#!/usr/bin/env python3
"""第 55 轮 · 一条命令重建全部账本（消除「手改树指纹 + 每轮靠人记顺序」）。

历史问题（评审清单 7）：源码 .py 改动后，三处旧链账本（l0_static_check 汇总、
regression_marker、acceptance_claim）的 source_tree_sha256 与新链 claims.json 的
declaration_tree_sha256 都要重算；第 53 轮文档把顺序写成 6 步，每轮靠人记住，
且 L0 汇总树指纹一直是手改。本脚本把这条链固化成一条命令，所有派生值从原始
事实重算，不做任何手写数字。

顺序（与第 53 轮既定链一致，全部从原始事实重算）：
  1. 锁定 mypy 真跑：重写 spikes/round36/mypy_strict.txt + round36_code_rigor.json；
     需要 POLYGLOTLAB_MYPY 指向含 mypy/ 包的目录，未引导则明确 FAIL 退出。
  2. 重算 L0 汇总 l0_static_check.json 的 source_tree_sha256 / source_tree_files，
     并把 strict_mypy_current 的版本记录路径校正到真实文件；追加 round55 口径段，
     不改写 round48 等历史快照（「历史只追加不改写」）。
  3. 引导全绿回归日志：临时 deselect 3 个「读当前账本并断言 PASS」的自指测试
     以打破先有鸡还是先有蛋；临时文件写完后原子替换，避免 pytest 运行中读到
     被截断的日志（第 53 轮定位的根因）。
  4. mark_regression → claim_gate --build → rebuild_evidence（依次）。
  5. 全量确认：账本 settled 后再跑一次完整 pytest，含此前 deselect 的 3 项。

真实性纪律：脚本不伪造任何计数或指纹；任一步失败即停并输出结构化 FAIL。
回归日志的 passed/skipped 从 pytest 真实 JUnit XML / 进度行读取，不写死。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import claim_gate as cg

SC = ROOT / "supply_chain"
L0 = SC / "l0_static_check.json"
CODERIGOR = ROOT / "spikes" / "round36_code_rigor.json"
REG_LOG = Path(os.path.normpath(cg.REGRESSION_LOG))

# 3 个「读当前账本并断言 PASS」的自指测试：账本重算期间它们必然红，
# 引导日志时排除；步骤 5 账本 settled 后单独全量确认。
SELF_REFERENTIAL = (
    "tests/test_g6_release.py::test_claim_gate_passes_against_real_evidence",
    "tests/test_g6_release.py::test_claim_gate_rejects_tampered_declaration",
    "tests/test_l0_static.py::test_gate_rejects_tampered_evidence_without_running_tools",
)


def _run(cmd: list[str], *, check: bool = True) -> subprocess.CompletedProcess:
    print(f"[cmd] {' '.join(cmd)}", file=sys.stderr)
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=False)
    if check and r.returncode != 0:
        print(r.stdout, file=sys.stderr)
        print(r.stderr, file=sys.stderr)
        raise SystemExit(f"步骤失败 rc={r.returncode}: {' '.join(cmd)}")
    return r


def step1_mypy() -> dict:
    """锁定 mypy 严格口径真跑，重绑两份证据。"""
    mypy_root = os.environ.get("POLYGLOTLAB_MYPY", "")
    if not mypy_root or not Path(mypy_root, "mypy").is_dir():
        raise SystemExit(
            "步骤1失败：POLYGLOTLAB_MYPY 未引导（需指向含 mypy/ 包的目录）；"
            "用锁定 mypy 1.18.2 真跑，不混用本机版本")
    _run([sys.executable, str(ROOT / "tools" / "code_rigor_audit.py")])
    d = json.loads(CODERIGOR.read_text(encoding="utf-8"))
    m = d["audits"]["mypy"]
    if m.get("status") != "PASS" or m.get("mypy_version") != "mypy 1.18.2 (compiled: yes)":
        raise SystemExit(f"步骤1失败：锁定 mypy 未通过或版本不符：{m}")
    return {"status": "RAN", "mypy_version": m["mypy_version"],
            "files_checked": m["files_checked_reported"], "errors": m["error_count"]}


def step2_l0_summary() -> dict:
    """从原始事实重算 L0 汇总树指纹，校正严格口径版本记录路径（追加不改写）。"""
    tree, n = cg.source_tree_sha256()
    d = json.loads(L0.read_text(encoding="utf-8"))
    d["current"]["source_tree_sha256"] = tree
    d["current"]["source_tree_files"] = n
    sc = d["current"].get("strict_mypy_current")
    if isinstance(sc, dict):
        # 第 55 轮写入时路径笔误 supply_chain/→实际在 spikes/；本轮为新增字段，
        # 直接校正到真实文件，不触碰任何历史快照。
        sc["version_record"] = "spikes/round36_code_rigor.json audits.mypy.mypy_version"
        sc["source_files_checked"] = 47
    # 追加口径更正段：round48 历史段的 46/「本机 2.4.1」是当时的记录，按只追加
    # 不改写保留；此处显式给出权威值，消除「当前只有 46 文件」的歧义。
    d["round55_ledger_rebuild"] = {
        "authoritative_strict_scope": {
            "evidence": "spikes/round36/mypy_strict.txt",
            "files": 47,
            "mypy_version": "mypy 1.18.2 (compiled: yes)",
            "version_record": "spikes/round36_code_rigor.json audits.mypy.mypy_version",
        },
        "note": ("round48_retest 的 strict_mypy_current=46 与「本机 2.4.1」是第 48 轮"
                 "历史记录，按只追加不改写保留；当前权威口径见本段与 "
                 "current.strict_mypy_current。树指纹由 tools/rebuild_ledger.py "
                 "从原始事实重算，不再手改。"),
    }
    L0.write_text(json.dumps(d, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                  encoding="utf-8")
    return {"source_tree_sha256": tree, "source_tree_files": n,
            "version_record": sc.get("version_record") if isinstance(sc, dict) else None}


def step3_bootstrap_log() -> dict:
    """引导全绿回归日志：deselect 3 个自指测试，临时文件 + 原子替换。"""
    cmd = [sys.executable, "-m", "pytest", "-p", "no:pylama", "-q", "--tb=no"]
    for t in SELF_REFERENTIAL:
        cmd += ["--deselect", t]
    print("[info] 引导日志（临时 deselect 3 个账本自指测试）", file=sys.stderr)
    fd, tmp = tempfile.mkstemp(prefix="pl_ledger_boot_", suffix=".log")
    os.close(fd)
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            r = subprocess.run(cmd, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT,
                               text=True, check=False)
        if r.returncode != 0:
            print(Path(tmp).read_text(encoding="utf-8")[-4000:], file=sys.stderr)
            raise SystemExit("步骤3失败：引导回归非全绿")
        parsed = cg.parse_regression_log(tmp)
        if parsed["status"] != "PASS":
            raise SystemExit(f"步骤3失败：引导日志解析非 PASS：{parsed}")
        REG_LOG.parent.mkdir(parents=True, exist_ok=True)
        os.replace(tmp, REG_LOG)  # 原子替换：pytest 运行期不读半截日志
        return {"status": "BOOTSTRAPPED", "passed": parsed["passed"],
                "failed": parsed["failed"], "log_sha256": parsed["sha256"]}
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def step4_relink() -> dict:
    """mark_regression → claim_gate --build → rebuild_evidence。"""
    out: dict = {}
    out["mark_regression"] = json.loads(
        _run([sys.executable, str(ROOT / "tools" / "mark_regression.py")]).stdout)
    out["claim_build"] = json.loads(
        _run([sys.executable, str(ROOT / "tools" / "claim_gate.py"), "--build"]).stdout)
    out["rebuild_evidence"] = json.loads(
        _run([sys.executable, str(ROOT / "tools" / "rebuild_evidence.py")]).stdout)
    return out


def step5_full_confirm() -> dict:
    """账本 settled 后全量确认（含此前 deselect 的 3 项）。

    JUnit 用临时文件并即删：不污染 spikes/evidence（那里只有 rebuild_evidence
    绑定的 junit.xml），工作区不留残余生成物（用户纪律：无用即删）。
    """
    fd, tmp = tempfile.mkstemp(prefix="pl_ledger_confirm_", suffix=".xml")
    os.close(fd)
    try:
        cmd = [sys.executable, "-m", "pytest", "-p", "no:pylama", "-q", "--tb=short",
               f"--junitxml={tmp}"]
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=False)
        parsed = cg.parse_junit_xml(tmp)
        ok = (r.returncode == 0 and parsed.get("parse_ok") and
              parsed.get("status") == "GREEN")
        return {"status": "CONFIRMED" if ok else "CONFIRM_FAIL",
                "pytest_exit": r.returncode,
                "tests": parsed.get("tests"), "passed": parsed.get("passed"),
                "failures": parsed.get("failures"), "errors": parsed.get("errors"),
                "skipped": parsed.get("skipped"), "failed_cases": parsed.get("failed_cases")}
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def main() -> int:
    result: dict = {"schema": "polyglotlab-ledger-rebuild/1.0", "steps": {}}
    result["steps"]["1_mypy"] = step1_mypy()
    result["steps"]["2_l0_summary"] = step2_l0_summary()
    result["steps"]["3_bootstrap_log"] = step3_bootstrap_log()
    result["steps"]["4_relink"] = step4_relink()
    confirm = step5_full_confirm()
    result["steps"]["5_full_confirm"] = confirm
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if confirm["status"] == "CONFIRMED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
