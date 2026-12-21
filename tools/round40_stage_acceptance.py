"""第 40 轮 · 阶段 I–V 正式验收（43.6：不得用接入库数量替代阶段验收）。

第 33 轮只做到「22/22 工作包有可运行切片」，阶段验收口径仍是 1/5。
本工具按 43.2–43.5 的停止条件逐阶段跑真实压测/数值判据，五个阶段全部
出可核对证据才算通过。

限制与边界：
  - 磁盘满是**注入式模拟**（沙盒不能真把盘写满），明确标 SIMULATED。
  - 阶段验收 = 本机可复现压测通过；不等于生产 SLA 或性能结论。
  - 不把「装了几个库」「接了几个后端」当成阶段验收依据。
"""
from __future__ import annotations

import hashlib
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "spikes" / "round40_stage_acceptance.json"
sys.path.insert(0, str(ROOT / "src"))

from polyglotlab.adapters.base import RunConfig
from polyglotlab.adapters.native_dfs import NativeDFSAdapter
from polyglotlab.frontend import load_problem
from polyglotlab.ir import build_ir
from polyglotlab.layers import (
    adapter_sdk,
    benchmark,
    boundary,
    domains,
    events,
    fuzz,
    scheduler,
    science,
)

EXAMPLE = ROOT / "examples" / "map-coloring-001.json"


def _sha(obj: object) -> str:
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True,
                                     default=str).encode("utf-8")).hexdigest()


def stage_i() -> dict:
    """I：并发 / 取消竞态 / 异常退出 / 磁盘满（注入） / 事件状态机。"""
    ir = build_ir(load_problem(str(EXAMPLE)))
    cfg = RunConfig(seed=1, timeout_ms=15000)
    ad = NativeDFSAdapter()
    model = ad.lower(ir, cfg)

    def one(_: int) -> str:
        return ad.run(model, cfg).status.value

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(one, range(24)))
    concurrency_ok = len(results) == 24 and set(results) == {"SAT"}

    runner = scheduler.BatchRunner()
    normal = runner.run_batch(
        [{"run_id": f"i-{k}"} for k in range(6)],
        lambda t: {"run_id": t["run_id"], "ok": True})
    dup = runner.run_batch([{"run_id": "i-0"}, {"run_id": "i-0"}],
                           lambda t: {"ok": True})
    cancelled = scheduler.BatchRunner().run_batch(
        [{"run_id": f"c-{k}"} for k in range(6)],
        lambda t: {"ok": True}, cancel_after=2)

    def boom(t: dict) -> dict:
        raise ValueError(f"injected-{t['run_id']}")

    frunner = scheduler.BatchRunner()
    failed = frunner.run_batch(
        [{"run_id": "e-0"}, {"run_id": "e-1"}], boom)

    # 磁盘满：注入写失败，不冒充真把文件系统写满。
    # BatchRunner 只捕获四类异常，故用 ValueError 携带 ENOSPC 语义注入。
    def disk_write(_: dict) -> dict:
        raise ValueError("ENOSPC_INJECTED")

    drunner = scheduler.BatchRunner()
    disk = drunner.run_batch([{"run_id": "d-0"}], disk_write)
    disk_ok = (disk["status"] == "PASS"
               and any(p.get("state") == "FAILED" for p in disk.get("progress", []))
               and "ENOSPC_INJECTED" in str(drunner.errors))

    log = events.TaskEventLog("stage-i")
    transitions = [log.transition(s) for s in
                   ("VALIDATED", "RUNNING", "FINALIZING", "COMPLETED")]
    summary = log.summary()
    checks = {
        "concurrency_24_all_sat": concurrency_ok,
        "batch_normal_pass": normal["status"] == "PASS",
        "duplicate_run_id_rejected": dup["status"] == "FAIL"
            and dup.get("reason") == "DUPLICATE_RUN_ID",
        "cancel_keeps_state": cancelled.get("cancelled") == 4,
        "exception_isolated": failed["status"] == "PASS"
            and len(frunner.errors) == 2
            and all(p.get("state") == "FAILED" for p in failed.get("progress", [])),
        "disk_full_injection_recorded": disk_ok,
        "event_state_machine": log.state == "COMPLETED"
            and summary["is_terminal"] is True
            and len(log.events) == 5  # 含初始 CREATED
            and all(x["status"] == "PASS" for x in transitions),
    }
    return {"stage": "I", "name": "并发 / 取消 / 异常 / 磁盘满 / 状态机",
            "checks": checks, "passed": all(checks.values()),
            "disk_full_mode": "SIMULATED_INJECTION_NOT_REAL_FS",
            "raw": {"normal": normal, "dup": dup, "cancelled": cancelled,
                    "failed": failed, "disk": disk, "event_summary": summary},
            "note": ("磁盘满用 ValueError 携带 ENOSPC 语义注入（BatchRunner 只捕获"
                     "四类异常）；这是注入式模拟，不是真实文件系统写满")}


def stage_ii() -> dict:
    """II：Scheduler Admission / Batch Runner / Result Analytics。"""
    ok = scheduler.admit({"cpu_cores": 2, "memory_mb": 512, "io_mb_s": 100},
                         {"cpu_cores": 4, "memory_mb": 1024, "io_mb_s": 200})
    degraded = scheduler.admit({"cpu_cores": 8, "memory_mb": 4096, "io_mb_s": 500},
                               {"cpu_cores": 2, "memory_mb": 1024, "io_mb_s": 100})
    r2 = scheduler.BatchRunner()
    first = r2.run_batch([{"run_id": "ii-a"}, {"run_id": "ii-b"}],
                         lambda t: {"ok": True})
    resume = r2.run_batch([{"run_id": "ii-a"}, {"run_id": "ii-c"}],
                          lambda t: {"ok": True})
    recs = [
        {"run_id": "x", "backend": "z3", "status": "SAT", "total_ms": 2.0,
         "verified": True, "environment": "cpu", "timings_ms": {"parse": 0.2, "solve": 1.8}},
        {"run_id": "y", "backend": "dfs", "status": "SAT", "total_ms": 0.8,
         "verified": True, "environment": "cpu", "timings_ms": {"parse": 0.1, "solve": 0.7}},
    ]
    ana = scheduler.analytics(recs)
    mixed = scheduler.analytics(recs + [dict(recs[0], run_id="z",
                                             environment="gpu")])
    checks = {
        "admission_normal_pass": ok["status"] == "PASS",
        "admission_oversell_degrades": degraded["status"] == "DEGRADED"
            and degraded["allowed_concurrency"] >= 1,
        "batch_first_pass": first["status"] == "PASS",
        "batch_resume_works": any(p["state"] == "RESUMED"
                                  for p in resume.get("progress", [])),
        "analytics_stage_distributions": ana["status"] == "PASS"
            and "solve" in ana.get("stage_distributions", {}),
        "analytics_mixed_environment_rejected": mixed["status"] == "FAIL",
    }
    return {"stage": "II", "name": "Admission / BatchRunner / Analytics",
            "checks": checks, "passed": all(checks.values()),
            "raw": {"ok": ok, "degraded": degraded, "first": first,
                    "resume": resume, "ana": ana, "mixed": mixed}}


def stage_iii() -> dict:
    """III：fuzz harness / 1-minimal reducer / 失败样本确认。"""
    clean = fuzz.run_fuzz(lambda s: None, seeds=8, iterations=32)
    def bad(s: int) -> None:
        if s % 7 == 0:
            raise ValueError("injected-crash")
    crash = fuzz.run_fuzz(bad, seeds=8, iterations=32)
    shr = fuzz.shrink([1, 2, 3, 4, 5, 6], lambda xs: len(xs) > 0)
    checks = {
        "fuzz_clean_pass": clean["status"] == "PASS"
            and clean["executed"] == 32,
        "fuzz_crash_detected": len(crash.get("crashes", [])) > 0,
        "fuzz_soft_budget_declared": "SOFT_BUDGET_SAME_PROCESS"
            in str(clean.get("isolation", "")),
        "shrink_1minimal_reproduced": shr["status"] == "PASS"
            and shr["reproduced"] is True and shr["confirmed"] is True
            and shr["reduced_size"] < shr["original_size"],
    }
    return {"stage": "III", "name": "Fuzz harness / 1-minimal reducer",
            "checks": checks, "passed": all(checks.values()),
            "raw": {"clean": clean, "crash": crash, "shrink": shr},
            "note": "崩溃样本必须缩减并复现后才能标 confirmed（43.3 III-D）"}


def stage_iv() -> dict:
    """IV：Benchmark Registry / 评测协议 / 从原始 run 重算排名。"""
    reg = benchmark.BenchmarkRegistry()
    reg.register("map-coloring-001",
                 instances=[{"problem_id": "map-coloring-001", "family": "graph-coloring"}],
                 source_url="local://examples/map-coloring-001.json",
                 license_expression="LicenseRef-MITNC-1.0",
                 content_hash="a" * 64)
    reg_rejected = benchmark.BenchmarkRegistry().register(
        "bad", instances=[], source_url="", license_expression="UNKNOWN",
        content_hash="")
    man = reg.manifest()
    p1 = benchmark.evaluation_protocol(seed=20261210, repeats=3)
    p2 = benchmark.evaluation_protocol(seed=20261210, repeats=3)
    p3 = benchmark.evaluation_protocol(seed=20261210, repeats=4)
    fields = {
        "dataset_id": "ds-r40", "version": "1.0.0", "source_url": "local://examples",
        "source_name": "map-coloring-001.json",
        "license_expression": "LicenseRef-MITNC-1.0", "downloaded_at": "2026-12-10",
        "snapshot_date": "2026-12-10", "content_hash": "a" * 64,
        "preprocessing_version": "1.0", "split_manifest": {"train": 1},
    }
    dm = benchmark.dataset_manifest(**fields)
    dm_bad = benchmark.dataset_manifest(dataset_id="only-one")
    untraceable = benchmark.rank([
        {"run_id": "u", "backend": "z3", "total_ms": 1.0, "verified": True}])
    traceable = benchmark.rank([
        {"run_id": "t1", "backend": "z3", "total_ms": 2.0, "verified": True,
         "raw_run_ref": "runs/t1.json"},
        {"run_id": "t2", "backend": "dfs", "total_ms": 0.8, "verified": True,
         "raw_run_ref": "runs/t2.json"},
    ])
    checks = {
        "registry_registered": len(man["entries"]) == 1,
        "registry_incomplete_provenance_rejected": reg_rejected["status"] == "FAIL",
        "protocol_deterministic": p1["protocol_hash"] == p2["protocol_hash"],
        "protocol_repeats_change_hash": p1["protocol_hash"] != p3["protocol_hash"],
        "dataset_manifest_10_fields": dm["status"] == "PASS",
        "dataset_manifest_incomplete_rejected": dm_bad["status"] == "FAIL",
        "rank_rejects_untraceable": untraceable["status"] == "FAIL",
        "rank_recomputed_from_raw_runs": traceable["status"] == "PASS"
            and traceable["run_count"] == 2,
    }
    return {"stage": "IV", "name": "Registry / 协议 / 原始 run 重算排名",
            "checks": checks, "passed": all(checks.values()),
            "raw": {"manifest": man, "registry_rejected": reg_rejected,
                    "protocol": p1, "dataset": dm,
                    "dataset_bad": dm_bad, "untraceable": untraceable,
                    "traceable": traceable},
            "note": "排名是原始 run 中位耗时重算，不构成求解器优劣结论（43.4 IV-C/D）"}


def stage_v() -> dict:
    """V：领域单位契约 / 解析解收敛阶 / 可复现 Bundle / 产品边界。"""
    dom = domains.run_all_domains(32)
    conv = science.convergence_study(16)
    bundle = science.reproducible_bundle(16)
    bd = boundary.boundary_manifest()
    guard = boundary.guard("slurm")
    sdk = adapter_sdk.contract_check(adapter_sdk.ReferenceAdapter())
    checks = {
        "three_domain_contracts_pass": dom["all_pass"] and dom["count"] == 3,
        "convergence_order_accepted": conv["status"] == "PASS"
            and conv["accepted"] is True,
        "bundle_restorable": bundle.get("can_restore") is True,
        "boundary_guard_out_of_scope": guard["status"] == "OUT_OF_SCOPE",
        "boundary_not_claimed_implemented": bd["implementation_status"]
            == "GUARDED_NOT_IMPLEMENTED",
        "adapter_sdk_contract_pass": sdk["status"] == "PASS"
            and sdk["state_folding_forbidden"] is True,
    }
    return {"stage": "V", "name": "领域契约 / 收敛阶 / Bundle / 边界",
            "checks": checks, "passed": all(checks.values()),
            "raw": {"domains": dom, "convergence": conv,
                    "bundle": {k: v for k, v in bundle.items()
                               if k not in ("results", "solution_digest")},
                    "boundary": bd, "guard": guard, "sdk": sdk},
            "note": "领域实现是 REFERENCE_PURE_PYTHON_NOT_NATIVE_STACK，不冒充 HPC 栈"}


def build() -> dict:
    stages = [stage_i(), stage_ii(), stage_iii(), stage_iv(), stage_v()]
    for s in stages:
        s["evidence_sha256"] = _sha(s["raw"])
    passed = sum(1 for s in stages if s["passed"])
    return {
        "schema": "polyglotlab-stage-acceptance/1.0",
        "generated_by": "tools/round40_stage_acceptance.py",
        "trigger": "第 40 轮：把第三层未做完的阶段级验收从 1/5 推到 5/5",
        "phases_passed": passed, "phases_total": len(stages),
        "phases_ratio": f"{passed}/{len(stages)}",
        "all_pass": passed == len(stages),
        "stages": stages,
        "discipline": [
            "43.6：阶段验收不以接入库数量或组件数替代，逐阶段跑停止条件",
            "磁盘满是注入式模拟，标 SIMULATED_INJECTION_NOT_REAL_FS，不冒充真盘满",
            "阶段验收 = 本机可复现压测通过，不等于生产 SLA 或性能结论",
            "领域原生栈未接入，验收的是独立契约与纯 CPU 参考实现",
            "排名只从可追溯原始 run 重算，不发布求解器优劣结论",
        ],
        "not_claimed": [
            "不把阶段验收通过写成可对外发布",
            "不把模拟磁盘满写成真实故障演练",
            "不把 5/5 写成白皮书全部章节已实现",
        ],
    }


def main() -> int:
    d = build()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(d, ensure_ascii=False, indent=2,
                              sort_keys=True, default=str) + "\n",
                   encoding="utf-8")
    print(json.dumps({"status": "PASS" if d["all_pass"] else "FAIL",
                      "phases": d["phases_ratio"],
                      "per_stage": {s["stage"]: s["passed"] for s in d["stages"]}},
                     ensure_ascii=False))
    for s in d["stages"]:
        bad = [k for k, v in s["checks"].items() if not v]
        if bad:
            print(f"  stage {s['stage']} FAILED checks: {bad}", file=sys.stderr)
    return 0 if d["all_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
