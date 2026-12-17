"""第 70 轮：R(4,4)=18 机检（Greenwood–Gleason 1955 定理的机器证书）。

命题：K18 的任意两色边染色必含单色 K4 ⇔ "无单色 K4 的两色染色"不存在 ⇔ CNF UNSAT。

编码（153 变量 = C(18,2) 条边，x_e=1 表示红）：
  对每个 4-点集 {a,b,c,d}，两条子句：不全红 / 不全蓝；共 2·C(18,4)=6120。

对称破坏（WLOG，写进证明链）：
  任一染色中取任一点，其 17 条边中至少 9 条同色；交换颜色名可令其为红；
  重标号可令该点为 1、那 9 个红邻居为 2..10。故固定 x_{1,2}..x_{1,10}=红
  （units）后的 UNSAT ⇒ 原问题 UNSAT（颜色名交换 + 顶点重标号都是问题的自同构）。

纪律：cadical/kissat 求解 → DRAT 机检（第三方 drat-trim）→ 篡改守卫拒绝伪造。
输出：spikes/round70_ramsey44_result.json
"""
from __future__ import annotations

import itertools
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "spikes"))
import drat_k_sweep as dk
from drat_k_sweep import run, sha256

WORK = Path("/home/administrator/projects/.drat_big/ramsey44")
CADICAL = ROOT / "third_party/cadical/bin/cadical"
KISSAT = Path("/home/administrator/projects/.drat_big/bin/kissat")
OUT = ROOT / "spikes" / "round70_ramsey44_result.json"
RC_UNSAT = 20


def encode(n: int = 18, units: list[tuple[int, int]] | None = None) -> tuple[str, int]:
    edges = list(itertools.combinations(range(1, n + 1), 2))
    var = {e: i + 1 for i, e in enumerate(edges)}
    clauses: list[str] = []

    def lits(quad, positive: bool) -> str:
        q = []
        for a, b in itertools.combinations(sorted(quad), 2):
            x = var[(a, b)]
            q.append(str(x) if positive else f"-{x}")
        return " ".join(q) + " 0"

    for quad in itertools.combinations(range(1, n + 1), 4):
        clauses.append(lits(quad, positive=False))  # 不全红
        clauses.append(lits(quad, positive=True))   # 不全蓝
    for a, b in (units or []):
        clauses.append(f"{var[(min(a, b), max(a, b))]} 0")
    text = f"p cnf {len(edges)} {len(clauses)}\n" + "\n".join(clauses) + "\n"
    return text, len(clauses)


def main() -> int:
    WORK.mkdir(parents=True, exist_ok=True)
    units = [(1, i) for i in range(2, 11)]  # WLOG：顶点 1 对 2..10 全红
    text, nclauses = encode(18, units)
    cnf = WORK / "r44_k18_units.cnf"
    proof = WORK / "r44_k18_units.drat"
    cnf.write_text(text, encoding="utf-8")

    result: dict = {
        "schema": "polyglotlab-ramsey/1.0",
        "claim": "R(4,4)=18：K18 两色必含单色 K4（UNSAT 证书）",
        "reference": "Greenwood & Gleason 1955（经典结果；本机独立机检）",
        "instance": {"n": 18, "vars": 153, "clauses": nclauses,
                     "cnf_sha256": sha256(cnf)},
        "symmetry_breaking": {
            "units": units,
            "lemma": ("任一染色存在一点其≥9 条同色边；颜色名交换+顶点重标号可令"
                      "该点为 1、9 个邻居为 2..10 且为红。故 units 下 UNSAT ⇒ 原 UNSAT。"),
        },
        "stages": {},
    }

    t0 = time.time()
    solvers = [("cadical", CADICAL, 900), ("kissat", KISSAT, 900)]
    solve = None
    for name, exe, budget in solvers:
        s = run([str(exe), "-q", str(cnf), str(proof)], cwd=WORK, timeout=budget)
        result["stages"].setdefault("solve_attempts", []).append({
            "solver": name, "status": ("UNSAT" if s.get("returncode") == RC_UNSAT
                                       else "TIMEOUT" if s.get("timed_out")
                                       else f"RC_{s.get('returncode')}"),
            "wall_seconds": s.get("wall_seconds"),
        })
        if s.get("returncode") == RC_UNSAT:
            solve = s
            result["stages"]["solve"] = {"solver": name, **result["stages"]["solve_attempts"][-1]}
            break
    rc = solve.get("returncode") if solve else None
    result["stages"].setdefault("solve", {"solver": None, "status": "ALL_TIMEOUT"})
    result["stages"]["solve"]["proof_bytes"] = (
        proof.stat().st_size if proof.is_file() else 0)

    if rc == RC_UNSAT:
        chk = dk.verify_drat(cnf, proof, WORK)
        guard = dk.tamper_guard(cnf, WORK)
        ok = bool(chk.get("verified"))
        result["stages"]["check"] = {
            "checker": "drat-trim",
            "drat_verified": ok,
            "core_summary": chk.get("core_summary"),
            "tamper_guard": guard,
        }
        result["verdict"] = "R44_18_UNSAT_CERTIFIED" if ok else "PROOF_CHECK_FAILED"
        if ok:
            # 另一半：K17 存在无单色 K4 的两色染色（R(4,4)>17 的见证）
            text17, _ = encode(17, None)
            cnf17 = WORK / "r44_k17.cnf"
            cnf17.write_text(text17, encoding="utf-8")
            import subprocess
            t17 = time.time()
            try:
                p17 = subprocess.run([str(CADICAL), "-q", str(cnf17)],
                                     cwd=WORK, capture_output=True, text=True,
                                     timeout=600, check=False)
                rc17, out17 = p17.returncode, p17.stdout
            except subprocess.TimeoutExpired:
                rc17, out17 = "TIMEOUT", ""
            wit: dict = {"solver_status": rc17,
                         "wall_seconds": round(time.time() - t17, 3)}
            if rc17 == 10:
                model = []
                for ln in out17.splitlines():
                    if ln.startswith("v "):
                        model.extend(int(t) for t in ln.split()[1:] if t != "0")
                red = {v for v in model if v > 0}
                # 独立复核：枚举全部 C(17,4) 个四点集
                mono = 0
                for quad in itertools.combinations(range(1, 18), 4):
                    pairs = list(itertools.combinations(quad, 2))
                    idx = {e: i + 1 for i, e in enumerate(
                        itertools.combinations(range(1, 18), 2))}
                    val = [idx[p] in red for p in pairs]
                    if all(val) or not any(val):
                        mono += 1
                wit.update({"red_edges": len(red), "monochromatic_k4": mono,
                            "valid": mono == 0 and len(red) > 0})
                wj = WORK / "r44_k17_witness.json"
                wj.write_text(json.dumps({
                    "claim": "K17 存在无单色 K4 的两色染色 ⇒ R(4,4) > 17",
                    "red_edge_pairs": sorted(tuple(e) for e in
                                             (sorted(itertools.combinations(range(1, 18), 2))[v - 1]
                                              for v in red)),
                    "monochromatic_k4": mono, "valid": wit["valid"],
                }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            result["stages"]["lower_witness_k17"] = wit
            result["verdict"] = ("R44_EQUALS_18_CERTIFIED"
                                 if result.get("verdict") == "R44_18_UNSAT_CERTIFIED"
                                 and wit.get("valid") else result["verdict"])
    else:
        result["verdict"] = "TIMEOUT"
    total = round(time.time() - t0, 2)
    result["total_seconds"] = total
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    print(json.dumps({"verdict": result["verdict"],
                      "attempts": result["stages"].get("solve_attempts"),
                      "check": (result["stages"].get("check") or {}).get("drat_verified"),
                      "total_seconds": total}, ensure_ascii=False))
    return 0 if result["verdict"] in ("R44_18_UNSAT_CERTIFIED",
                                      "R44_EQUALS_18_CERTIFIED") else 1


if __name__ == "__main__":
    raise SystemExit(main())
