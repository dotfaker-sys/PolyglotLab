"""第 11 轮 G6 分层审计的测试固化。

守住两个硬约束：
  1. 带版本后缀的 `.so.*` 必须纳入原生清单（旧版漏掉 99 个 OR-Tools .libs 库）。
  2. 内嵌第三方组件许可证**仍必须标 UNVERIFIED**——L2/L3 的新证据不许被
     包装成「清单已核验 PASS」。
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SC = os.path.join(ROOT, "supply_chain")


@pytest.fixture(scope="module")
def audit():
    p = os.path.join(SC, "native_component_audit.json")
    if not os.path.isfile(p):
        pytest.skip("native_component_audit.json 未生成（需 tools/native_audit.py）")
    return json.loads(Path(p).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def inventory():
    return json.loads(Path(os.path.join(SC, "native_inventory.json")).read_text(encoding="utf-8"))


# ---------- L1：文件清单覆盖 ----------
def test_versioned_so_libraries_are_included(inventory):
    """回归旧 bug：只认 .so 结尾会漏掉 .libs/ 下全部带版本后缀的库。"""
    paths = [f["path"] for f in inventory["files"]]
    dotlibs = [p for p in paths if "/.libs/" in p]
    assert len(dotlibs) >= 99
    assert any(p.endswith(".so.9") for p in dotlibs)
    assert any(".so.2508.0.0" in p for p in dotlibs)
    assert inventory["coverage"]["dotlibs_versioned_so_included"] is True
    assert inventory["ortools_dotlibs_count"] >= 99
    assert inventory["ortools_dotlibs_bytes"] > 60 * 1024 * 1024


def test_inventory_file_hashes_well_formed(inventory):
    assert inventory["coverage"]["file_level_sha256"] is True
    assert all(len(f["sha256"]) == 64 for f in inventory["files"])
    assert inventory["native_file_count"] == len(inventory["files"])


# ---------- L2 / L3：分层证据 ----------
def test_five_layer_statuses_are_honest(audit):
    expected = {
        "L1_file_inventory": "PASS",
        "L2_dynamic_dependencies": "PASS",
        "L3_embedded_component_hints": "PARTIAL",
        "L4_license_texts": "PARTIAL",
        "L5_static_linked_full_inventory": "UNVERIFIED",
    }
    assert {k: v["status"] for k, v in audit["layers"].items()} == expected


def test_dynamic_needed_covers_coin_or_and_absl(audit):
    needed = audit["layers"]["L2_dynamic_dependencies"]["unique_needed"]
    assert len(needed) >= 100
    assert any(n.startswith("libCbc") for n in needed)
    assert any(n.startswith("libClp") for n in needed)
    assert any(n.startswith("libabsl") for n in needed)
    assert any(n.startswith("libortools") for n in needed)


def test_string_hints_are_labelled_partial_not_inventory(audit):
    l3 = audit["layers"]["L3_embedded_component_hints"]
    assert l3["status"] == "PARTIAL"
    assert "不等于" in l3["note"] and "清单" in l3["note"]
    groups = l3["groups"]
    assert any(k in groups for k in ("SCIP", "Gurobi", "Eigen", "CBC", "CLP"))
    assert "Gurobi/CPLEX/Xpress" in l3["note"] or "商业求解器" in l3["note"]


def test_l4_reports_missing_third_party_notice(audit):
    l4 = audit["layers"]["L4_license_texts"]
    assert l4["third_party_notice_present"] is False
    assert l4["status"] == "PARTIAL"
    assert len(l4["ortools_wheel_license"]) == 1
    assert len(l4["z3_wheel_license"]) == 0  # 实测：Z3 wheel 不带 LICENSE 文件


# ---------- 硬约束：不许把 UNVERIFIED 改写成 PASS ----------
def test_embedded_license_status_stays_unverified(inventory, audit):
    assert inventory["third_party_license_status"] == "UNVERIFIED"
    assert inventory["coverage"]["embedded_third_party_components_inventory"] is False
    assert audit["layers"]["L5_static_linked_full_inventory"]["status"] == "UNVERIFIED"
    assert "UNVERIFIED" in audit["honest_boundary"]


def test_release_md_does_not_claim_embedded_license_pass():
    # RELEASE.md 是 git-ignored 生成物，干净克隆缺失属正常；
    # 但「不得把 UNVERIFIED 写成 PASS」的硬约束由 audit/inventory 测试永远守住。
    p = os.path.join(SC, "RELEASE.md")
    if not os.path.isfile(p):
        pytest.skip("RELEASE_MD_ABSENT_IN_CLEAN_CLONE: 跑 tools/g6_release.py 可重建")
    t = Path(p).read_text(encoding="utf-8")
    assert "原生二进制内嵌第三方组件许可证 | **UNVERIFIED**" in t
    assert "PASS（文件级，含 `.so.*`）" in t
    assert "静态链接组件完整清单" in t


def test_signed_manifest_covers_layered_audit():
    # SHA256SUMS 是 git-ignored 生成物，缺失时跳过制品签名覆盖校验
    p = os.path.join(SC, "SHA256SUMS")
    if not os.path.isfile(p):
        pytest.skip("SHA256SUMS_ABSENT_IN_CLEAN_CLONE: 跑 tools/g6_release.py 可重建")
    sums = Path(p).read_text(encoding="utf-8")
    assert "polyglotlab/supply_chain/native_component_audit.json" in sums


def test_all_audit_records_have_valid_hashes(audit):
    for r in audit["records"] + audit["vendored"]:
        assert len(r["sha256"]) == 64
        assert r["bytes"] > 0
        assert r["component_label"]
    labels = {r["component_label"] for r in audit["records"] + audit["vendored"]}
    assert any("COIN-OR" in x for x in labels)
    assert any("Soufflé" in x for x in labels)
