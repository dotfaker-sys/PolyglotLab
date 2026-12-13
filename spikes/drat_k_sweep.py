"""第 52 轮：DSJC125.5 图着色颜色数能力曲线（逐级扫描到超时为止）。

命令：PYTHONPATH=src python3 spikes/drat_k_sweep.py
输出：spikes/drat_k_sweep_result.json（真实运行结果，不编造）

问题：CNF 由 one-hot 编码的 k 色图着色，逐级 k=3,4,5,... 求解并机检 UNSAT。
    随 k 增大，证明越长、求解越慢；到某点超过硬超时即停止，该点就是
    「当前环境 + 当前工具版本能处理多难」的实测边界。

纪律：
- 求解/检查都设硬超时；超时一律写 TIMEOUT，绝不推断 UNSAT/SAT。
- 遇到第一个求解超时即停止（更高 k 只会更难，不做无谓挣扎）；
  超时点及其之前的完整曲线一起写入证据。
- 每个 UNSAT 结论都必须经 drat-trim 独立验证 + 反例守卫（裸空子句被拒）。
- 耗时只记录供复现核对，不排名、不发布性能结论。
- 不声明 SAT 侧结论：本扫描针对 UNSAT 机检能力；若求解返回 SAT，
  只记录 witness 字节数并由 verifier 层逐边验证，不据此推断色数。
"""
from __future__ import annotations

import datetime
import json
import subprocess
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CADICAL = ROOT / "third_party/cadical/bin/cadical"
DRAT_TRIM = ROOT / "third_party/drat-trim/bin/drat-trim"
INSTANCE = ROOT / "benchmarks/instances/DSJC125.5.col"
OUT = ROOT / "spikes/drat_k_sweep_result.json"

SOLVE_TIMEOUT_S = 120         # 求解硬超时：超过即 TIMEOUT，不推断
CHECK_TIMEOUT_S = 180         # drat-trim 检查硬超时
K_START = 3                   # 从最小可证 UNSAT 起点开始
K_HARD_CAP = 30               # 防御性上限：正常会在首个超时点提前停止

RC_SAT = 10
RC_UNSAT = 20


def sha256(path: Path) -> str:
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_dimacs_col(path: Path) -> tuple[int, list[tuple[int, int]]]:
    n = 0
    edges: list[tuple[int, int]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("c"):
            continue
        parts = line.split()
        if parts[0] == "p":
            n = int(parts[2])
        elif parts[0] == "e":
            edges.append((int(parts[1]), int(parts[2])))
    return n, edges


def encode_cnf(n: int, edges: list[tuple[int, int]], k: int) -> tuple[str, dict]:
    """与 cadical_adapter.cnf_encoding 同构的 one-hot 编码。"""
    def var(v: int, c: int) -> int:
        return (v - 1) * k + c + 1
    clauses: list[list[int]] = []
    for v in range(1, n + 1):
        clauses.append([var(v, c) for c in range(k)])
    for u, v in edges:
        for c in range(k):
            clauses.append([-var(u, c), -var(v, c)])
    text = (f"p cnf {n * k} {len(clauses)}\n"
            + "".join(" ".join(map(str, cl)) + " 0\n" for cl in clauses))
    return text, {"vars": n * k, "clauses": len(clauses),
                  "encoding": "one-hot x[v,c]=(v-1)*k+c+1"}


def run(cmd: list[Path | str], cwd: Path, timeout: int) -> dict:
    t0 = time.monotonic()
    argv = [str(x) for x in cmd]
    try:
        p = subprocess.run(argv, cwd=cwd, capture_output=True, text=True,
                           timeout=timeout, check=False)
        return {"argv": argv, "returncode": p.returncode,
                "stdout_tail": p.stdout[-1500:], "stderr_tail": p.stderr[-800:],
                "wall_seconds": round(time.monotonic() - t0, 3),
                "timed_out": False, "timeout_limit_seconds": timeout}
    except subprocess.TimeoutExpired as exc:
        return {"argv": argv, "returncode": "TIMEOUT",
                "stdout_tail": str(exc.stdout or "")[-800:],
                "stderr_tail": str(exc.stderr or "")[-400:],
                "wall_seconds": round(time.monotonic() - t0, 3),
                "timed_out": True, "timeout_limit_seconds": timeout}


def verify_drat(cnf: Path, proof: Path, work: Path) -> dict:
    check = run([DRAT_TRIM, cnf.name, proof.name], work, CHECK_TIMEOUT_S)
    if check["timed_out"]:
        check["verified"] = False
        check["reason"] = "drat-trim 检查超时，不得声称已证明"
        return check
    core = [ln.strip() for ln in check["stdout_tail"].splitlines()
            if "in core" in ln or "verification time" in ln]
    check["core_summary"] = core
    check["verified"] = (check["returncode"] == 0 and "s VERIFIED" in check["stdout_tail"])
    return check


def tamper_guard(cnf: Path, work: Path) -> dict:
    """反例守卫：裸空子句 `0` 必须被 drat-trim 拒绝，证明检查器非橡皮图章。"""
    bad = work / "bare_empty.drat"
    bad.write_text("0\n", encoding="utf-8")
    g = run([DRAT_TRIM, cnf.name, bad.name], work, CHECK_TIMEOUT_S)
    rejected = (not g["timed_out"] and (
        g["returncode"] != 0 or "s NOT VERIFIED" in g["stdout_tail"]))
    return {"mutation": "以裸空子句 0 替换整份证明", "rejected": rejected,
            "returncode": g["returncode"], "timed_out": g["timed_out"],
            "wall_seconds": g["wall_seconds"]}


def sweep() -> dict:
    n, edges = parse_dimacs_col(INSTANCE)
    inst_sha = sha256(INSTANCE)
    records: list[dict] = []
    reason = "K_HARD_CAP_REACHED"
    with tempfile.TemporaryDirectory(prefix="pl-k-sweep-") as td:
        work = Path(td)
        for k in range(K_START, K_HARD_CAP + 1):
            text, enc = encode_cnf(n, edges, k)
            cnf = work / f"DSJC125.5_k{k}.cnf"
            proof = work / f"DSJC125.5_k{k}.drat"
            witness = work / f"DSJC125.5_k{k}.witness"
            cnf.write_text(text, encoding="utf-8")

            solve = run([CADICAL, "--no-binary", "-w", witness.name,
                         cnf.name, proof.name], work, SOLVE_TIMEOUT_S)
            rec: dict = {
                "k": k, "instance": INSTANCE.name, "instance_sha256": inst_sha,
                "nodes": n, "edges": len(edges), "cnf_vars": enc["vars"],
                "cnf_clauses": enc["clauses"], "encoding": enc["encoding"],
                "cnf_sha256": sha256(cnf),
                "solve": solve, "solve_wall_seconds": solve["wall_seconds"],
                "proof_bytes": proof.stat().st_size if proof.exists() else 0,
            }

            if solve["timed_out"]:
                rec["verdict"] = "TIMEOUT"
                rec["note"] = (f"求解超过硬超时 {SOLVE_TIMEOUT_S}s；"
                               "不推断 UNSAT/SAT，检查/反例守卫不适用。"
                               "这是实测能力边界，更高 k 未继续。")
                records.append(rec)
                reason = "FIRST_SOLVE_TIMEOUT"
                break

            if solve["returncode"] == RC_UNSAT:
                check = verify_drat(cnf, proof, work)
                guard = tamper_guard(cnf, work)
                rec["independent_check"] = check
                rec["check_wall_seconds"] = check["wall_seconds"]
                rec["tamper_guard"] = guard
                if check["timed_out"]:
                    rec["verdict"] = "CHECK_TIMEOUT"
                    rec["note"] = "求解完成但 drat-trim 检查超时，不得声称已证明；停止扫描。"
                    records.append(rec)
                    reason = "FIRST_CHECK_TIMEOUT"
                    break
                rec["verdict"] = ("UNSAT_CERTIFIED_TAMPER_OK"
                                  if check["verified"] and guard["rejected"]
                                  else "UNSAT_UNVERIFIED")
            elif solve["returncode"] == RC_SAT:
                rec["verdict"] = "SAT"
                rec["witness_bytes"] = witness.stat().st_size if witness.exists() else 0
                rec["note"] = ("求解返回 SAT；witness 字节数记录，逐边验证由 verifier 负责。"
                               "本扫描针对 UNSAT 机检能力，不据此推断色数。")
            else:
                rec["verdict"] = f"UNEXPECTED_RC_{solve['returncode']}"
                rec["note"] = "非预期退出码；不推断结论，停止扫描。"
                records.append(rec)
                reason = "UNEXPECTED_RC"
                break
            records.append(rec)

    certified = [r["k"] for r in records if r["verdict"] == "UNSAT_CERTIFIED_TAMPER_OK"]
    boundary = next((r["k"] for r in records
                     if r["verdict"] in ("TIMEOUT", "CHECK_TIMEOUT")), None)
    return {
        "schema": "polyglotlab-drat-k-sweep/1.0",
        "round": 52,
        "generated_at_utc": datetime.datetime.now(datetime.UTC).isoformat(),
        "instance": INSTANCE.name,
        "instance_sha256": inst_sha,
        "nodes": n, "edges": len(edges),
        "tools": {"cadical_sha256": sha256(CADICAL),
                  "drat_trim_sha256": sha256(DRAT_TRIM)},
        "budget": {"solve_timeout_seconds": SOLVE_TIMEOUT_S,
                   "check_timeout_seconds": CHECK_TIMEOUT_S,
                   "k_start": K_START, "k_hard_cap": K_HARD_CAP},
        "discipline": {
            "timeout": "硬超时；超时写 TIMEOUT，不推断 UNSAT/SAT；首个超时即停止",
            "certificate": "每个 UNSAT 均经 drat-trim 独立验证 + 裸空子句反例守卫",
            "performance": "耗时仅记录供复现核对，不排名、不发布性能结论",
            "scope": "仅测 UNSAT 机检能力边界，不声明色数或 SAT 侧结论",
        },
        "stop_reason": reason,
        "last_certified_k": max(certified) if certified else None,
        "first_boundary_k": boundary,
        "curve": records,
    }


def main() -> None:
    result = sweep()
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                   encoding="utf-8")
    print(json.dumps({
        "stop_reason": result["stop_reason"],
        "last_certified_k": result["last_certified_k"],
        "first_boundary_k": result["first_boundary_k"],
        "curve": [{"k": r["k"], "verdict": r["verdict"],
                   "solve_s": r["solve_wall_seconds"],
                   "proof_bytes": r["proof_bytes"],
                   "check_s": r.get("check_wall_seconds")} for r in result["curve"]],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
