"""第 64 轮：文献已知界对照（known_bounds）+ 下界冲锋工具（对称规范化）单元测试。"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
import sys

sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "spikes"))


def _frontier():
    spec = importlib.util.spec_from_file_location(
        "drat_k_frontier", ROOT / "spikes" / "drat_k_frontier.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------- 文献界分类 ----------
def test_registry_integrity():
    reg = json.loads((ROOT / "benchmarks" / "known_bounds.json").read_text(
        encoding="utf-8"))
    inst = reg["instances"]["DSJC125.5"]
    lb = inst["lower_bound"]
    ub = inst["upper_bound"]
    assert lb["value"] == 13 and lb["source"] and lb["quote"]
    assert ub["value"] == 17 and ub["source"]
    assert lb["value"] <= ub["value"]


def test_classify_reproduction_and_frontier():
    import known_bounds as kb
    # k=10 恰为团数，也在文献 LB(13) 内 → 复现
    assert kb.classify("DSJC125.5", 10, "UNSAT")["label"] == "REPRODUCES_KNOWN_UNSAT"
    assert kb.classify("DSJC125.5", 13, "UNSAT")["label"] == "REPRODUCES_KNOWN_UNSAT"
    # 14..16 机检 UNSAT = 改进下界（真正前沿）
    c = kb.classify("DSJC125.5", 14, "UNSAT")
    assert c["label"] == "IMPROVES_LOWER_BOUND" and "15" in c["note"]
    # 16 找到着色 = 改进上界
    assert kb.classify("DSJC125.5", 16, "SAT")["label"] == "IMPROVES_UPPER_BOUND"
    # 17 着色 = 复现已知上界
    assert kb.classify("DSJC125.5", 17, "SAT")["label"] == "REPRODUCES_KNOWN_SAT"
    # 18 UNSAT 与文献上界矛盾 → 强制复核
    assert kb.classify("DSJC125.5", 18, "UNSAT")["label"] == "INCONSISTENT_WITH_LITERATURE"


def test_classify_missing_bounds_refuses_improvement_labels():
    import known_bounds as kb
    out = kb.classify("DSJC125.1", 5, "UNSAT")
    assert out["label"] == "UNCLASSIFIABLE_BOUNDS_MISSING"
    assert kb.classify("NOPE", 3, "UNSAT")["label"] == "UNKNOWN_INSTANCE"


# ---------- 对称规范化（团 units） ----------
def test_add_units_updates_header():
    fr = _frontier()
    cnf = "p cnf 6 3\n1 2 0\n-1 3 0\n2 0\n"
    out, clauses = fr.add_units(cnf, [4, 5])
    lines = out.splitlines()
    assert lines[0] == "p cnf 6 5"
    assert lines[-2].strip() == "4 0" and lines[-1].strip() == "5 0"
    assert clauses == 5


def test_verify_clique_positive_and_negative():
    fr = _frontier()
    edges = [(1, 2), (1, 3), (2, 3), (3, 4)]
    assert fr.verify_clique(edges, [1, 2, 3]) is True
    assert fr.verify_clique(edges, [1, 2, 4]) is False


def test_fidelity_with_units_pass_and_fail():
    fr = _frontier()
    n, edges, k = 3, [(1, 2), (2, 3)], 3
    base, _ = fr.encode_cnf(n, edges, k)
    units = [(1, 1), (2, 2)]
    lits = [(v - 1) * k + c for v, c in units]
    with_units, _ = fr.add_units(base, lits)
    ok = fr.fidelity_with_units(with_units, n, edges, k, units)
    assert ok["status"] == "PASS"
    # 多塞一条未声明子句 → 判 FAIL
    tampered = with_units.replace("\np cnf",
                                  f"\n{999} 0\np cnf", 1) if False else \
        with_units + f"{999} 0\n"
    bad = fr.fidelity_with_units(tampered, n, edges, k, units)
    assert bad["status"] == "FAIL"


def test_symmetry_lemma_is_recorded_where_it_matters():
    src = (ROOT / "spikes" / "drat_k_frontier.py").read_text(encoding="utf-8")
    for anchor in ("颜色名置换", "UNSAT(F∧units) ⇒ UNSAT(F)", "clique_verified_pairwise_edges"):
        assert anchor in src
