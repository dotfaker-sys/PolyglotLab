"""第 53 轮：k=10 加长检查——复用已求解的 DRAT 证明，重试检查无需重新求解。

第 52 轮 deep probe 的 k=10 求解耗时 407.9s、证明 1.64GB、检查超 300s，
但证明写在 tempfile 临时目录，进程结束即删除，重试检查只能重新求解七分钟。
本脚本把大文件留在仓库外的持久工作目录，分两阶段执行：

  python3 spikes/drat_k10_longcheck.py solve            # 求解并生成证明（约 7 分钟）
  python3 spikes/drat_k10_longcheck.py check --check-timeout 1200

纪律：
- 持久目录默认 $HOME/.polyglotlab_k10_work（可用 POLYGLOTLAB_K10_WORKDIR 覆盖），
  永不进仓库；结果 JSON 只记录元数据/哈希/耗时/结论，不含证明正文。
- 编码保真每阶段独立计算；check 阶段核对 cnf/proof 的 sha256 与 solve 阶段
  写入的 manifest 一致，防止拿错证明张冠李戴。
- 检查超时照写 CHECK_TIMEOUT，不推断已证明；检查通过且反例守卫拒绝才写
  UNSAT_CERTIFIED_TAMPER_OK。不做"瓶颈在检查"这类别次运行才成立的定性。
"""
from __future__ import annotations

import datetime
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

from drat_k_sweep import (  # 复用第 52 轮编码/核对/子进程封装，避免重复实现
    CADICAL,
    DRAT_TRIM,
    INSTANCE,
    K_HARD_CAP,
    RC_SAT,
    RC_UNSAT,
    encode_cnf,
    parse_dimacs_col_with_header,
    run,
    sha256,
    verify_encoding_fidelity,
)

K = 10
SOLVE_TIMEOUT_S = 600
DEFAULT_CHECK_TIMEOUT_S = 1200
OUT = HERE / "drat_k10_longcheck_result.json"
SCHEMA = "polyglotlab-drat-k10-longcheck/1.0"

# 仓库外的持久工作目录；大文件（cnf/proof/witness）只留此处。
WORK = Path(os.environ.get("POLYGLOTLAB_K10_WORKDIR",
                           str(Path.home() / ".polyglotlab_k10_work")))
MANIFEST = WORK / "manifest.json"


def _paths() -> tuple[Path, Path, Path]:
    return (WORK / f"DSJC125.5_k{K}.cnf",
            WORK / f"DSJC125.5_k{K}.drat",
            WORK / f"DSJC125.5_k{K}.witness")


def _load_manifest() -> dict | None:
    return json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.is_file() else None


def stage_solve(force: bool) -> dict:
    """CaDiCaL 求解 k=10 并生成 DRAT 证明到持久目录。"""
    WORK.mkdir(parents=True, exist_ok=True)
    cnf, proof, witness = _paths()
    if proof.is_file() and proof.stat().st_size > 0 and not force:
        return {"stage": "solve", "status": "REUSED_EXISTING_PROOF",
                "proof_bytes": proof.stat().st_size,
                "note": "持久目录已有非空证明；未重新求解。需要重跑请加 --force。"}
    n, edges, admission = parse_dimacs_col_with_header(INSTANCE)
    text, enc = encode_cnf(n, edges, K)
    cnf.write_text(text, encoding="utf-8")
    fidelity = verify_encoding_fidelity(text, n, edges, K)
    solve = run([CADICAL, "--no-binary", "-w", witness.name,
                 cnf.name, proof.name], WORK, SOLVE_TIMEOUT_S)
    rec: dict = {
        "schema": SCHEMA, "stage": "solve", "round": 53,
        "generated_at_utc": datetime.datetime.now(datetime.UTC).isoformat(),
        "k": K, "instance": INSTANCE.name, "instance_sha256": sha256(INSTANCE),
        "nodes": n, "edges": len(edges), "cnf_vars": enc["vars"],
        "cnf_clauses": enc["clauses"], "cnf_sha256": sha256(cnf),
        # 第 55 轮：登记工具哈希与头声明放行口径——交叉引用/沿用逻辑靠它判过期。
        "tools": {"cadical_sha256": sha256(CADICAL),
                  "drat_trim_sha256": sha256(DRAT_TRIM)},
        "instance_header_admission": admission,
        "encoding_fidelity": fidelity,
        "solve": solve, "solve_wall_seconds": solve["wall_seconds"],
        "timeout_limit_seconds": SOLVE_TIMEOUT_S,
        "proof_bytes": proof.stat().st_size if proof.is_file() else 0,
    }
    if solve["timed_out"]:
        rec["verdict"] = "TIMEOUT"
        rec["note"] = f"求解超过 {SOLVE_TIMEOUT_S}s；未生成完整证明，不得推断 UNSAT/SAT。"
    elif solve["returncode"] == RC_UNSAT and rec["proof_bytes"] > 0:
        rec["verdict"] = "PROOF_GENERATED"
        rec["proof_sha256"] = sha256(proof)
        MANIFEST.write_text(json.dumps({
            "k": K, "instance_sha256": rec["instance_sha256"],
            "cnf_sha256": rec["cnf_sha256"], "proof_sha256": rec["proof_sha256"],
            "proof_bytes": rec["proof_bytes"], "solve": solve,
        }, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    elif solve["returncode"] == RC_SAT:
        rec["verdict"] = "SAT"
        rec["note"] = "求解返回 SAT；本脚本针对 UNSAT 检查，不据此推断色数。"
    else:
        rec["verdict"] = f"UNEXPECTED_RC_{solve['returncode']}"
        rec["note"] = "非预期退出码；不生成检查结论。"
    _merge_result(rec)
    return rec


def stage_check(check_timeout: int) -> dict:
    """从持久目录读回证明，用加长预算跑 drat-trim，并按需跑反例守卫。"""
    cnf, proof, _witness = _paths()
    manifest = _load_manifest()
    if not manifest or not cnf.is_file() or not proof.is_file():
        return {"stage": "check", "status": "NO_PROOF",
                "note": "持久目录无配套 proof/manifest；请先运行 solve 阶段。"}
    cnf_sha, proof_sha = sha256(cnf), sha256(proof)
    if (manifest.get("cnf_sha256") != cnf_sha
            or manifest.get("proof_sha256") != proof_sha
            or manifest.get("k") != K):
        return {"stage": "check", "status": "PROOF_MISMATCH",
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
    rec: dict = {
        "schema": SCHEMA, "stage": "check", "round": 53,
        "generated_at_utc": datetime.datetime.now(datetime.UTC).isoformat(),
        "k": K, "instance": INSTANCE.name, "instance_sha256": manifest["instance_sha256"],
        "nodes": 125, "edges": 3891,
        "proof_bytes": proof.stat().st_size, "proof_sha256": proof_sha,
        "cnf_sha256": cnf_sha,
        "manifest_solve": manifest["solve"],
        "independent_check": check, "check_wall_seconds": check["wall_seconds"],
        "check_timeout_seconds": check_timeout,
        "workdir_note": "证明留在仓库外的持久目录；结果 JSON 不含证明正文",
    }
    n, edges, _admission = parse_dimacs_col_with_header(INSTANCE)
    text, _ = encode_cnf(n, edges, K)
    rec["encoding_fidelity"] = verify_encoding_fidelity(text, n, edges, K)

    if check["timed_out"]:
        rec["verdict"] = "CHECK_TIMEOUT"
        rec["note"] = (f"加长预算 {check_timeout}s 下 drat-trim 检查仍超时"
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
        rec["note"] = (f"加长预算下 drat-trim 独立验证通过（{check['wall_seconds']}s）；"
                       + ("反例守卫拒绝篡改证明。" if guard_rejected
                          else "反例守卫未拒绝，判别力不足，不得声称已证明。"))
    else:
        rec["verdict"] = "CHECK_FAILED"
        rec["note"] = ("drat-trim 检查在预算内结束但未输出 s VERIFIED；"
                       "不得声称已证明。")
    _merge_result(rec)
    return rec


def _merge_result(rec: dict) -> None:
    """把 solve/check 结果合并进同一份证据 JSON（按阶段键覆盖，保留另一阶段）。"""
    data = json.loads(OUT.read_text(encoding="utf-8")) if OUT.is_file() else {
        "schema": SCHEMA, "round": 53, "instance": INSTANCE.name, "k": K,
    }
    data[rec["stage"]] = rec
    data["generated_at_utc"] = datetime.datetime.now(datetime.UTC).isoformat()
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                   encoding="utf-8")


def main() -> None:
    args = sys.argv[1:]
    stage = args[0] if args else "solve"
    force = "--force" in args
    ct = DEFAULT_CHECK_TIMEOUT_S
    if "--check-timeout" in args:
        ct = int(args[args.index("--check-timeout") + 1])
    if K > K_HARD_CAP:
        raise SystemExit(f"K={K} 超过上限 {K_HARD_CAP}")
    if stage == "solve":
        out = stage_solve(force)
    elif stage == "check":
        out = stage_check(ct)
    else:
        raise SystemExit(f"未知阶段 {stage!r}；用 solve / check")
    print(json.dumps({"stage": out.get("stage"), "status": out.get("status"),
                      "verdict": out.get("verdict"),
                      "solve_wall_seconds": out.get("solve_wall_seconds"),
                      "check_wall_seconds": out.get("check_wall_seconds"),
                      "proof_bytes": out.get("proof_bytes"),
                      "note": out.get("note")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
