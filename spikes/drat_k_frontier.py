"""第 64 轮：DSJC125.5 下界线冲锋（k ≥ 11），带**可证**的对称规范化与断点证据。

背景（文献界，见 benchmarks/known_bounds.json）：
  已知下界 13（Van Gelder 2008，SAT 机证）、已知上界 17（最优已知着色）。
  我们此前 k=3..10 的机检全部落在已知范围内（k=10 恰等于团数 ω=10）——纯复现。
  真正前沿：k=13 独立复现文献记录、k=14..16 改进下界、k=16 UNSAT 则 χ=17 精确。

对称规范化（数学保证，不是"加约束冒充"）：
  一个-hot 编码 F(G,k) 在颜色名置换下封闭（π 作用 x_{v,c} → x_{v,π(c)}）。
  **引理**：对任意团 S 与单射 τ:S→[k]，SAT(F) ⇔ SAT(F ∧ ∧_{s∈S} x_{s,τ(s)})。
  证明：⇒ 取任一模型，按 S 上实际颜色构造置换 σ 把 τ 拉回，置换后的模型满足 units；
  ⇐ 平凡。因此 UNSAT(F∧units) ⇒ UNSAT(F)。
  团 S 由 OR-Tools CP-SAT 精确求解并逐边核验（写进证据，第三方可按引理复算）。

纪律：超时=TIMEOUT 不推断；UNSAT 必须 drat-trim 机检 + 反例守卫 + 证明留存；
每个阶段断点写盘（长任务被收割也不丢证据）；与文献界对照给出 REPRODUCES/IMPROVES 标签。

命令：python spikes/drat_k_frontier.py --k 11 --solve-timeout 2700 --check-timeout 840
输出：spikes/round64_frontier_result.json（每阶段原子重写）+ 大文件在 ~/projects/.drat_big/
"""
from __future__ import annotations

import datetime
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "spikes"))
sys.path.insert(0, str(ROOT / "src"))

import drat_k_sweep as dk
from drat_k_sweep import (
    encode_cnf,
    parse_dimacs_col_with_header,
    run,
    sha256,
)

CADICAL = ROOT / "third_party/cadical/bin/cadical"
INSTANCE = ROOT / "benchmarks/instances/DSJC125.5.col"
OUT = ROOT / "spikes/round64_frontier_result.json"
BIG = Path.home() / "projects" / ".drat_big"
CLIQUE_CACHE = ROOT / "spikes/round64_clique.json"

RC_SAT = 10
RC_UNSAT = 20


def find_clique(n: int, edges: list[tuple[int, int]], timeout_s: int = 90) -> list[int]:
    """CP-SAT 精确求最大团（结果缓存）；只用自证：返回的团必须在主流程逐边核验。"""
    if CLIQUE_CACHE.is_file():
        d = json.loads(CLIQUE_CACHE.read_text(encoding="utf-8"))
        return [int(v) for v in d["clique"]]
    from ortools.sat.python import cp_model
    adj = {v: set() for v in range(1, n + 1)}
    for u, v in edges:
        adj[u].add(v)
        adj[v].add(u)
    m = cp_model.CpModel()
    x = {v: m.NewBoolVar(f"x{v}") for v in range(1, n + 1)}
    for v in range(1, n + 1):
        for w in range(v + 1, n + 1):
            if w not in adj[v]:
                m.Add(x[v] + x[w] <= 1)
    m.Maximize(sum(x.values()))
    s = cp_model.CpSolver()
    s.parameters.max_time_in_seconds = timeout_s
    st = s.Solve(m)
    if s.StatusName(st) != "OPTIMAL":
        raise SystemExit(f"团求解未达 OPTIMAL（{s.StatusName(st)}），不冒险使用非最优团")
    clique = sorted(v for v in range(1, n + 1) if s.Value(x[v]))
    CLIQUE_CACHE.write_text(json.dumps(
        {"clique": clique, "method": "cp-sat optimal", "n": n,
         "generated_at": datetime.datetime.now(datetime.UTC).isoformat()},
        ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return clique


def verify_clique(edges: list[tuple[int, int]], clique: list[int]) -> bool:
    adj = set()
    for u, v in edges:
        adj.add((min(u, v), max(u, v)))
    for i in range(len(clique)):
        for j in range(i + 1, len(clique)):
            a, b = sorted((clique[i], clique[j]))
            if (a, b) not in adj:
                return False
    return True


def add_units(cnf_text: str, units: list[int]) -> tuple[str, int]:
    """在 DIMACS 文本上追加单元子句并同步 p 头的子句计数。"""
    lines = cnf_text.splitlines()
    header_i = next(i for i, ln in enumerate(lines) if ln.startswith("p cnf"))
    parts = lines[header_i].split()
    nv, nc = int(parts[2]), int(parts[3])
    lines[header_i] = f"p cnf {nv} {nc + len(units)}"
    body = lines + [f"{lit} 0" for lit in units]
    return "\n".join(body) + "\n", nc + len(units)


def fidelity_with_units(cnf_text: str, n: int, edges: list[tuple[int, int]],
                        k: int, units: list[tuple[int, int]]) -> dict:
    """核对：原图约束子句齐全 + 额外子句恰为声明的 units（不多不少）。"""
    base, _meta = encode_cnf(n, edges, k)
    base_lines = {ln.strip() for ln in base.splitlines() if ln.strip()
                  and not ln.startswith("p ") and not ln.startswith("c ")}
    all_lines = [ln.strip() for ln in cnf_text.splitlines() if ln.strip()
                 and not ln.startswith("p ") and not ln.startswith("c ")]
    from collections import Counter
    cnt = Counter(all_lines)
    missing = [c for c in base_lines if cnt[c] == 0]
    unit_strs = Counter(f"{(v - 1) * k + c} 0" for v, c in units)
    extra = Counter({ln: cnt[ln] for ln in cnt}) - Counter({ln: 1 for ln in base_lines})
    extra_ok = (Counter({k2: v for k2, v in extra.items() if v > 0}) == unit_strs)
    return {"graph_clauses_missing": len(missing), "extras_match_units": extra_ok,
            "status": "PASS" if not missing and extra_ok else "FAIL"}


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="drat_k_frontier")
    ap.add_argument("--k", type=int, required=True)
    ap.add_argument("--solve-timeout", type=int, default=2700)
    ap.add_argument("--check-timeout", type=int, default=840)
    args = ap.parse_args(argv)

    BIG.mkdir(parents=True, exist_ok=True)
    work = BIG / f"DSJC125.5_k{args.k}"
    work.mkdir(exist_ok=True)
    n, edges, admission = parse_dimacs_col_with_header(INSTANCE)
    clique = find_clique(n, edges)
    if not verify_clique(edges, clique):
        raise SystemExit("团逐边核验失败：拒绝使用（对称规范化失去依据）")
    use = clique[: args.k]
    units = [(v, i + 1) for i, v in enumerate(use)]

    result: dict = {
        "schema": "polyglotlab-frontier-k/1.0",
        "k": args.k, "instance": INSTANCE.name, "instance_sha256": sha256(INSTANCE),
        "n": n, "m": len(edges), "admission": admission,
        "symmetry_lemma": {
            "statement": "颜色名置换封闭 ⇒ SAT(F) ⇔ SAT(F ∧ 团 units)；UNSAT(F∧units) ⇒ UNSAT(F)",
            "clique": clique, "clique_verified_pairwise_edges": True,
            "units": [[v, c] for v, c in units],
            "third_party_hint": "按 unit 列表重建 CNF（one-hot 同构 encode_cnf）后跑 drat-trim 即复算",
        },
        "generated_at": datetime.datetime.now(datetime.UTC).isoformat(),
        "stages": {},
    }

    def checkpoint() -> None:
        tmp = OUT.with_suffix(".tmp")
        tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
        os.replace(tmp, OUT)

    cnf_text, _meta = encode_cnf(n, edges, args.k)
    cnf_text, nclauses = add_units(cnf_text, [lit for v, c in units
                                              for lit in [(v - 1) * args.k + c]])
    fid = fidelity_with_units(cnf_text, n, edges, args.k, units)
    result["stages"]["encoding"] = {"clauses": nclauses, "fidelity": fid,
                                    "status": "PASS" if fid["status"] == "PASS" else "FAIL"}
    checkpoint()
    if fid["status"] != "PASS":
        print(json.dumps(result["stages"]["encoding"], ensure_ascii=False))
        return 1

    cnf = work / f"k{args.k}.cnf"
    proof = work / f"k{args.k}.drat"
    cnf.write_text(cnf_text, encoding="utf-8")

    solve = run([CADICAL, "-q", str(cnf), str(proof)], cwd=work,
                timeout=args.solve_timeout)
    rc = solve.get("returncode")
    result["stages"]["solve"] = {
        "status": ("UNSAT" if rc == RC_UNSAT else
                   "SAT" if rc == RC_SAT else
                   "TIMEOUT" if solve.get("timed_out") else f"RC_{rc}"),
        "returncode": rc, "wall_seconds": solve.get("wall_seconds"),
        "proof_bytes": proof.stat().st_size if proof.is_file() else 0,
    }
    checkpoint()
    if rc == RC_UNSAT:
        dk.CHECK_TIMEOUT_S = args.check_timeout
        chk = dk.verify_drat(cnf, proof, work)
        guard = dk.tamper_guard(cnf, work)
        result["stages"]["check"] = {"drat_trim": chk, "tamper_guard": guard}
        ok = bool(chk.get("verified"))  # verify_drat 的字段名是 verified（第 64 轮修正）
        result["verdict"] = ("UNSAT_CERTIFIED" if ok else "UNSAT_PROOF_CHECK_FAILED")
        if ok:
            sys.path.insert(0, str(ROOT / "tools"))
            import known_bounds
            try:
                result["literature_classification"] = known_bounds.classify(
                    "DSJC125.5", args.k, "UNSAT")
            except Exception as exc:  # noqa: BLE001 - 分类失败不阻断证据本身
                result["literature_classification"] = {"error": repr(exc)}
        checkpoint()
    elif rc == RC_SAT:
        result["verdict"] = "SAT_WITNESS_GENERATED_NEEDS_SEPARATE_VERIFY"
        checkpoint()
    else:
        result["verdict"] = ("TIMEOUT" if solve.get("timed_out") else f"ERROR_RC_{rc}")
        checkpoint()
    print(json.dumps({"k": args.k, "verdict": result.get("verdict"),
                      "solve": result["stages"]["solve"],
                      "out": str(OUT)}, ensure_ascii=False, indent=2))
    return 0 if result.get("verdict") == "UNSAT_CERTIFIED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
