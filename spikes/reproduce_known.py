"""第 68 轮 A+C：复现"已知答案"实例。

A. Leighton 系列（DIMACS 元数据保证存在 k 着色）：le450_5a~5d 求 5 着色、
   le450_15a~15d 求 15 着色——见证逐边验证 + 落盘（可脱离本脚本复核）。
C. DSJC125.1（文献最优着色 5）：① 5 着色见证（同上）；② k=4 UNSAT 机检
   （drat_k_frontier_std.py --instance，标准编码+团固定+DRAT）。

方法：标准着色编码 CNF → kissat（SAT 侧；模型解析后 Python 逐边验证）→
落盘见证；UNSAT 侧走 drat_k_frontier_std.py（团 units + DRAT 机检）。
纪律：着色必然逐边验证；UNSAT 必须 DRAT VERIFIED；失败/TIMEOUT 如实记录。

输出：spikes/round68_known_repro_result.json + spikes/round68_known_repro/witness_*.json
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "spikes"))
sys.path.insert(0, str(ROOT / "tools"))
import known_bounds
from drat_k_frontier_std import encode_std
from drat_k_sweep import parse_dimacs_col_with_header

OUT = ROOT / "spikes" / "round68_known_repro_result.json"
WD = ROOT / "spikes" / "round68_known_repro"
CNF_DIR = Path("/home/administrator/projects/.drat_big/known_repro_cnf")
PY = sys.executable
KISSAT = Path("/home/administrator/projects/.drat_big/bin/kissat")
SAT_TIMEOUT = 600


def _load(name: str):
    path = ROOT / "benchmarks" / "instances" / f"{name}.col"
    n, edges, admission = parse_dimacs_col_with_header(path)
    return path, n, edges, admission


def _conflicts(edges, color):
    return [(u, v) for u, v in edges if color.get(u) == color.get(v)]


def find_coloring(name: str, k: int):
    """已有合法见证则复用；否则标准编码 CNF → kissat 求模型。
    返回 (color, seconds, rc)。
    """
    wf = WD / f"witness_{name}_k{k}.json"
    if wf.is_file():
        w = json.loads(wf.read_text(encoding="utf-8"))
        if w.get("valid") is True and w.get("k") == k:
            return {int(v): int(c) for v, c in w["coloring"]}, 0.0, "cached"
    _path, n, edges, _ = _load(name)
    text, _clauses = encode_std(n, edges, k)
    CNF_DIR.mkdir(parents=True, exist_ok=True)
    cnf = CNF_DIR / f"{name}_k{k}.cnf"
    cnf.write_text(text, encoding="utf-8")
    t0 = time.time()
    try:
        p = subprocess.run([str(KISSAT), str(cnf)], check=False, capture_output=True,
                           text=True, timeout=SAT_TIMEOUT)
    except subprocess.TimeoutExpired:
        return {}, round(time.time() - t0, 1), "timeout"
    secs = round(time.time() - t0, 2)
    color = {}
    if p.returncode == 10:
        for ln in p.stdout.splitlines():
            if ln.startswith("v "):
                for tok in ln.split()[1:]:
                    lit = int(tok)
                    if lit > 0:
                        v, c = (lit - 1) // k + 1, (lit - 1) % k + 1
                        color[v] = c
    return color, secs, p.returncode


def witness_verify(inst_path: Path, name: str, color: dict, k: int) -> dict:
    n, edges, _ = parse_dimacs_col_with_header(inst_path)
    bad = _conflicts(edges, {int(v): int(c) for v, c in color.items()})
    payload = {
        "k": k, "instance": name,
        "instance_sha256": hashlib.sha256(inst_path.read_bytes()).hexdigest(),
        "coloring": sorted((int(v), int(c)) for v, c in color.items()),
        "generated_by": (f"标准着色编码 + kissat 4.0.5（{SAT_TIMEOUT}s 上限）"
                         f" via spikes/reproduce_known.py"),
        "colors_used": len(set(color.values())),
        "edges_checked": len(edges),
        "edges_violated": len(bad),
        "valid": not bad,
    }
    WD.mkdir(parents=True, exist_ok=True)
    wf = WD / f"witness_{name}_k{k}.json"
    wf.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    back = json.loads(wf.read_text(encoding="utf-8"))
    c2 = {int(v): int(c) for v, c in back["coloring"]}
    bad2 = _conflicts(edges, c2)
    payload["witness_file"] = str(wf.relative_to(ROOT))
    payload["witness_sha256"] = hashlib.sha256(wf.read_bytes()).hexdigest()
    payload["recheck_from_file_ok"] = (not bad2 and len(c2) == n
                                      and len(set(c2.values())) <= k)
    return payload


def run_sat_case(name: str, k: int) -> dict:
    path, n, edges, _adm = _load(name)
    color, secs, rc = find_coloring(name, k)
    rec = {"mode": "SAT_WITNESS", "instance": name, "k": k,
           "seconds": secs, "solver": "kissat", "solver_rc": rc,
           "vertices": len(color)}
    if rc == "timeout":
        rec["result"] = "TIMEOUT"
        return rec
    if rc == "cached":
        # 复用既有见证（不重写文件，保留原始生成方式描述）
        w = json.loads((WD / f"witness_{name}_k{k}.json").read_text(encoding="utf-8"))
        bad = _conflicts(edges, color)
        rec.update({
            "result": "SAT_WITNESS_OK" if (len(color) == n and not bad) else "WITNESS_INVALID",
            "solver": "cached_witness",
            "witness_file": str((WD / f"witness_{name}_k{k}.json").relative_to(ROOT)),
            "witness_sha256": hashlib.sha256(
                (WD / f"witness_{name}_k{k}.json").read_bytes()).hexdigest(),
            "generated_by_original": w.get("generated_by"),
            "recheck_from_file_ok": len(color) == n and not bad,
        })
        if rec["result"] == "SAT_WITNESS_OK":
            rec["literature_classification"] = known_bounds.classify(name, k, "SAT")
        return rec
    bad = _conflicts(edges, color) if len(color) == n else edges[:1]
    if bad:
        rec.update({"result": "WITNESS_NOT_FOUND", "conflicts": len(bad)})
        return rec
    rec.update(witness_verify(path, name, color, k))
    rec["result"] = "SAT_WITNESS_OK"
    rec["literature_classification"] = known_bounds.classify(name, k, "SAT")
    return rec


def run_dsjc125_1_unsat_k4() -> dict:
    cmd = [PY, "spikes/drat_k_frontier_std.py", "--k", "4", "--solver", "kissat",
           "--instance", "benchmarks/instances/DSJC125.1.col",
           "--solve-timeout", "600", "--check-timeout", "600"]
    p = subprocess.run(cmd, cwd=ROOT, check=False, capture_output=True, text=True,
                       timeout=1500)
    jf = ROOT / "spikes" / "round68_frontier_DSJC125.1_k4_kissat.json"
    rec = {"mode": "UNSAT_CERT", "instance": "DSJC125.1", "k": 4,
           "frontier_rc": p.returncode, "frontier_stdout_tail": p.stdout[-400:]}
    if jf.is_file():
        d = json.loads(jf.read_text(encoding="utf-8"))
        rec.update({"verdict": d.get("verdict"),
                    "solve": d.get("stages", {}).get("solve"),
                    "drat_verified": (d.get("stages", {}).get("check") or {}).get("drat_verified"),
                    "literature_classification": d.get("literature_classification")})
    return rec


def main() -> int:
    summary = {"schema": "polyglotlab-known-repro/1.0",
               "generated_by": "spikes/reproduce_known.py",
               "sat_solver": "kissat (deterministic, no seed)", "cases": []}
    for base in ("le450_5a", "le450_5b", "le450_5c", "le450_5d"):
        summary["cases"].append(run_sat_case(base, 5))
    for base in ("le450_15a", "le450_15b", "le450_15c", "le450_15d"):
        summary["cases"].append(run_sat_case(base, 15))
    summary["cases"].append(run_sat_case("DSJC125.1", 5))
    summary["cases"].append(run_dsjc125_1_unsat_k4())

    all_ok = all(
        c.get("result") == "SAT_WITNESS_OK" and c.get("recheck_from_file_ok")
        or (c.get("mode") == "UNSAT_CERT" and c.get("drat_verified") is True)
        for c in summary["cases"]
    )
    summary["all_reproduced"] = all_ok
    OUT.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"all_reproduced": all_ok,
                      "cases": [{"i": c["instance"], "k": c["k"],
                                 "r": c.get("result") or c.get("verdict")}
                                for c in summary["cases"]]}, ensure_ascii=False, indent=1))
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
