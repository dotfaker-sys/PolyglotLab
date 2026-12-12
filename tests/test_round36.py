"""第 36 轮：代码严谨度审查 + 开源许可证三层证据台账。

任务要求「严谨的审查、任何地方都要非常严谨、开源项目搜索极其严谨」。
本测试把审查结论固定成可复放断言，防止再次出现「证据没跟上源码」。
"""
from __future__ import annotations

import importlib.util
import json
import sys
from functools import partial
from pathlib import Path

import pytest  # 第48轮:制品缺失skip守卫

ROOT = Path(__file__).resolve().parent.parent
_run = partial(__import__("subprocess").run, check=False)


def _load(name: str, path: Path | None = None):
    p = path or (ROOT / "tools" / f"{name}.py")
    spec = importlib.util.spec_from_file_location(f"pl_r36_{name}", p)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


# ---------- A. mypy 严格口径 ----------
def test_mypy_strict_evidence_is_real_and_zero_errors():
    p = ROOT / "spikes" / "round36" / "mypy_strict.txt"
    assert p.is_file()
    text = p.read_text(encoding="utf-8")
    errors = [l for l in text.splitlines() if ": error:" in l]
    assert errors == [], f"严格口径仍有类型错误: {errors[:5]}"
    assert "Success: no issues found" in text
    # 第 42 轮：审查器改为实际执行，文件数必须等于当前真实源码数，不再写死 41。
    src_count = len([q for q in (ROOT / "src/polyglotlab").rglob("*.py")
                     if "__pycache__" not in str(q)])
    assert f"{src_count} source files" in text


def test_l0_summary_records_the_stale_evidence_incident():
    """旧 24 文件快照必须被登记为已发现并补救，不许假装一直是 0 错误。"""
    d = json.loads((ROOT / "supply_chain" / "l0_static_check.json").read_text(
        encoding="utf-8"))
    assert d["overall_status"] == "GATED_ZERO_FINDINGS"
    r36 = d.get("round36_rigor_audit")
    assert r36, "L0 汇总缺少第 36 轮严谨审查登记"
    assert r36["stale_mypy_evidence_detected"] is True  # 第 36 轮历史事件登记
    assert r36["old_mypy_evidence"]["files"] == 24      # 旧快照保留，不涂改
    src_count = len([q for q in (ROOT / "src/polyglotlab").rglob("*.py")
                     if "__pycache__" not in str(q)])
    assert r36["mypy_strict_files_checked"] == src_count  # 当前实际执行已更新
    assert r36["mypy_strict_errors"] == 0
    assert "true_fix" in json.dumps(r36, ensure_ascii=False)


def test_code_rigor_audit_passes():
    d = json.loads((ROOT / "spikes" / "round36_code_rigor.json").read_text(
        encoding="utf-8"))
    assert d["overall_status"] == "PASS"
    a = d["audits"]
    assert a["mypy"]["error_count"] == 0
    assert a["ast"]["unapproved"] == []
    assert a["ruff"]["gated_findings"] == 0
    # 第 42 轮：证据已实际执行更新，当前不得再 stale；历史登记另在 L0 里核对。
    assert a["contract"]["stale_evidence_detected"] is False
    assert a["contract"]["status"] == "PASS"
    assert a["mypy"]["files_checked_reported"] == a["mypy"]["source_files_in_tree"]
    l0 = json.loads((ROOT / "supply_chain" / "l0_static_check.json").read_text(
        encoding="utf-8"))
    assert l0["round36_rigor_audit"]["stale_mypy_evidence_detected"] is True
    assert a["contract"]["history_note"]
    # 豁免必须逐条带理由，且总数与实测一致
    assert len(a["ast"]["approved_register"]) >= 5
    assert all(x["reason"] for x in a["ast"]["approved_register"])
    # 真修清单不得为空，且不含 type: ignore 之类的绕过
    fixes = a["ruff"]["fixed_this_round"]
    assert len(fixes) >= 6
    assert not any("type: ignore" in f for f in fixes)


def test_fixed_source_code_has_no_type_ignore_for_new_errors():
    """本轮修的 15 个错误必须是真修，不是用 ignore 压掉。"""
    for rel in ("src/polyglotlab/layers/egraph.py",
                "src/polyglotlab/layers/benchmark.py",
                "src/polyglotlab/adapters/clingo_adapter.py",
                "src/polyglotlab/rpc.py"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "# type: ignore" not in text, f"{rel} 不得用 ignore 绕过类型检查"
    eg = (ROOT / "src/polyglotlab/layers/egraph.py").read_text(encoding="utf-8")
    assert "args: tuple[int, ...]" in eg
    assert "self._nodes[l]" in eg  # 实现确实按索引用，标注与实现一致


def test_zip_strict_and_loop_var_fixes_present():
    wh = (ROOT / "src/polyglotlab/layers/warehouse.py").read_text(encoding="utf-8")
    assert wh.count("strict=True") >= 2
    ver = (ROOT / "src/polyglotlab/verifier.py").read_text(encoding="utf-8")
    assert "strict=True" in ver
    for rel in ("src/polyglotlab/experiment.py",
                "src/polyglotlab/worker/artifacts.py", "tools/sbom.py"):
        t = (ROOT / rel).read_text(encoding="utf-8")
        assert "raw_line" in t or "raw_rel" in t


# ---------- B. 开源许可证三层证据台账 ----------
def test_license_evidence_deterministic_and_three_layers():
    if not (ROOT.parent / "PolyglotLab_L5_推导证据").is_dir():
        pytest.skip("L5_ARCHIVE_ABSENT: 仓外许可证归档不在干净克隆；跑 tools/fetch_upstream_licenses.py 可重建")
    p = ROOT / "supply_chain" / "license_evidence.json"
    assert p.is_file()
    before = p.read_bytes()
    mod = _load("license_evidence")
    assert mod.main() == 0
    assert p.read_bytes() == before, "台账必须字节确定（进制品）"
    d = json.loads(p.read_text(encoding="utf-8"))
    L = d["layers"]
    assert L["L1_artifact_metadata"]["count"] == 32
    assert L["L2_archived_text"]["verified"] >= 30
    assert L["L2_archived_text"]["missing"] == 0
    assert L["L3_upstream_web"]["count"] >= 4
    assert len(L["L3_upstream_web"]["change_nodes"]) >= 3


def test_license_evidence_never_makes_spdx_determination():
    if not (ROOT.parent / "PolyglotLab_L5_推导证据").is_dir():
        pytest.skip("L5_ARCHIVE_ABSENT: 仓外许可证归档不在干净克隆；跑 tools/fetch_upstream_licenses.py 可重建")
    """45.2 / B 决策：台账是事实溯源，不是 SPDX 判定。"""
    d = json.loads((ROOT / "supply_chain" / "license_evidence.json").read_text(
        encoding="utf-8"))
    disc = d["discipline"]
    assert disc["spdx_determination"] == "LEFT_BLANK_BY_DESIGN"
    assert disc["l5_status"] == "UNVERIFIED_UNCHANGED"
    assert disc["trust_level"] == "DEMO_SELF_SIGNED_UNCHANGED"
    assert disc["no_inferred_promotion"] is True
    assert disc["no_absence_claim_from_unreadable_source"] is True
    assert disc["no_performance_conclusion"] is True
    text = json.dumps(d, ensure_ascii=False)
    assert "licenseConcluded" not in text
    # 所有归档原文都带真实 sha256
    for r in d["layers"]["L2_archived_text"]["records"]:
        assert r["evidence_level"] == "ARCHIVED_TEXT_VERIFIED"
        assert len(r["sha256"]) == 64 and r["bytes"] > 0


def test_license_evidence_exposes_duckdb_without_local_declaration():
    """联网报告说 MIT，但本地 wheel 只有 classifier —— 如实登记，不升级。"""
    d = json.loads((ROOT / "supply_chain" / "license_evidence.json").read_text(
        encoding="utf-8"))
    rec = d["sbom_consistency"]["duckdb"]
    assert rec["status"] == "NO_LOCAL_DECLARATION"
    assert rec["sbom_source"] == "INFERRED"
    assert "不得升级" in rec["note"]
    assert d["divergences"] == [], "规范化后不应有同义写法造成的假差异"


def test_license_evidence_scip_change_node_is_official():
    d = json.loads((ROOT / "supply_chain" / "license_evidence.json").read_text(
        encoding="utf-8"))
    nodes = d["layers"]["L3_upstream_web"]["change_nodes"]
    scip = next(n for n in nodes if n["component"] == "SCIP")
    assert scip["status"] == "OFFICIAL_DECLARED"
    assert "8.0.3" in scip["node"]
    assert any("scipopt.org" in u for u in scip["urls"])
    assert "download.php" in scip["urls"][0]
    # npm.io 索引页必须明确标为第三方推断，且注明版本不符
    ot = next(n for n in nodes if n["component"] == "@opentui/core-linux-x64")
    assert ot["status"] == "THIRD_PARTY_INFERRED"
    assert "0.9.9" in ot["note"]


def test_open_items_are_honest_and_l5_still_unverified():
    d = json.loads((ROOT / "supply_chain" / "license_evidence.json").read_text(
        encoding="utf-8"))
    assert len(d["open_items"]) >= 5
    assert any("静态链接" in x for x in d["open_items"])
    inv = json.loads((ROOT / "supply_chain" / "l5_input_inventory.json").read_text(
        encoding="utf-8"))
    assert inv["l5_status"] == "UNVERIFIED"


def test_upstream_report_is_archived_in_repo():
    """独立联网溯源报告入库，且报告里的 NOT_CONFIRMED 不被悄悄抹掉。"""
    p = ROOT / "docs" / "第三十六轮_开源依赖溯源核验.md"
    assert p.is_file()
    t = p.read_text(encoding="utf-8")
    assert "NOT_CONFIRMED" in t
    assert "OFFICIAL_DECLARED" in t
    assert "不构成法律意见" in t
    assert "L5" in t


def test_round36_docs_and_coverage_exist():
    assert (ROOT / "docs" / "第三十六轮_严谨审查与开源溯源.md").is_file()
    cov = json.loads((ROOT / "spikes" / "round36_coverage.json").read_text(
        encoding="utf-8"))
    assert cov["mypy_strict_errors"] == 0
    assert cov["code_rigor_status"] == "PASS"
    assert cov["license_evidence_layers"] == 3
    assert cov["spdx_determination"] == "LEFT_BLANK_BY_DESIGN"
    assert "KMS" in json.dumps(cov["remaining_gaps"], ensure_ascii=False)
