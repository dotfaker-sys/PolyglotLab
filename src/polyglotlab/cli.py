"""polyglot CLI（7.1 / 9 第 6 周）：无 TTY 可运行，缺后端不崩溃。"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any

from . import capability
from .adapters import CERT_BACKENDS, FAMILY_BACKENDS, get_adapter
from .adapters import souffle_adapter as _souffle_adapter
from .adapters.base import DEFAULT_TIMEOUT_MS, BudgetExceeded, RunConfig
from .contracts import (
    EvidenceLevel,
    ProblemValidationError,
    ResultStatus,
    SolverResult,
    VerificationReport,
    jsonl_envelope,
    sha256_hex,
)
from .diff import compare_all, compare_reachability, minimize_counterexample
from .env import environment_fingerprint, runtime_capabilities
from .experiment import SQLiteStore, create_bundle, verify_bundle
from .frontend import load_problem, load_reachability_problem
from .ir import build_ir, build_reachability_ir
from .report import render_report
from .rpc import serve as serve_rpc
from .verifier import verify_reachability_result, verify_result
from .worker import (
    COMPLETED,
    PROTOCOL_VERSION,
    ArtifactStore,
    WorkerRunner,
    encode,
    last_result,
)

DEFAULT_OUT = "runs_workspace"
DEFAULT_BACKENDS = tuple(FAMILY_BACKENDS["graph-coloring"])
REACH_BACKENDS = tuple(FAMILY_BACKENDS["reachability"])


def _timed(fn, timings, key):
    t0 = time.perf_counter()
    try:
        return fn()
    finally:
        # 即使后端抛 BudgetExceeded 也要记录阶段耗时，避免后续 KeyError
        timings[key] = round((time.perf_counter() - t0) * 1000.0, 3)


def _execute(problem_path: str, backend_id: str, config: RunConfig, out_root: str,
             *, loader, builder, verifier, ir_relpath: str) -> dict:
    """通用管线：解析→IR→能力路由→lowering→执行→独立验证→Bundle→报告。"""
    timings: dict = {}
    t_total = time.perf_counter()
    problem = _timed(lambda: loader(problem_path), timings, "parse")
    ir = _timed(lambda: builder(problem), timings, "ir_build")

    cap_ok, cap_reason = _timed(lambda: capability.check(backend_id, ir), timings, "capability_check")
    adapter = get_adapter(backend_id)
    health_ok, health_reason = adapter.health_check()
    if not cap_ok or not health_ok:
        reason = cap_reason if not cap_ok else health_reason
        result = SolverResult(
            run_id=f"run-{uuid.uuid4().hex[:12]}", problem_id=ir.problem_id,
            problem_hash=ir.problem_hash, backend={"id": backend_id, "version": "UNVERIFIED"},
            status=ResultStatus.UNSUPPORTED, solution=None, objective=None,
            metrics={"enforcement": "evidence-gate"}, verification={"status": "NOT_APPLICABLE"},
            seed=config.seed, parameters=config.to_dict(),
            diagnostics=[{"diagnostic_id": "C001", "stage": "capability", "severity": "ERROR",
                          "message": reason}],
        )
        verification = VerificationReport("NOT_APPLICABLE", "no-execution", EvidenceLevel.UNVERIFIED,
                                          {"reason": reason}, ["未执行后端，不产出科学结论"])
        lowering = {"note": "capability gate rejected", "reason": reason}
    else:
        ok, why = adapter.validate_capability(ir)
        if not ok:
            raise RuntimeError(f"adapter capability mismatch: {why}")
        lowered = _timed(lambda: adapter.lower(ir, config), timings, "lowering")
        try:
            result = _timed(lambda: adapter.run(lowered, config), timings, "solver")
        except BudgetExceeded as exc:
            # 预算耗尽 ≠ UNSAT（白皮书 6.3 / BudgetExceeded 纪律）
            result = SolverResult(
                run_id=f"run-{uuid.uuid4().hex[:12]}", problem_id=ir.problem_id,
                problem_hash=ir.problem_hash,
                backend={"id": backend_id, "version": adapter.version},
                status=ResultStatus.TIMEOUT, solution=None, objective=None,
                metrics={"enforcement": "algorithmic-budget", "budget_reason": str(exc)},
                verification={"status": "NOT_APPLICABLE"},
                seed=config.seed, parameters=config.to_dict(),
                diagnostics=[{"diagnostic_id": "B001", "stage": "solver", "severity": "WARNING",
                              "message": str(exc)}],
            )
        timings["solver"] = result.metrics.get("solver_wall_time_ms", timings["solver"])
        verification = _timed(lambda: verifier(ir, result), timings, "validation")
        result.verification = verification.to_dict()
        lowering = lowered.to_dict()
        cleanup_warning = _cleanup_warning(adapter)
        if cleanup_warning:
            result.diagnostics.append({
                "diagnostic_id": "C002", "stage": "cleanup", "severity": "WARNING",
                "message": cleanup_warning,
            })

    env = environment_fingerprint()
    stdout_log = json.dumps(jsonl_envelope(
        "event.completed", {"run_id": result.run_id, "status": result.status.value},
        task_id=result.run_id, message_id=str(uuid.uuid4()),
        timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    ), ensure_ascii=False) + "\n"
    stderr_log = "".join(f"[{d.get('stage')}] {d.get('message')}\n" for d in result.diagnostics) or "(empty)\n"

    store = SQLiteStore(os.path.join(out_root, "experiments.sqlite3"))
    env["storage_mode"] = store.mode
    env["storage_note"] = store.fallback_reason or "SQLite 事务索引可用"

    ctx = {"result": result.to_dict(), "verification": verification.to_dict(),
           "ir": ir.to_dict(), "stage_timings": timings, "environment": env,
           "comparison": None}
    report_md = render_report(ctx)
    timings["serialization"] = 0.0
    bundle_path, manifest = create_bundle(
        out_root, problem=problem, ir=ir, result=result, verification=verification,
        config=config.to_dict(), stage_timings=timings, environment=env,
        lowering=lowering, stdout_log=stdout_log, stderr_log=stderr_log, report_md=report_md,
        ir_relpath=ir_relpath,
    )
    timings["serialization"] = round((time.perf_counter() - t_total) * 1000.0
                                     - sum(v for k, v in timings.items() if k != "serialization"), 3)
    store.insert(result, verification, bundle_path)
    store.close()
    return {"bundle_path": bundle_path, "result": result, "verification": verification,
            "manifest": manifest, "report_md": report_md, "ir": ir,
            "storage_mode": store.mode, "storage_note": env["storage_note"]}


def _cleanup_warning(adapter) -> str | None:
    """第 77 轮修复：adapter.cleanup() 此前被 `except Exception: pass` 裸吞，
    清理失败（残留进程 / 无法关闭临时目录）完全不可见。现返回告警文本，
    由调用方落到 result.diagnostics 或 stderr；仍不让清理失败中断主流程。"""
    try:
        adapter.cleanup()
    except Exception as exc:  # noqa: BLE001 - 清理失败不改变求解结论，但必须留痕
        return (f"adapter.cleanup() 失败（{type(exc).__name__}: {exc}）；"
                "可能残留子进程/临时资源")
    return None


def cadical_certificate_runner(ir, *, timeout_ms: int | None = None):
    """第 51 轮：UNSAT 默认佐证器——现场跑 CaDiCaL+drat-trim 机检证书。

    返回 cadical_adapter 写入的机检证书摘要 dict；二进制缺失/超时/非 UNSAT
    一律返回 None，由 verifier 回退穷举。编排层注入，verifier 保持纯函数。
    第 54 轮：新增 `timeout_ms` 可选参数——RPC 图形入口把请求的求解预算传进来
    （第 53 轮评审：佐证器此前固定用自己的默认预算，与请求预算脱节）。
    """
    from .adapters.cadical_adapter import CadicalAdapter
    ad = CadicalAdapter()
    if not ad.health_check()[0]:
        return None
    try:
        cfg = RunConfig(timeout_ms=timeout_ms) if timeout_ms else RunConfig()
        result = ad.run(ad.lower(ir, cfg), cfg)
    finally:
        warn = _cleanup_warning(ad)
        if warn:
            # 求解结果已拿到时把告警挂到结果上；异常路径下只能进 stderr。
            if "result" in locals():
                result.diagnostics.append({
                    "diagnostic_id": "C002", "stage": "cleanup",
                    "severity": "WARNING", "message": warn})
            else:
                print(f"WARNING: {warn}", file=sys.stderr)
    if result.status == ResultStatus.UNSAT:
        cert = (result.metrics or {}).get("verification")
        return cert if isinstance(cert, dict) else None
    return None


def _graph_verifier(ir, result):
    """图着色默认验证：UNSAT 优先用机检证书佐证，穷举后备。"""
    return verify_result(ir, result, certificate_runner=cadical_certificate_runner)


def execute(problem_path: str, backend_id: str, config: RunConfig,
            out_root: str = DEFAULT_OUT) -> dict:
    return _execute(problem_path, backend_id, config, out_root,
                    loader=load_problem, builder=build_ir, verifier=_graph_verifier,
                    ir_relpath="ir/graph_ir.json")


def execute_reach(problem_path: str, backend_id: str, config: RunConfig,
                  out_root: str = DEFAULT_OUT) -> dict:
    return _execute(problem_path, backend_id, config, out_root,
                    loader=load_reachability_problem, builder=build_reachability_ir,
                    verifier=verify_reachability_result,
                    ir_relpath="ir/reachability_ir.json")


def _compare_record(problem_path, config, out_root, backends, executor, compare_fn) -> dict:
    runs = [executor(problem_path, b, config, out_root) for b in backends]
    ir = runs[0]["ir"]
    results = [r["result"] for r in runs]
    cmp = compare_all(ir, results, compare_fn=compare_fn)
    cid = f"cmp-{uuid.uuid4().hex[:12]}"
    path = os.path.join(out_root, "comparisons")
    os.makedirs(path, exist_ok=True)
    record = {
        "comparison_id": cid, "problem_hash": ir.problem_hash,
        "family": ir.domain_name,
        "runs": [{"backend": r["result"].backend.get("id"),
                  "run_id": r["result"].run_id, "bundle": r["bundle_path"]} for r in runs],
        "statuses": [{"backend": r["result"].backend.get("id"),
                      "status": r["result"].status.value,
                      "evidence_level": r["verification"].to_dict().get("evidence_level")}
                     for r in runs],
        "comparison": cmp,
        "note": "差分比较的是共同问题契约下的语义一致性，不是性能排名；单路径不构成差分验收",
    }
    with open(os.path.join(path, f"{cid}.json"), "w", encoding="utf-8") as f:
        json.dump(record, f, ensure_ascii=False, indent=2)
    if cmp["comparable"] and cmp["agreement"] is False:
        def pred(ir2):
            rr = []
            for b in backends:
                a = get_adapter(b)
                rr.append(a.run(a.lower(ir2, config), config))
            return compare_all(ir2, rr, compare_fn=compare_fn)["agreement"] is False
        min_ir, rounds = minimize_counterexample(ir, pred)
        with open(os.path.join(path, f"{cid}.counterexample.json"), "w", encoding="utf-8") as f:
            json.dump({"minimized_edges": [list(e) for e in min_ir.edges],
                       "rounds": rounds, "status": "DISCOVERED-not-triaged",
                       "backends": backends}, f, ensure_ascii=False, indent=2)
    return {"comparison": cmp, "comparison_id": cid,
            "statuses": record["statuses"],
            "bundles": [r["bundle_path"] for r in runs],
            "bundle_a": runs[0]["bundle_path"],
            "bundle_b": runs[1]["bundle_path"] if len(runs) > 1 else None}


def cmd_compare(problem_path: str, config: RunConfig, out_root: str,
                backends: list[str] | None = None) -> dict:
    """图着色三路径差分（26 章 P1）。"""
    return _compare_record(problem_path, config, out_root,
                           list(backends or DEFAULT_BACKENDS), execute, None)


def cmd_compare_reach(problem_path: str, config: RunConfig, out_root: str,
                      backends: list[str] | None = None) -> dict:
    """关系可达性差分。当前仅 Native BFS 通过 G3，默认单路径 → 明确不构成验收。"""
    return _compare_record(problem_path, config, out_root,
                           list(backends or REACH_BACKENDS), execute_reach, compare_reachability)


def _compare_text_summary(label: str, out: dict) -> str:
    """人类可读差分摘要（第 57 轮）；默认输出仍是 JSON，仅 --text 时使用。"""
    cmp = out.get("comparison") or {}
    lines = [f"问题: {label}",
             f"差分: comparable={cmp.get('comparable')} agreement={cmp.get('agreement')}"]
    for s in out.get("statuses") or []:
        lines.append(f"  - {s.get('backend')!s:<12s} status={s.get('status')!s:<10s} "
                     f"evidence={s.get('evidence_level')!s}")
    reason = cmp.get("reason")
    if reason:
        lines.append(f"说明: {reason}")
    for b in out.get("bundles") or []:
        lines.append(f"bundle: {b}")
    return "\n".join(lines)


def _run_text_summary(out: dict) -> str:
    v = out["verification"].to_dict()
    return "\n".join([
        f"run_id: {out['result'].run_id}",
        f"status: {out['result'].status.value}",
        f"verification: {v.get('status')} evidence={v.get('evidence_level')}",
        f"bundle: {out['bundle_path']}",
    ])


def cmd_worker_run(problem_path: str, config: RunConfig, out_root: str) -> dict:
    """阶段 I 验收：真实 JSONL 跨进程往返 + 资源观测 + Artifact 原子提交。

    一个 Worker 里连发两条 request（echo 协议自测 + souffle 真实求解），
    验证 seq 递增、done 终帧、结果帧解析；事件流与原始输出落为不可变快照。
    """
    prob = load_reachability_problem(problem_path)
    ir = build_reachability_ir(prob)
    cap_ok, cap_reason = capability.check("souffle", ir)
    health_ok, health_reason = get_adapter("souffle").health_check()
    if not cap_ok or not health_ok:
        return {"status": "UNSUPPORTED",
                "reason": cap_reason if not cap_ok else health_reason}

    model = get_adapter("souffle").lower(ir, config)
    program = model.metadata["datalog_program"]
    tp = _souffle_adapter.TP

    requests = [
        {"op": "echo", "payload": "protocol-smoke"},
        {"op": "souffle", "program": program, "exe": _souffle_adapter._exe(),
         "env_patch": {"LD_LIBRARY_PATH": os.path.join(tp, "lib"),
                       "PATH": os.path.join(tp, "bin")}},
    ]
    runner = WorkerRunner(worker_id=f"cli-{uuid.uuid4().hex[:8]}",
                          requests=requests, timeout_ms=config.timeout_ms)
    outcome = runner.run()

    store = ArtifactStore(os.path.join(out_root, "worker_artifacts"))
    run_id = f"worker-{uuid.uuid4().hex[:12]}"
    events_jsonl = "".join(encode(e) for e in outcome.events)
    result_frame = last_result(outcome.events)
    commit = store.commit(run_id, {
        "worker/events.jsonl": events_jsonl,
        "worker/outcome.json": outcome.to_dict(),
        "worker/stdout.log": outcome.stdout,
        "worker/stderr.log": outcome.stderr,
        "worker/requests.json": requests,
    }, metadata={"problem_id": ir.problem_id,
                 "worker_protocol": PROTOCOL_VERSION,
                 "backend": "souffle", "runner_status": outcome.status})
    verification = store.verify(run_id)

    return {
        "status": "PASS" if (outcome.status == COMPLETED and verification["status"] == "PASS"
                             and result_frame is not None and not outcome.protocol_errors)
                  else "FAIL",
        "runner": outcome.to_dict(),
        "result_frame": ({"op": result_frame["op"], "exit_code": result_frame["exit_code"],
                          "stdout_bytes": len(result_frame["stdout"].encode("utf-8"))}
                         if result_frame else None),
        "artifact": {"run_id": run_id, "path": commit["path"],
                     "files": commit["file_count"], "verify": verification},
    }


def _l3(args) -> dict:
    """白皮书第三层工作包的统一只读/可复现入口（第 33 轮）。"""
    from . import layers
    from .diff import compare_all

    a = args.action
    if a == "semantic":
        src = {"family": "graph-coloring", "constraint_count": 2,
               "objective": None, "domain_bound": 3,
               "solution_set": [[0, 1], [1, 0]]}
        tgt = {"family": "graph-coloring", "constraint_count": 2,
               "objective": None, "domain_bound": 3,
               "solution_set": [[1, 0], [0, 1]]}
        mp = layers.semantic.mapping_record(["c[v]"], ["assign(V,C)"])
        return layers.semantic.semantic_diff_report(src, tgt, [mp], evidence_level="V2")
    if a == "dsl":
        # 第 40 轮：正式 DSL 接入（lark G4–G6）。--problem 可指向 .pgl 文件；
        # 未给则用与 examples/map-coloring-001.json 等价的内置算例做差分验收。
        from pathlib import Path as _Path

        from . import dsl as _dsl
        default_text = (
            "problem map-coloring-001 {\n"
            "  family graph-coloring;\n  mode decision;\n  colors 3;\n"
            "  nodes A B C;\n  edge A -> B;\n  edge B -> C;\n"
            "  edge C -> A;\n  seed 20261207;\n}\n")
        # 第 42 轮严谨审查：`_l3` 里 semantic 分支已有 dict 型 `src`，
        # 同一函数内再赋 str 会触发 mypy [assignment]。改独立变量名，不靠 ignore。
        if args.problem:
            text = _Path(args.problem).read_text(encoding="utf-8")
            dsl_source: str = args.problem
        else:
            text, dsl_source = default_text, "<builtin-dsl>"
        rec = _dsl.parse_dsl(text, dsl_source)
        out = {"schema": "polyglotlab-cli-dsl/1.0", "source": dsl_source,
               "status": rec["status"], "token_count": rec.get("token_count"),
               "token_violations": rec.get("token_violations"),
               "rule_level_provenance": rec.get("rule_level_provenance"),
               "error": rec.get("error")}
        if rec["status"] == "PASS":
            out.update({
                "spec_signature": rec["spec_signature"],
                "token_stream": _dsl.ledger_jsonl(rec["token_ledger"]),
                "token_stream_sha256": rec["token_stream_jsonl_sha256"],
                "token_explorer": _dsl.token_explorer(
                    rec["token_ledger"], token_type="NAME"),
                "bundle_embedded": True,
                "differential": _dsl.differential_json_vs_dsl(
                    "examples/map-coloring-001.json", text)
                if dsl_source == "<builtin-dsl>" else "SKIPPED_CUSTOM_SOURCE",
            })
        return out
    if a == "domains":
        from .layers import domains as _domains
        return _domains.run_all_domains()
    if a == "boundary":
        from .layers import boundary as _boundary
        return _boundary.boundary_manifest()
    if a == "stages":
        import json as _json
        from pathlib import Path as _Path
        # cli.py 在 src/polyglotlab/，三级 parent 才是仓库根；两级会指到 src/。
        p = _Path(__file__).resolve().parent.parent.parent / "spikes" / \
            "round40_stage_acceptance.json"
        if not p.is_file():
            return {"status": "EVIDENCE_MISSING",
                    "note": "请先运行 python3 tools/round40_stage_acceptance.py"}
        return _json.loads(p.read_text(encoding="utf-8"))
    if a == "faults":
        # 真实内核/进程级故障演练，不是注入模拟
        from .layers import faults as _faults
        return _faults.run_all_faults()
    if a == "remaining":
        import json as _json
        from pathlib import Path as _Path
        p = _Path(__file__).resolve().parent.parent.parent / "spikes" / \
            "round41_coverage.json"
        if not p.is_file():
            return {"status": "EVIDENCE_MISSING",
                    "note": "请先运行 python3 tools/round41_completion.py"}
        return _json.loads(p.read_text(encoding="utf-8"))
    if a == "registry":
        return layers.registry.default_registry().manifest()
    if a == "cache":
        c = layers.cache.SixLayerCache()
        key = layers.cache.execution_fingerprint(
            input_hash="demo", backend_id="z3", backend_version="4.15.3.0",
            ir_schema_version="graph-ir/1.0", config={"seed": 0},
            environment="cpu-only")
        c.put("L2_RESULT_MEMO", key, {"demo": True})
        return {"lookup": c.get(key), "stats": c.stats(),
                "invalidate": c.invalidate("backend_version"), "after": c.get(key)}
    if a == "events":
        log = layers.events.TaskEventLog("run-l3-demo")
        states = ["VALIDATED", "RUNNING", "FINALIZING", "COMPLETED"]
        return {"transitions": [log.transition(s) for s in states],
                "summary": log.summary(), "illegal": log.transition("RUNNING")}
    if a == "batch":
        br = layers.scheduler.BatchRunner()
        tasks = [{"run_id": f"r{i}", "n": i} for i in range(3)]
        out = br.run_batch(tasks, lambda x: {"n": x["n"]})
        out["analytics"] = layers.scheduler.analytics([
            {"environment": "cpu-only", "backend": "z3", "total_ms": 2.0,
             "timings_ms": {"parse": 0.2, "solve": 1.8}},
            {"environment": "cpu-only", "backend": "z3", "total_ms": 2.4,
             "timings_ms": {"parse": 0.3, "solve": 2.1}}])
        return out
    if a == "fuzz":
        out = layers.fuzz.run_fuzz(
            lambda x: x if x % 7 == 0 else 1 // (x % 2 + 1),
            seeds=7, iterations=64, budget_ms=500.0)
        out["shrink"] = layers.fuzz.shrink(
            [1, 2, 3, 4, 5], lambda xs: any(v == 3 for v in xs))
        return out
    if a == "rank":
        runs = [{"run_id": "a", "backend": "z3", "total_ms": 2.0,
                 "raw_run_ref": "bundle-a", "verified": True},
                {"run_id": "b", "backend": "dfs", "total_ms": 0.8,
                 "raw_run_ref": "bundle-b", "verified": True}]
        return {"ranking": layers.benchmark.rank(runs),
                "rejected": layers.benchmark.rank(
                    [{"run_id": "c", "backend": "z3", "total_ms": 1.0,
                      "verified": False}]),
                "protocol": layers.benchmark.evaluation_protocol()}
    if a == "dataset":
        return layers.dataset.dataset_manifest(
            dataset_id="demo", version="1.0", source_url="urn:internal",
            source_name="demo", license_expression="CC0-1.0",
            downloaded_at="2026-12-09", snapshot_date="2026-12-09",
            content_hash="0" * 64, preprocessing_version="none/1.0",
            split_manifest={"train": 1, "dev": 0, "test": 0,
                            "hidden": 0, "seed": 7})
    if a == "perf":
        out = layers.perf.measure(lambda: sum(range(1000)), repeats=5, warmups=1)
        out["claim_check"] = layers.perf.performance_claim_complete({"cpu": "unknown"})
        return out
    if a == "science":
        return layers.science.reproducible_bundle(n=32)
    if a == "workbench":
        snap = layers.workbench.render(
            {"tokens": ["a", "+", "b"]},
            ir={"ir_schema_version": "graph-ir/1.0", "nodes": ["a"]},
            backends=[capability.manifest(b) for b in capability.REGISTRY],
            runs=[{"run_id": "demo", "backend": "z3", "status": "SAT"}])
        return {"snapshot": snap, "text": layers.workbench.text(snap)}
    if a == "egraph":
        return layers.egraph.saturation_demo()
    if a == "asp":
        prob = load_problem(args.problem or "examples/map-coloring-001.json")
        ir = build_ir(prob)
        cfg = RunConfig()
        results = []
        for bid in ("native-dfs", "z3", "ortools", "clingo"):
            ad = get_adapter(bid)
            results.append(ad.run(ad.lower(ir, cfg), cfg))
        return {"backends": [r.status.value for r in results],
                "differential": compare_all(ir, results),
                "verification_pending": [r.verification for r in results]}
    if a == "cert":
        # 第 50 轮：DRAT 机检证书路径四路验收（含 cadical）。不并入默认三路径差分，
        # 单独呈现每路的验证等级；cadical 缺二进制时返回 UNSUPPORTED 不崩溃。
        prob = load_problem(args.problem or "examples/map-coloring-001.json")
        ir = build_ir(prob)
        cfg = RunConfig()
        results = []
        cleanup_warnings = []
        for bid in CERT_BACKENDS:
            ad = get_adapter(bid)
            results.append(ad.run(ad.lower(ir, cfg), cfg))
            warn = _cleanup_warning(ad)
            if warn:
                cleanup_warnings.append({"backend": bid, "warning": warn})
        return {
            "backends": [r.backend.get("id") for r in results],
            "statuses": [r.status.value for r in results],
            "verification": [r.verification for r in results],
            "cleanup_warnings": cleanup_warnings,
            "differential": compare_all(ir, results),
            "note": "cadical 路径的 UNSAT 由 drat-trim 独立机检；SAT witness 由 verifier 逐边验证；"
                    "默认 graph-coloring 三路径差分不变",
        }
    recs = [
        {"run_id": "a", "backend": "z3", "status": "SAT", "total_ms": 2.0,
         "verified": True, "timings_ms": {"parse": 0.2, "solve": 1.8}},
        {"run_id": "b", "backend": "dfs", "status": "SAT", "total_ms": 0.8,
         "verified": True, "timings_ms": {"parse": 0.1, "solve": 0.7}}]
    hp = layers.warehouse.health_check()
    out = {"health": hp, "analyze": layers.warehouse.analyze(recs)}
    if args.out_dir:
        out["archive"] = layers.warehouse.archive(
            recs, os.path.join(args.out_dir, "runs.parquet"))
    return out


def main(argv=None) -> int:
    # 第 84 轮：Windows 控制台默认代码页无法编码中文 JSON → 统一 UTF-8（失败则保持原状）
    for _s in (sys.stdout, sys.stderr):
        _rc = getattr(_s, "reconfigure", None)
        if callable(_rc):
            try:
                _rc(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                continue
    ir: Any  # 两个问题族共用同一 CLI 入口；IR 形状由各问题族契约定义
    p = argparse.ArgumentParser(prog="polyglot", description="PolyglotLab v1.7 first slice")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("doctor")
    pv = sub.add_parser("validate"); pv.add_argument("problem_file")
    pc = sub.add_parser("compile"); pc.add_argument("problem_file")
    pr = sub.add_parser("run")
    pr.add_argument("problem_file"); pr.add_argument("--backend", default="native-dfs",
                                                     choices=list(dict.fromkeys(
                                                         (*DEFAULT_BACKENDS, "cadical"))))
    pr.add_argument("--seed", type=int, default=20261207)
    pr.add_argument("--timeout-ms", type=int, default=DEFAULT_TIMEOUT_MS)
    pr.add_argument("--out", default=DEFAULT_OUT)
    pr.add_argument("--text", action="store_true", help="人类可读摘要而非 JSON")
    pcm = sub.add_parser("compare"); pcm.add_argument("problem_file")
    pcm.add_argument("--seed", type=int, default=20261207)
    pcm.add_argument("--timeout-ms", type=int, default=DEFAULT_TIMEOUT_MS)
    pcm.add_argument("--out", default=DEFAULT_OUT)
    pcm.add_argument("--text", action="store_true", help="人类可读摘要而非 JSON")
    pve = sub.add_parser("verify"); pve.add_argument("bundle_dir")
    prf = sub.add_parser("refs"); prf.add_argument("backend", nargs="?", default="z3")

    # 第二个问题族
    prv = sub.add_parser("reach-validate"); prv.add_argument("problem_file")
    prc = sub.add_parser("reach-compile"); prc.add_argument("problem_file")
    prr = sub.add_parser("reach-run")
    prr.add_argument("problem_file"); prr.add_argument("--backend", default="native-bfs",
                                                       choices=list(FAMILY_BACKENDS["reachability"]))
    prr.add_argument("--seed", type=int, default=20261207)
    prr.add_argument("--timeout-ms", type=int, default=DEFAULT_TIMEOUT_MS)
    prr.add_argument("--out", default=DEFAULT_OUT)
    prr.add_argument("--text", action="store_true", help="人类可读摘要而非 JSON")
    prcm = sub.add_parser("reach-compare"); prcm.add_argument("problem_file")
    prcm.add_argument("--seed", type=int, default=20261207)
    prcm.add_argument("--timeout-ms", type=int, default=DEFAULT_TIMEOUT_MS)
    prcm.add_argument("--out", default=DEFAULT_OUT)
    prcm.add_argument("--text", action="store_true", help="人类可读摘要而非 JSON")
    # 阶段 I 工作包
    pwr = sub.add_parser("worker-run"); pwr.add_argument("problem_file")
    pwr.add_argument("--seed", type=int, default=20261207)
    pwr.add_argument("--timeout-ms", type=int, default=DEFAULT_TIMEOUT_MS)
    pwr.add_argument("--out", default=DEFAULT_OUT)
    # 第 60 轮：代码来源台账（来源线 v1）
    pprov = sub.add_parser("provenance",
                           help="代码来源台账：审计任意仓库的未声明开源代码（第 60 轮）")
    pprov.add_argument("repo", nargs="?", default=".")
    pprov.add_argument("--offline", default=None, metavar="LEDGER",
                       help="按既有台账离线重放（不联网）")
    pprov.add_argument("--delay", type=float, default=1.0,
                       help="两次查询间隔秒数（匿名限流保护）")
    pprov.add_argument("--max-files", type=int, default=1500)
    pprov.add_argument("--out", default=None, help="写出全量台账 JSON 的路径")
    # 第 62 轮：相似度判定（抓"改过的开源代码"）
    pprov.add_argument("--corpus", action="append", default=None, metavar="DIR",
                       help="本地开源源码语料目录（可多次给出）；给出则启用相似度红绿灯")
    pprov.add_argument("--similarity-threshold", type=float, default=0.8,
                       help="相似度阈值（默认 0.8；0.7 更严）")
    pprov.add_argument("--similarity-min-lines", type=int, default=15)
    pprov.add_argument("--engine", choices=["swh", "scanoss"], default="swh",
                       help="精确匹配引擎：swh=Software Heritage 字节匹配（默认）；"
                            "scanoss=调用 SCANOSS 官方扫描器（片段级，需 pip install scanoss，"
                            "联网且受匿名限流；配置 SCANOSS_API_KEY 可提高额度）")
    pprov.add_argument("--scanoss-timeout", type=int, default=180)
    # 第 33 轮：第三层工作包统一入口（43 章 II–V / 14 / 18 / 23 / 45 / 46）
    pl3 = sub.add_parser("l3", help="第三层工作包（白皮书 v1.7 中长期路线）")
    pl3.add_argument("action", choices=[
        "semantic", "registry", "cache", "events", "batch", "fuzz", "rank",
        "dataset", "perf", "science", "workbench", "egraph", "asp", "warehouse",
          # 第 40 轮：第三层收口（DSL G4–G6 / 领域契约 / 产品边界 / 阶段验收）
          "dsl", "domains", "boundary", "stages",
          # 第 41 轮：剩余项封口（真实故障演练 / 剩余事实台账）
          "faults", "remaining",
          # 第 50 轮：DRAT 机检证书路径四路验收
          "cert"])
    pl3.add_argument("--problem", default=None)
    pl3.add_argument("--out-dir", default=None)
    # 7.3：JSON Lines 计算核心 + polyglot ui 真交互式终端入口
    sub.add_parser("rpc", help="JSONL Compute Core over stdio（供 TUI 调用）")
    sub.add_parser("mcp", help="MCP server over stdio（供 AI 助手直接调用证据链工具）")
    pui = sub.add_parser("ui", help="进入 OpenTUI 真交互式终端工作台（需要 TTY）")
    pui.add_argument("--problem", default="examples/map-coloring-001.json")
    # 第 57 轮：自然语言入口（可选层；LLM 只做翻译，证据仍来自本机真实执行）
    pa = sub.add_parser("ask", help="自然语言→问题 JSON→本机求解与差分（需 OpenAI 兼容 LLM）")
    pa.add_argument("text", nargs="?", default=None, help="自然语言问题描述；缺省读 stdin")
    pa.add_argument("--file", default=None, help="从文件读取描述（与 text 二选一）")
    pa.add_argument("--dry-run", action="store_true", help="只生成问题 JSON 并落盘，不执行求解")
    pa.add_argument("--json", action="store_true", help="输出完整 JSON（默认人类可读摘要）")
    pa.add_argument("--max-attempts", type=int, default=2)
    pa.add_argument("--seed", type=int, default=20261207)
    pa.add_argument("--timeout-ms", type=int, default=DEFAULT_TIMEOUT_MS)
    pa.add_argument("--out", default=DEFAULT_OUT)
    # 第 61 轮：复现线入口（论文仓库 → 环境评估/声明对照/三级结论/报告）
    prep = sub.add_parser("repro", help="复现一个论文仓库：环境评估→声明对照→三级结论→报告")
    prep.add_argument("target", help="本地仓库路径或 git URL")
    prep.add_argument("--out", default="runs_workspace/repro")
    prep.add_argument("--provenance", action="store_true",
                      help="附带来源台账扫描（联网；匿名限流，建议 --provenance-max-files 控制）")
    prep.add_argument("--provenance-max-files", type=int, default=60)
    prep.add_argument("--timeout-ms", type=int, default=180000)
    prep.add_argument("--claim-memory-mb", type=int, default=4096,
                      help="单条声明执行的地址空间上限（MB）；重套件可调大")
    prep.add_argument("--json", action="store_true")
    args = p.parse_args(argv)

    try:
        if args.cmd == "doctor":
            print(json.dumps({"environment": environment_fingerprint(),
                              "runtime": runtime_capabilities(),
                              "capability_registry": capability.REGISTRY,
                              "family_backends": FAMILY_BACKENDS,
                              "backend_health": {b: get_adapter(b).health_check()
                                                 for b in capability.REGISTRY},
                              "evidence_cards": ["backend-references/z3.yaml",
                                                 "backend-references/ortools.yaml",
                                                 "backend-references/souffle.yaml"]},
                             ensure_ascii=False, indent=2))
        elif args.cmd == "validate":
            prob = load_problem(args.problem_file)
            print(json.dumps({"status": "PASS", "problem": prob.to_dict()}, ensure_ascii=False, indent=2))
        elif args.cmd == "compile":
            ir = build_ir(load_problem(args.problem_file))
            print(json.dumps(ir.to_dict(), ensure_ascii=False, indent=2))
        elif args.cmd in ("run", "compare", "reach-run", "reach-compare"):
            cfg = RunConfig(seed=args.seed, timeout_ms=args.timeout_ms)
            if args.cmd == "run":
                out = execute(args.problem_file, args.backend, cfg, args.out)
                if args.text:
                    print(_run_text_summary(out))
                else:
                    print(json.dumps({"run_id": out["result"].run_id,
                                      "status": out["result"].status.value,
                                      "verification": out["verification"].to_dict(),
                                      "bundle": out["bundle_path"]}, ensure_ascii=False, indent=2))
            elif args.cmd == "compare":
                out = cmd_compare(args.problem_file, cfg, args.out)
                if args.text:
                    print(_compare_text_summary(args.problem_file, out))
                else:
                    print(json.dumps(out, ensure_ascii=False, indent=2, default=str))
            elif args.cmd == "reach-run":
                out = execute_reach(args.problem_file, args.backend, cfg, args.out)
                if args.text:
                    print(_run_text_summary(out))
                else:
                    print(json.dumps({"run_id": out["result"].run_id,
                                      "status": out["result"].status.value,
                                      "verification": out["verification"].to_dict(),
                                      "diagnostics": out["result"].diagnostics,
                                      "bundle": out["bundle_path"]}, ensure_ascii=False, indent=2))
            else:
                out = cmd_compare_reach(args.problem_file, cfg, args.out)
                if args.text:
                    print(_compare_text_summary(args.problem_file, out))
                else:
                    print(json.dumps(out, ensure_ascii=False, indent=2, default=str))
        elif args.cmd == "worker-run":
            out = cmd_worker_run(args.problem_file,
                                 RunConfig(seed=args.seed, timeout_ms=args.timeout_ms),
                                 args.out)
            print(json.dumps(out, ensure_ascii=False, indent=2))
        elif args.cmd == "reach-validate":
            prob = load_reachability_problem(args.problem_file)
            print(json.dumps({"status": "PASS", "problem": prob.to_dict()}, ensure_ascii=False, indent=2))
        elif args.cmd == "reach-compile":
            ir = build_reachability_ir(load_reachability_problem(args.problem_file))
            print(json.dumps(ir.to_dict(), ensure_ascii=False, indent=2))
        elif args.cmd == "verify":
            print(json.dumps(verify_bundle(args.bundle_dir), ensure_ascii=False, indent=2))
        elif args.cmd == "rpc":
            # stdout 是 JSONL 协议流，绝不写别的；诊断日志走 stderr
            return serve_rpc(root=os.path.dirname(os.path.dirname(
                os.path.dirname(os.path.abspath(__file__)))))
        elif args.cmd == "mcp":
            from .mcp_server import serve as serve_mcp
            return serve_mcp()
        elif args.cmd == "ui":
            import shutil
            import subprocess
            root = os.path.dirname(os.path.dirname(
                os.path.dirname(os.path.abspath(__file__))))
            entry = os.path.join(root, "tui", "src", "main.ts")
            if not sys.stdin.isatty() or not sys.stdout.isatty():
                print(json.dumps({
                    "status": "NO_TTY",
                    "message": "真交互式 TUI 需要 TTY；非 TTY 环境请使用普通 CLI 子命令",
                    "fallback": ["doctor", "validate", "compile", "run", "compare",
                                 "verify", "refs", "worker-run", "l3", "rpc"],
                    "note": "9.1：无 TTY 时普通 CLI 子命令仍可运行，不伪造交互"},
                    ensure_ascii=False, indent=2), file=sys.stderr)
                return 2
            bun = shutil.which("bun")
            if not bun or not os.path.isfile(entry):
                print(json.dumps({"status": "RUNTIME_UNAVAILABLE",
                                  "bun": bun, "entry": entry,
                                  "message": "需要 Bun 1.4.0+ 与 tui/ 源码；"
                                             "请用 bun install 重建 TUI 运行时"},
                                 ensure_ascii=False, indent=2), file=sys.stderr)
                return 3
            env = dict(os.environ)
            env["POLYGLOTLAB_ROOT"] = root
            env["POLYGLOTLAB_PROBLEM"] = args.problem
            env.setdefault("TERM", "xterm-256color")
            return subprocess.call([bun, "run", entry], cwd=root, env=env)
        elif args.cmd == "l3":
            print(json.dumps(_l3(args), ensure_ascii=False, indent=2, default=str))
            return 0
        elif args.cmd == "provenance":
            if getattr(args, "engine", "swh") == "scanoss":
                from .layers import scanoss_engine as _scanoss
                led = _scanoss.scan(args.repo, timeout_s=args.scanoss_timeout)
                print(json.dumps(led, ensure_ascii=False, indent=2))
                return 0 if led.get("status") in ("OK",) else 1
            from .layers import provenance as _prov
            from .layers import similarity as _sim
            offline = args.offline
            client = None if offline else _prov.SwhClient(delay_seconds=args.delay)
            ledger = _prov.scan(args.repo, client=client, offline_ledger=offline,
                                max_files=args.max_files)
            payload: dict = {"verdict": ledger["verdict"], "mode": ledger["mode"],
                             "summary": ledger["summary"], "flags": ledger["flags"],
                             "declared_roots": ledger["declared_roots"],
                             "corpus": ledger["corpus"],
                             "limitations": ledger["limitations"]}
            if args.corpus:
                sim = _sim.scan_similarity(
                    args.repo, args.corpus,
                    threshold=args.similarity_threshold,
                    min_lines=args.similarity_min_lines)
                payload["similarity"] = sim
                if payload["verdict"] == "PASS" and sim["verdict"] == "FLAGS_FOUND":
                    payload["verdict"] = "FLAGS_FOUND"
            if args.out:
                _prov.write_ledger(ledger, args.out)
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        elif args.cmd == "refs":
            card = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
                                "backend-references", f"{args.backend}.yaml")
            print(Path(card).read_text(encoding="utf-8") if os.path.isfile(card)
                  else f"Evidence Card not found: {card}")
        elif args.cmd == "ask":
            from . import nl as _nl
            text: str | None = args.text
            if args.file:
                with open(args.file, encoding="utf-8") as f:
                    text = f.read()
            if not text:
                if sys.stdin.isatty():
                    print(json.dumps({"status": "NO_INPUT",
                                      "message": "需要自然语言描述：polyglot ask \"...\" / --file / stdin"},
                                     ensure_ascii=False, indent=2), file=sys.stderr)
                    return 2
                text = sys.stdin.read()
            nl_cfg = _nl.config_from_env()
            if nl_cfg is None:
                print(json.dumps({
                    "status": "LLM_NOT_CONFIGURED",
                    "required_env": [_nl.ENV_BASE_URL, _nl.ENV_API_KEY, _nl.ENV_MODEL],
                    "note": "LLM 只做自然语言→问题 JSON 的翻译；求解/差分/验证全部本机真实执行；"
                            "密钥只从环境变量读取，不入库、不入日志",
                    "examples": {
                        "deepseek": {"POLYGLOTLAB_LLM_BASE_URL": "https://api.deepseek.com/v1",
                                     "POLYGLOTLAB_LLM_MODEL": "deepseek-chat"},
                        "qwen": {"POLYGLOTLAB_LLM_BASE_URL":
                                 "https://dashscope.aliyuncs.com/compatible-mode/v1",
                                 "POLYGLOTLAB_LLM_MODEL": "qwen-plus"}},
                }, ensure_ascii=False, indent=2), file=sys.stderr)
                return 3
            try:
                parsed = _nl.parse_nl_problem(text, nl_cfg, max_attempts=args.max_attempts)
            except _nl.NLClientError as exc:
                print(json.dumps({"status": "NL_PARSE_FAILED", "message": str(exc)},
                                 ensure_ascii=False, indent=2), file=sys.stderr)
                return 1
            ask_id = f"ask-{uuid.uuid4().hex[:12]}"
            ask_dir = os.path.join(args.out, "ask", ask_id)
            os.makedirs(ask_dir, exist_ok=True)
            problem_path = os.path.join(ask_dir, "problem.generated.json")
            with open(problem_path, "w", encoding="utf-8") as f:
                json.dump(parsed.raw, f, ensure_ascii=False, indent=2)
            provenance = {
                "schema": "polyglotlab-nl-provenance/1.0",
                "ask_id": ask_id,
                "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "model": parsed.model,
                "endpoint_host": _nl.endpoint_host(nl_cfg.base_url),
                "attempts": parsed.attempts,
                "family": parsed.family,
                "problem_id": parsed.raw.get("problem_id"),
                "description_sha256": sha256_hex(text.encode("utf-8")),
                "prompt_sha256": parsed.prompt_sha256,
                "response_sha256": parsed.response_sha256,
                "problem_file": problem_path,
                "note": "LLM 输出不是证据：问题 JSON 已过契约校验；求解与验证均为本机真实执行，"
                        "证据等级不受 LLM 影响",
            }
            with open(os.path.join(ask_dir, "nl_provenance.json"), "w", encoding="utf-8") as f:
                json.dump(provenance, f, ensure_ascii=False, indent=2)
            if args.dry_run:
                print(json.dumps({"status": "DRY_RUN", "ask_id": ask_id,
                                  "family": parsed.family,
                                  "generated_problem": parsed.raw,
                                  "problem_file": problem_path,
                                  "provenance_file": os.path.join(ask_dir, "nl_provenance.json"),
                                  "provenance": provenance},
                                 ensure_ascii=False, indent=2))
                return 0
            run_cfg = RunConfig(seed=args.seed, timeout_ms=args.timeout_ms)
            if parsed.family == "reachability":
                cmp_out = cmd_compare_reach(problem_path, run_cfg, args.out)
            else:
                cmp_out = cmd_compare(problem_path, run_cfg, args.out)
            if args.json:
                print(json.dumps({"status": "OK", "ask_id": ask_id, "family": parsed.family,
                                  "problem_file": problem_path, "provenance": provenance,
                                  "result": cmp_out}, ensure_ascii=False, indent=2, default=str))
            else:
                print(_compare_text_summary(problem_path, cmp_out))
                print(f"provenance: {os.path.join(ask_dir, 'nl_provenance.json')}")
            return 0
        elif args.cmd == "repro":
            from .repro import reproduce as _reproduce
            rep = _reproduce(args.target, out_root=args.out,
                             do_provenance=args.provenance,
                             provenance_max_files=args.provenance_max_files,
                             default_timeout_ms=args.timeout_ms,
                             claim_memory_mb=args.claim_memory_mb)
            if args.json:
                print(json.dumps(rep, ensure_ascii=False, indent=2, default=str))
            else:
                print(f"结论: {rep.get('conclusion')}")
                print(f"报告: {rep.get('out_dir')}/report.md")
                if rep.get("status") == "ERROR":
                    print(f"错误: {rep.get('error')}")
                    return 1
            return 0
    except ProblemValidationError as exc:
        print(json.dumps({"status": "INVALID_INPUT", "diagnostics": exc.diagnostics},
                         ensure_ascii=False, indent=2), file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - 容错降级：后端/证据不可用时返回明确状态而非崩溃（8.3 证据门禁约定）
        print(json.dumps({"status": "ERROR", "message": repr(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
