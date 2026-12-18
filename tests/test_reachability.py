from pathlib import Path

"""第二个问题族「关系可达性」验收（基线三 / 11 章 G3 / 42 章测试金字塔）。

核心纪律：Soufflé G3 未通过 → 只有 Native BFS 一条执行路径；
单路径比较必须返回 comparable=false / agreement=None，不得伪装成差分验收。
"""
import json
import os
import random

import pytest

from polyglotlab.adapters import get_adapter
from polyglotlab.adapters.base import RunConfig
from polyglotlab.cli import cmd_compare_reach, execute_reach
from polyglotlab.contracts import (
    REACHABILITY_SEMANTIC_CONTRACT,
    ProblemValidationError,
    ResultStatus,
)
from polyglotlab.experiment import verify_bundle
from polyglotlab.frontend import load_reachability_problem
from polyglotlab.ir import build_reachability_ir
from polyglotlab.verifier import (
    corroborate_unreachable,
    independent_reachability_status,
    verify_reachability_result,
    verify_reachability_witness,
)

ROOT = os.path.join(os.path.dirname(__file__), "..")
EXAMPLES = os.path.join(ROOT, "examples")


def _ex(name):
    return os.path.join(EXAMPLES, name)


def _ir(name):
    return build_reachability_ir(load_reachability_problem(_ex(name)))


def _write(tmp_path, raw, name="r.json"):
    p = tmp_path / name
    p.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    return str(p)


def _base(**kw):
    raw = {"schema_version": "1.0.0", "problem_id": "r", "family": "reachability",
           "mode": "decision", "nodes": ["s", "a", "t"],
           "edges": [["s", "a"], ["a", "t"]],
           "source": "s", "target": "t", "seed": 20261207}
    raw.update(kw)
    return raw


# ---------- L1 契约与 IR ----------
def test_semantic_contract_and_schema_assets():
    assert REACHABILITY_SEMANTIC_CONTRACT["family"] == "reachability"
    assert "长度为 0" in REACHABILITY_SEMANTIC_CONTRACT["statement"]
    schema = os.path.join(ROOT, "docs", "contracts", "reachability_problem.schema.json")
    s = json.loads(Path(schema).read_text(encoding="utf-8"))
    assert s["properties"]["family"]["const"] == "reachability"
    assert "source" in s["required"] and "target" in s["required"]


@pytest.mark.parametrize("bad", [
    _base(family="graph-coloring"),
    _base(mode="shortest_path"),
    _base(source="Z"),
    _base(target="Z"),
    _base(edges=[["s", "Z"]]),
    _base(nodes=["s", "s", "t"]),
    _base(schema_version="9.9.9"),
])
def test_frontend_rejects_invalid_contracts(tmp_path, bad):
    with pytest.raises(ProblemValidationError) as e:
        load_reachability_problem(_write(tmp_path, bad))
    assert e.value.diagnostics


def test_ir_preserves_direction_and_hash_is_stable(tmp_path):
    ir = build_reachability_ir(load_reachability_problem(
        _write(tmp_path, _base(edges=[["t", "s"], ["t", "s"], ["s", "a"]]))))
    assert ir.edges == (("s", "a"), ("t", "s"))       # 有向，不做端点排序
    assert ir.ir_schema_version == "reachability-ir/1.0"
    ir2 = build_reachability_ir(load_reachability_problem(
        _write(tmp_path, _base(edges=[["s", "a"], ["t", "s"]]), "r2.json")))
    assert ir.semantic_contract_hash == ir2.semantic_contract_hash


# ---------- Native BFS + 独立验证器 ----------
@pytest.mark.parametrize("name", ["reach-chain-001.json", "reach-cycle-001.json"])
def test_native_bfs_sat_path_witness_and_v1(name):
    ir = _ir(name)
    a = get_adapter("native-bfs")
    cfg = RunConfig()
    r = a.run(a.lower(ir, cfg), cfg)
    assert r.status == ResultStatus.SAT
    assert r.solution["path"][0] == ir.source and r.solution["path"][-1] == ir.target
    assert verify_reachability_witness(ir, r.solution).status == "PASS"
    assert verify_reachability_result(ir, r).evidence_level.value == "V1"
    assert independent_reachability_status(ir) == "SAT"


def test_native_bfs_unsat_and_v4_corroboration():
    ir = _ir("reach-unreachable-001.json")
    a = get_adapter("native-bfs")
    r = a.run(a.lower(ir, RunConfig()), RunConfig())
    assert r.status == ResultStatus.UNSAT and r.solution is None
    assert corroborate_unreachable(ir).status == "PASS"
    assert verify_reachability_result(ir, r).evidence_level.value == "V4"
    assert independent_reachability_status(ir) == "UNSAT"


def test_self_query_is_zero_length_reachable():
    ir = _ir("reach-self-001.json")
    a = get_adapter("native-bfs")
    r = a.run(a.lower(ir, RunConfig()), RunConfig())
    assert r.status == ResultStatus.SAT and r.solution == {"path": ["s"]}
    assert verify_reachability_witness(ir, r.solution).status == "PASS"


def test_witness_checker_rejects_forged_path():
    ir = _ir("reach-chain-001.json")
    for forged in ({"path": ["s", "t"]}, {"path": ["a", "s", "a", "b", "t"]}, None, {}):
        assert verify_reachability_witness(ir, forged).status == "FAIL"


def test_budget_exceeded_is_timeout_not_unsat(tmp_path):
    out = execute_reach(_ex("reach-chain-001.json"), "native-bfs",
                        RunConfig(max_nodes_explored=0), str(tmp_path / "out"))
    assert out["result"].status == ResultStatus.TIMEOUT
    assert out["result"].status is not ResultStatus.UNSAT
    assert out["verification"].status == "NOT_APPLICABLE"


def test_independent_closure_matches_bfs_on_100_random_graphs(tmp_path):
    """L4 属性：Floyd–Warshall 独立 oracle 与正向 BFS 在 100 个随机有向图一致。"""
    rnd = random.Random(20261207)
    failures = []
    for i in range(100):
        n = rnd.randint(1, 8)
        nodes = [f"v{j}" for j in range(n)]
        edges = [[f"v{x}", f"v{y}"] for x in range(n) for y in range(n)
                 if rnd.random() < 0.25]
        s, t = rnd.choice(nodes), rnd.choice(nodes)
        ir = build_reachability_ir(load_reachability_problem(_write(
            tmp_path, _base(problem_id=f"rnd-{i}", nodes=nodes, edges=edges,
                            source=s, target=t), f"rnd{i}.json")))
        oracle = independent_reachability_status(ir)
        a = get_adapter("native-bfs")
        r = a.run(a.lower(ir, RunConfig()), RunConfig())
        got = "SAT" if r.status == ResultStatus.SAT else "UNSAT"
        if got != oracle or verify_reachability_result(ir, r).status != "PASS":
            failures.append({"i": i, "oracle": oracle, "bfs": got})
    if failures:
        (tmp_path / "counterexamples.json").write_text(json.dumps(failures), encoding="utf-8")
    assert not failures


# ---------- Soufflé：G3 PASS + G4 真实执行 ----------
SOUFFLE_OK = get_adapter("souffle").health_check()[0]


@pytest.mark.skipif(
    not SOUFFLE_OK,
    reason="souffle 不可用（vendored Linux ELF；非 Linux 按设计跳过）")
def test_souffle_health_check_and_evidence_card():
    ok, msg = get_adapter("souffle").health_check()
    assert ok, msg
    card = Path(os.path.join(ROOT, "backend-references", "souffle.yaml")).read_text(encoding="utf-8")
    for token in ("UPL-1.0", "g3_spike", "status: PASS", "vendored-userland-build",
                  "witness_source", "rollback_path", "UNVERIFIED"):
        assert token in card
    src = json.loads(Path(os.path.join(ROOT, "spikes", "souffle_source_probe.json")).read_text(encoding="utf-8"))
    assert src["license"]["license_detected"] == "UPL-1.0"
    assert src["source"]["tarball_sha256"].startswith("5d009ad6")
    # 第 13 轮：commit_sha 已由双 API 源转正，不得再退化成 UNVERIFIED
    assert "commit_sha: \"5682a9f12e2668ecdd26348fe63cc508bc0fcf47\"" in card
    tag = json.loads(Path(os.path.join(ROOT, "spikes", "souffle_tag_probe.json")).read_text(encoding="utf-8"))
    assert tag["cross_check_match"] is True and tag["status"] == "VERIFIED_DUAL_API_SOURCE"
    assert len(tag["commit_sha"]) == 40
    # 第 14 轮：官方 release 校验链由用户代下转正，不得再退化成 UNVERIFIED
    assert "official_sha512_status: \"VERIFIED" in card
    assert "official_release_evidence:" in card
    assert "6/6 OK" in card
    inst = json.loads(Path(os.path.join(ROOT, "spikes", "souffle_install_result.json")).read_text(encoding="utf-8"))
    assert inst["status"] == "PASS"
    assert all(inst["checks"].values())
    assert inst["installation"]["sha256"].startswith("ae6730cb")


@pytest.mark.skipif(not SOUFFLE_OK, reason="Soufflé G3 未通过")
@pytest.mark.parametrize("name,expected", [
    ("reach-chain-001.json", ResultStatus.SAT),
    ("reach-unreachable-001.json", ResultStatus.UNSAT),
    ("reach-cycle-001.json", ResultStatus.SAT),
    ("reach-self-001.json", ResultStatus.SAT),
])
def test_souffle_four_samples_match_contract(name, expected):
    ir = _ir(name)
    a = get_adapter("souffle")
    cfg = RunConfig()
    r = a.run(a.lower(ir, cfg), cfg)
    assert r.status == expected
    assert r.backend["tag"] == "2.5"
    assert r.metrics["souffle_exit_code"] == 0
    assert verify_reachability_result(ir, r).status == "PASS"
    if r.status == ResultStatus.SAT:
        assert verify_reachability_witness(ir, r.solution).status == "PASS"
        assert r.solution["witness_source"] == "platform-side-BFS-reconstruction"
        assert r.solution["backend_output"].startswith("reachable-relation-set")
        assert [ir.source, ir.target] == [r.solution["path"][0], r.solution["path"][-1]]
        assert any(d["diagnostic_id"] == "S017" for d in r.diagnostics)
    else:
        assert r.solution is None


@pytest.mark.skipif(not SOUFFLE_OK, reason="Soufflé G3 未通过")
def test_souffle_lowering_is_executable_datalog():
    ir = _ir("reach-chain-001.json")
    lm = get_adapter("souffle").lower(ir, RunConfig())
    prog = lm.metadata["datalog_program"]
    assert lm.metadata["execution_status"] == "EXECUTED_BY_SOUFFLE_ADAPTER"
    assert lm.metadata["syntax_verified_by_souffle"] is True
    for token in (".type Node <: symbol", ".decl node(", ".decl edge(", ".output reachable()",
                  "reachable(x, x) :- node(x).", "reachable(x, y) :- edge(x, z), reachable(z, y).",
                  'edge("s", "a").'):
        assert token in prog


@pytest.mark.skipif(not SOUFFLE_OK, reason="Soufflé G3 未通过")
def test_souffle_timeout_is_never_unsat():
    ir = _ir("reach-chain-001.json")
    a = get_adapter("souffle")
    r = a.run(a.lower(ir, RunConfig(timeout_ms=0)), RunConfig(timeout_ms=0))
    assert r.status == ResultStatus.TIMEOUT
    assert r.status is not ResultStatus.UNSAT
    assert r.solution is None
    assert "绝不推断为 UNSAT" in r.diagnostics[0]["message"]


@pytest.mark.skipif(not SOUFFLE_OK, reason="Soufflé G3 未通过")
def test_souffle_rejects_unsupported_symbol_names(tmp_path):
    ir = build_reachability_ir(load_reachability_problem(_write(
        tmp_path, _base(nodes=['s"x', "t"], edges=[['s"x', "t"]],
                        source='s"x', target="t"))))
    a = get_adapter("souffle")
    r = a.run(a.lower(ir, RunConfig()), RunConfig())
    assert r.status == ResultStatus.UNSUPPORTED
    assert "SYMBOL_UNSUPPORTED" in r.diagnostics[0]["message"]


def test_souffle_missing_evidence_is_still_gated(monkeypatch, tmp_path):
    """故障注入：G3 结果不可读时必须退回 UNSUPPORTED，不伪造双路径。"""
    import polyglotlab.adapters.souffle_adapter as mod
    monkeypatch.setattr(mod, "SPIKE_RESULT", str(tmp_path / "missing.json"))
    ir = _ir("reach-chain-001.json")
    a = mod.SouffleAdapter()
    assert a.health_check()[0] is False
    r = a.run(a.lower(ir, RunConfig()), RunConfig())
    assert r.status == ResultStatus.UNSUPPORTED
    assert "EVIDENCE_GATE" in r.diagnostics[0]["message"] or "缺少" in r.diagnostics[0]["message"]


# ---------- 差分：双路径验收 ----------
@pytest.mark.skipif(not SOUFFLE_OK, reason="Soufflé G3 未通过")
@pytest.mark.parametrize("name", ["reach-chain-001.json", "reach-unreachable-001.json",
                                  "reach-cycle-001.json", "reach-self-001.json"])
def test_reach_compare_two_backends_agree(tmp_path, name):
    out = cmd_compare_reach(_ex(name), RunConfig(), str(tmp_path / name.replace(".json", "")))
    c = out["comparison"]
    assert c["comparable"] is True
    assert c["agreement"] is True, c
    assert c["single_path"] is False
    assert len(c["pairwise"]) == 1
    assert set(c["backends"]) == {"native-bfs", "souffle"}


@pytest.mark.skipif(not SOUFFLE_OK, reason="Soufflé G3 未通过")
def test_100_seeded_graphs_two_backends_and_oracle(tmp_path):
    rnd = random.Random(20261207)
    failures = []
    for i in range(100):
        n = rnd.randint(1, 8)
        nodes = [f"v{j}" for j in range(n)]
        edges = [[f"v{x}", f"v{y}"] for x in range(n) for y in range(n)
                 if rnd.random() < 0.25]
        s, t = rnd.choice(nodes), rnd.choice(nodes)
        ir = build_reachability_ir(load_reachability_problem(_write(
            tmp_path, _base(problem_id=f"dual-{i}", nodes=nodes, edges=edges,
                            source=s, target=t), f"dual{i}.json")))
        cfg = RunConfig()
        results = []
        for b in ("native-bfs", "souffle"):
            a = get_adapter(b)
            results.append(a.run(a.lower(ir, cfg), cfg))
        st = [r.status for r in results]
        oracle = independent_reachability_status(ir)
        expect = ResultStatus.SAT if oracle == "SAT" else ResultStatus.UNSAT
        if any(x != expect for x in st) or any(
                verify_reachability_result(ir, r).status != "PASS" for r in results):
            failures.append({"i": i, "oracle": oracle, "statuses": [x.value for x in st]})
    if failures:
        (tmp_path / "counterexamples.json").write_text(json.dumps(failures), encoding="utf-8")
    assert not failures


def test_reach_diff_never_infers_unreachable_from_timeout():
    """即使一条路径 TIMEOUT，整体也不可判定。"""
    from polyglotlab.contracts import SolverResult
    from polyglotlab.diff import compare_all, compare_reachability
    ir = _ir("reach-unreachable-001.json")

    def mk(status, backend):
        return SolverResult("r", ir.problem_id, ir.problem_hash, {"id": backend},
                            status, None, None, {}, {"status": "NOT_APPLICABLE"}, 1, {})
    rep = compare_all(ir, [mk(ResultStatus.UNSAT, "native-bfs"),
                           mk(ResultStatus.TIMEOUT, "souffle")],
                      compare_fn=compare_reachability)
    assert rep["comparable"] is False
    assert rep["agreement"] is None
    assert "不推断为不可达" in rep["pairwise"][0]["reason"]


# ---------- L3 端到端 ----------
def test_e2e_reach_bundle_and_verify(tmp_path):
    out = execute_reach(_ex("reach-chain-001.json"), "native-bfs", RunConfig(), str(tmp_path / "out"))
    assert out["result"].status == ResultStatus.SAT
    assert out["verification"].evidence_level.value == "V1"
    b = out["bundle_path"]
    assert os.path.isfile(os.path.join(b, "ir", "reachability_ir.json"))
    assert out["manifest"]["domain_ir_type"] == "reachability"
    assert out["manifest"]["domain_ir_path"] == "ir/reachability_ir.json"
    assert verify_bundle(b)["status"] == "PASS"
    assert "关系可达性" in out["report_md"] or "reachability" in out["report_md"]


@pytest.mark.skipif(not SOUFFLE_OK, reason="Soufflé G3 未通过")
def test_e2e_souffle_run_is_verified_and_bundle_replays(tmp_path):
    out = execute_reach(_ex("reach-chain-001.json"), "souffle", RunConfig(), str(tmp_path / "out"))
    assert out["result"].status == ResultStatus.SAT
    assert out["verification"].status == "PASS"
    assert out["verification"].evidence_level.value == "V1"
    assert verify_bundle(out["bundle_path"])["status"] == "PASS"
    assert out["manifest"]["domain_ir_type"] == "reachability"
