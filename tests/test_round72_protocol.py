"""第 72 轮：核对规程的自动化测试（含对抗场景）。

背景：协议执行时发现真 bug——`third_party/LICENSE` + `third_party/attrslib/`（子目录
无自有许可）时，'最深命中目录'把父级声明遮掉，对抗测试（加声明→flag 消失）失败。
修复：_declared_root_for 只在 has_evidence 的候选里取最深。本测试锁定：
  1. 父级有 LICENSE、子目录无 → 仍算已声明（不是红旗）；
  2. 层层都无证据 → 红旗不变；
  3. 目录名不在 vendored 集合（即使有 LICENSE）→ 仍红旗；
  4. 双跑台账确定（同输入两次指纹一致）。
"""
from __future__ import annotations

import hashlib
import json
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


def _mk(tmp_path: Path, *, sub: str, license_at: Path | None) -> Path:
    corpus = tmp_path / "corpus"
    corpus.mkdir(parents=True)
    (corpus / "lib.py").write_text(SRC, encoding="utf-8")
    repo = tmp_path / "repo"
    lib = repo / sub
    lib.mkdir(parents=True)
    (lib / "lib.py").write_text(SRC, encoding="utf-8")
    if license_at is not None:
        lic = repo / license_at
        lic.parent.mkdir(parents=True, exist_ok=True)
        lic.write_text("MIT License\n", encoding="utf-8")
    return repo


def test_parent_license_covers_nested_dir(tmp_path):
    repo = _mk(tmp_path, sub="third_party/attrslib", license_at=Path("third_party/LICENSE"))
    r = similarity.scan_similarity(repo, [str(tmp_path / "corpus")], threshold=0.8)
    ents = [e for e in r["entries"] if e["path"].startswith("third_party/")]
    assert ents and all(e["verdict"] == "DECLARED_UPSTREAM" for e in ents)
    assert r["flags"] == []


def test_no_evidence_anywhere_still_flagged(tmp_path):
    repo = _mk(tmp_path, sub="third_party/attrslib", license_at=None)
    r = similarity.scan_similarity(repo, [str(tmp_path / "corpus")], threshold=0.8)
    assert r["flags"], "无任何证据时不得视为声明根"


def test_non_vendor_dir_with_license_still_flagged(tmp_path):
    repo = _mk(tmp_path, sub="mylib", license_at=Path("mylib/LICENSE"))
    r = similarity.scan_similarity(repo, [str(tmp_path / "corpus")], threshold=0.8)
    assert r["flags"], "目录名不在 vendored 集合时，LICENSE 不能冒充声明"


def test_two_runs_identical(tmp_path):
    repo = _mk(tmp_path, sub="third_party/x", license_at=Path("third_party/LICENSE"))
    corpus = [str(tmp_path / "corpus")]

    def fp(led: dict) -> str:
        keep = {"verdict": led["verdict"], "files_compared": led["files_compared"],
                "counts": led["counts"],
                "entries": [{k: e[k] for k in ("path", "verdict", "similarity")}
                            for e in led["entries"]]}
        return hashlib.sha256(json.dumps(keep, sort_keys=True).encode()).hexdigest()

    r1 = similarity.scan_similarity(repo, corpus, threshold=0.8)
    r2 = similarity.scan_similarity(repo, corpus, threshold=0.8)
    assert fp(r1) == fp(r2)
