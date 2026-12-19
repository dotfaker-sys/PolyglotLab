"""第 16/17 轮 · L0 静态检查回归。

守住两条线：
  A. 第 16 轮历史基线（ruff 213 / mypy 27 / fixed=0 / 5 份原始证据 / mypy 2.4.1 崩溃）
     原样保留，不改写历史结论；
  B. 第 17 轮整改结果（ruff 0 / mypy 0 / 离线证据门禁接入）自洽，
     不许把 52 项 EXE002 环境伪告警或 26 行 noqa 包装成"全部修复"（第 18/19/20 轮共新增 5 个 .py，口径 47→49→51→52）。
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import zipfile
from itertools import pairwise
from pathlib import Path

import pytest  # 第48轮:制品缺失skip守卫

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUMMARY = os.path.join(ROOT, "supply_chain", "l0_static_check.json")
RAW_DIR = os.path.join(ROOT, "spikes", "l0")


def _d():
    return json.loads(Path(SUMMARY).read_text(encoding="utf-8"))


def _t(rel):
    return Path(ROOT, rel).read_text(encoding="utf-8")


# ---------- A. 历史基线不改写 ----------
def test_schema_and_gate_status():
    d = _d()
    assert d["schema"] == "polyglotlab-l0-static-check/2.0"
    assert d["overall_status"] == "GATED_ZERO_FINDINGS"
    assert "baseline_round16" in d and "remediation_round17" in d
    assert "evidence_sync_fix" in d
    assert d["baseline_round16"]["status"] == "BASELINE_ONLY_NOT_GATED"
    assert d["remediation_round17"]["status"] == "COMPLETE"


def test_round16_baseline_counts_preserved():
    b = _d()["baseline_round16"]
    assert b["ruff"]["version"] == "0.17.6"
    assert b["ruff"]["findings"] == 213
    assert b["ruff"]["enabled_rules"] == 408
    assert b["ruff"]["fixed"] == 0
    assert dict(b["ruff"]["by_rule_top"])["SIM115"] == 56
    assert dict(b["ruff"]["by_rule_top"])["EXE002"] == 46
    assert b["mypy"]["version"] == "1.18.2"
    assert b["mypy"]["errors"] == 27
    assert b["mypy"]["files_with_errors"] == 10
    assert b["mypy"]["source_files_checked"] == 23
    assert b["mypy"]["fixed"] == 0
    assert len(b["raw_evidence"]) == 5


def test_round16_raw_evidence_hashes_match():
    for name, rec in _d()["baseline_round16"]["raw_evidence"].items():
        p = os.path.join(RAW_DIR, name)
        assert os.path.isfile(p), f"缺原始证据 {name}"
        b = Path(p).read_bytes()
        assert len(b) == rec["bytes"]
        assert hashlib.sha256(b).hexdigest() == rec["sha256"]


def test_round16_ruff_raw_json_line_count():
    raw = json.loads(Path(RAW_DIR, "ruff_0.17.6.json").read_text(encoding="utf-8"))
    assert len(raw) == _d()["baseline_round16"]["ruff"]["findings"]
    assert all("code" in x and "filename" in x for x in raw)


def test_mypy_241_crash_and_workaround_are_honest():
    m = _d()["baseline_round16"]["mypy_2_4_1"]
    assert m["version"].startswith("2.4.1")
    assert m["status"] == "PASS_WITH_CACHE_DIR_WORKAROUND"
    assert "sqlite3" in m["crash_reason"] and "disk I/O error" in m["crash_reason"]
    assert "JSONL_FALLBACK" in m["note"]
    assert any("--no-incremental" in x for x in m["workarounds_tried"])
    assert m["cache_dir_overlay2_errors"] == 26
    assert m["cache_dir_overlay2_errors"] != _d()["baseline_round16"]["mypy"]["errors"]


def test_mypy_raw_outputs_are_present_and_not_faked():
    m118 = _t("spikes/l0/mypy_1.18.2.txt")
    mcd = _t("spikes/l0/mypy_2.4.1_cachedir_overlay2.txt")
    crash = _t("spikes/l0/mypy_2.4.1_crash.txt")
    assert "Found 27 errors in 10 files (checked 23 source files)" in m118
    assert "Found 26 errors in 10 files (checked 23 source files)" in mcd
    assert "INTERNAL ERROR" in crash
    assert "INTERNAL ERROR" in _t("spikes/l0/mypy_2.4.1_noincremental.txt")


# ---------- B. 第 17 轮整改与门禁 ----------
def test_current_findings_are_zero_and_evidence_hashes_match():
    c = _d()["current"]
    assert c["ruff"]["findings"] == 0 and c["ruff"]["exit_code"] == 0
    assert c["ruff"]["enabled_rules"] == 408
    assert c["mypy_1_18_2"]["errors"] == 0 and c["mypy_1_18_2"]["exit_code"] == 0
    # mypy_1.18.2_final.txt 是第 18 轮弱口径历史快照（24 文件），按「历史只追加
    # 不改写」保持原值；当前真实源码覆盖数由严格口径证据（round36/mypy_strict.txt）
    # 承担，见 test_claim_has_strict_mypy_fields_aligned_with_real_source_tree。
    assert c["mypy_1_18_2"]["source_files_checked"] == 24
    for key in ("ruff", "mypy_1_18_2"):
        rel = c[key]["evidence"]
        b = Path(ROOT, rel).read_bytes()
        assert len(b) == c[key]["evidence_bytes"]
        assert hashlib.sha256(b).hexdigest() == c[key]["evidence_sha256"]
    assert json.loads(Path(ROOT, c["ruff"]["evidence"]).read_text(encoding="utf-8")) == []
    assert "Success: no issues found in 24 source files" in \
        _t(c["mypy_1_18_2"]["evidence"])


def test_batches_are_monotonically_decreasing_and_honest():
    bs = _d()["remediation_round17"]["batches"]
    assert len(bs) == 4
    nums = [(b["before_excluding_EXE002"], b["after_excluding_EXE002"]) for b in bs]
    assert nums[0][0] == 169 and nums[-1][1] == 0
    for (before, after), (next_before, _) in pairwise(nums):
        assert after == next_before, "批次计数必须连续可复核"
        assert after < before
    assert all(b["semantic_change"] is False for b in bs)
    r = _d()["remediation_round17"]["reproduced_baseline"]
    assert r["ruff_findings_including_EXE002"] == 216
    assert r["ruff_findings_excluding_EXE002"] == 169
    assert r["mypy_errors"] == 27
    note = _d()["remediation_round17"]["starting_point_note"]
    assert "216" in note and "213" in note and "不假装与历史数字完全一致" in note


def test_suppression_and_mypy_fixes_are_documented():
    r = _d()["remediation_round17"]
    s = r["suppression_accounting"]
    assert s["noqa_lines_added"] == 26
    assert set(s["codes"]) == {"BLE001", "S110", "S112"}
    assert "文档化抑制" in s["honest_note"]
    m = r["mypy_fixes"]
    assert m["before"] == 27 and m["after"] == 0
    assert m["semantic_change"] is False
    assert len(m["categories"]) >= 6


def test_exe002_is_environment_finding_not_fixed_code():
    e = _d()["exe002_environment_finding"]
    a = json.loads(Path(ROOT, e["evidence"]).read_text(encoding="utf-8"))
    assert e["count"] == 52 and a["files_flagged"] == 52
    assert a["distinct_permission_modes"] == ["0o777"]
    assert a["all_have_exec_bit"] is True
    assert e["enabled_rules_unchanged"] == 408
    assert "规则集" in e["decision"] and "--ignore EXE002" in e["decision"]
    assert "EXE001" in e["round16_report_correction"]
    d = _d()
    full = d["current"]["ruff_full_including_EXE002"]
    assert hashlib.sha256(
        Path(ROOT, full["evidence"]).read_bytes()).hexdigest() == full["evidence_sha256"]
    # 第 48 轮：EXE002 是文件系统权限的环境发现，不是代码属性。
    # virtiofs 0o777 环境：完整口径数量恒等于「.py 总数 − 带 shebang 数」；
    # 正常权限环境（如第 48 轮重测的 /workspace）：EXE002 不复现 → findings=0。
    # 两种环境都必须诚实登记，登记值与证据文件一致。
    round48 = d.get("round48_retest")
    if round48 and full["findings"] == 0:
        # 正常权限环境：EXE002 未复现，证据应为空列表
        assert json.loads(
            Path(ROOT, full["evidence"]).read_text(encoding="utf-8")) == []
        assert "EXE002 未复现" in full.get("environment_note", "") or \
               "EXE002" in json.dumps(full, ensure_ascii=False)
        return
    # virtiofs 环境（历史口径）：完整口径 = .py 总数 − 带 shebang 的 .py 数
    n_py = d["current"]["source_tree_files"]
    py_files = [q for sub in ("src", "tools", "tests", "spikes")
                for q in Path(ROOT, sub).rglob("*.py")
                if "__pycache__" not in str(q)]
    with_shebang = sum(1 for q in py_files
                       if q.read_bytes().startswith(b"#!"))
    expected = n_py - with_shebang
    assert len(py_files) == n_py
    assert full["findings"] == expected and full["codes"] == {"EXE002": expected}


def test_gate_is_offline_and_enforced_in_g6_release():
    d = _d()
    assert "离线证据" in d["gate_definition"]
    assert "不现场调用" in d["gate_definition"]
    src = _t("tools/g6_release.py")
    assert "def check_l0_gate()" in src
    assert "l0_gate = check_l0_gate()" in src
    assert "拒绝生成制品" in src
    assert "spikes/l0/ruff_0.17.6_final.json" in src
    assert "spikes/l0/mypy_1.18.2_final.txt" in src
    assert "source_tree_sha256" in src and "源码树" in src
    assert "source_tree_sha256" in _d()["current"]


@pytest.mark.ledger_selfref
def test_gate_rejects_tampered_evidence_without_running_tools():
    """把门禁函数导入后，用临时证据文件验证哈希不符会被拒（不改动真实证据）。"""
    import shutil
    import sys
    import tempfile

    sys.path.insert(0, os.path.join(ROOT, "tools"))
    sys.path.insert(0, os.path.join(ROOT, "src"))
    import g6_release

    tmp = tempfile.mkdtemp(prefix="pl_l0_gate_")
    try:
        real = g6_release.SC
        g6_release.SC = tmp
        shutil.copy(os.path.join(SUMMARY), os.path.join(tmp, "l0_static_check.json"))
        d = json.loads(Path(tmp, "l0_static_check.json").read_text(encoding="utf-8"))
        d["current"]["ruff"]["evidence_sha256"] = "0" * 64
        Path(tmp, "l0_static_check.json").write_text(json.dumps(d), encoding="utf-8")
        try:
            g6_release.check_l0_gate()
        except ValueError as exc:
            assert "哈希不符" in str(exc)
        else:
            raise AssertionError("篡改证据哈希后门禁必须拒绝")
        # 恢复正确哈希应通过（证据文件从 ROOT 读，与 SC 无关）
        d["current"]["ruff"]["evidence_sha256"] = \
            _d()["current"]["ruff"]["evidence_sha256"]
        Path(tmp, "l0_static_check.json").write_text(json.dumps(d), encoding="utf-8")
        assert g6_release.check_l0_gate()["status"] == "PASS"
        # 源码树指纹被篡改（模拟「证据落盘后又改了源码」）也必须拒绝
        d["current"]["source_tree_sha256"] = "0" * 64
        Path(tmp, "l0_static_check.json").write_text(json.dumps(d), encoding="utf-8")
        try:
            g6_release.check_l0_gate()
        except ValueError as exc:
            assert "源码树" in str(exc)
        else:
            raise AssertionError("源码树与证据不一致时门禁必须拒绝")
    finally:
        g6_release.SC = real
        shutil.rmtree(tmp, ignore_errors=True)


def test_no_host_absolute_paths_in_summary():
    t = _t("supply_chain/l0_static_check.json")
    for bad in ("/tmp/pl_deps", "/tmp/pl_devtools", "/tmp/pl_mypy118",
                "/tmp/pl_mypy_cache", "<workspace>/PolyglotLab",
                "/opt/yb/runtimes"):
        assert bad not in t, f"泄漏本机路径 {bad}"
    assert _d()["paths_removed_for_reproducibility"] is True


def test_docs_and_release_reflect_gate_without_overclaiming():
    # RELEASE.md 是 git-ignored 生成物：存在时校验其门禁状态措辞（语义断言），
    # 干净克隆里缺失属正常，只跳过这一段，不跳过 tracked 的源码级文档断言。
    rel_md = os.path.join(ROOT, "supply_chain", "RELEASE.md")
    if os.path.isfile(rel_md):
        rel = _t("supply_chain/RELEASE.md")
        assert "L0 静态检查" in rel
        # 状态行必须是门禁已接入；第 16 轮历史段落里出现旧状态词是允许的
        assert "| L0 静态检查（Ruff / mypy） | **GATED_ZERO_FINDINGS**" in rel
        assert "L0 静态检查 | PASS" not in rel
        assert "EXE002" in rel and "文档化抑制" in rel
    flow = _t("docs/施工流程.md")
    assert "第 17 轮" in flow
    assert _t("docs/第十七轮_L0整改与门禁接入.md")


def test_release_zip_not_polluted_by_l0_caches():
    # 源码级断言永远跑：排除规则必须在 g6_release.py 里
    src = _t("tools/g6_release.py")
    assert '".mypy_cache"' in src and '".ruff_cache"' in src
    assert '"supply_chain/l0_static_check.json"' in src
    assert "spikes/l0/ruff_0.17.6_final.json" in src
    # 第 21 轮：临时运行结果目录按前缀排除，38 个含本机绝对路径的
    # demo_runs_4 文件曾混入制品；固定名字挡不住后续编号
    assert "EXCLUDE_DIR_PREFIXES" in src and "_dir_excluded" in src
    # release.zip 是 git-ignored 生成物，干净克隆缺失时只跳过制品内容校验
    zpath = os.path.join(os.path.dirname(ROOT), "PolyglotLab_release.zip")
    if not os.path.isfile(zpath):
        pytest.skip("RELEASE_ZIP_ABSENT_IN_CLEAN_CLONE: 跑 tools/g6_release.py 可重建")
    names = zipfile.ZipFile(zpath).namelist()
    assert not [x for x in names if "/.mypy_cache/" in x or "/.ruff_cache/" in x]
    assert not [x for x in names if "/demo_runs" in x]
    assert len(names) == len(set(names)), "制品包含重名成员"
    prefix = "polyglotlab/"
    assert all(x.startswith(prefix) for x in names), "制品包含未封装的根级成员"
    tracked = {
        item.decode("utf-8")
        for item in subprocess.check_output(
            ["git", "ls-tree", "-r", "-z", "--name-only", "HEAD"],
            cwd=ROOT,
        ).split(b"\0")
        if item
    }
    untracked_members = sorted(x[len(prefix):] for x in names
                               if x[len(prefix):] not in tracked)
    assert not untracked_members, f"制品混入未跟踪文件：{untracked_members[:10]}"


def test_repo_metadata_and_signing_key_never_enter_release():
    """第 21 轮：建 git 仓库后守住三条边界。"""
    # 1. 仓库元数据不进制品（EXCLUDE_DIRS 已有 .git，隐藏文件补在 EXCLUDE_FILES）
    src = _t("tools/g6_release.py")
    assert '".git"' in src
    for name in (".gitignore", ".gitattributes", ".gitmodules"):
        assert f'"{name}"' in src, f"{name} 必须排除出发布制品"
    gi = _t(".gitignore")
    assert "demo_signing_key.pem" in gi
    assert "demo_signing_key.pem" in src
    # 3. virtiofs 0o777 的应对写进忽略规则说明，避免后人误开 filemode
    assert "core.filemode" in gi

    # release.zip 是 git-ignored 生成物；源码/.gitignore 排除规则已校验，
    # 制品成员级断言仅在制品存在时运行（干净克隆正常缺失）。
    zpath = os.path.join(os.path.dirname(ROOT), "PolyglotLab_release.zip")
    if not os.path.isfile(zpath):
        pytest.skip("RELEASE_ZIP_ABSENT_IN_CLEAN_CLONE: 跑 tools/g6_release.py 可重建")
    names = zipfile.ZipFile(zpath).namelist()
    assert not [x for x in names if "/.git/" in x or x.endswith("/.gitignore")]
    assert not [x for x in names if "demo_signing_key" in x]
