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


def _skip_if_no_release():
    """第 48 轮：发布制品（release.zip / SHA256SUMS / 签名 / RELEASE.md）
    都是 git-ignored 生成物，干净克隆里正常缺失。跳过这些「依赖制品」的
    测试，但不跳过纯源码/文档的诚实语义断言（它们永远运行）。"""
    needed = ("SHA256SUMS", "SHA256SUMS.sig", "RELEASE.md", "VERIFY.md",
              "signing_public_key.pem")
    missing = [n for n in needed if not os.path.isfile(os.path.join(SC, n))]
    if not os.path.isfile(os.path.join(WORKSPACE, "PolyglotLab_release.zip")):
        missing.append("PolyglotLab_release.zip")
    if missing:
        pytest.skip("RELEASE_ARTIFACTS_ABSENT_IN_CLEAN_CLONE: " +
                    ",".join(missing) + "；跑 tools/g6_release.py 可重建")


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
    _skip_if_no_release()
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
    _skip_if_no_release()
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
    _skip_if_no_release()
    sig = base64.b64decode(Path(os.path.join(SC, "SHA256SUMS.sig")).read_text(encoding="utf-8").strip())
    pub = serialization.load_pem_public_key(
        Path(os.path.join(SC, "signing_public_key.pem")).read_bytes())
    with pytest.raises(InvalidSignature):
        pub.verify(sig, b"tampered  PolyglotLab_release.zip\n")


def test_release_docs_do_not_claim_full_trust():
    _skip_if_no_release()
    rel = Path(os.path.join(SC, "RELEASE.md")).read_text(encoding="utf-8")
    ver = Path(os.path.join(SC, "VERIFY.md")).read_text(encoding="utf-8")
    assert "UNVERIFIED" in rel and "DEMO" in rel
    assert "自签名" in ver and "不构成发布信任" in ver


def test_release_docs_report_current_strict_mypy_scope():
    """发布说明必须写当前严格口径，历史 24 文件快照只能作背景。"""
    _skip_if_no_release()
    rel = Path(os.path.join(SC, "RELEASE.md")).read_text(encoding="utf-8")
    l0 = json.loads(Path(os.path.join(SC, "l0_static_check.json")).read_text(
        encoding="utf-8"))
    strict = l0["current"]["strict_mypy_current"]
    assert f"0 错误 / {strict['source_files_checked']} 文件" in rel
    assert "第 18 轮 24 文件弱口径仅作历史快照" in rel
    assert "第 17 轮：ruff 0.17.6" not in rel


# ---------- 第 25 轮：验收声明门禁（声明 vs 原始证据重算） ----------
def _claim_gate():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "claim_gate_for_test", os.path.join(ROOT, "tools", "claim_gate.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.mark.ledger_selfref
def test_claim_gate_passes_against_real_evidence():
    """声明自洽 + 规矩 6 原始输出在持久层。

    不在这里调用 check_claim_gate() 比对实时日志：回归本身会重写日志，
    那会造成「声明必须等于正在生成的这份日志」的自指。真实的声明-实测
    比对由 g6_release.main() 在发布时执行（见 main 门禁测试）。
    """
    cg = _claim_gate()
    # 第 60 轮审计：干净克隆没有仓外持久层日志（这是刻意的安全设计：
    # 日志随仓库走就失去"改仓不可改证据"的意义）。此时无法做声明↔实测比对，
    # 诚实降级为 skip；施工机上日志存在时本测试照常全量执行。
    if not os.path.isfile(cg.REGRESSION_LOG):
        pytest.skip("REGRESSION_LOG_ABSENT_IN_CLEAN_CLONE: 仓外持久层日志不在干净克隆；"
                    "运行 tools/rebuild_ledger.py（需锁定 mypy 环境）后即有")
    declared = json.loads(Path(cg.CLAIM_PATH).read_text(encoding="utf-8"))
    for k in ("regression_passed", "ruff_gated_findings", "ruff_full_exe002",
              "ruff_full_total", "mypy_source_files", "source_tree_sha256",
              "honest_items", "not_executed_markers_found"):
        assert k in declared, k
    assert declared["ruff_gated_findings"] == 0
    assert declared["ruff_full_exe002"] == declared["ruff_full_total"]
    assert declared["honest_items"] == []
    assert declared["not_executed_markers_found"] >= 1
    assert os.path.isfile(cg.REGRESSION_LOG), "验收原始输出必须落在持久层"
    # 篡改声明仍必须被真实门禁拒绝
    bad = dict(declared, regression_passed=242)
    import tempfile
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(bad, f)
        tmp = f.name
    try:
        orig = cg.CLAIM_PATH
        cg.CLAIM_PATH = tmp
        r = cg.check_claim_gate()
    finally:
        cg.CLAIM_PATH = orig
        os.unlink(tmp)
    assert r["status"] == "FAIL"
    assert any(x["item"] == "regression_passed" for x in r["mismatches"]), r


@pytest.mark.ledger_selfref
def test_claim_gate_rejects_tampered_declaration(monkeypatch, tmp_path):
    """把声明里的回归数改成 242（第 24 轮那个错误值）必须被拒。"""
    cg = _claim_gate()
    if not os.path.isfile(cg.REGRESSION_LOG):
        pytest.skip("REGRESSION_LOG_ABSENT_IN_CLEAN_CLONE: 缺仓外持久层日志时"
                    "无法做声明↔实测比对；运行 tools/rebuild_ledger.py 后即有")
    declared = json.loads(Path(cg.CLAIM_PATH).read_text(encoding="utf-8"))
    declared["regression_passed"] = 242
    fake = tmp_path / "acceptance_claim.json"
    fake.write_text(json.dumps(declared), encoding="utf-8")
    monkeypatch.setattr(cg, "CLAIM_PATH", str(fake))
    r = cg.check_claim_gate()
    assert r["status"] == "FAIL"
    assert any(x["item"] == "regression_passed" and x["declared"] == 242
               for x in r["mismatches"]), r


def test_claim_gate_rejects_failed_regression_log(monkeypatch, tmp_path):
    """日志里有 FAILED 就不得生成声明，杜绝带着失败发布。"""
    cg = _claim_gate()
    log = tmp_path / "bad.log"
    log.write_text("....F..... [100%]\nFAILED tests/test_x.py::test_y\n", encoding="utf-8")
    monkeypatch.setattr(cg, "REGRESSION_LOG", str(log))
    r = cg.parse_regression_log(str(log))
    assert r["status"] == "FAIL"
    assert "REGRESSION_NOT_GREEN" in r["reason"]


def test_claim_gate_parses_only_progress_dots(monkeypatch, tmp_path):
    """全文 count('.') 会把 Python 3.16 的点算进去；只认行首连续点。"""
    cg = _claim_gate()
    log = tmp_path / "dots.log"
    log.write_text("Python 3.16 warning\n....  [100%]\n", encoding="utf-8")
    monkeypatch.setattr(cg, "REGRESSION_LOG", str(log))
    r = cg.parse_regression_log(str(log))
    assert r["status"] == "PASS", r
    assert r["passed"] == 4, r   # 不是 5
    text = log.read_text(encoding="utf-8")
    assert text.count(".") > 4     # 确认这个反例确实能骗过朴素计数


def test_claim_gate_rejects_completed_honesty_items(monkeypatch, tmp_path):
    """把 L5 挂起项改成 PASS 必须被拒，不许包装成完成。"""
    cg = _claim_gate()
    audit_path = Path(ROOT) / "supply_chain" / "native_component_audit.json"
    audit = json.loads(audit_path.read_text(encoding="utf-8"))
    audit["layers"]["L5_static_linked_full_inventory"]["status"] = "PASS"
    fake = tmp_path / "native_component_audit.json"
    fake.write_text(json.dumps(audit), encoding="utf-8")
    real_p = cg._p
    monkeypatch.setattr(cg, "_p", lambda rel: str(fake) if rel.endswith("native_component_audit.json") else real_p(rel))
    r = cg.check_honest_items()
    assert r["status"] == "FAIL"
    assert any("L5_static" in x["item"] for x in r["violations"]), r


def test_g6_release_main_enforces_claim_gate(monkeypatch):
    """门禁真的接进 main()，不是只写了个模块没人调。"""
    import importlib
    import sys
    import types
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    g6 = importlib.import_module("g6_release")
    monkeypatch.setattr(g6, "check_l0_gate", lambda: {"status": "PASS"})
    fake = types.SimpleNamespace(
        check_claim_gate=lambda: {"status": "FAIL", "mismatches": [{"item": "x"}]})
    monkeypatch.setattr(g6, "_claim_gate_module", lambda: fake)
    with pytest.raises(ValueError, match="验收声明门禁"):
        g6.main()

def test_claim_gate_rejects_non_exe002_ruff_findings(monkeypatch, tmp_path):
    """静态检查没真归零时，门禁必须拒绝，不能只把数字记进账本。"""
    cg = _claim_gate()
    real_gated, real_full = cg.RUFF_GATED, cg.RUFF_FULL
    bad = tmp_path / "ruff_full.json"
    bad.write_text(json.dumps([{"code": "FURB167"}, {"code": "EXE002"}]), encoding="utf-8")
    empty = tmp_path / "ruff_gated.json"
    empty.write_text("[]", encoding="utf-8")
    monkeypatch.setattr(cg, "RUFF_FULL", str(bad))
    monkeypatch.setattr(cg, "RUFF_GATED", str(empty))
    r = cg.parse_ruff()
    assert r["status"] == "FAIL"
    assert "FURB167" in r["reason"], r
    assert real_gated and real_full  # 确认原常量确实被替换过

# ---------- 第 26 轮：regen_cross_kernel 立项守门 ----------
def _regen_runbook():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "regen_runbook_for_test", os.path.join(ROOT, "tools", "regen_cross_kernel.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_charter_executed_and_guest_replay_passed():
    rb = _regen_runbook()
    s = rb.cmd_status()
    assert s["phase"] == "P4"
    assert s["charter_status"] == "EXECUTED_PASS_SAME"
    assert s["regen_cross_kernel"] == "PASS"
    assert s["guest_executed"] is True
    plan = rb.cmd_plan()
    phases = {x["phase"]: x["status"] for x in plan["phases"]}
    assert all(phases[p] == "DONE" for p in ("P0", "P1", "P2", "P3", "P4"))
    assert plan["risks"] >= 10


def test_runbook_is_documentation_only_and_preflight_passes():
    import ast
    rb = _regen_runbook()
    src = Path(os.path.join(ROOT, "tools", "regen_cross_kernel.py")).read_text(
        encoding="utf-8")
    tree = ast.parse(src)
    imports = {n.module for n in ast.walk(tree)
               if isinstance(n, ast.ImportFrom) and n.module}
    assert "subprocess" not in imports, "立项工具不得具备启动进程能力"
    dry = rb.cmd_dry_run()
    assert dry["executed"] is False and dry["qemu_launched"] is False
    assert dry["downloads_performed"] is False
    assert len(dry["commands"]) >= 8
    pre = rb.cmd_preflight()
    assert pre["status"] == "PASS", pre
    assert pre["checks"]["round20_bytes_match"] == "7/7"


def test_input_manifest_and_compare_are_usable(tmp_path):
    """基准清单直接取发布制品逐成员哈希；同一份制品比对必须 SAME。"""
    _skip_if_no_release()
    import zipfile
    rb = _regen_runbook()
    mf = rb.input_manifest()
    assert mf["member_count"] > 200
    with zipfile.ZipFile(rb.BASE_ZIP) as z:
        assert mf["member_count"] == len(z.namelist())
        assert mf["base_zip_sha256"] == __import__("hashlib").sha256(
            rb.BASE_ZIP.read_bytes()).hexdigest()
    dest = tmp_path / "manifest.json"
    dest.write_text(json.dumps(mf), encoding="utf-8")
    r = rb.cmd_compare(rb.BASE_ZIP, dest)
    assert r["status"] == "SAME", r
    assert r["content_changed"] == [] and r["only_in_base"] == []


def test_claim_gate_rejects_charter_without_evidence(monkeypatch, tmp_path):
    """PASS 不是改个字符串就算：回退状态或删掉证据目录都必须被门禁拒绝。"""
    cg = _claim_gate()
    charter = json.loads(Path(cg.CHARTER).read_text(encoding="utf-8"))
    charter["status"] = "CHARTER_READY_NOT_EXECUTED"
    charter["current_state"]["regen_cross_kernel"] = "NOT_EXECUTED"
    fake = tmp_path / "charter.json"
    fake.write_text(json.dumps(charter), encoding="utf-8")
    monkeypatch.setattr(cg, "CHARTER", str(fake))
    r = cg.check_charter()
    assert r["status"] == "FAIL"
    assert any(x["item"] == "charter.status" for x in r["violations"]), r

    real_charter = os.path.join(ROOT, "spikes", "round26_regen_charter.json")
    monkeypatch.setattr(cg, "CHARTER", real_charter)
    monkeypatch.setattr(cg, "REGEN_EVIDENCE", str(tmp_path / "empty_spikes"))
    r2 = cg.check_charter()
    assert r2["status"] == "FAIL"
    assert any("MISSING_REGEN_EVIDENCE" in str(x["reason"])
               for x in r2["violations"]), r2


# ---------- 第 31 轮：跨内核重放证据守门 ----------
BASELINE_SHA = "4437791cb4dd9ad3655913bf75de322a3788fe0ccf108188c086e29dd79e0cf8"


def _r31(rel):
    return json.loads((Path(ROOT) / rel).read_text(encoding="utf-8"))


def test_round31_boot_log_markers():
    t = (Path(ROOT) / "spikes" / "round31_cross_kernel_boot.log").read_text(
        encoding="utf-8", errors="replace")
    for marker in ("Linux version 6.8.0-155-generic", "Run /init",
                   "POLYGLOTLAB_CROSS_KERNEL_BOOT_MARKER", "BOOT_OK",
                   "REGEN_RESULT_BEGIN", "PYTHON_EXIT=0", "MARKER_END",
                   "reboot: Power down"):
        assert marker in t, marker


def test_round31_guest_kernel_differs_from_host():
    import platform
    d = _r31("spikes/round31_guest_replay.json")
    assert d["environment"]["guest_kernel"] == "6.8.0-155-generic"
    assert d["environment"]["guest_kernel"] != platform.release()


def test_round31_replay_same_and_matches_baseline():
    d = _r31("spikes/round31_guest_replay.json")
    c2 = d["comparison"]
    assert c2["status"] == "SAME"
    assert c2["base_member_count"] == c2["guest_member_count"] == 226
    assert c2["only_in_base"] == [] and c2["only_in_guest"] == []
    assert c2["content_changed"] == []
    assert d["replay"]["sha256"] == BASELINE_SHA


def test_round31_input_manifest_is_baseline():
    m = _r31("spikes/round31_input_manifest.json")
    assert m["member_count"] == 226
    assert m["base_zip_sha256"] == BASELINE_SHA
    assert len(m["members"]) == 226


def test_round31_v3_timeout_record_kept():
    v = _r31("spikes/round31_v3_timeout.json")
    assert v["qemu_exit"] == 124
    assert "TIMEOUT" in v["result"]
    assert "不把 v3 写成 PASS" in json.dumps(v, ensure_ascii=False)


def test_round31_evidence_boundaries():
    e = _r31("spikes/round31_cross_kernel_evidence.json")
    assert e["gates"]["P1"]["status"] == "PASS"
    assert e["gates"]["P2"]["status"] == "PASS"
    assert e["gates"]["P3"]["status"] == "PASS"
    joined = " ".join(e["boundaries"])
    assert "跨真实机器仍 UNVERIFIED" in joined
    assert "不是环境漂移" in joined
    assert e["withdrawal_path_43_6"]["primary_evidence"]


def test_round31_charter_and_scope_status():
    c2 = _r31("spikes/round26_regen_charter.json")
    s = _r31("spikes/round25_regen_scope.json")
    assert c2["status"] == "EXECUTED_PASS_SAME"
    assert c2["current_state"]["regen_cross_kernel"] == "PASS"
    assert c2["round31_execution"]["result"] == "PASS"
    assert s["status"] == "SCOPE_VERIFIED_GUEST_EXECUTED_SAME"
    assert "not_executed_reason" in s


def test_round31_claim_gate_charter_pass():
    cg = _claim_gate()
    r = cg.check_charter()
    assert r["status"] == "PASS", r["violations"]
    assert r["charter_status"] == "EXECUTED_PASS_SAME"
    assert r["regen_cross_kernel"] == "PASS"


def test_round31_asset_manifest():
    a = _r31("spikes/round31_asset_manifest.json")
    assert a["total_debs"] >= 15
    assert a["qemu"].startswith("6.2.0")
    assert a["guest_kernel"] == "6.8.0-155-generic"
    assert all(len(x["sha256"]) == 64 for x in a["assets"])
