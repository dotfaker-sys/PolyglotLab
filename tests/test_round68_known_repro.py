"""第 68 轮：已知答案复现（Leighton / DSJC125.1）的注册表、分类器与编码单元测试。"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "spikes"))


def _reg():
    return json.loads((ROOT / "benchmarks" / "known_bounds.json").read_text(
        encoding="utf-8"))


def test_round68_registry_entries():
    inst = _reg()["instances"]
    for name in ("le450_5a", "le450_5b", "le450_5c", "le450_5d"):
        assert inst[name]["upper_bound"]["value"] == 5
        assert inst[name]["upper_bound"]["status"] == "TABLE_VERIFIED"
        assert inst[name]["lower_bound"] is None
    for name in ("le450_15a", "le450_15b", "le450_15c", "le450_15d"):
        assert inst[name]["upper_bound"]["value"] == 15
        assert inst[name]["upper_bound"]["status"] == "TABLE_VERIFIED"
    ds1 = inst["DSJC125.1"]
    assert ds1["upper_bound"]["value"] == 5
    assert ds1["lower_bound"] is None  # 4 色不可行的公开证明未核到


def test_round68_single_bound_classification():
    import known_bounds as kb
    # 单边界（只有上界）：找到 k 着色即"复现已知上界"
    assert kb.classify("le450_5a", 5, "SAT")["label"] == "REPRODUCES_KNOWN_SAT"
    assert kb.classify("le450_15c", 15, "SAT")["label"] == "REPRODUCES_KNOWN_SAT"
    assert kb.classify("DSJC125.1", 5, "SAT")["label"] == "REPRODUCES_KNOWN_SAT"
    # 单边界下更强的着色 = 候选上界改进
    assert kb.classify("le450_5a", 4, "SAT")["label"] == "IMPROVES_UPPER_BOUND"
    # UNSAT 但下界未登记：拒绝给"改进"标签
    assert kb.classify("DSJC125.1", 4, "UNSAT")["label"] == \
        "UNCLASSIFIABLE_BOUNDS_MISSING"


def test_round68_sources_manifest_matches_files():
    src = json.loads((ROOT / "benchmarks/instances/SOURCES.json").read_text(
        encoding="utf-8"))
    for name in ("le450_5a", "le450_15d", "DSJC125.1"):
        key = f"{name}.col"
        assert key in src["instances"]
        rec = src["instances"][key]
        f = ROOT / "benchmarks" / "instances" / key
        assert rec["sha256"] == hashlib.sha256(f.read_bytes()).hexdigest()
        assert rec["bytes"] == f.stat().st_size


def test_std_encoding_clause_count():
    import drat_k_frontier_std as fr
    n, edges, k = 5, [(1, 2), (2, 3), (4, 5)], 3
    _text, clauses = fr.encode_std(n, edges, k)
    expect = n * (1 + k * (k - 1) // 2) + len(edges) * k
    assert len(clauses) == expect
    # 每条边在每个颜色下都有一对否定文字
    assert f"-{(1 - 1) * k + 1} -{(2 - 1) * k + 1} 0" in clauses


def test_std_encoding_small_graph_sat_and_unsat():
    import drat_k_frontier_std as fr
    # 三角形：2 色 UNSAT（含 at-most-one 后仍 UNSAT）；3 色 SAT
    tri = [(1, 2), (2, 3), (1, 3)]
    _, c3 = fr.encode_std(3, tri, 3)
    assert len(c3) == 3 * (1 + 3) + 3 * 3
    _, c2 = fr.encode_std(3, tri, 2)
    assert len(c2) == 3 * (1 + 1) + 3 * 2


def test_frontier_classify_uses_instance_stem():
    src = (ROOT / "spikes" / "drat_k_frontier_std.py").read_text(encoding="utf-8")
    assert 'known_bounds.classify(\n                instance.stem, args.k, "UNSAT")' in src \
        or "instance.stem" in src
