"""第 70 轮（第二级）：Schur 数 S(4)=45 机检。

命题：1..45 的四色染色必存在同色 x,y,z 且 x+y=z（Schur 三元组）；
而 1..44 存在合法的四色染色 ⇒ S(4)=45。
（经典计算结果：Baumert 1965；本机独立机检，含 DRAT 证书与见证。）

编码：布尔 c[i][col]（i=1..n，col=1..4），每位恰一色；
对每个 1≤x≤y、z=x+y≤n：每色一条三元子句 ¬c[x][col] ∨ ¬c[y][col] ∨ ¬c[z][col]。
对称破坏（WLOG，颜色名置换）：c[1][1]=真。

纪律：UNSAT 必须 DRAT VERIFIED；SAT（n=44）逐三元组复核；失败如实记录。
输出：spikes/round70_schur_result.json
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "spikes"))
import drat_k_sweep as dk
from drat_k_sweep import run, sha256

WORK = Path("/home/administrator/projects/.drat_big/schur_s4")
CADICAL = ROOT / "third_party/cadical/bin/cadical"
KISSAT = Path("/home/administrator/projects/.drat_big/bin/kissat")
OUT = ROOT / "spikes" / "round70_schur_result.json"
RC_SAT, RC_UNSAT = 10, 20
K = 4


def var(i: int, c: int, n: int) -> int:
    return (i - 1) * K + c


def encode(n: int) -> tuple[str, int]:
    clauses: list[str] = []
    for i in range(1, n + 1):
        clauses.append(" ".join(str(var(i, c, n)) for c in range(1, K + 1)) + " 0")
        for c1 in range(1, K + 1):
            for c2 in range(c1 + 1, K + 1):
                clauses.append(f"-{var(i, c1, n)} -{var(i, c2, n)} 0")
    for x in range(1, n + 1):
        for y in range(x, n + 1):
            z = x + y
            if z > n:
                break
            for c in range(1, K + 1):
                clauses.append(
                    f"-{var(x, c, n)} -{var(y, c, n)} -{var(z, c, n)} 0")
    clauses.append(f"{var(1, 1, n)} 0")  # WLOG：颜色名置换，令 1 号为色 1
    text = f"p cnf {n * K} {len(clauses)}\n" + "\n".join(clauses) + "\n"
    return text, len(clauses)


def verify_coloring(n: int, color: dict[int, int]) -> int:
    bad = 0
    for x in range(1, n + 1):
        for y in range(x, n + 1):
            z = x + y
            if z > n:
                break
            if color.get(x) == color.get(y) == color.get(z):
                bad += 1
    return bad


def main() -> int:
    WORK.mkdir(parents=True, exist_ok=True)
    result: dict = {
        "schema": "polyglotlab-schur/1.0",
        "claim": "S(4)=45：1..45 四色必有同色 x+y=z；1..44 可避开",
        "reference": "Baumert 1965（经典计算构造；本机独立机检）",
        "stages": {},
    }

    # ---- 上界侧：n=45 UNSAT ----
    text45, cl45 = encode(45)
    cnf45 = WORK / "schur45.cnf"
    proof45 = WORK / "schur45.drat"
    cnf45.write_text(text45, encoding="utf-8")
    result["unsat_45"] = {"vars": 45 * K, "clauses": cl45,
                          "cnf_sha256": sha256(cnf45)}
    t0 = time.time()
    solve = None
    for name, exe, budget in (("cadical", CADICAL, 1800), ("kissat", KISSAT, 1800)):
        s = run([str(exe), "-q", str(cnf45), str(proof45)], cwd=WORK, timeout=budget)
        st = ("UNSAT" if s.get("returncode") == RC_UNSAT else
              "TIMEOUT" if s.get("timed_out") else f"RC_{s.get('returncode')}")
        result["stages"].setdefault("solve45", []).append(
            {"solver": name, "status": st, "wall_seconds": s.get("wall_seconds")})
        if s.get("returncode") == RC_UNSAT:
            solve = s
            break
    if solve is not None:
        chk = dk.verify_drat(cnf45, proof45, WORK)
        guard = dk.tamper_guard(cnf45, WORK)
        result["stages"]["check45"] = {
            "checker": "drat-trim", "drat_verified": bool(chk.get("verified")),
            "proof_bytes": proof45.stat().st_size if proof45.is_file() else 0,
            "core_summary": chk.get("core_summary"),
            "tamper_guard": guard,
        }
    result["upper_45_certified"] = bool(
        (result["stages"].get("check45") or {}).get("drat_verified"))

    # ---- 下界侧：n=44 SAT 见证 ----
    text44, cl44 = encode(44)
    cnf44 = WORK / "schur44.cnf"
    cnf44.write_text(text44, encoding="utf-8")
    result["sat_44"] = {"clauses": cl44}
    import subprocess
    try:
        p = subprocess.run([str(CADICAL), "-q", str(cnf44)], cwd=WORK,
                           capture_output=True, text=True, timeout=900, check=False)
        rc44, out44 = p.returncode, p.stdout
    except subprocess.TimeoutExpired:
        rc44, out44 = "TIMEOUT", ""
    if rc44 == RC_SAT:
        model = []
        for ln in out44.splitlines():
            if ln.startswith("v "):
                model.extend(int(t) for t in ln.split()[1:] if t != "0")
        color = {}
        for lit in model:
            if lit > 0:
                i = (lit - 1) // K + 1
                c = (lit - 1) % K + 1
                color[i] = c
        bad = verify_coloring(44, color)
        result["stages"]["witness44"] = {
            "assigned": len(color), "colors_used": len(set(color.values())),
            "violated_triples": bad, "valid": len(color) == 44 and bad == 0,
        }
        if len(color) == 44 and bad == 0:
            wf = WORK / "schur44_witness.json"
            wf.write_text(json.dumps({
                "claim": "1..44 四色避开同色 x+y=z ⇒ S(4) > 44",
                "coloring": sorted(color.items()), "valid": True,
            }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    else:
        result["stages"]["witness44"] = {"solver_status": rc44, "valid": False}

    lower_ok = bool((result["stages"].get("witness44") or {}).get("valid"))
    upper_ok = result["upper_45_certified"]
    result["verdict"] = ("SCHUR_S4_45_CERTIFIED" if upper_ok and lower_ok else
                         "UPPER_OK_LOWER_MISSING" if upper_ok else
                         "LOWER_OK_UPPER_TIMEOUT" if lower_ok else "TIMEOUT")
    result["total_seconds"] = round(time.time() - t0, 2)
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    print(json.dumps({"verdict": result["verdict"],
                      "solve45": result["stages"].get("solve45"),
                      "check45": (result["stages"].get("check45") or {}).get("drat_verified"),
                      "witness44": result["stages"].get("witness44"),
                      "total_seconds": result["total_seconds"]}, ensure_ascii=False))
    return 0 if result["verdict"] == "SCHUR_S4_45_CERTIFIED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
