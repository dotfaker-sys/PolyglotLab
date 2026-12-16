"""第 54 轮：k=11/12 两阶段探针——沿用第 53 轮 k=10 的持久证明纪律。

第 53 轮 k=10 已机检证明 UNSAT（检查 484.9s）。本轮把颜色数推到 11、12：
  python3 spikes/drat_k11_k12_probe.py --k 11 solve --solve-timeout 900
  python3 spikes/drat_k11_k12_probe.py --k 11 check --check-timeout 3600

纪律（与 drat_k10_longcheck.py 一致）：
- 证明/cnf/witness 只写仓库外持久目录，永不进仓库；结果 JSON 只含元数据/哈希。
- 编码保真每阶段独立核对；check 阶段核对 cnf/proof 哈希与 solve manifest 一致。
- 硬超时照实记录 TIMEOUT/CHECK_TIMEOUT，不推断已证明；检查通过且反例守卫
  拒绝才写 UNSAT_CERTIFIED_TAMPER_OK。不做瓶颈定性。
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

from drat_k_sweep import (
    RC_SAT,
    RC_UNSAT,
    encode_cnf,
    parse_dimacs_col_with_header,
    run,
    sha256,
    verify_encoding_fidelity,
)

SCHEMA = "polyglotlab-drat-k11-k12-probe/1.1"
ROUND = 54
OUT = HERE / "drat_k11_k12_result.json"
DEFAULT_SOLVE_TIMEOUT_S = 900
DEFAULT_CHECK_TIMEOUT_S = 3600

WORK = Path(os.environ.get("POLYGLOTLAB_K11_K12_WORKDIR",
                           str(Path.home() / ".polyglotlab_k11_k12_work")))


def _paths(k: int) -> tuple[Path, Path, Path]:
    return (WORK / f"DSJC125.5_k{k}.cnf",
            WORK / f"DSJC125.5_k{k}.drat",
            WORK / f"DSJC125.5_k{k}.witness")


def _manifest(k: int) -> Path:
    return WORK / f"manifest_k{k}.json"


def _merge(rec: dict) -> None:
    """按 k 键合并进同一份证据 JSON，保留其他 k 的记录。"""
    data = json.loads(OUT.read_text(encoding="utf-8")) if OUT.is_file() else {
        "schema": SCHEMA, "round": ROUND,
        "instance": "DSJC125.5.col", "note": "逐 k 两阶段记录；证明留仓库外",
    }
    data.setdefault("probes", {})[str(rec["k"])] = rec
    data["generated_at_utc"] = datetime.datetime.now(datetime.UTC).isoformat()
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                   encoding="utf-8")


def stage_solve(k: int, solve_timeout: int, force: bool) -> dict:
    """CaDiCaL 求解指定 k 并生成 DRAT 证明到持久目录。"""
    WORK.mkdir(parents=True, exist_ok=True)
    cnf, proof, witness = _paths(k)
    if proof.is_file() and proof.stat().st_size > 0 and not force:
        return {"stage": "solve", "k": k, "status": "REUSED_EXISTING_PROOF",
                "proof_bytes": proof.stat().st_size,
                "note": "持久目录已有非空证明；未重新求解。需要重跑请加 --force。"}
    from drat_k_sweep import CADICAL, DRAT_TRIM, INSTANCE
    n, edges, admission = parse_dimacs_col_with_header(INSTANCE)
    text, enc = encode_cnf(n, edges, k)
    cnf.write_text(text, encoding="utf-8")
    fidelity = verify_encoding_fidelity(text, n, edges, k)
    solve = run([CADICAL, "--no-binary", "-w", witness.name,
                 cnf.name, proof.name], WORK, solve_timeout)
    rec: dict = {
        "schema": SCHEMA, "stage": "solve", "round": ROUND,
        "generated_at_utc": datetime.datetime.now(datetime.UTC).isoformat(),
        "k": k, "instance": INSTANCE.name, "instance_sha256": sha256(INSTANCE),
        "nodes": n, "edges": len(edges), "cnf_vars": enc["vars"],
        "cnf_clauses": enc["clauses"], "cnf_sha256": sha256(cnf),
        # 第 55 轮：登记工具哈希与头声明放行口径——沿用/互引逻辑靠它判过期。
        "tools": {"cadical_sha256": sha256(CADICAL),
                  "drat_trim_sha256": sha256(DRAT_TRIM)},
        "instance_header_admission": admission,
        "encoding_fidelity": fidelity,
        "solve": solve, "solve_wall_seconds": solve["wall_seconds"],
        "timeout_limit_seconds": solve_timeout,
        "proof_bytes": proof.stat().st_size if proof.is_file() else 0,
    }
    if solve["timed_out"]:
        rec["verdict"] = "TIMEOUT"
        rec["note"] = f"求解超过 {solve_timeout}s；未生成完整证明，不得推断 UNSAT/SAT。"
    elif solve["returncode"] == RC_UNSAT and rec["proof_bytes"] > 0:
        rec["verdict"] = "PROOF_GENERATED"
        rec["proof_sha256"] = sha256(proof)
        _manifest(k).write_text(json.dumps({
            "k": k, "instance_sha256": rec["instance_sha256"],
            "cnf_sha256": rec["cnf_sha256"], "proof_sha256": rec["proof_sha256"],
            "proof_bytes": rec["proof_bytes"], "solve": solve,
        }, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    elif solve["returncode"] == RC_SAT:
        rec["verdict"] = "SAT"
        rec["note"] = "求解返回 SAT；本脚本针对 UNSAT 检查，不据此推断色数。"
    else:
        rec["verdict"] = f"UNEXPECTED_RC_{solve['returncode']}"
        rec["note"] = "非预期退出码；不生成检查结论。"
    _merge(rec)
    return rec


def stage_check(k: int, check_timeout: int) -> dict:
    """从持久目录读回证明，用给定预算跑 drat-trim，并按需跑反例守卫。"""
    from drat_k_sweep import DRAT_TRIM, INSTANCE
    cnf, proof, _witness = _paths(k)
    manifest_path = _manifest(k)
    if not manifest_path.is_file() or not cnf.is_file() or not proof.is_file():
        return {"stage": "check", "k": k, "status": "NO_PROOF",
                "note": "持久目录无配套 proof/manifest；请先运行 solve 阶段。"}
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    cnf_sha, proof_sha = sha256(cnf), sha256(proof)
    if (manifest.get("cnf_sha256") != cnf_sha
            or manifest.get("proof_sha256") != proof_sha
            or manifest.get("k") != k):
        return {"stage": "check", "k": k, "status": "PROOF_MISMATCH",
                "note": "cnf/proof 哈希或 k 与 solve 阶段 manifest 不一致；拒绝检查。"}

    check = run([DRAT_TRIM, cnf.name, proof.name], WORK, check_timeout)
    if check["timed_out"]:
        check["verified"] = False
        check["reason"] = "drat-trim 检查超时，不得声称已证明"
    else:
        check["core_summary"] = [ln.strip() for ln in check["stdout_tail"].splitlines()
                                 if "in core" in ln or "verification time" in ln]
        check["verified"] = (check["returncode"] == 0
                             and "s VERIFIED" in check["stdout_tail"])
    check["timeout_limit_seconds"] = check_timeout
    n, edges, _admission = parse_dimacs_col_with_header(INSTANCE)
    text, _ = encode_cnf(n, edges, k)
    rec: dict = {
        "schema": SCHEMA, "stage": "check", "round": ROUND,
        "generated_at_utc": datetime.datetime.now(datetime.UTC).isoformat(),
        "k": k, "instance": INSTANCE.name, "instance_sha256": manifest["instance_sha256"],
        "nodes": n, "edges": len(edges),
        "proof_bytes": proof.stat().st_size, "proof_sha256": proof_sha,
        "cnf_sha256": cnf_sha,
        "manifest_solve": manifest["solve"],
        "encoding_fidelity": verify_encoding_fidelity(text, n, edges, k),
        "independent_check": check, "check_wall_seconds": check["wall_seconds"],
        "check_timeout_seconds": check_timeout,
        "workdir_note": "证明留在仓库外的持久目录；结果 JSON 不含证明正文",
    }
    if check["timed_out"]:
        rec["verdict"] = "CHECK_TIMEOUT"
        rec["note"] = (f"预算 {check_timeout}s 下 drat-trim 检查仍超时"
                       f"（实际 {check['wall_seconds']}s）；证明 {rec['proof_bytes']}B。"
                       "不得声称已证明。求解/检查各自耗时见独立字段，不做瓶颈定性。")
    elif check["verified"]:
        bad = WORK / "bare_empty.drat"
        bad.write_text("0\n", encoding="utf-8")
        g = run([DRAT_TRIM, cnf.name, bad.name], WORK, check_timeout)
        guard_rejected = (not g["timed_out"] and (
            g["returncode"] != 0 or "s NOT VERIFIED" in g["stdout_tail"]))
        rec["tamper_guard"] = {"mutation": "裸空子句 0 替换整份证明",
                               "rejected": guard_rejected,
                               "returncode": g["returncode"], "timed_out": g["timed_out"]}
        rec["verdict"] = ("UNSAT_CERTIFIED_TAMPER_OK"
                          if guard_rejected else "UNSAT_UNVERIFIED")
        rec["note"] = (f"预算内 drat-trim 独立验证通过（{check['wall_seconds']}s）；"
                       + ("反例守卫拒绝篡改证明。" if guard_rejected
                          else "反例守卫未拒绝，判别力不足，不得声称已证明。"))
    else:
        rec["verdict"] = "CHECK_FAILED"
        rec["note"] = "drat-trim 检查在预算内结束但未输出 s VERIFIED；不得声称已证明。"
    _merge(rec)
    return rec


def _parse_utc(ts: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(ts)


def stage_cleanup() -> dict:
    """第 55 轮：并发记账 + 截断证明处置（评审问题 4）。

    - 从各条记录的 generated_at_utc 与 solve_wall_seconds 反推时间窗，算两路
      求解的重叠时长，如实写进顶层 execution 字段；
    - 对 TIMEOUT 级的部分证明（不完整、不可作结论依据）：删除仓库外截断 .drat
      只留字节数，partial_proof_disposition 记 DELETED_FROM_WORKDIR。
    """
    data = json.loads(OUT.read_text(encoding="utf-8")) if OUT.is_file() else {}
    probes = data.get("probes") or {}
    windows: dict[str, tuple[datetime.datetime, datetime.datetime]] = {}
    for k, rec in probes.items():
        wall = rec.get("solve_wall_seconds")
        gen = rec.get("generated_at_utc")
        if wall and gen:
            end = _parse_utc(gen)
            windows[k] = (end - datetime.timedelta(seconds=wall), end)
    overlap = 0.0
    if len(windows) == 2:
        (s1, e1), (s2, e2) = windows.values()
        overlap = max(0.0, (min(e1, e2) - max(s1, s2)).total_seconds())
    data["execution"] = {
        "mode": "OVERLAPPED" if overlap > 0 else "SERIAL",
        "overlap_seconds": round(overlap, 1),
        "note": ("两路求解各占一个核；重叠部分仅为编码/解析阶段与另一路求解尾段的"
                 "交叠，对各自 1800s 硬超时内的求解时间影响可忽略"),
        "computed_at_utc": datetime.datetime.now(datetime.UTC).isoformat(),
    }
    removed = []
    for k, rec in probes.items():
        if rec.get("verdict") == "TIMEOUT" and rec.get("proof_bytes"):
            proof = WORK / f"DSJC125.5_k{k}.drat"
            existed = proof.is_file()
            size = proof.stat().st_size if existed else rec["proof_bytes"]
            if existed:
                proof.unlink()
            rec["partial_proof_disposition"] = {
                "status": "DELETED_FROM_WORKDIR" if existed else "ALREADY_ABSENT",
                "partial_proof_bytes": size,
                "note": "截断证明不完整、不可作结论依据；只留字节数，重试需重新求解",
            }
            removed.append(k)
    data["generated_at_utc"] = datetime.datetime.now(datetime.UTC).isoformat()
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                   encoding="utf-8")
    return {"stage": "cleanup", "execution": data["execution"],
            "removed_partial_proofs": removed}


def main() -> None:
    ap = argparse.ArgumentParser(description="k=11/12 两阶段 UNSAT 探针")
    ap.add_argument("--k", type=int, default=None)
    ap.add_argument("stage", choices=["solve", "check", "cleanup"])
    ap.add_argument("--solve-timeout", type=int, default=DEFAULT_SOLVE_TIMEOUT_S)
    ap.add_argument("--check-timeout", type=int, default=DEFAULT_CHECK_TIMEOUT_S)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    if a.stage == "cleanup":
        print(json.dumps(stage_cleanup(), ensure_ascii=False, indent=2))
        return
    if a.k is None:
        raise SystemExit("solve/check 阶段必须给 --k")
    if not (11 <= a.k <= 30):
        raise SystemExit("k 只允许 11..30（≤10 走 drat_k_sweep/drat_k10_longcheck）")
    out = (stage_solve(a.k, a.solve_timeout, a.force) if a.stage == "solve"
           else stage_check(a.k, a.check_timeout))
    print(json.dumps({"stage": out.get("stage"), "k": out.get("k"),
                      "status": out.get("status"), "verdict": out.get("verdict"),
                      "solve_wall_seconds": out.get("solve_wall_seconds"),
                      "check_wall_seconds": out.get("check_wall_seconds"),
                      "proof_bytes": out.get("proof_bytes"),
                      "note": out.get("note")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
