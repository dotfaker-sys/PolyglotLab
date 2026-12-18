"""第 73 轮：真实布局的许可证据识别（dist-info 两种布局）+ ansicolors 型缺口。

真实世界布局：
  pip        _vendor/<pkg>/LICENSE
  setuptools _vendor/<pkg>-<ver>.dist-info/LICENSE（与包目录平级）
  pex        _vendored/<pkg>/<pkg>-<ver>.dist-info/licenses/LICENSE（嵌套）
规则：许可类文件才算证据；**光有 dist-info 元数据不算**（pex 的 ansicolors 只有
METADATA 的 License 字段、没有许可文本 —— 真实缺口）。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from polyglotlab.layers import provenance, similarity

SRC = "\n".join(
    [f"def handler_{i}(payload):" for i in range(6)]
    + [f"    return payload.get('k{i}', {i}) * 2" for i in range(6)]
    + ["def run(p):", "    total = 0", "    for k in p:", "        total += p[k]",
       "    return total", ""])


def _corpus(tmp_path: Path) -> Path:
    c = tmp_path / "corpus"
    c.mkdir()
    (c / "lib.py").write_text(SRC, encoding="utf-8")
    return c


def test_sibling_distinfo_license_counts(tmp_path):
    """setuptools 布局：license 在包目录的平级 dist-info 里。"""
    repo = tmp_path / "repo"
    lib = repo / "third_party" / "pkg"
    lib.mkdir(parents=True)
    (lib / "lib.py").write_text(SRC, encoding="utf-8")
    di = repo / "third_party" / "pkg-1.0.dist-info"
    di.mkdir()
    (di / "LICENSE").write_text("MIT\n", encoding="utf-8")
    r = similarity.scan_similarity(repo, [str(_corpus(tmp_path))], threshold=0.8)
    assert [e for e in r["entries"] if e["verdict"] != "BELOW_THRESHOLD"]
    assert all(e["verdict"] == "DECLARED_UPSTREAM" for e in r["entries"])
    assert r["flags"] == []


def test_nested_licenses_dir_counts(tmp_path):
    """pex 布局：dist-info/licenses/LICENSE 嵌套两层。"""
    repo = tmp_path / "repo"
    lib = repo / "third_party" / "pkg"
    lib.mkdir(parents=True)
    (lib / "lib.py").write_text(SRC, encoding="utf-8")
    lic = lib / "pkg-1.0.dist-info" / "licenses"
    lic.mkdir(parents=True)
    (lic / "LICENSE").write_text("ISC\n", encoding="utf-8")
    r = similarity.scan_similarity(repo, [str(_corpus(tmp_path))], threshold=0.8)
    assert r["flags"] == []
    assert all(e["verdict"] == "DECLARED_UPSTREAM" for e in r["entries"])


def test_distinfo_metadata_only_is_not_evidence(tmp_path):
    """ansicolors 型缺口：只有 dist-info/METADATA（License 字段），无许可文本 → 红旗。"""
    repo = tmp_path / "repo"
    lib = repo / "third_party" / "ansicolors"
    lib.mkdir(parents=True)
    (lib / "lib.py").write_text(SRC, encoding="utf-8")
    di = lib / "ansicolors-1.1.8.dist-info"
    di.mkdir()
    (di / "METADATA").write_text("Name: ansicolors\nLicense: ISC\n", encoding="utf-8")
    r = similarity.scan_similarity(repo, [str(_corpus(tmp_path))], threshold=0.8)
    assert r["flags"], "仅元数据字段不得充当许可文本证据"


def test_subtree_evidence_bounded(tmp_path):
    """深度受限：声明根下过深（>4 层）的许可文件不作为证据，防误放行。"""
    deep = tmp_path / "repo" / "third_party" / "a" / "b" / "c" / "d" / "e"
    deep.mkdir(parents=True)
    (deep / "LICENSE").write_text("MIT\n", encoding="utf-8")
    found = provenance._license_evidence_in_subtree(tmp_path / "repo" / "third_party")
    assert found == []
