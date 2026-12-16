"""第 62 轮：相似度判定（抓改过的开源代码）+ 论文数字复现（numeric 声明）。

相似度用确定性 fixture 语料测试（不联网）；numeric 声明在沙箱内执行。
"""
from __future__ import annotations

import json

import pytest

from polyglotlab.layers import similarity
from polyglotlab.repro import pipeline
from polyglotlab.worker import sandbox as sbx

AVAILABLE = sbx.sandbox_available()[0]


def _orig_lines(n=40):
    return [f"value_{i} = compute_{i}(input_{i}) + offset_{i}" for i in range(n)]


def _write(p, lines):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.fixture()
def corpus(tmp_path):
    c = tmp_path / "corpus_oss"
    _write(c / "pkg" / "original.py", _orig_lines(40))
    _write(c / "LICENSE", ["MIT License"] * 20)  # boilerplate 应被跳过
    return c


def _target(tmp_path, keep: int, extra: int) -> object:
    lines = _orig_lines(keep) + [f"brand_new_{i} = totally_different_{i}" for i in range(extra)]
    d = tmp_path / f"target_{keep}_{extra}"
    _write(d / "copied.py", lines)
    return d


def test_similarity_flags_modified_copy(tmp_path, corpus):
    """90% 相同（改了一部分）且无声明 → UNDECLARED_SIMILAR 红旗。"""
    t = _target(tmp_path, keep=45, extra=5)
    led = similarity.scan_similarity(t, [str(corpus)], threshold=0.8)
    assert led["verdict"] == "FLAGS_FOUND"
    f = led["flags"][0]
    assert f["path"] == "copied.py" and f["similarity"] >= 0.8
    assert "original.py" in f["corpus"]


def test_similarity_below_threshold_not_flagged(tmp_path, corpus):
    """只有 ~50% 相同 → BELOW_THRESHOLD，不红旗，但如实记录数值。"""
    t = _target(tmp_path, keep=20, extra=20)
    led = similarity.scan_similarity(t, [str(corpus)], threshold=0.8)
    assert led["verdict"] == "PASS"
    assert led["flags"] == []
    assert any(e["verdict"] == "BELOW_THRESHOLD" for e in led["entries"])


def test_similarity_threshold_configurable(tmp_path, corpus):
    """阈值 0.7 时，同一份 ~70% 相似文件从 BELOW 变红（证明阈值可配、写入台账）。"""
    t = _target(tmp_path, keep=28, extra=12)  # 约 0.7
    led08 = similarity.scan_similarity(t, [str(corpus)], threshold=0.8)
    led07 = similarity.scan_similarity(t, [str(corpus)], threshold=0.7)
    assert led08["flags"] == []
    assert led07["verdict"] == "FLAGS_FOUND"
    assert led07["threshold"] == 0.7


def test_similarity_declared_vendored_not_flagged(tmp_path, corpus):
    """vendored 目录带 LICENSE 声明 → DECLARED_UPSTREAM，不红旗。"""
    t = tmp_path / "declared"
    _write(t / "vendor" / "pkg" / "copied.py", _orig_lines(40))
    _write(t / "vendor" / "pkg" / "LICENSE", ["MIT License"] * 20)
    led = similarity.scan_similarity(t, [str(corpus)], threshold=0.8)
    assert led["verdict"] == "PASS"
    assert any(e["verdict"] == "DECLARED_UPSTREAM" for e in led["entries"])


def test_similarity_small_files_skipped(tmp_path, corpus):
    t = tmp_path / "tiny"
    _write(t / "tiny.py", _orig_lines(5))
    led = similarity.scan_similarity(t, [str(corpus)], threshold=0.8)
    assert led["files_compared"] == 0 and led["verdict"] == "PASS"


def test_similarity_no_corpus_is_incomplete(tmp_path):
    t = _target(tmp_path, keep=40, extra=0)
    led = similarity.scan_similarity(t, [str(tmp_path / "nonexistent")])
    assert led["verdict"] == "INCOMPLETE"


def test_comment_only_changes_still_flagged(tmp_path, corpus):
    """只加整行注释（改了一行）→ 规范化后仍高度相似 → 红旗（补上 v1 的盲区）。"""
    lines = ["# 我加的一行注释"] + _orig_lines(40)
    t = tmp_path / "commented"
    _write(t / "core_modified.py", lines)
    led = similarity.scan_similarity(t, [str(corpus)], threshold=0.8)
    assert led["verdict"] == "FLAGS_FOUND"
    assert led["flags"][0]["similarity"] >= 0.95


# ---------- numeric 声明（论文数字复现通道） ----------
def _numeric_repo(tmp_path, *, tol: float):
    d = tmp_path / f"num_{tol}"
    d.mkdir()
    (d / "repro.claims.json").write_text(json.dumps({"claims": [
        {"id": "accuracy", "kind": "numeric",
         "command": ["/bin/sh", "-c", "echo 'accuracy=0.93'"],
         "expected": {"regex": r"accuracy=([0-9.]+)", "value": 0.92,
                      "tolerance": tol}}]}), encoding="utf-8")
    return d


@pytest.mark.skipif(not AVAILABLE, reason="bwrap 不可用")
def test_numeric_claim_match(tmp_path):
    rep = pipeline.reproduce(str(_numeric_repo(tmp_path, tol=0.02)),
                             out_root=str(tmp_path / "out"))
    c = rep["claims"][0]
    assert c["verdict"] == "MATCH" and c["actual"]["value"] == 0.93
    assert rep["conclusion"] == "REPRODUCED"


@pytest.mark.skipif(not AVAILABLE, reason="bwrap 不可用")
def test_numeric_claim_mismatch(tmp_path):
    rep = pipeline.reproduce(str(_numeric_repo(tmp_path, tol=0.005)),
                             out_root=str(tmp_path / "out"))
    assert rep["claims"][0]["verdict"] == "MISMATCH"
    # 仓库无锁 → 差值不归因实验方
    assert rep["conclusion"] == "INCONCLUSIVE_ENV"


def test_mcp_provenance_schema_accepts_corpus():
    from polyglotlab import mcp_server
    tool = next(t for t in mcp_server._TOOLS if t["name"] == "provenance_scan")
    props = tool["inputSchema"]["properties"]
    assert "corpus" in props and "similarity_threshold" in props
