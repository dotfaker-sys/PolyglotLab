"""第 60 轮：代码来源台账（来源线 v1）的确定性行为。

全部离线：查询客户端一律注入假实现，不触网。覆盖四级来源状态、vendored 声明
证据、网络失败语义（绝不 PASS）、截断/中止、排除规则、离线重放与 MCP 接线。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from polyglotlab.layers import provenance as prov


class FakeClient:
    """按 blob SHA-1 返回预置内容元数据（None=档案库未知）；可整体抛查询错误模拟断网。"""

    def __init__(self, mapping: dict[str, dict | None] | None = None,
                 error: str | None = None) -> None:
        self.mapping = mapping or {}
        self.error = error
        self.calls: list[str] = []

    def lookup(self, blob_sha1: str) -> dict | None:
        self.calls.append(blob_sha1)
        if self.error is not None:
            raise prov.ProvenanceQueryError(self.error)
        return self.mapping.get(blob_sha1)


def _known(blob: str) -> dict:
    return {"swhid": f"swh:1:cnt:{blob}", "length": None,
            "checksums": {}, "license_url": None}


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))  # 第84轮：避免 Windows 文本模式写 CRLF
    return path


def _blob(text: str) -> str:
    return prov.git_blob_sha1(text.encode("utf-8"))


def _by_path(ledger: dict) -> dict[str, dict]:
    return {e["path"]: e for e in ledger["entries"]}


# ── 哈希基元 ─────────────────────────────────────────────────────
def test_git_blob_sha1_known_vectors():
    assert prov.git_blob_sha1(b"") == "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"
    assert prov.git_blob_sha1(b"hello\n") == "ce013625030ba8dba906f756967f9e9ca394464a"


def test_normalized_hash_ignores_whitespace():
    assert prov.normalized_sha256(b"a b\n\tc") == prov.normalized_sha256(b"abc")
    assert prov.normalized_sha256(b"\xff\xfe\x00") is None


# ── 四级来源状态 ─────────────────────────────────────────────────
def test_declared_and_undeclared_classification(tmp_path):
    own = "def solve():\n    return 42\n" * 2
    copied = "print('vendored library code here')\n" * 2
    _write(tmp_path / "src" / "main.py", own)
    _write(tmp_path / "third_party" / "lib" / "lib.py", copied)
    _write(tmp_path / "third_party" / "lib" / "LICENSE", "MIT License text\n")

    client = FakeClient({_blob(copied): _known(_blob(copied))})
    ledger = prov.scan(tmp_path, client=client)
    by = _by_path(ledger)
    assert by["src/main.py"]["status"] == prov.ST_SELF_WRITTEN
    assert by["third_party/lib/lib.py"]["status"] == prov.ST_DECLARED_UPSTREAM
    assert by["third_party/lib/lib.py"]["evidence"]["declared_root"] == "third_party/lib"
    assert by["third_party/lib/lib.py"]["evidence"]["swhid"].startswith("swh:1:cnt:")
    assert ledger["verdict"] == prov.VERDICT_PASS
    assert ledger["flags"] == []


def test_undeclared_match_is_flag(tmp_path):
    copied = "some library content that is clearly long enough for scanning\n"
    _write(tmp_path / "src" / "stolen.py", copied)
    client = FakeClient({_blob(copied): _known(_blob(copied))})
    ledger = prov.scan(tmp_path, client=client)
    entry = _by_path(ledger)["src/stolen.py"]
    assert entry["status"] == prov.ST_UNDECLARED_MATCH
    assert entry["evidence"]["swhid"] == f"swh:1:cnt:{_blob(copied)}"
    assert ledger["verdict"] == prov.VERDICT_FLAGS
    assert ledger["flags"] == ["src/stolen.py"]
    assert "FLAGS_FOUND" in prov.summary_text(ledger)


def test_vendor_without_evidence_is_flag(tmp_path):
    copied = "vendored code without any license or manifest evidence here\n"
    _write(tmp_path / "vendor" / "x.py", copied)
    client = FakeClient({_blob(copied): _known(_blob(copied))})
    ledger = prov.scan(tmp_path, client=client)
    entry = _by_path(ledger)["vendor/x.py"]
    assert entry["status"] == prov.ST_UNDECLARED_MATCH
    assert "缺少许可/清单声明证据" in entry["note"]


def test_vendored_unmatched_is_not_self_written(tmp_path):
    text = "vendored but locally modified content longer than the minimum size\n"
    _write(tmp_path / "third_party" / "l" / "m.py", text)
    _write(tmp_path / "third_party" / "l" / "LICENSE", "MIT\n")
    ledger = prov.scan(tmp_path, client=FakeClient())
    entry = _by_path(ledger)["third_party/l/m.py"]
    assert entry["status"] == prov.ST_VENDORED_UNMATCHED
    assert ledger["verdict"] == prov.VERDICT_PASS


# ── 失败语义：绝不把「没查成」写成 PASS ──────────────────────────
def test_network_error_never_passes(tmp_path):
    for i in range(2):
        _write(tmp_path / f"f{i}.py", f"print('content number {i} long enough')\n")
    ledger = prov.scan(tmp_path, client=FakeClient(error="NETWORK: timeout"))
    assert ledger["verdict"] == prov.VERDICT_INCOMPLETE
    assert ledger["summary"][prov.ST_NOT_QUERIED] == 2
    assert all(e["status"] == prov.ST_NOT_QUERIED for e in ledger["entries"])


def test_aborts_after_consecutive_network_errors(tmp_path):
    for i in range(6):
        _write(tmp_path / f"f{i}.py", f"print('file number {i} long enough content')\n")
    ledger = prov.scan(tmp_path, client=FakeClient(error="NETWORK: down"))
    assert ledger["summary"]["aborted_after_network_errors"] is True
    assert ledger["summary"]["total_files"] == 6
    notes = [e["note"] for e in ledger["entries"]]
    assert notes[:3] == ["NETWORK: down"] * 3
    assert all(n == "SCAN_ABORTED_AFTER_NETWORK_ERRORS" for n in notes[3:])


# ── 跳过与排除规则 ───────────────────────────────────────────────
def test_license_config_and_manifests_excluded_without_query(tmp_path):
    _write(tmp_path / "LICENSE", "AGPL-3.0 full text placeholder\n")
    _write(tmp_path / "package-lock.json", "{}\n")
    _write(tmp_path / ".gitignore", "*.pyc\n")
    _write(tmp_path / "SHA256SUMS.txt", "deadbeef  file\n")
    client = FakeClient()
    ledger = prov.scan(tmp_path, client=client)
    assert all(e["status"] == prov.ST_EXCLUDED for e in ledger["entries"])
    assert client.calls == [], "排除项不得发起网络查询"


def test_small_and_binary_files_skipped(tmp_path):
    _write(tmp_path / "tiny.py", "x=1\n")
    (tmp_path / "bin.dat").write_bytes(b"\x00" * 64)
    ledger = prov.scan(tmp_path, client=FakeClient())
    by = _by_path(ledger)
    assert by["tiny.py"]["status"] == prov.ST_SKIPPED_SMALL
    assert by["bin.dat"]["status"] == prov.ST_SKIPPED_BINARY


def test_pruned_directories_not_scanned(tmp_path):
    _write(tmp_path / "node_modules" / "pkg" / "index.js", "console.log('x')\n" * 3)
    _write(tmp_path / ".git" / "config", "[core]\n" * 10)
    ledger = prov.scan(tmp_path, client=FakeClient())
    assert ledger["entries"] == []


# ── 「一个文件都没比对过」绝不写成 PASS（第 74 轮补） ──────────────
def test_empty_directory_is_incomplete_not_pass(tmp_path):
    ledger = prov.scan(tmp_path, client=FakeClient())
    assert ledger["summary"]["total_files"] == 0
    assert ledger["verdict"] == prov.VERDICT_INCOMPLETE


def test_all_excluded_or_skipped_is_incomplete_not_pass(tmp_path):
    _write(tmp_path / "LICENSE", "AGPL-3.0 full text placeholder\n")
    _write(tmp_path / "package-lock.json", "{}\n")
    _write(tmp_path / "tiny.py", "x=1\n")
    (tmp_path / "bin.dat").write_bytes(b"\x00" * 64)
    ledger = prov.scan(tmp_path, client=FakeClient())
    assert ledger["summary"]["total_files"] == 4
    assert ledger["summary"][prov.ST_UNDECLARED_MATCH] == 0
    assert ledger["verdict"] == prov.VERDICT_INCOMPLETE


# ── 截断与离线重放 ───────────────────────────────────────────────
def test_max_files_truncation_marks_incomplete(tmp_path):
    for i in range(3):
        _write(tmp_path / f"f{i}.py", f"print('file number {i} with enough content')\n")
    ledger = prov.scan(tmp_path, client=FakeClient(), max_files=2)
    assert ledger["summary"]["truncated_by_max_files"] is True
    assert ledger["summary"]["total_files"] == 2
    assert ledger["verdict"] == prov.VERDICT_INCOMPLETE


def test_offline_replay_matches_recorded_status(tmp_path):
    repo = tmp_path / "repo"
    _write(repo / "a.py", "self written content that is long enough to scan\n")
    first = prov.scan(repo, client=FakeClient())
    ledger_path = tmp_path / "ledger.json"
    prov.write_ledger(first, ledger_path)

    replayed = prov.scan(repo, offline_ledger=ledger_path)
    assert replayed["mode"] == "OFFLINE_REPLAY"
    assert replayed["entries"][0]["status"] == prov.ST_SELF_WRITTEN
    assert replayed["verdict"] == prov.VERDICT_PASS


def test_replay_miss_marks_incomplete(tmp_path):
    repo = tmp_path / "repo"
    _write(repo / "a.py", "self written content that is long enough to scan\n")
    first = prov.scan(repo, client=FakeClient())
    ledger_path = tmp_path / "ledger.json"
    prov.write_ledger(first, ledger_path)

    _write(repo / "new.py", "brand new file content that was never scanned\n")
    replayed = prov.scan(repo, offline_ledger=ledger_path)
    assert replayed["summary"][prov.ST_REPLAY_MISS] == 1
    assert replayed["verdict"] == prov.VERDICT_INCOMPLETE


def test_scan_requires_directory(tmp_path):
    with pytest.raises(ValueError):
        prov.scan(tmp_path / "missing")


# ── MCP 接线 ─────────────────────────────────────────────────────
def test_mcp_registers_provenance_tool():
    from polyglotlab import mcp_server
    names = [t["name"] for t in mcp_server._TOOLS]
    assert "provenance_scan" in names
    # 第 61 轮起加入复现线工具（repro_audit / repro_env），不再写死工具总数；
    # 本测试只守住"来源工具必须在注册表里"这一事实。
    assert len(mcp_server._TOOLS) >= 6


def test_mcp_provenance_handler_offline(tmp_path):
    from polyglotlab import mcp_server
    repo = tmp_path / "repo"
    _write(repo / "a.py", "self written content that is long enough to scan\n")
    first = prov.scan(repo, client=FakeClient())
    ledger_path = tmp_path / "ledger.json"
    prov.write_ledger(first, ledger_path)

    result = mcp_server._HANDLERS["provenance_scan"](
        {"path": str(repo), "offline_ledger": str(ledger_path)})
    assert result["status"] == "OK"
    assert result["verdict"] == prov.VERDICT_PASS
    assert result["mode"] == "OFFLINE_REPLAY"
