#!/usr/bin/env python3
"""第 56 轮 · 一条命令重建全部账本（消除「手改树指纹 + 每轮依赖人工记忆顺序」）。

历史问题（评审清单 7）：源码 .py 改动后，三处旧链账本（l0_static_check 汇总、
regression_marker、acceptance_claim）的 source_tree_sha256 与新链 claims.json 的
declaration_tree_sha256 都要重算；第 53 轮文档把顺序写成 6 步，每轮依赖人工记忆住，
且 L0 汇总树指纹一直是手改。本脚本把这条链固化成一条命令，所有派生值从原始
事实重算，不写死任何数字、版本串或测试名单。

第 56 轮修正（评审「仍然待修清单」第 1 条 + 回归数 244）：
  - 移除写死的 mypy 版本串/文件数：一律从 code_rigor_audit.py 实际执行产出的
    round36_code_rigor.json 读取实际值。
  - 移除写死的自指测试名单：用 pytest marker `ledger_selfref` 由测试自己声明，
    collect-only 动态发现；新增/移除自指测试无需改本脚本。
  - 绑定完整日志而非引导日志（根治 regression_passed=244）：引导日志只用于
    让账本先 self-consistent（deselect 自指测试打破鸡生蛋）；账本 settle 后再跑
    一次完整 pytest，把**完整日志**原子写回 REG_LOG，重新 mark_regression +
    claim_gate --build + rebuild_evidence，使最终账本绑定完整日志的权威计数。

顺序（全部从原始事实重算）：
  1. 锁定 mypy 实际执行 → 重写 mypy_strict.txt + round36_code_rigor.json；
     读回实际版本/文件数，不写死。
  2. 重算 L0 汇总树指纹与严格口径字段（从步骤 1 读回的值填充）。
  3. 引导日志：deselect 动态发现的自指测试 → 临时文件 + 原子替换 REG_LOG。
  4. mark_regression → claim_gate --build → rebuild_evidence（引导口径，让账本 settle）。
  5. 完整日志：账本 settle 后跑完整 pytest（含自指测试）→ 原子写回 REG_LOG →
     再次 mark_regression → claim_gate --build → rebuild_evidence（最终权威口径）。
  6. 全量确认：再跑一次完整 pytest，核对全绿 + 计数与账本一致。

真实性纪律：脚本不伪造任何计数或指纹；任一步失败即停并输出结构化 FAIL。
本脚本自身是 .py，属于源码树指纹口径；改动后重跑一次即可让账本追上。
"""
from __future__ import annotations

import hashlib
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


def _run(cmd: list[str], *, check: bool = True) -> subprocess.CompletedProcess:
    print(f"[cmd] {' '.join(cmd)}", file=sys.stderr)
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=False)
    if check and r.returncode != 0:
        print(r.stdout, file=sys.stderr)
        print(r.stderr, file=sys.stderr)
        raise SystemExit(f"步骤失败 rc={r.returncode}: {' '.join(cmd)}")
    return r


def _discover_selfref() -> list[str]:
    """从 pytest marker 动态发现自指测试 node id（不写死名单）。"""
    r = _run([sys.executable, "-m", "pytest", "--collect-only", "-m",
              "ledger_selfref", "-p", "no:pylama"], check=False)
    if r.returncode != 0:
        raise SystemExit(f"自指测试发现失败：{r.stdout[-2000:]}")
    nodes = [ln.strip() for ln in r.stdout.splitlines()
             if "::" in ln and ln.strip().startswith("tests/")]
    if not nodes:
        raise SystemExit("自指测试发现为空：marker `ledger_selfref` 未标记任何测试")
    return nodes


def step1_mypy() -> dict:
    """锁定 mypy 严格口径实际执行，重绑两份证据；版本/文件数从产物读回。"""
    mypy_root = os.environ.get("POLYGLOTLAB_MYPY", "")
    if not mypy_root or not Path(mypy_root, "mypy").is_dir():
        raise SystemExit(
            "步骤1失败：POLYGLOTLAB_MYPY 未引导（需指向含 mypy/ 包的目录）；"
            "用锁定 mypy 1.18.2 实际执行，不混用本机版本")
    _run([sys.executable, str(ROOT / "tools" / "code_rigor_audit.py")])
    d = json.loads(CODERIGOR.read_text(encoding="utf-8"))
    m = d["audits"]["mypy"]
    if m.get("status") != "PASS" or not m.get("mypy_version", "").startswith("mypy 1.18.2"):
        raise SystemExit(f"步骤1失败：锁定 mypy 未通过或版本不符：{m}")
    return {"status": "RAN", "mypy_version": m["mypy_version"],
            "files_checked": m["files_checked_reported"], "errors": m["error_count"]}


def step2_l0_summary(mypy: dict) -> dict:
    """从原始事实重算 L0 汇总树指纹与严格口径字段（值来自步骤 1，不写死）。"""
    tree, n = cg.source_tree_sha256()
    d = json.loads(L0.read_text(encoding="utf-8"))
    d["current"]["source_tree_sha256"] = tree
    d["current"]["source_tree_files"] = n
    version = mypy["mypy_version"]
    files = mypy["files_checked"]
    sc = d["current"].get("strict_mypy_current")
    if isinstance(sc, dict):
        sc["version_record"] = "spikes/round36_code_rigor.json audits.mypy.mypy_version"
        sc["source_files_checked"] = files
        # 去掉过期的「第 N 轮重绑」轮次标注（第 54 轮写下、第 55 轮又重跑过），
        # 改为中性表述，避免每轮重建后标注与实际执行轮次不符。
        sc["generated_by"] = ("tools/code_rigor_audit.py 在锁定版本环境实际执行"
                              "（轮次无关；版本/文件数见本字段与权威口径段）")
    # 第 57 轮：round36_rigor_audit 的「当前实际执行文件数/证据哈希」也随实际执行重绑，
    # 否则源码树新增文件后 test_round36 的「当前实际执行已更新」断言会拿旧值失败。
    r36 = d.get("round36_rigor_audit")
    if isinstance(r36, dict):
        r36["mypy_strict_files_checked"] = files
        ev = ROOT / "spikes" / "round36" / "mypy_strict.txt"
        if ev.is_file():
            r36["mypy_strict_evidence_sha256"] = hashlib.sha256(
                ev.read_bytes()).hexdigest()
    # 追加口径更正段：round48 历史段的 46/「本机 2.4.1」按只追加不改写保留；
    # 权威值从本次实际执行读回，不写死数字或版本串。
    d["round55_ledger_rebuild"] = {
        "authoritative_strict_scope": {
            "evidence": "spikes/round36/mypy_strict.txt",
            "files": files,
            "mypy_version": version,
            "version_record": "spikes/round36_code_rigor.json audits.mypy.mypy_version",
        },
        "note": ("round48_retest 的 strict_mypy_current=46 与「本机 2.4.1」是第 48 轮"
                 "历史记录，按只追加不改写保留；当前权威口径见本段与 "
                 "current.strict_mypy_current，其文件数/版本由 tools/rebuild_ledger.py "
                 "从 code_rigor_audit.py 实际执行产物读回，不写死。树指纹由本脚本从原始"
                 "事实重算，不再手改。"),
    }
    L0.write_text(json.dumps(d, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                  encoding="utf-8")
    return {"source_tree_sha256": tree, "source_tree_files": n,
            "strict_files": files, "strict_mypy_version": version}


def _run_pytest_to_log(log_path: Path, *, deselect: list[str] | None = None) -> dict:
    """跑 pytest 并把原始输出写到 log_path（临时文件 + 原子替换）。"""
    cmd = [sys.executable, "-m", "pytest", "-p", "no:pylama", "-q", "--tb=no"]
    for t in (deselect or []):
        cmd += ["--deselect", t]
    # 临时文件必须与目标日志同盘，否则 os.replace 会因跨设备（/tmp 常为 tmpfs）报 EXDEV
    log_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".pl_ledger_", suffix=".log",
                               dir=str(log_path.parent))
    os.close(fd)
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            r = subprocess.run(cmd, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT,
                               text=True, check=False)
        if r.returncode != 0:
            print(Path(tmp).read_text(encoding="utf-8")[-4000:], file=sys.stderr)
            raise SystemExit("pytest 非全绿")
        parsed = cg.parse_regression_log(tmp)
        if parsed["status"] != "PASS":
            raise SystemExit(f"日志解析非 PASS：{parsed}")
        log_path.parent.mkdir(parents=True, exist_ok=True)
        os.replace(tmp, log_path)  # 原子替换：pytest 运行期不读半截日志
        return parsed
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def step3_bootstrap_log(selfref: list[str]) -> dict:
    """引导日志：deselect 自指测试，让账本先 self-consistent。"""
    print("[info] 引导日志（deselect 动态发现的自指测试）", file=sys.stderr)
    p = _run_pytest_to_log(REG_LOG, deselect=selfref)
    return {"status": "BOOTSTRAPPED", "deselected": selfref,
            "passed": p["passed"], "skipped": p["skipped"],
            "note": "引导口径（少自指测试），仅用于打破鸡生蛋，非最终绑定"}


def step4_relink_bootstrap() -> dict:
    """引导口径下先让账本 settle。"""
    out: dict = {}
    out["mark_regression"] = json.loads(
        _run([sys.executable, str(ROOT / "tools" / "mark_regression.py")]).stdout)
    out["claim_build"] = json.loads(
        _run([sys.executable, str(ROOT / "tools" / "claim_gate.py"), "--build"]).stdout)
    out["rebuild_evidence"] = json.loads(
        _run([sys.executable, str(ROOT / "tools" / "rebuild_evidence.py")]).stdout)
    return out


def step5_bind_full_log() -> dict:
    """账本 settle 后跑完整 pytest，把完整日志写回 REG_LOG 并重新绑定账本。

    根治 regression_passed=244：最终账本绑定的是完整日志（含自指测试），
    parse_regression_log 逐字符计数得到与 JUnit 一致的权威 passed/skipped。
    """
    print("[info] 完整日志（含自指测试）→ 最终绑定", file=sys.stderr)
    parsed = _run_pytest_to_log(REG_LOG)  # 无 deselect
    out: dict = {"full_log": {"passed": parsed["passed"], "skipped": parsed["skipped"],
                              "failed": parsed["failed"], "errors": parsed["errors"]}}
    out["mark_regression"] = json.loads(
        _run([sys.executable, str(ROOT / "tools" / "mark_regression.py")]).stdout)
    out["claim_build"] = json.loads(
        _run([sys.executable, str(ROOT / "tools" / "claim_gate.py"), "--build"]).stdout)
    out["rebuild_evidence"] = json.loads(
        _run([sys.executable, str(ROOT / "tools" / "rebuild_evidence.py")]).stdout)
    return out


def step6_full_confirm() -> dict:
    """账本 settled 后再次全量确认（含全部测试），核对计数与 JUnit 一致。"""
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


def step7_vcs_binding() -> dict:
    """第 58 轮：把账本现场绑定到 git 提交（见 tools/vcs_binding.py 的限制与边界）。

    放在最后一步：此时源码树已全绿确认，戳与本次重建终态一致。
    git 不可用（解包分发树）时如实 NO_GIT，不阻断重建也不伪造。
    """
    r = _run([sys.executable, str(ROOT / "tools" / "vcs_binding.py")])
    out = (r.stdout or "").strip()
    try:
        d = json.loads(out.splitlines()[-1]) if out else {}
    except json.JSONDecodeError:
        return {"status": "STAMP_OUTPUT_UNPARSED", "raw": out[:300]}
    if d.get("status") != "STAMPED":
        return {"status": d.get("status", "NO_GIT"), "note": d.get("note")}
    stamp = json.loads((ROOT / "supply_chain" / "vcs_binding.json").read_text(
        encoding="utf-8"))
    return {"status": "STAMPED", "commit": stamp.get("commit"),
            "dirty": stamp.get("dirty"),
            "dirty_paths_count": stamp.get("dirty_paths_count"),
            "source_tree_sha256": stamp.get("source_tree_sha256")}


def main() -> int:
    result: dict = {"schema": "polyglotlab-ledger-rebuild/1.1", "steps": {}}
    mypy = step1_mypy()
    result["steps"]["1_mypy"] = mypy
    result["steps"]["2_l0_summary"] = step2_l0_summary(mypy)
    selfref = _discover_selfref()
    result["steps"]["selfref_discovered"] = selfref
    result["steps"]["3_bootstrap_log"] = step3_bootstrap_log(selfref)
    result["steps"]["4_relink_bootstrap"] = step4_relink_bootstrap()
    result["steps"]["5_bind_full_log"] = step5_bind_full_log()
    confirm = step6_full_confirm()
    result["steps"]["6_full_confirm"] = confirm
    result["steps"]["7_vcs_binding"] = step7_vcs_binding()
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if confirm["status"] == "CONFIRMED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
