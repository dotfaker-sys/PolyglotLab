"""第 43 轮 · 对抗性严谨审查的回归防线。

用户：「肯定还有问题，你用严谨的思路进行审查」。本轮不信任上一轮绿灯，
改成对抗性查法：先验假设 → 实测证伪/证实 → 只修被证实的问题 → 钉成测试。

实测证伪、不算缺陷的两条也写在文件里，防止以后有人把「没查过」写成「查过没问题」：
  1) 怀疑 SHA256SUMS 只列 19 行、361 成员里 343 个没被覆盖 →
     实测篡改一个未单列成员，zip 整体哈希第一行立刻 HASH_MISMATCH，验签 FAIL。
  2) 怀疑 cross_machine_manifest.json 被排除出制品是遗漏 →
     源码注释与文件内容证明是有意设计（避免自指循环），且稳定摘要不含敏感信息。
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WS = ROOT.parent
PACK = WS / "PolyglotLab_跨机器一键重放包"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "src"))


def _skip_if_no_pack():
    """第 48 轮：WS 级生成物（重放包/release.zip）不在干净克隆里是正常状态，
    跳过并计入 summary，而不是让整套测试变红。
    重建方式：tools/cross_machine_replay.py 与 tools/g6_release.py。"""
    if not PACK.is_dir():
        pytest.skip("REPLAY_PACK_ABSENT_IN_CLEAN_CLONE: 跑 tools/cross_machine_replay.py 可重建")
    if not (WS / "PolyglotLab_release.zip").is_file():
        pytest.skip("RELEASE_ZIP_ABSENT_IN_CLEAN_CLONE: 跑 tools/g6_release.py 可重建")


def _skip_if_no_sums():
    if not (ROOT / "supply_chain/SHA256SUMS").is_file():
        pytest.skip("SHA256SUMS_ABSENT: git-ignored 生成物，跑 tools/g6_release.py 可重建")


def _j(rel: str) -> dict:
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def _src_py_count() -> int:
    return len([q for q in (ROOT / "src/polyglotlab").rglob("*.py")
                if "__pycache__" not in str(q)])


def _load(rel: str):
    spec = importlib.util.spec_from_file_location("pl43_" + rel.replace("/", "_"),
                                                  ROOT / rel)
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


# ---------- 1. 打破「声明自洽但过期」的 mypy 循环 ----------
def test_claim_has_strict_mypy_fields_aligned_with_real_source_tree():
    c = _j("supply_chain/acceptance_claim.json")
    src = _src_py_count()
    assert c["mypy_strict_source_files"] == src
    assert c["mypy_strict_src_py_files"] == src
    assert c["mypy_strict_errors"] == 0
    # 旧 24 文件快照保留，但必须显式标注是弱口径历史值，不能冒充当前结论
    assert c["mypy_source_files"] == 24
    assert c["mypy_source_files_scope"] == \
        "HISTORICAL_ROUND18_SNAPSHOT_WITHOUT_CHECK_UNTYPED_DEFS"
    assert "mypy_1.18.2_final.txt" in \
        (ROOT / "tools/claim_gate.py").read_text(encoding="utf-8")
    strict = (ROOT / "spikes/round36/mypy_strict.txt").read_text(encoding="utf-8")
    assert f"{src} source files" in strict


def test_stale_strict_mypy_evidence_blocks_recompute(monkeypatch, tmp_path):
    """注入一个 41 文件的假严格证据：recompute 必须 FAIL，不能自洽 PASS。"""
    import claim_gate as cg
    fake = tmp_path / "fake_mypy_strict.txt"
    fake.write_text("Success: no issues found in 41 source files\n",
                    encoding="utf-8")
    monkeypatch.setattr(cg, "MYPY_STRICT_TXT", str(fake))
    r = cg.parse_mypy_strict()
    assert r["status"] == "FAIL"
    assert "STRICT_MYPY_STALE_OR_DIRTY" in r["reason"]
    out = cg.recompute()
    assert out["problems"], "过期证据必须让 recompute 产生 problem"


def test_strict_mypy_evidence_missing_is_fail_not_silent_pass(monkeypatch, tmp_path):
    import claim_gate as cg
    monkeypatch.setattr(cg, "MYPY_STRICT_TXT", str(tmp_path / "nope.txt"))
    r = cg.parse_mypy_strict()
    assert r["status"] == "FAIL"
    assert "UNREADABLE" in r["reason"]


def test_claim_gate_constants_are_labeled_as_historical():
    t = (ROOT / "tools/claim_gate.py").read_text(encoding="utf-8")
    assert "ROUND26_BASELINE_ZIP_SHA256" in t
    assert "ROUND31_GUEST_MEMBER_COUNT = 226" in t
    assert "不是当前制品基准" in t
    # 注释与实现不符的措辞已修
    assert "其余从声明重算" not in t
    assert "其余一律从原始证据文件重算" in t


# ---------- 2. 诚实标记扫描覆盖面 ----------
def test_honest_scan_coverage_is_recorded():
    c = _j("supply_chain/acceptance_claim.json")
    assert c["honest_evidence_files_scanned"] >= 10
    assert c["honest_evidence_files_with_pending_markers"] >= 5
    import claim_gate as cg
    h = cg.check_honest_items()
    assert h["status"] == "PASS"
    assert h["evidence_files_scanned"] == c["honest_evidence_files_scanned"]


def test_evidence_deletion_would_be_detected(monkeypatch, tmp_path):
    """把证据目录指向空目录，扫描数掉到 0，门禁必须 FAIL。"""
    import claim_gate as cg
    real = cg._p
    monkeypatch.setattr(
        cg, "_p",
        lambda rel: str(tmp_path / rel) if rel in ("spikes", "supply_chain")
        else real(rel))
    (tmp_path / "spikes").mkdir()
    (tmp_path / "supply_chain").mkdir()
    h = cg.check_honest_items()
    assert h["status"] == "FAIL"
    assert any(x["reason"].startswith("证据文件数异常偏少")
               for x in h["violations"])


# ---------- 3. 跨机器重放包的交付完整性 ----------
COMPANIONS = ("SHA256SUMS", "SHA256SUMS.sig", "signing_public_key.pem",
              "VERIFY.md", "RELEASE.md", "NOTICE.md", "SBOM.md",
              "native_component_audit.md")


def test_replay_bundle_carries_verification_companions_but_no_private_key():
    _skip_if_no_pack()
    for name in COMPANIONS:
        assert (PACK / name).is_file(), name
    assert (PACK / "verify_bundle.py").is_file()
    assert (PACK / "VERIFY_BUNDLE.md").is_file()
    assert not (PACK / "demo_signing_key.pem").exists()
    assert not (PACK / "PRIVATE_KEY").exists()
    import zipfile
    with zipfile.ZipFile(WS / "PolyglotLab_release.zip") as z:
        assert not any("demo_signing_key" in n for n in z.namelist())


def test_replay_readme_uses_current_member_count_and_labels_history():
    _skip_if_no_pack()
    m = json.loads((PACK / "expected_manifest.json").read_text(encoding="utf-8"))
    readme = (PACK / "README.md").read_text(encoding="utf-8")
    assert f"{m['expected_members']} 个成员" in readme
    assert "297 个成员" not in readme
    assert "234 是当时历史值，非当前制品成员数" in readme
    assert "包内不含私钥" in readme
    assert "verify_bundle.py" in readme


def test_stable_summary_has_no_stale_artifact_member_count():
    d = _j("spikes/round37/cross_machine_manifest.json")
    arch = d["architecture"]["source_archive_arch_independent"]
    assert arch["members"] == "SEE_EXTERNAL_EXPECTED_MANIFEST"
    assert "members_note" in arch
    # 不能用全文子串：逐文件 SHA-256 里本来就可能出现 "351"。
    assert '"members": 351' not in json.dumps(arch, ensure_ascii=False)
    assert arch["members"] != 351


def test_replay_sh_runs_bundle_verifier():
    _skip_if_no_pack()
    t = (PACK / "replay.sh").read_text(encoding="utf-8")
    assert 'export PL_PACK="$PACK"' in t
    assert 'python3 "$PACK/verify_bundle.py"' in t
    assert "verify_bundle.py" in t


def test_bundle_verifier_passes_on_intact_tree():
    _skip_if_no_pack()
    env = dict(os.environ, PL_PACK=str(PACK), PL_ROOT=str(ROOT))
    p = subprocess.run([sys.executable, str(PACK / "verify_bundle.py")],
                       env=env, capture_output=True, text=True, timeout=120,
                       check=False)
    out = json.loads(p.stdout)
    assert p.returncode == 0, p.stdout + p.stderr
    assert out["status"] == "PASS"
    assert out["checked"] >= 19
    assert out["signature_status"] == "VALID_DEMO_SELF_SIGNED"
    assert out["trust_level"] == "DEMO_SELF_SIGNED"


def test_bundle_verifier_detects_tampered_checksum(tmp_path):
    _skip_if_no_pack()
    """篡改随包 SHA256SUMS 的一行，独立验签必须 FAIL（反向验证）。"""
    for name in COMPANIONS + ("verify_bundle.py", "expected_manifest.json"):
        shutil.copy(PACK / name, tmp_path / name)
    sums = tmp_path / "SHA256SUMS"
    rows = sums.read_text(encoding="utf-8").splitlines()
    _, rel = rows[-1].split("  ", 1)
    rows[-1] = "0" * 64 + "  " + rel
    sums.write_text("\n".join(rows) + "\n", encoding="utf-8")
    env = dict(os.environ, PL_PACK=str(tmp_path), PL_ROOT=str(ROOT))
    p = subprocess.run([sys.executable, str(tmp_path / "verify_bundle.py")],
                       env=env, capture_output=True, text=True, timeout=120,
                       check=False)
    out = json.loads(p.stdout)
    assert out["status"] == "FAIL"
    assert any("HASH_MISMATCH" in x for x in out["problems"])


# ---------- 4. 两个被实测证伪的怀疑（防止以后误写成缺陷或误当成已覆盖） ----------
def test_zip_level_hash_really_covers_all_members():
    _skip_if_no_pack()
    _skip_if_no_sums()
    """SHA256SUMS 第一行是 zip 整体哈希，因此 343 个未单列成员也被覆盖。"""
    sums = (ROOT / "supply_chain/SHA256SUMS").read_text(encoding="utf-8")
    first = sums.splitlines()[0]
    import hashlib
    zsha = hashlib.sha256((WS / "PolyglotLab_release.zip").read_bytes()).hexdigest()
    hexv, rel = first.split("  ", 1)
    assert rel == "PolyglotLab_release.zip"
    assert hexv.lower() == zsha


def test_excluded_cross_machine_manifest_is_intentional_and_clean():
    src = (ROOT / "tools/g6_release.py").read_text(encoding="utf-8")
    assert "cross_machine_manifest.json" in src
    assert "自指循环" in src
    d = _j("spikes/round37/cross_machine_manifest.json")
    s = json.dumps(d, ensure_ascii=False)
    for bad in ("/data/workspace", "/home/", "cube.guest", "PRIVATE KEY"):
        assert bad not in s


# ---------- 5. 私钥卫生 ----------
def test_demo_private_key_risk_is_documented():
    """永远运行：只检查文档与证据事实，不依赖私钥存在（第 48 轮拆分）。"""
    assert subprocess.run(
        ["git", "check-ignore", "-q", "supply_chain/demo_signing_key.pem"],
        cwd=ROOT, check=False).returncode == 0
    cov = _j("spikes/round43_coverage.json")
    a6 = next(f for f in cov["findings"] if f["id"] == "A6")
    assert a6["chmod_effective"] is False
    assert a6["env_limited"] is True
    assert a6["residual_risk"]
    assert a6["resolution"] == "RISK_DOCUMENTED_NOT_ENV_FIXABLE"
    # 私钥残余风险记录在 README 与 round43 coverage（tracked、永远存在）；
    # NOTICE.md 是 sbom.py 生成的第三方许可证清单，本就不承载私钥说明，
    # 且是 git-ignored 生成物——旧断言指向它是错误的，这里改到真实证据源。
    readme = (ROOT / "README.md")
    assert "私钥" in readme.read_text(encoding="utf-8")


def test_demo_signing_roundtrip():
    """私钥存在时验证签名往返；干净克隆无私钥 → skip（演示密钥不入库）。"""
    key = ROOT / "supply_chain" / "demo_signing_key.pem"
    if not key.is_file():
        pytest.skip("DEMO_PRIVATE_KEY_ABSENT_IN_CLEAN_CLONE: 演示私钥不入库；"
                    "完整签名链见 tools/g6_release.py（无私钥自动生成一次性演示密钥）")
    assert key.read_text(encoding="utf-8").startswith("-----BEGIN PRIVATE KEY-----")
    import zipfile
    _skip_if_no_pack()
    with zipfile.ZipFile(WS / "PolyglotLab_release.zip") as z:
        assert not any("demo_signing_key" in n for n in z.namelist())
    assert not (PACK / "demo_signing_key.pem").exists()


# ---------- 5b. A7：回归日志必须绑定当前源码树 ----------
def test_regression_marker_mechanism_is_self_contained(monkeypatch, tmp_path):
    """用自足的临时环境验证：tree / 日志哈希任一变化，门禁都必须 FAIL。"""
    import hashlib

    import claim_gate as cg
    fake_log = tmp_path / "regression.log"
    fake_log.write_text(".......... [100%]\n", encoding="utf-8")
    tree, _ = cg.source_tree_sha256()
    # 自足：计数也按 fake_log 自己解析填，不读持久层当前日志。
    # 旧实现读 real_reg["passed"]，当持久层日志此刻含 FAILED 行时
    # parse_regression_log() 无 passed 键 → KeyError，测试反而比门禁先崩，
    # 违背「self_contained」本意（第 48 轮修）。
    fake_reg = cg.parse_regression_log(str(fake_log))
    marker = {
        "schema": "polyglotlab-regression-marker/1.0",
        "source_tree_sha256": tree,
        "regression_log_sha256": hashlib.sha256(fake_log.read_bytes()).hexdigest(),
        "regression_passed": fake_reg["passed"],
        "regression_failed": fake_reg["failed"],
    }
    mp = tmp_path / "regression_marker.json"
    mp.write_text(json.dumps(marker), encoding="utf-8")
    real_p = cg._p
    monkeypatch.setattr(
        cg, "_p",
        lambda rel: str(mp) if rel == "supply_chain/regression_marker.json"
        else real_p(rel))
    monkeypatch.setattr(cg, "REGRESSION_LOG", str(fake_log))
    assert cg.check_regression_marker(tree)["status"] == "PASS"
    # 源码树变了但没重跑回归 → 拒绝
    r = cg.check_regression_marker("0" * 64)
    assert r["status"] == "FAIL"
    assert "SOURCE_TREE_CHANGED_SINCE_REGRESSION" in r["reason"]
    # 日志被换成旧/新内容但没重新标记 → 拒绝
    fake_log.write_text("..... [100%]\n", encoding="utf-8")
    r = cg.check_regression_marker(tree)
    assert r["status"] == "FAIL"
    assert "REGRESSION_LOG_CHANGED_SINCE_MARK" in r["reason"]


def test_regression_marker_is_wired_into_recompute():
    src = (ROOT / "tools/claim_gate.py").read_text(encoding="utf-8")
    assert "def check_regression_marker(" in src
    assert "marker = check_regression_marker(tree)" in src
    assert "parts = [reg, ruff, mypy, mypy_strict, honest, charter, marker]" in src
    assert (ROOT / "tools/mark_regression.py").is_file()

# ---------- 6. 本轮证据与文档 ----------
def test_round43_evidence_and_docs_exist():
    cov = _j("spikes/round43_coverage.json")
    assert cov["schema"] == "polyglotlab-round43-adversarial-audit/1.0"
    assert len(cov["findings"]) >= 6
    assert all(f["fixed"] is True for f in cov["findings"])
    assert len(cov["falsified_hypotheses"]) == 2
    assert (ROOT / "docs/第四十三轮_对抗性严谨审查.md").is_file()
