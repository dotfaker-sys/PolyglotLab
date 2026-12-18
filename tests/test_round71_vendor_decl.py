"""第 71 轮：声明根识别的真实世界修正——`_vendor`（pip 约定）与相似度判定联动。

背景：对 pypa/pip 实测时发现 pip 的 vendored 目录名是 `src/pip/_vendor`，
原 VENDOR_DIR_NAMES 只有 vendor/vendored/... → 声明齐全的 vendored requests
被误报为 UNDECLARED_SIMILAR。本测试锁定修复：
  - `_vendor` 且目录内有 LICENSE → 命中声明根 → DECLARED_UPSTREAM，不是红旗；
  - `_vendor` 但目录内无许可/清单证据 → 声明根不成立 → 仍按未声明处理；
  - 无声明目录 → 红旗不变（防过度放宽）。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from polyglotlab.layers import similarity

SRC = "\n".join(
    [f"def handler_{i}(payload):" for i in range(6)]
    + [f"    return payload.get('k{i}', {i}) * 2" for i in range(6)]
    + ["def run(p):", "    total = 0", "    for k in p:", "        total += p[k]",
       "    return total", ""])


def _mk(root: Path, vendor_sub: str, with_license: bool) -> None:
    corpus = root / "corpus"
    corpus.mkdir(parents=True)
    (corpus / "lib.py").write_text(SRC, encoding="utf-8")
    repo = root / "repo"
    v = repo / vendor_sub
    v.mkdir(parents=True)
    (v / "lib.py").write_text(SRC, encoding="utf-8")
    if with_license:
        (v / "LICENSE").write_text("MIT License\n", encoding="utf-8")
    own = repo / "own"
    own.mkdir()
    (own / "mine.py").write_text(
        "def my_func(x):\n    y = x + 1\n    z = y * 2\n    return z\n" * 5,
        encoding="utf-8")


def test_underscore_vendor_with_license_is_declared(tmp_path):
    _mk(tmp_path, "_vendor", with_license=True)
    r = similarity.scan_similarity(str(tmp_path / "repo"),
                                   [str(tmp_path / "corpus")], threshold=0.8)
    ents = [e for e in r["entries"] if e["path"].startswith("_vendor/")]
    assert ents and all(e["verdict"] == "DECLARED_UPSTREAM" for e in ents)
    assert r["verdict"] != "FLAGS_FOUND"


def test_underscore_vendor_without_license_still_flagged(tmp_path):
    _mk(tmp_path, "_vendor", with_license=False)
    r = similarity.scan_similarity(str(tmp_path / "repo"),
                                   [str(tmp_path / "corpus")], threshold=0.8)
    flagged = [f for f in r["flags"] if f["path"].startswith("_vendor/")]
    assert flagged, "无许可证据的 _vendor 不得被当成声明根"


def test_plain_dir_still_flagged(tmp_path):
    _mk(tmp_path, "noplain", with_license=True)
    r = similarity.scan_similarity(str(tmp_path / "repo"),
                                   [str(tmp_path / "corpus")], threshold=0.8)
    flagged = [f for f in r["flags"] if f["path"].startswith("noplain/")]
    assert flagged, "普通目录即使有 LICENSE 也不得冒充声明根"


def test_vendor_names_include_pip_convention():
    from polyglotlab.layers import provenance
    assert "_vendor" in provenance.VENDOR_DIR_NAMES
    assert "_vendored" in provenance.VENDOR_DIR_NAMES
