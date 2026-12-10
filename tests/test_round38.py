"""第 38 轮：主项目协议 AGPL-3.0 的落地边界测试。

用户原话「协议使用AGPL-3.0」。本轮固定四件事：
  1) SPDX 标识符按官方规则解析为 AGPL-3.0-only（旧 AGPL-3.0 已弃用）
  2) LICENSE 全文有来源、有哈希、与 GNU 官方 §13 逐字交叉验证
  3) 只适用于自研代码，第三方组件许可一个都不许被改
  4) 不出具法律意见 / 兼容性结论，内部研究定位不变
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _j(rel: str) -> dict:
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def test_license_text_matches_declared_hash_and_official_version():
    d = _j("supply_chain/primary_license.json")
    raw = (ROOT / "LICENSE").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == d["license_text"]["sha256"]
    assert len(raw) == d["license_text"]["bytes"] == 34020
    text = raw.decode("utf-8")
    assert "GNU AFFERO GENERAL PUBLIC LICENSE" in text
    assert "Version 3, 19 November 2007" in text
    assert "13. Remote Network Interaction" in text
    assert d["license_text"]["source_url"].startswith(
        "https://raw.githubusercontent.com/spdx/license-list-data/")


def test_section13_cross_checked_against_gnu_official():
    d = _j("supply_chain/primary_license.json")
    checks = d["license_text"]["cross_check_result"]
    assert all(checks.values()), checks
    assert checks["section_13_matches_gnu_official"] is True
    assert d["license_text"]["cross_check_url"] == \
        "https://www.gnu.org/licenses/agpl-3.0.html"


def test_spdx_identifier_resolution_is_documented():
    d = _j("supply_chain/primary_license.json")
    assert d["user_input"] == "AGPL-3.0"
    assert d["spdx_expression"] == "AGPL-3.0-only"
    r = d["identifier_resolution"]
    assert "AGPL-3.0-or-later" in r["not_selected"]
    assert "弃用" in r["rule"]
    assert any("spdx.org/licenses/AGPL-3.0" in x for x in r["sources"])
    assert any("identify-licenses-clearly" in x for x in r["sources"])
    assert "switch" in r


def test_scope_does_not_relicense_third_party():
    d = _j("supply_chain/primary_license.json")
    s = d["scope"]
    assert any("src/" in x for x in s["applies_to"])
    joined = " ".join(s["does_not_apply_to"])
    assert "32 个锁定 Python 第三方组件" in joined
    assert "third_party/" in joined
    assert "二进制" in joined
    assert "不重新许可" in s["no_relicensing"]


def test_no_legal_or_compatibility_opinion():
    d = _j("supply_chain/primary_license.json")
    assert d["legal_opinion"] == "NOT_RENDERED"
    assert d["compatibility_assessment"] == "NOT_RENDERED"
    assert d["distribution"] == "INTERNAL_RESEARCH_NO_EXTERNAL_DISTRIBUTION"
    assert "§13" in d["section_13_notice"]
    assert any("兼容性判定" in x for x in d["not_claimed"])
    assert any("已履行" in x for x in d["not_claimed"])


def test_cyclonedx_primary_component_carries_spdx():
    c = _j("supply_chain/cyclonedx.json")
    lic = c["metadata"]["component"]["licenses"]
    assert lic[0]["license"]["id"] == "AGPL-3.0-only"


def test_third_party_spdx_values_are_untouched():
    c = _j("supply_chain/cyclonedx.json")
    ids = [x["license"]["id"] for comp in c["components"]
           for x in comp.get("licenses", [])]
    assert ids, "第三方组件许可列表不应为空"
    assert "AGPL-3.0-only" not in ids
    ev = _j("supply_chain/license_evidence.json")
    body = json.dumps(ev["layers"]["L1_artifact_metadata"], ensure_ascii=False)
    assert "AGPL-3.0-only" not in body


def test_primary_license_tool_is_deterministic():
    import subprocess
    import sys
    p = ROOT / "supply_chain" / "primary_license.json"
    before = p.read_bytes()
    r = subprocess.run([sys.executable, "tools/primary_license.py"],
                       cwd=ROOT, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stdout + r.stderr
    assert p.read_bytes() == before


def test_g6_release_enforces_primary_license():
    t = (ROOT / "tools" / "g6_release.py").read_text(encoding="utf-8")
    assert "primary_license.json" in t
    assert "AGPL-3.0-only" in t
    assert "section_13_matches_gnu_official" in t
    assert "NOT_RENDERED" in t
    assert "CycloneDX 主组件未正确标注" in t


def test_claim_gate_guards_round38_fields():
    t = (ROOT / "tools" / "claim_gate.py").read_text(encoding="utf-8")
    for token in ("r38_primary_spdx", "r38_license_sha256",
                  "r38_legal_opinion", "r38_section13_verified",
                  "AGPL-3.0-only", "INTERNAL_RESEARCH_NO_EXTERNAL_DISTRIBUTION"):
        assert token in t, token


def test_round38_docs_and_coverage():
    assert (ROOT / "docs" / "第三十八轮_主项目协议AGPL-3.0.md").is_file()
    assert "AGPL-3.0-only" in (ROOT / "README.md").read_text(encoding="utf-8")
    c = _j("spikes/round38_coverage.json")
    assert c["spdx_expression"] == "AGPL-3.0-only"
    assert c["legal_opinion"] == "NOT_RENDERED"
    assert c["third_party_licenses_unchanged"] is True
    assert len(c["external_sources"]) >= 3
