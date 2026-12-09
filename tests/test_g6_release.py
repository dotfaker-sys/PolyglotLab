from pathlib import Path

"""G6 发布门禁验收（45.2）：标准 SBOM、全闭包哈希、确定性制品、签名与限制与边界。

前置：python tools/sbom.py && python tools/g6_release.py
"""
import base64
import json
import os

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SC = os.path.join(ROOT, "supply_chain")
WORKSPACE = os.path.dirname(ROOT)

pytestmark = pytest.mark.skipif(
    not os.path.isfile(os.path.join(SC, "cyclonedx.json")),
    reason="先运行 python tools/g6_release.py 生成发布门禁产物")


def test_cyclonedx_standard_format():
    d = json.loads(Path(os.path.join(SC, "cyclonedx.json")).read_text(encoding="utf-8"))
    assert d["bomFormat"] == "CycloneDX"
    assert d["specVersion"] == "1.6"
    assert d["serialNumber"].startswith("urn:uuid:")
    assert d["metadata"]["component"]["name"] == "PolyglotLab"
    assert len(d["components"]) >= 18
    ortools = next(c for c in d["components"] if c["name"] == "ortools")
    assert ortools["version"] == "9.15.6755"
    assert ortools["purl"] == "pkg:pypi/ortools@9.15.6755"
    assert ortools["licenses"][0]["license"]["id"] == "Apache-2.0"
    props = {p["name"]: p["value"] for p in ortools["properties"]}
    assert props["polyglotlab:spdx_status"] == "INFERRED"
    assert any(f["hashes"][0]["alg"] == "SHA-256" for f in d["formulation"])


def test_cyclonedx_serial_is_deterministic():
    import sys
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import importlib
    g6 = importlib.import_module("g6_release")
    sbom = json.loads(Path(os.path.join(SC, "sbom.json")).read_text(encoding="utf-8"))
    a = g6.build_cyclonedx(sbom)["serialNumber"]
    b = g6.build_cyclonedx(sbom)["serialNumber"]
    assert a == b  # 不用随机 uuid，否则制品不可复现


def test_wheel_hashes_cover_full_metadata_closure():
    d = json.loads(Path(os.path.join(SC, "wheel_hashes.json")).read_text(encoding="utf-8"))
    assert d["coverage"]["components"] == len(d["records"]) >= 18
    assert d["coverage"]["verified"] >= 4
    for r in d["records"]:
        assert r["status"] in ("VERIFIED", "UNVERIFIED")
        if r["status"] == "VERIFIED":
            assert len(r["sha256"]) == 64 and r["wheel"].endswith(".whl")
        else:
            assert r["reason"]  # 未取得哈希必须给出真实原因，不静默通过
    pinned = {r["name"]: r for r in d["records"]}
    assert pinned["z3-solver"]["version"] == "4.15.3.0"
    assert pinned["ortools"]["version"] == "9.15.6755"


def test_native_inventory_is_honest_about_embedded_components():
    d = json.loads(Path(os.path.join(SC, "native_inventory.json")).read_text(encoding="utf-8"))
    assert d["third_party_license_status"] == "UNVERIFIED"
    assert d["coverage"]["file_level_sha256"] is True
    assert d["coverage"]["embedded_third_party_components_inventory"] is False
    assert any(f["path"].endswith(".so") for f in d["files"])
    assert all(len(f["sha256"]) == 64 for f in d["files"])
    # 第 11 轮回归：带版本后缀的 .so.* 不得再被漏掉
    assert d["coverage"]["dotlibs_versioned_so_included"] is True
    assert d["ortools_dotlibs_count"] >= 99
    assert any("/.libs/" in f["path"] and ".so." in f["path"] for f in d["files"])


def test_release_zip_is_byte_deterministic():
    import importlib
    import sys
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    g6 = importlib.import_module("g6_release")
    sums = Path(os.path.join(SC, "SHA256SUMS")).read_text(encoding="utf-8")
    recorded = next(l for l in sums.splitlines() if l.endswith("  PolyglotLab_release.zip")).split()[0]
    zip_path = os.path.join(WORKSPACE, "PolyglotLab_release.zip")
    assert os.path.isfile(zip_path)
    import hashlib
    assert hashlib.sha256(Path(zip_path).read_bytes()).hexdigest() == recorded
    rebuilt = g6.build_release_zip()
    assert rebuilt["sha256"] == recorded  # 相同输入 → 相同字节


def test_verify_release_pass():
    import importlib
    import sys
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    vr = importlib.import_module("verify_release")
    r = vr.verify()
    assert r["status"] == "PASS", r
    assert r["signature_valid"] is True
    assert r["checked_files"] >= 8
    assert r["trust_level"] == "DEMO_SELF_SIGNED"


def test_signature_rejects_tampered_checksum_manifest():
    sig = base64.b64decode(Path(os.path.join(SC, "SHA256SUMS.sig")).read_text(encoding="utf-8").strip())
    pub = serialization.load_pem_public_key(
        Path(os.path.join(SC, "signing_public_key.pem")).read_bytes())
    with pytest.raises(InvalidSignature):
        pub.verify(sig, b"tampered  PolyglotLab_release.zip\n")


def test_release_docs_do_not_claim_full_trust():
    rel = Path(os.path.join(SC, "RELEASE.md")).read_text(encoding="utf-8")
    ver = Path(os.path.join(SC, "VERIFY.md")).read_text(encoding="utf-8")
    assert "UNVERIFIED" in rel and "DEMO" in rel
    assert "自签名" in ver and "不构成发布信任" in ver
