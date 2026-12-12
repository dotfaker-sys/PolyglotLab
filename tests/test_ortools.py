from pathlib import Path

"""第二批接入验收：OR-Tools CP-SAT 第三路径 + G6 供应链 + Benchmark Manifest。

对应白皮书：基线三、26 章 P1、6.3/19.1 状态语义、42 章测试金字塔、45.2 供应链。
"""
import json
import os
import random

import pytest

from polyglotlab.adapters import get_adapter
from polyglotlab.adapters.base import RunConfig
from polyglotlab.cli import DEFAULT_BACKENDS, cmd_compare
from polyglotlab.contracts import ResultStatus
from polyglotlab.frontend import load_problem
from polyglotlab.ir import build_ir
from polyglotlab.verifier import corroborate_unsat, verify_result, verify_solution

ROOT = os.path.join(os.path.dirname(__file__), "..")
EXAMPLES = os.path.join(ROOT, "examples")
ORTOOLS_OK = get_adapter("ortools").health_check()[0]

pytestmark = pytest.mark.skipif(
    not ORTOOLS_OK, reason="OR-Tools Evidence Card / G3 spike 未通过，按基线延长周期而非压缩验收")


def _ex(name):
    return os.path.join(EXAMPLES, name)


def _solve(problem_file, backend, cfg=None):
    cfg = cfg or RunConfig()
    ir = build_ir(load_problem(problem_file))
    a = get_adapter(backend)
    return ir, a.run(a.lower(ir, cfg), cfg)


def _write(tmp_path, raw, name):
    p = tmp_path / name
    p.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    return str(p)


# ---------- G1/G2/G3 证据 ----------
def test_health_check_and_evidence_card():
    ok, msg = get_adapter("ortools").health_check()
    assert ok, msg
    card = os.path.join(ROOT, "backend-references", "ortools.yaml")
    assert os.path.isfile(card)
    text = Path(card).read_text(encoding="utf-8")
    for token in ("9.15.6755", "Apache-2.0", "spikes/ortools_min_spike.py",
                  "rollback_path", "CP-SAT 返回 OPTIMAL", "UNVERIFIED"):
        assert token in text


def test_spike_results_are_real_and_stored():
    result = json.loads(Path(os.path.join(ROOT, "spikes", "ortools_spike_result.json")).read_text(encoding="utf-8"))
    assert result["status"] == "PASS"
    assert result["sat_case"]["status"] == "OPTIMAL"
    assert result["infeasible_case"]["status"] == "INFEASIBLE"
    assert result["time_limit_0.0"]["status"] == "UNKNOWN"
    probe = json.loads(Path(os.path.join(ROOT, "spikes", "ortools_params_probe.json")).read_text(encoding="utf-8"))
    assert probe["deterministic"] is True
    assert probe["num_search_workers"]["set_ok"] is True
    assert probe["random_seed"]["set_ok"] is True


# ---------- 状态语义（最关键的施工纪律） ----------
def test_cp_sat_optimal_is_mapped_to_sat_not_project_optimal():
    """⚠️ CP-SAT OPTIMAL ≠ 最小色数最优性证明；绝不升级为 V3/OPTIMAL。"""
    ir, r = _solve(_ex("map-coloring-001.json"), "ortools")
    assert r.status == ResultStatus.SAT
    assert r.status is not ResultStatus.OPTIMAL
    assert r.metrics["cp_sat_status_name"] == "OPTIMAL"
    assert r.metrics["cp_sat_raw_status"] == 4
    assert r.metrics["status_mapping"].endswith("(NOT OPTIMAL)")
    assert r.objective is None
    assert any(d["diagnostic_id"] == "S001" for d in r.diagnostics)
    v = verify_result(ir, r)
    assert v.status == "PASS" and v.evidence_level.value == "V1"
    assert verify_solution(ir, r.solution).status == "PASS"


def test_cp_sat_infeasible_maps_to_unsat_with_v4_corroboration():
    ir, r = _solve(_ex("triangle-k2-unsat.json"), "ortools")
    assert r.status == ResultStatus.UNSAT
    v = verify_result(ir, r)
    assert v.status == "PASS" and v.evidence_level.value == "V4"
    assert corroborate_unsat(ir).status == "PASS"


def test_timeout_is_never_inferred_as_unsat():
    ir, r = _solve(_ex("map-coloring-001.json"), "ortools", RunConfig(timeout_ms=0))
    assert r.status == ResultStatus.TIMEOUT
    assert r.status is not ResultStatus.UNSAT
    assert r.solution is None
    assert verify_result(ir, r).status == "NOT_APPLICABLE"


def test_three_backends_agree_on_sat_and_unsat(tmp_path):
    for name in ("map-coloring-001.json", "triangle-k2-unsat.json"):
        out = cmd_compare(_ex(name), RunConfig(), str(tmp_path / name.replace(".json", "")))
        cmp = out["comparison"]
        assert cmp["comparable"] is True
        assert cmp["agreement"] is True
        assert len(cmp["pairwise"]) == 3          # 3 选 2
        assert set(cmp["backends"]) == set(DEFAULT_BACKENDS)


def test_diff_never_infers_unsat_when_one_path_times_out():
    """即使三条路径中有一条 TIMEOUT，也不得把整体结果写成 UNSAT。"""
    from polyglotlab.contracts import SolverResult
    from polyglotlab.diff import compare_all
    ir = build_ir(load_problem(_ex("map-coloring-001.json")))

    def mk(status, backend):
        return SolverResult("r", ir.problem_id, ir.problem_hash, {"id": backend},
                            status, None, None, {}, {"status": "NOT_APPLICABLE"}, 1, {})
    rep = compare_all(ir, [mk(ResultStatus.UNSAT, "native-dfs"),
                           mk(ResultStatus.UNSAT, "z3"),
                           mk(ResultStatus.TIMEOUT, "ortools")])
    assert rep["comparable"] is False
    assert rep["agreement"] is None
    assert "不推断 UNSAT" in rep["pairwise"][-1]["reason"]


# ---------- 100 实例三路径回归 ----------
def test_100_seeded_instances_three_backends(tmp_path):
    rnd = random.Random(20261207)
    failures = []
    for i in range(100):
        n = rnd.randint(1, 6)
        k = rnd.randint(1, 3)
        nodes = [f"v{j}" for j in range(n)]
        edges = [[f"v{x}", f"v{y}"] for x in range(n) for y in range(x + 1, n)
                 if rnd.random() < 0.5]
        raw = {"schema_version": "1.0.0", "problem_id": f"tri-{i}",
               "family": "graph-coloring", "mode": "decision", "colors": k,
               "nodes": nodes, "edges": edges, "seed": 20261207}
        path = _write(tmp_path, raw, f"tri{i}.json")
        ir = build_ir(load_problem(path))
        cfg = RunConfig(seed=20261207)
        statuses, results = [], []
        for b in DEFAULT_BACKENDS:
            a = get_adapter(b)
            r = a.run(a.lower(ir, cfg), cfg)
            statuses.append(r.status)
            results.append(r)
        if len(set(statuses)) != 1:
            failures.append({"i": i, "statuses": [s.value for s in statuses]})
            continue
        for r in results:
            if r.status == ResultStatus.SAT:
                assert verify_solution(ir, r.solution).status == "PASS"
            elif r.status == ResultStatus.UNSAT:
                assert corroborate_unsat(ir).status == "PASS"
    if failures:
        (tmp_path / "counterexamples.json").write_text(json.dumps(failures), encoding="utf-8")
    assert not failures


# ---------- G6 供应链与基准清单 ----------
def test_sbom_consistency_and_honest_coverage():
    sbom = json.loads(Path(os.path.join(ROOT, "supply_chain", "sbom.json")).read_text(encoding="utf-8"))
    comps = {c["name"].lower(): c for c in sbom["components"]}
    assert comps["z3-solver"]["version"] == "4.15.3.0"
    assert comps["ortools"]["version"] == "9.15.6755"
    assert comps["ortools"]["spdx"] == "Apache-2.0"
    # 第 33 轮新增 clingo / duckdb / pyarrow 三个精确 wheel，4 → 7
    assert len(sbom["artifacts"]) >= 4
    assert any(a["sha256"].startswith("033836c0") for a in sbom["artifacts"])
    # 防子串误判回归：pandas License 全文含 SUBMIT，旧逻辑会误判成 MIT。
    # 不同 pandas 版本可能带 License-Expression（DECLARED）或仅 Classifier（INFERRED），
    # 关键是 SPDX 值正确且状态有据可查，不硬编码某一种来源。
    assert comps["pandas"]["spdx"] == "BSD-3-Clause"
    assert comps["pandas"]["spdx_status"] in ("DECLARED", "INFERRED")
    assert comps["pandas"]["spdx_source"] != "none"
    assert all("spdx_status" in c for c in sbom["components"] if c["status"] == "INSTALLED")
    assert isinstance(sbom["inferred_items"], list)
    # 诚实声明：G6 已补齐的项必须为真，仍未覆盖的项必须保留 False，不得两头伪装
    # 第 12 轮：sbom.coverage 只陈述本工具自身覆盖；下游证据改为各自文件独立核验，
    # 不再由 sbom.py 代为宣称（消除跨步骤状态依赖，保证一次生成即字节稳定）。
    cov = sbom["coverage"]
    assert cov["python_distribution_metadata"] is True
    assert cov["wheel_sha256_for_pinned_roots"] is True
    assert cov["native_binary_third_party_inventory"] is False
    arts = {x["artifact"] for x in sbom["downstream_evidence"]}
    assert {"supply_chain/cyclonedx.json", "supply_chain/wheel_hashes.json",
            "supply_chain/native_component_audit.json",
            "supply_chain/SHA256SUMS"} <= arts
    wh = json.loads(Path(os.path.join(ROOT, "supply_chain", "wheel_hashes.json")).read_text(encoding="utf-8"))
    assert wh["coverage"]["full_transitive_wheel_hashes"] is True
    cdx = json.loads(Path(os.path.join(ROOT, "supply_chain", "cyclonedx.json")).read_text(encoding="utf-8"))
    assert cdx["bomFormat"] == "CycloneDX" and cdx["specVersion"] == "1.6"
    # 下游签名/许可清单是 git-ignored 生成物，干净克隆缺失属正常；
    # 上面的 SBOM 本体一致性断言已全部执行完，这里才跳过制品存在性校验。
    if not os.path.isfile(os.path.join(ROOT, "supply_chain", "SHA256SUMS.sig")):
        pytest.skip("SHA256SUMS_SIG_ABSENT_IN_CLEAN_CLONE: 跑 tools/g6_release.py 可重建")
    assert os.path.isfile(os.path.join(ROOT, "supply_chain", "NOTICE.md"))


def test_benchmark_manifest_required_fields():
    m = json.loads(Path(os.path.join(ROOT, "benchmarks", "manifest.json")).read_text(encoding="utf-8"))
    assert m["seed"] == 20261207
    assert m["splits"]["regression"] == 100
    assert m["splits"]["smoke"] >= 4
    required = ("benchmark_id", "family", "instance_id", "generator_id", "generator_version",
                "seed", "input_hash", "schema_version", "license", "source",
                "difficulty_features", "expected_validator", "creation_timestamp", "split")
    # 17.2 必需字段逐条齐全
    for e in m["benchmarks"]:
        for k in required:
            assert k in e, k
        assert e["input_hash"].startswith("sha256:")
    assert m["created_at"]
    assert m["splits"]["holdout"] == 0


def test_lock_file_pins_only_spiked_components():
    text = Path(os.path.join(ROOT, "requirements.lock.txt")).read_text(encoding="utf-8")
    assert "ortools==9.15.6755" in text
    assert "z3-solver==4.15.3.0" in text
    # 第 33 轮：clingo 5.8.3 已通过 G2–G5，按基线三「第二批按验收接入」
    # 正式进锁文件；其余仍禁止（尤其 egglog 按 43.6 撤回）。
    assert "clingo==5.8.3" in text
    assert "backend-references/clingo.yaml" in text
    for forbidden in ("souffle==", "egglog==", "opentui=="):
        assert forbidden not in text
