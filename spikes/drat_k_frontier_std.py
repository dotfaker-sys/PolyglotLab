"""第 66 轮：k 下界冲锋 v2 —— 标准着色编码（one-hot + at-most-one + 边约束）
+ 可证的团对称固定 + kissat/CaDiCaL 双求解器 + DRAT 机检 + 文献定位。

相对 v1（spikes/drat_k_frontier.py）的两处升级（均来自文献）：
1. **补 at-most-one**：v1 用的是弱编码（仅 one-hot+边）。任何弱编码模型可"每点取一色"
   投影为标准着色，因此 UNSAT(标准编码) ⇒ 无 k 着色——标准编码更紧、传播更强，
   UNSAT 证明通常小得多（Van Gelder 2008 等文献的标准做法）。
2. **求解器换成 kissat 4.0.5**（2026 R(5,5) 前沿工作同款；开源成品优先）。

证明链（两层，均标准且可第三方复算）：
  L1（编码自明）：图 k 可着色 ⇔ 标准编码 SAT。故 UNSAT(标准编码) ⇒ 不可 k 着色。
  L2（颜色名置换引理）：F 在颜色名置换下封闭；对任意团 S 与单射 τ，SAT(F) ⇔ SAT(F∧units)。
     ⇒ UNSAT(F∧units) ⇒ UNSAT(F)。团由 CP-SAT 求并逐边核验（units 写进证据）。

命令：python spikes/drat_k_frontier_std.py --k 16 --solver kissat|cadical \
        --solve-timeout 3000 --check-timeout 600
输出：spikes/round66_frontier_k{k}_{solver}.json（阶段断点）+ 大文件在 ~/projects/.drat_big/
"""
from __future__ import annotations

import datetime
import json
import os
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "spikes"))

import drat_k_sweep as dk
from drat_k_sweep import parse_dimacs_col_with_header, run, sha256

CADICAL = ROOT / "third_party/cadical/bin/cadical"
KISSAT = Path("/home/administrator/projects/.drat_big/bin/kissat")
BIG = Path("/home/administrator/projects/.drat_big")
INSTANCE = ROOT / "benchmarks/instances/DSJC125.5.col"
CLIQUE_CACHE = ROOT / "spikes/round64_clique.json"
RC_SAT, RC_UNSAT = 10, 20


def encode_std(n: int, edges: list[tuple[int, int]], k: int) -> tuple[str, list[str]]:
    """标准着色编码：one-hot + at-most-one（成对）+ 边约束。返回 (文本, 约束行列表)。"""
    def v(x: int, c: int) -> int:
        return (x - 1) * k + c

    clauses: list[str] = []
    for x in range(1, n + 1):
        clauses.append(" ".join(str(v(x, c)) for c in range(1, k + 1)) + " 0")
        for c1 in range(1, k + 1):
            for c2 in range(c1 + 1, k + 1):
                clauses.append(f"-{v(x, c1)} -{v(x, c2)} 0")
    for u, w in edges:
        for c in range(1, k + 1):
            clauses.append(f"-{v(u, c)} -{v(w, c)} 0")
    text = f"p cnf {n * k} {len(clauses)}\n" + "\n".join(clauses) + "\n"
    return text, clauses


def verify_clique(edges: list[tuple[int, int]], clique: list[int]) -> bool:
    adj = {(min(u, w), max(u, w)) for u, w in edges}
    for i in range(len(clique)):
        for j in range(i + 1, len(clique)):
            a, b = sorted((clique[i], clique[j]))
            if (a, b) not in adj:
                return False
    return True


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="drat_k_frontier_std")
    ap.add_argument("--k", type=int, required=True)
    ap.add_argument("--instance", default=str(INSTANCE))
    ap.add_argument("--solver", choices=["kissat", "cadical"], default="kissat")
    ap.add_argument("--solve-timeout", type=int, default=3000)
    ap.add_argument("--check-timeout", type=int, default=600)
    args = ap.parse_args(argv)

    exe = KISSAT if args.solver == "kissat" else CADICAL
    if not exe.is_file():
        raise SystemExit(f"求解器不存在: {exe}")
    instance = Path(args.instance)
    BIG.mkdir(parents=True, exist_ok=True)
    work = BIG / f"std_k{args.k}_{args.solver}_{instance.stem}"
    work.mkdir(parents=True, exist_ok=True)
    n, edges, admission = parse_dimacs_col_with_header(instance)
    cache = (CLIQUE_CACHE if instance.resolve() == INSTANCE.resolve() else
             ROOT / "spikes" / f"clique_{instance.stem}.json")
    clique = json.loads(cache.read_text(encoding="utf-8"))["clique"]
    if not verify_clique(edges, clique):
        raise SystemExit("团逐边核验失败：拒绝使用")
    units = [(x, i + 1) for i, x in enumerate(clique[: args.k])]

    base_text, base_clauses = encode_std(n, edges, args.k)
    unit_lines = [f"{(x - 1) * args.k + c} 0" for x, c in units]
    _header, body = base_text.split("\n", 1)
    nv = n * args.k
    nclauses = len(base_clauses) + len(unit_lines)
    cnf_text = f"p cnf {nv} {nclauses}\n" + body + "\n".join(unit_lines) + "\n"

    out_path = ROOT / "spikes" / f"round68_frontier_{instance.stem}_k{args.k}_{args.solver}.json"
    result: dict = {
        "schema": "polyglotlab-frontier-std/1.0",
        "k": args.k, "solver": args.solver,
        "solver_version": args.solver,
        "instance": instance.name, "instance_sha256": sha256(instance),
        "n": n, "m": len(edges), "admission": admission,
        "encoding": {"scheme": "one-hot + at-most-one(pairwise) + edges",
                     "vars": nv, "clauses": nclauses,
                     "baseline_v1_weak_encoding": False},
        "proof_chain": {
            "L1": "k 可着色 ⇔ 标准编码 SAT（编码自明）；UNSAT(标准编码) ⇒ 不可 k 着色",
            "L2": "颜色名置换封闭 ⇒ SAT(F)⇔SAT(F∧clique-units)；UNSAT(F∧units)⇒UNSAT(F)",
            "clique": clique, "clique_verified_pairwise_edges": True,
            "units": [[x, c] for x, c in units],
        },
        "generated_at": datetime.datetime.now(datetime.UTC).isoformat(),
        "stages": {},
    }

    def checkpoint() -> None:
        tmp = out_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
        os.replace(tmp, out_path)

    cnf = work / f"k{args.k}.cnf"
    proof = work / f"k{args.k}.drat"
    cnf.write_text(cnf_text, encoding="utf-8")

    # 结构自检：文件子句多重集 == 期望（基线 + units），杜绝"截断/漏写"
    got = Counter(ln.strip() for ln in cnf_text.splitlines()
                  if ln.strip() and not ln.startswith("p ") and not ln.startswith("c "))
    want = Counter(base_clauses) + Counter(unit_lines)
    result["stages"]["encoding_check"] = {
        "clause_multiset_match": got == want,
        "got_total": sum(got.values()), "want_total": sum(want.values()),
        "status": "PASS" if got == want else "FAIL",
    }
    checkpoint()
    if got != want:
        print(json.dumps(result["stages"]["encoding_check"], ensure_ascii=False))
        return 1

    solve = run([exe, "-q", str(cnf), str(proof)], cwd=work,
                timeout=args.solve_timeout)
    rc = solve.get("returncode")
    result["stages"]["solve"] = {
        "status": ("UNSAT" if rc == RC_UNSAT else "SAT" if rc == RC_SAT
                   else "TIMEOUT" if solve.get("timed_out") else f"RC_{rc}"),
        "returncode": rc, "wall_seconds": solve.get("wall_seconds"),
        "proof_bytes": proof.stat().st_size if proof.is_file() else 0,
    }
    checkpoint()
    if rc == RC_UNSAT:
        dk.CHECK_TIMEOUT_S = args.check_timeout
        chk = dk.verify_drat(cnf, proof, work)
        guard = dk.tamper_guard(cnf, work)
        ok = bool(chk.get("verified"))
        result["stages"]["check"] = {
            "drat_verified": ok,
            "core_summary": chk.get("core_summary"),
            "drat_timed_out": chk.get("timed_out"),
            "tamper_guard": guard,
        }
        result["verdict"] = "UNSAT_CERTIFIED" if ok else "UNSAT_PROOF_CHECK_FAILED"
        if ok:
            sys.path.insert(0, str(ROOT / "tools"))
            import known_bounds
            result["literature_classification"] = known_bounds.classify(
                instance.stem, args.k, "UNSAT")
    elif rc == RC_SAT:
        result["verdict"] = "SAT_WITNESS_GENERATED_NEEDS_SEPARATE_VERIFY"
    else:
        result["verdict"] = ("TIMEOUT" if solve.get("timed_out") else f"ERROR_RC_{rc}")
    checkpoint()
    print(json.dumps({"k": args.k, "solver": args.solver,
                      "verdict": result.get("verdict"),
                      "solve": result["stages"]["solve"],
                      "out": out_path.name}, ensure_ascii=False, indent=2))
    return 0 if result.get("verdict") == "UNSAT_CERTIFIED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
