"""PolyglotLab v1.7 首个闭环的测试金字塔（42 章）：L1/L2/L3/L4/L5。"""
import json
import os
import random
import tempfile
from dataclasses import replace

import pytest

from polyglotlab.adapters import get_adapter
from polyglotlab.adapters.base import RunConfig
from polyglotlab.capability import check
from polyglotlab.cli import cmd_compare, execute
from polyglotlab.contracts import (
    ProblemValidationError,
    ResultStatus,
    SolverResult,
    content_hash,
)
from polyglotlab.diff import compare
from polyglotlab.experiment import verify_bundle
from polyglotlab.frontend import load_problem
from polyglotlab.ir import build_ir
from polyglotlab.verifier import (
    corroborate_unsat,
    enumerate_all_solutions,
    verify_result,
    verify_solution,
)

EXAMPLES = os.path.join(os.path.dirname(__file__), "..", "examples")
Z3_OK = get_adapter("z3").health_check()[0]


def _ex(name):
    return os.path.join(EXAMPLES, name)


def _write(tmp_path, raw, name="case.json"):
    p = tmp_path / name
    p.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    return str(p)


def _base(**kw):
    raw = {"schema_version": "1.0.0", "problem_id": "t", "family": "graph-coloring",
           "mode": "decision", "colors": 3, "nodes": ["A", "B", "C"],
           "edges": [["A", "B"], ["B", "C"], ["C", "A"]], "seed": 20261207}
    raw.update(kw)
    return raw


# ---------- L1 单元 ----------
def test_canonical_hash_is_deterministic():
    a = {"b": 1, "a": [1, 2]}
    b = {"a": [1, 2], "b": 1}
    assert content_hash(a) == content_hash(b)
    assert content_hash(a).startswith("sha256:")


@pytest.mark.parametrize("bad", [
    _base(nodes=["A", "A"]),
    _base(edges=[["A", "A"]]),
    _base(edges=[["A", "Z"]]),
    _base(colors=0),
    _base(family="sat"),
    _base(mode="min_colors"),
    _base(schema_version="9.9.9"),
])
def test_frontend_rejects_invalid_contracts(tmp_path, bad):
    with pytest.raises(ProblemValidationError) as e:
        load_problem(_write(tmp_path, bad))
    assert e.value.diagnostics


def test_ir_normalizes_undirected_edges(tmp_path):
    p = load_problem(_write(tmp_path, _base(edges=[["B", "A"], ["A", "B"], ["C", "B"]])))
    ir = build_ir(p)
    assert ir.edges == (("A", "B"), ("B", "C"))
    assert ir.ir_schema_version == "graph-ir/1.0"


def test_native_dfs_and_independent_verifier():
    a = get_adapter("native-dfs")
    cfg = RunConfig(seed=20261207)
    ir = build_ir(load_problem(_ex("map-coloring-001.json")))
    r = a.run(a.lower(ir, cfg), cfg)
    assert r.status == ResultStatus.SAT
    assert verify_solution(ir, r.solution).status == "PASS"

    ir2 = build_ir(load_problem(_ex("triangle-k2-unsat.json")))
    r2 = a.run(a.lower(ir2, cfg), cfg)
    assert r2.status == ResultStatus.UNSAT
    assert corroborate_unsat(ir2).status == "PASS"


def test_timeout_is_never_reported_as_unsat():
    a = get_adapter("native-dfs")
    ir = build_ir(load_problem(_ex("map-coloring-001.json")))
    cfg = RunConfig(max_nodes_explored=1)
    r = a.run(a.lower(ir, cfg), cfg)
    assert r.status == ResultStatus.TIMEOUT
    assert verify_result(ir, r).status == "NOT_APPLICABLE"


def test_verifier_is_independent_of_lowering():
    ir = build_ir(load_problem(_ex("map-coloring-001.json")))
    bad = {"A": 0, "B": 0, "C": 2}          # A-B 冲突
    rep = verify_solution(ir, bad)
    assert rep.status == "FAIL"
    assert any("两端颜色相同" in e for e in rep.details["errors"])
    assert rep.evidence_level.value == "V1"


def test_v2_complete_enumeration_and_v4_scope():
    ir = build_ir(load_problem(_ex("map-coloring-001.json")))
    sols, complete = enumerate_all_solutions(ir)
    assert complete and len(sols) == 6
    big = replace(ir, nodes=tuple(f"v{i}" for i in range(20)), num_colors=3)
    assert corroborate_unsat(big).status == "UNVERIFIED"   # 不伪装成已证明


# ---------- L2 契约 ----------
def test_capability_gate_returns_unsupported():
    ir = build_ir(load_problem(_ex("map-coloring-001.json")))
    assert check("unknown-backend", ir)[0] is False
    assert check("z3", replace(ir, mode="min_colors"))[0] is False
    assert check("native-dfs", replace(ir, ir_schema_version="graph-ir/9.9"))[0] is False


def test_adapter_contract_lifecycle_complete():
    for b in ("native-dfs", "z3", "ortools", "native-bfs", "souffle"):
        assert get_adapter(b).contract_check() == []


def test_result_status_enum_is_not_collapsed():
    assert len({s.value for s in ResultStatus}) == 8


# ---------- L3 端到端 ----------
def test_e2e_bundle_verify_and_report(tmp_path):
    out = str(tmp_path / "out")
    a = execute(_ex("map-coloring-001.json"), "native-dfs", RunConfig(), out)
    assert a["result"].status == ResultStatus.SAT
    assert a["verification"].status == "PASS"
    chk = verify_bundle(a["bundle_path"])
    assert chk["status"] == "PASS" and chk["checked_files"] >= 10
    assert "证据等级" in a["report_md"] and "单次运行" in a["report_md"]
    assert os.path.isfile(os.path.join(out, "experiments.sqlite3"))


def test_e2e_three_backends_and_compare(tmp_path):
    if not Z3_OK or not get_adapter("ortools").health_check()[0]:
        pytest.skip("Z3 / OR-Tools Evidence Card 或 spike 未通过，按基线不压缩验收")
    out = str(tmp_path / "out")
    res = cmd_compare(_ex("map-coloring-001.json"), RunConfig(), out)
    assert res["comparison"]["comparable"] is True
    assert res["comparison"]["agreement"] is True
    assert len(res["comparison"]["pairwise"]) == 3
    assert os.path.isdir(os.path.join(out, "comparisons"))


# ---------- L4 差分 / 属性 ----------
def test_diff_accepts_different_valid_solutions():
    ir = build_ir(load_problem(_ex("map-coloring-001.json")))
    def mk(sol, backend):
        return SolverResult("r", ir.problem_id, ir.problem_hash, {"id": backend},
                            ResultStatus.SAT, sol, None, {}, {"status": "PASS", "evidence_level": "V1"}, 1, {})
    rep = compare(ir, mk({"A": 0, "B": 1, "C": 2}, "a"),
                  mk({"A": 1, "B": 2, "C": 0}, "b"))
    assert rep["agreement"] is True and rep["solutions_may_differ"] is True


def test_diff_never_infers_unsat_from_timeout():
    ir = build_ir(load_problem(_ex("map-coloring-001.json")))
    def mk(status, backend):
        return SolverResult("r", ir.problem_id, ir.problem_hash, {"id": backend},
                            status, None, None, {}, {"status": "NOT_APPLICABLE"}, 1, {})
    rep = compare(ir, mk(ResultStatus.TIMEOUT, "a"), mk(ResultStatus.UNSAT, "b"))
    assert rep["comparable"] is False
    assert "不推断 UNSAT" in rep["reason"]


def test_100_seeded_random_instances(tmp_path):
    """9.1：固定 seed 的 100 个小规模随机图实例，差分 + 独立验证。"""
    if not Z3_OK:
        pytest.skip("Z3 未通过 spike；按白皮书延长周期而不是压缩验收")
    rnd = random.Random(20261207)
    failures = []
    for i in range(100):
        n = rnd.randint(1, 6)
        k = rnd.randint(1, 3)
        nodes = [f"v{j}" for j in range(n)]
        edges = [[f"v{x}", f"v{y}"] for x in range(n) for y in range(x + 1, n)
                 if rnd.random() < 0.5]
        ir = build_ir(load_problem(_write(tmp_path, _base(
            problem_id=f"seed-{i}", colors=k, nodes=nodes, edges=edges), f"s{i}.json")))
        cfg = RunConfig(seed=20261207)
        a = get_adapter("native-dfs"); b = get_adapter("z3")
        ra = a.run(a.lower(ir, cfg), cfg)
        rb = b.run(b.lower(ir, cfg), cfg)
        if ra.status != rb.status:
            failures.append({"i": i, "native": ra.status.value, "z3": rb.status.value})
            continue
        for r in (ra, rb):
            if r.status == ResultStatus.SAT:
                assert verify_solution(ir, r.solution).status == "PASS"
            elif r.status == ResultStatus.UNSAT:
                assert corroborate_unsat(ir).status == "PASS"
    if failures:
        (tmp_path / "counterexamples.json").write_text(json.dumps(failures), encoding="utf-8")
    assert not failures


def test_hypothesis_property_verifier_rejects_invalid_colorings():
    pytest.importorskip("hypothesis")
    from hypothesis import given, settings
    from hypothesis import strategies as st

    @settings(max_examples=50, deadline=None, derandomize=True)
    @given(n=st.integers(1, 5), k=st.integers(1, 3), es=st.integers(0, 100000))
    def prop(n, k, es):
        r = random.Random(es)
        nodes = [f"v{i}" for i in range(n)]
        edges = [[f"v{i}", f"v{j}"] for i in range(n) for j in range(i + 1, n)
                 if r.random() < 0.5]
        with tempfile.TemporaryDirectory() as d:
            ir = build_ir(load_problem(_write(__import__("pathlib").Path(d), _base(
                colors=k, nodes=nodes, edges=edges))))
            bad = {v: 0 for v in nodes}
            if edges:
                assert verify_solution(ir, bad).status == "FAIL"
    prop()


# ---------- L5 故障注入 ----------
def test_missing_backend_is_explicit_unsupported(tmp_path, monkeypatch):
    import polyglotlab.adapters.z3_adapter as mod
    monkeypatch.setattr(mod, "z3", None)
    out = execute(_ex("map-coloring-001.json"), "z3", RunConfig(), str(tmp_path / "out"))
    assert out["result"].status == ResultStatus.UNSUPPORTED
    assert out["verification"].status == "NOT_APPLICABLE"
    assert verify_bundle(out["bundle_path"])["status"] == "PASS"


def test_corrupted_bundle_is_detected(tmp_path):
    out = execute(_ex("path4.json"), "native-dfs", RunConfig(), str(tmp_path / "out"))
    with open(os.path.join(out["bundle_path"], "result.json"), "a", encoding="utf-8") as f:
        f.write("tampered")
    chk = verify_bundle(out["bundle_path"])
    assert chk["status"] == "FAIL" and "result.json" in chk["corrupted"]
