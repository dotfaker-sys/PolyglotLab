"""第 18 轮 · 代码严谨度回归。

守住四个真实缺陷的修复，且不许规则漂移：
  1. 清单畸形行必须返回明确 FAIL，不得抛 ValueError 让校验器崩溃；
  2. 绝对路径 / `..` / 反斜杠 / 空 rel / NUL 必须拒绝，不得越界读文件；
  3. `src` 版与 `tools/verify_release.py` 独立版对同输入给出**相同 reason**；
  4. 契约守卫不能依赖 assert（python -O 会剥离）。
"""
from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import zipfile
from pathlib import Path
from unittest.mock import mock_open, patch

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from polyglotlab.checksums import ChecksumLineError, is_safe_rel, parse_checksum_line
from polyglotlab.experiment import REQUIRED_FILES, SQLiteStore, verify_bundle
from polyglotlab.verifier import independent_reachability_status
from polyglotlab.worker.artifacts import ArtifactStore

ROOT = Path(__file__).resolve().parent.parent
VR_PATH = ROOT / "tools" / "verify_release.py"
GOOD_LINE = "a" * 64 + "  polyglotlab/docs/ok.md"

# (输入行, 期望 reason)；good 单独测
BAD_LINES = [
    ("no-double-space", "MALFORMED_LINE"),
    ("deadbeef  ok.md", "MALFORMED_HASH"),
    ("A" * 64 + "  /etc/passwd", "UNSAFE_PATH"),
    ("a" * 64 + "  ../../etc/passwd", "UNSAFE_PATH"),
    ("a" * 64 + "  dir/../../etc/passwd", "UNSAFE_PATH"),
    ("a" * 64 + "  ..\\etc\\passwd", "UNSAFE_PATH"),
    ("a" * 64 + "  ", "UNSAFE_PATH"),
    ("a" * 64 + "  ok.md\x00evil", "UNSAFE_PATH"),
]


def _load_vr():
    spec = importlib.util.spec_from_file_location("pl_verify_release", VR_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def vr():
    return _load_vr()


def test_good_line_parses_and_uppercase_hex_is_normalised():
    h, rel = parse_checksum_line("A" * 64 + "  polyglotlab/docs/ok.md")
    assert h == "a" * 64 and rel == "polyglotlab/docs/ok.md"


@pytest.mark.parametrize("line,reason", BAD_LINES)
def test_src_parser_rejects_bad_lines(line, reason):
    with pytest.raises(ChecksumLineError) as ei:
        parse_checksum_line(line)
    assert ei.value.reason == reason
    assert ei.value.line == line


@pytest.mark.parametrize("line,reason", BAD_LINES)
def test_standalone_verifier_uses_identical_rules(vr, line, reason):
    """独立脚本不 import src，靠这份比对防止两套规则漂移。"""
    with pytest.raises(vr._BadLine) as ei:  # 访问独立脚本的内部副本：本测试正是为守住它与 src 版同规则
        vr._parse_checksum_line(line)
    assert ei.value.reason == reason
    assert ei.value.line == line


def test_two_implementations_agree_on_good_line(vr):
    assert parse_checksum_line(GOOD_LINE) == vr._parse_checksum_line(GOOD_LINE)


@pytest.mark.parametrize(
    "rel,ok",
    [("polyglotlab/docs/x.md", True), ("a/./b", True), ("..", False),
     ("../x", False), ("a/../..", False), ("/abs", False), ("C:\\x", False),
     ("", False), ("x\x00y", False), ("x\ny", False)],
)
def test_is_safe_rel_matches_standalone(vr, rel, ok):
    assert is_safe_rel(rel) is ok
    assert vr._is_safe_rel(rel) is ok


def _write_malformed_sums(tmp_path, monkeypatch, vr, line):
    sc = tmp_path / "supply_chain"
    sc.mkdir()
    (sc / "SHA256SUMS").write_text(line + "\n", encoding="utf-8")
    monkeypatch.setattr(vr, "SC", str(sc))
    monkeypatch.setattr(vr, "WORKSPACE", str(tmp_path))
    return vr.verify()


@pytest.mark.parametrize("line,reason", BAD_LINES)
def test_verify_release_returns_fail_not_crash(tmp_path, monkeypatch, vr, line, reason):
    r = _write_malformed_sums(tmp_path, monkeypatch, vr, line)
    assert r["status"] == "FAIL"
    assert r["checked_files"] == 0, "不安全路径不得进入文件读取"
    assert r["hash_mismatches"] and r["hash_mismatches"][0]["reason"] == reason


def test_verify_release_rejects_non_utf8_without_crash(tmp_path, monkeypatch, vr):
    sc = tmp_path / "supply_chain"
    sc.mkdir()
    (sc / "SHA256SUMS").write_bytes(b"\xff\xfe\x00bad")
    monkeypatch.setattr(vr, "SC", str(sc))
    monkeypatch.setattr(vr, "WORKSPACE", str(tmp_path))
    r = vr.verify()
    assert r["status"] == "FAIL"
    assert any(x["reason"] == "NON_UTF8" for x in r["hash_mismatches"])


def test_verify_release_still_passes_for_valid_manifest_and_signature(tmp_path, monkeypatch, vr):
    """加固不能破坏正常路径：清单合法 + 签名有效 → PASS。"""
    sc = tmp_path / "supply_chain"
    sc.mkdir()
    (tmp_path / "artifact.bin").write_bytes(b"payload")
    digest = hashlib.sha256(b"payload").hexdigest()
    sums = f"{digest}  artifact.bin\n"
    (sc / "SHA256SUMS").write_text(sums, encoding="utf-8")
    key = Ed25519PrivateKey.generate()
    pub = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    (sc / "signing_public_key.pem").write_bytes(pub)
    sig = key.sign(sums.encode("utf-8"))
    (sc / "SHA256SUMS.sig").write_text(base64.b64encode(sig).decode("ascii"), encoding="utf-8")
    monkeypatch.setattr(vr, "SC", str(sc))
    monkeypatch.setattr(vr, "WORKSPACE", str(tmp_path))
    r = vr.verify()
    assert r["status"] == "PASS", r
    assert r["checked_files"] == 1 and r["signature_valid"] is True


def test_verify_release_hashes_packaged_members_from_zip(tmp_path, monkeypatch, vr):
    """发布清单中的 ZIP 内成员无需先解压，也必须按 ZIP 实际字节校验。"""
    sc = tmp_path / "supply_chain"
    sc.mkdir()
    release = tmp_path / "PolyglotLab_release.zip"
    member = "polyglotlab/docs/ok.md"
    with zipfile.ZipFile(release, "w") as archive:
        archive.writestr(member, b"packaged")
    zip_digest = hashlib.sha256(release.read_bytes()).hexdigest()
    member_digest = hashlib.sha256(b"packaged").hexdigest()
    sums = (f"{zip_digest}  PolyglotLab_release.zip\n"
            f"{member_digest}  {member}\n")
    (sc / "SHA256SUMS").write_text(sums, encoding="utf-8")
    key = Ed25519PrivateKey.generate()
    pub = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    (sc / "signing_public_key.pem").write_bytes(pub)
    sig = key.sign(sums.encode("utf-8"))
    (sc / "SHA256SUMS.sig").write_text(
        base64.b64encode(sig).decode("ascii"), encoding="utf-8")
    monkeypatch.setattr(vr, "SC", str(sc))
    monkeypatch.setattr(vr, "WORKSPACE", str(tmp_path))
    r = vr.verify()
    assert r["status"] == "PASS", r
    assert r["checked_files"] == 2 and r["checked_zip_members"] == 1


@pytest.mark.parametrize("pub_bytes,sig_text", [
    (b"not-a-pem", "aGVsbG8="),
    (None, "!!!not-base64!!!"),
])
def test_verify_release_broken_signature_material_never_crashes(
        tmp_path, monkeypatch, vr, pub_bytes, sig_text):
    sc = tmp_path / "supply_chain"
    sc.mkdir()
    (sc / "SHA256SUMS").write_bytes(b"")
    if pub_bytes is not None:
        (sc / "signing_public_key.pem").write_bytes(pub_bytes)
    else:
        key = Ed25519PrivateKey.generate()
        (sc / "signing_public_key.pem").write_bytes(key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
    (sc / "SHA256SUMS.sig").write_text(sig_text, encoding="utf-8")
    monkeypatch.setattr(vr, "SC", str(sc))
    monkeypatch.setattr(vr, "WORKSPACE", str(tmp_path))
    r = vr.verify()
    assert r["status"] == "FAIL" and r["signature_valid"] is False


def _minimal_bundle(base: Path) -> None:
    for rel in REQUIRED_FILES:
        p = base / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x", encoding="utf-8")
    ir = base / "ir" / "graph_ir.json"
    ir.parent.mkdir(parents=True, exist_ok=True)
    ir.write_text("{}", encoding="utf-8")
    (base / "manifest.json").write_text(
        json.dumps({"schema_version": "1.0.0", "protocol_version": "1.0"}), encoding="utf-8")


def test_verify_bundle_reports_malformed_line_instead_of_crashing(tmp_path):
    base = tmp_path / "bundle"
    _minimal_bundle(base)
    (base / "checksums.sha256").write_text(
        "a" * 64 + "  ../../etc/passwd\n", encoding="utf-8")
    r = verify_bundle(str(base))
    assert r["status"] == "FAIL"
    assert r["corrupted"] == []
    assert r["malformed"] and r["malformed"][0]["reason"] == "UNSAFE_PATH"


def test_verify_bundle_reports_missing_separator(tmp_path):
    base = tmp_path / "bundle"
    _minimal_bundle(base)
    (base / "checksums.sha256").write_text("garbage-line\n", encoding="utf-8")
    r = verify_bundle(str(base))
    assert r["status"] == "FAIL"
    assert [x["reason"] for x in r["malformed"]] == ["MALFORMED_LINE"]


def test_artifact_store_rejects_unsafe_checksum_path(tmp_path):
    store = ArtifactStore(str(tmp_path / "artifacts"))
    base = Path(store.path("run-1"))
    base.mkdir(parents=True, exist_ok=True)
    (base / "checksums.sha256").write_text(
        "a" * 64 + "  /etc/passwd\n", encoding="utf-8")
    r = store.verify("run-1")
    assert r["status"] == "FAIL" and r["reason"] == "UNSAFE_PATH"


def test_artifact_store_accepts_valid_registry(tmp_path):
    """正常提交路径不回归：commit 后 verify 必须 PASS。"""
    store = ArtifactStore(str(tmp_path / "artifacts"))
    store.commit("run-2", {"notes.txt": b"hello"})
    assert store.verify("run-2")["status"] == "PASS"


def test_reachability_guard_is_not_an_assert():
    with pytest.raises(TypeError, match="ReachabilityIR"):
        independent_reachability_status(object())


def test_sqlite_store_count_closes_jsonl_handle(tmp_path):
    """用 mock_open 证明 count() 走 with，而不是泄漏文件句柄。"""
    store = SQLiteStore(str(tmp_path / "index.db"))
    if store.conn is not None:
        store.conn.close()
    store.mode = "JSONL_FALLBACK"
    store.conn = None
    store.jsonl_path = str(tmp_path / "index.db.jsonl")
    Path(store.jsonl_path).write_text('{"a":1}\n{"b":2}\n', encoding="utf-8")
    m = mock_open(read_data='{"a":1}\n{"b":2}\n')
    with patch("polyglotlab.experiment.open", m, create=True):
        assert store.count() == 2
    assert m().__exit__.called, "count() 必须用 with 显式关闭句柄"


def test_no_leftover_split_call_in_checksum_parsers():
    """三处清单解析必须走统一规则，不许再出现裸 split + os.path.join。"""
    exp = (ROOT / "src/polyglotlab/experiment.py").read_text(encoding="utf-8")
    art = (ROOT / "src/polyglotlab/worker/artifacts.py").read_text(encoding="utf-8")
    standalone = VR_PATH.read_text(encoding="utf-8")
    assert 'line.split("  ", 1)' not in exp, "Bundle 校验不得裸解析清单行"
    assert 'line.split("  ", 1)' not in art, "Artifact 校验不得裸解析清单行"
    assert "parse_checksum_line" in exp and "parse_checksum_line" in art
    assert "_parse_checksum_line" in standalone
    assert (ROOT / "src/polyglotlab/checksums.py").is_file()
