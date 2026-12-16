"""第 58 轮：中等规模已知真值基准（把正确性叙事拉出 n≤11 枚举范围）。

背景：此前 100 实例随机回归的规模是 n∈[1,6]、k∈[1,3]，独立验证受 2×10⁵
枚举上限约束（n≲11）。本基准用两个 n≥100 且**真值已知**的实例：

  A. DSJC125.1（官方 DIMACS 实例，125 节点 / 368 边）k=2 判定 →
     真值 UNSAT，依据是独立的 BFS 二着色检查找到奇环（不依赖任何求解器）。
     后端：z3 / ortools / native-dfs（小预算，超时如实记）+ CaDiCaL DRAT 机检。
  B. planted-k5-n100（seed=20261207 确定性生成，100 节点 / 5 部）k=5 →
     真值 SAT，依据是植入着色本身即见证。后端：z3 / ortools / native-dfs。

纪律：
- 超时一律 TIMEOUT，绝不推断 SAT/UNSAT；TIMEOUT 后端不参与差分并如实列出。
- UNSAT 结论必须附带 drat-trim 独立机检（无二进制则如实 UNAVAILABLE）。
- SAT 见证逐边独立验证（V1/V2），不据 SAT 推断色数。
- 耗时只作复现核对，不排名、不发布性能结论。
"""
from __future__ import annotations

import hashlib
import json
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "spikes"))

from drat_k_sweep import parse_dimacs_col

from polyglotlab.adapters import get_adapter
from polyglotlab.adapters.base import BudgetExceeded, RunConfig
from polyglotlab.cli import cadical_certificate_runner
from polyglotlab.contracts import SolverResult
from polyglotlab.diff import compare_all
from polyglotlab.frontend import validate_problem_dict
from polyglotlab.ir import build_ir
from polyglotlab.verifier import verify_result

INSTANCE = ROOT / "benchmarks" / "instances" / "DSJC125.1.col"
OUT = ROOT / "benchmarks" / "results" / "medium_bench_result.json"
SEED = 20261207


def _sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _bipartite_check(n: int, edges: list[tuple[int, int]]) -> dict:
    """独立真值依据：BFS 二着色。不可二着色 ⇔ 存在奇环 ⇔ k=2 必然 UNSAT。"""
    adj: dict[int, list[int]] = {v: [] for v in range(1, n + 1)}
    for u, v in edges:
        adj[u].append(v)
        adj[v].append(u)
    color: dict[int, int] = {}
    conflicts = 0
    for start in range(1, n + 1):
        if start in color:
            continue
        color[start] = 0
        stack = [start]
        while stack:
            u = stack.pop()
            for v in adj[u]:
                if v not in color:
                    color[v] = 1 - color[u]
                    stack.append(v)
                elif color[v] == color[u]:
                    conflicts += 1
    return {"bipartite": conflicts == 0, "conflicts": conflicts,
            "truth_basis": "不可二着色 ⇒ 存在奇环 ⇒ k=2 必然 UNSAT（BFS 独立于求解器）"}


def _planted(n: int, parts: int, p_cross: float) -> tuple[list[tuple[int, int]], dict[int, int]]:
    """确定性植入 k 部图：同部无边 ⇒ 部号即合法着色（真值 SAT 的构造性依据）。"""
    rng = random.Random(SEED)
    part = {v: (v - 1) % parts for v in range(1, n + 1)}
    edges: list[tuple[int, int]] = []
    for u in range(1, n + 1):
        for v in range(u + 1, n + 1):
            if part[u] != part[v] and rng.random() < p_cross:
                edges.append((u, v))
    return edges, part


def _problem_ir(pid: str, n: int, edges: list[tuple[int, int]], colors: int):
    raw = {
        "schema_version": "1.0.0", "problem_id": pid, "family": "graph-coloring",
        "mode": "decision", "colors": colors,
        "nodes": [str(v) for v in range(1, n + 1)],
        "edges": [[str(u), str(v)] for u, v in edges],
        "seed": SEED,
    }
    raw_bytes = json.dumps(raw, ensure_ascii=False, sort_keys=True).encode("utf-8")
    spec = validate_problem_dict(raw, f"<bench:{pid}>", raw_bytes)
    return build_ir(spec)


def _run_backend(ir, backend_id: str, timeout_ms: int) -> tuple[dict, SolverResult | None]:
    adapter = get_adapter(backend_id)
    ok, reason = adapter.health_check()
    if not ok:
        return {"backend": backend_id, "status": "UNAVAILABLE", "reason": reason,
                "elapsed_ms": 0.0}, None
    cfg = RunConfig(timeout_ms=timeout_ms)
    t0 = time.perf_counter()
    try:
        result = adapter.run(adapter.lower(ir, cfg), cfg)
    except BudgetExceeded:
        return {"backend": backend_id, "status": "TIMEOUT",
                "reason": "预算耗尽≠结论", "elapsed_ms": round(
                    (time.perf_counter() - t0) * 1000.0, 1)}, None
    finally:
        try:
            adapter.cleanup()
        except Exception:  # noqa: BLE001, S110 - 容错降级：清理失败不影响基准记录（已登记审计豁免表）
            pass
    elapsed = round((time.perf_counter() - t0) * 1000.0, 1)
    verification = verify_result(ir, result, certificate_runner=cadical_certificate_runner)
    return {"backend": backend_id, "status": result.status.value,
            "verification_status": verification.status,
            "evidence_level": verification.evidence_level.value,
            "elapsed_ms": elapsed}, result


def _differential(ir, results: list[SolverResult]) -> dict:
    if len(results) < 2:
        return {"comparable": False, "agreement": None,
                "reason": "完成的执行路径少于两条，不构成差分验收"}
    cmp = compare_all(ir, results)
    return {"comparable": cmp.get("comparable"), "agreement": cmp.get("agreement"),
            "reason": cmp.get("reason")}


def _verdict(expected: str, statuses: list[str], agreement) -> str:
    done = [s for s in statuses if s in ("SAT", "UNSAT")]
    if any(s not in ("SAT", "UNSAT", "TIMEOUT", "UNAVAILABLE") for s in statuses):
        return "MISMATCH_NON_TERMINAL"
    if expected == "UNSAT" and "SAT" in done:
        return "MISMATCH"
    if expected == "SAT" and "UNSAT" in done:
        return "MISMATCH"
    if agreement is False:
        return "MISMATCH_DIFFERENTIAL"
    return "CONSISTENT" if len(done) >= 2 else "CONSISTENT_SINGLE_PATH"


def case_a(z3_ms: int, ortools_ms: int, native_ms: int) -> dict:
    n, edges = parse_dimacs_col(INSTANCE)
    ir = _problem_ir("DSJC125.1-k2", n, edges, 2)
    bip = _bipartite_check(n, edges)
    backends = []
    results: list[SolverResult] = []
    for bid, ms in (("z3", z3_ms), ("ortools", ortools_ms), ("native-dfs", native_ms)):
        rec, res = _run_backend(ir, bid, ms)
        backends.append(rec)
        if res is not None:
            results.append(res)
    diff = _differential(ir, results)
    cert = cadical_certificate_runner(ir, timeout_ms=10000)
    statuses = [b["status"] for b in backends]
    return {
        "case": "DSJC125.1-k2", "nodes": n, "edges": len(edges), "colors": 2,
        "instance": INSTANCE.relative_to(ROOT).as_posix(),
        "instance_sha256": _sha256_file(INSTANCE),
        "expected": "UNSAT", "bipartite_check": bip,
        "backends": backends, "differential": diff,
        "drat_machine_check": ("PASS" if cert else "UNAVAILABLE"),
        "drat_check_detail": ((cert or {}).get("independent_check") or None),
        "verdict": _verdict("UNSAT", statuses, diff.get("agreement")),
    }


def case_b(z3_ms: int, ortools_ms: int, native_ms: int) -> dict:
    n, parts = 100, 5
    edges, _planted_color = _planted(n, parts, p_cross=0.5)
    ir = _problem_ir(f"planted-k5-n{n}", n, edges, parts)
    backends = []
    results: list[SolverResult] = []
    for bid, ms in (("z3", z3_ms), ("ortools", ortools_ms), ("native-dfs", native_ms)):
        rec, res = _run_backend(ir, bid, ms)
        backends.append(rec)
        if res is not None:
            results.append(res)
    diff = _differential(ir, results)
    statuses = [b["status"] for b in backends]
    return {
        "case": f"planted-k5-n{n}", "nodes": n, "edges": len(edges), "colors": parts,
        "instance": f"确定性生成（seed={SEED}, 5 部植入）",
        "instance_sha256": hashlib.sha256(
            json.dumps(sorted(edges)).encode("utf-8")).hexdigest(),
        "expected": "SAT", "truth_basis": "同部无边 ⇒ 部号即合法见证",
        "backends": backends, "differential": diff,
        "verdict": _verdict("SAT", statuses, diff.get("agreement")),
    }


def run(z3_ms: int = 15000, ortools_ms: int = 15000, native_ms: int = 5000) -> dict:
    a = case_a(z3_ms, ortools_ms, native_ms)
    b = case_b(z3_ms, ortools_ms, native_ms)
    return {
        "schema": "polyglotlab-medium-bench/1.0",
        "generated_by": "benchmarks/medium_bench.py",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "purpose": ("中等规模（n≥100）已知真值正确性基准：首次把三路径差分"
                    "拉出 n≤11 的穷举验证范围；不发布性能结论"),
        "cases": [a, b],
        "limitations": [
            "耗时仅作复现核对，不是性能结论（单机、VM 环境）",
            "DSJC125.1 实例来自仓库内官方镜像（sha256 已记录），真值依据为独立 BFS 奇环检查",
            "native-dfs 为无传播朴素 DFS，大图上超时如实记 TIMEOUT，不作为求解器代表",
            "k=2 的 UNSAT 由 CaDiCaL DRAT 机检；其他 k 的机检能力曲线见 spikes/drat_k_sweep",
        ],
    }


def main() -> int:
    d = run()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary = {c["case"]: {"verdict": c["verdict"], "expected": c["expected"],
                           "backends": [f'{b["backend"]}:{b["status"]}' for b in c["backends"]]}
               for c in d["cases"]}
    print(json.dumps({"status": "DONE", "out": OUT.relative_to(ROOT).as_posix(),
                      "cases": summary}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
