"""第 33 轮：白皮书第三层工作包的验收测试（26.1 / 42 / 43 / 45 / 46）。"""
from __future__ import annotations

from pathlib import Path

import pytest

from polyglotlab import capability, layers
from polyglotlab.adapters import ADAPTERS, ASP_BACKENDS, FAMILY_BACKENDS, get_adapter

ROOT = Path(__file__).resolve().parent.parent

# ---------- 46 章：组件状态机与撤回证据 ----------
def test_registry_states_and_egglog_withdrawn():
    r = layers.registry.default_registry().manifest()
    assert r["allowed_states"] == [
        "PROPOSED", "SPIKE", "ACCEPTED", "INTEGRATED", "DEPRECATED", "REJECTED"]
    comp = {c["name"]: c for c in r["components"]}
    for name in ("z3", "ortools", "souffle", "clingo", "duckdb", "pyarrow"):
        assert comp[name]["state"] == "INTEGRATED"
    assert comp["egglog"]["state"] == "REJECTED"
    assert "43.6" in comp["egglog"]["evidence"]
    assert comp["opentui"]["state"] == "INTEGRATED"  # 第 34 轮真交互式 TUI 接入


def test_registry_rejects_illegal_transition():
    r = layers.registry.ComponentRegistry()
    r.register("x", state="PROPOSED")
    assert r.transition("x", "INTEGRATED")["status"] == "FAIL"
    assert r.transition("x", "SPIKE")["status"] == "PASS"
    assert r.transition("x", "ACCEPTED")["status"] == "PASS"


def test_lock_file_excludes_egglog():
    t = (ROOT / "requirements.lock.txt").read_text(encoding="utf-8")
    assert "egglog==" not in t
    assert "clingo==5.8.3" in t
    assert "duckdb==2.0.1" in t
    assert "pyarrow==26.0.1" in t
    assert "43.6" in t


# ---------- 18 章：Semantic Observatory ----------
def test_semantic_diff_report_levels():
    src = {"family": "g", "constraint_count": 2, "objective": None,
           "domain_bound": 3, "solution_set": [[0, 1]]}
    tgt = {**src, "solution_set": [[1, 0]], "representation": "asp"}
    mp = layers.semantic.mapping_record(["v"], ["c"])
    unverified = layers.semantic.semantic_diff_report(src, tgt, [mp])
    evidenced = layers.semantic.semantic_diff_report(
        src, {**src, "representation": "smt"}, [mp], evidence_level="V2")
    assert unverified["verdict"] == "UNVERIFIED"
    same = {**src, "representation": "smt"}
    assert layers.semantic.semantic_diff_report(src, same, [mp])["verdict"] \
        == "REPRESENTATION_ONLY"
    assert evidenced["verdict"] == "SEMANTIC_EQUIVALENCE_EVIDENCED"
    assert layers.semantic.semantic_diff_report(
        src, tgt, [mp], evidence_level="V9")["status"] == "FAIL"


def test_semantic_case_identical_representation():
    a = {"family": "g", "constraint_count": 1}
    assert layers.semantic.semantic_diff_report(a, {**a}, [])["verdict"] \
        == "IDENTICAL_REPRESENTATION"


# ---------- 23 章：Adapter SDK ----------
def test_adapter_sdk_contract_and_path_safety():
    r = layers.adapter_sdk.contract_check(layers.adapter_sdk.ReferenceAdapter())
    assert r["status"] == "PASS"
    assert r["state_folding_forbidden"] is True
    assert layers.adapter_sdk.path_allowed("a/b.txt") is True
    assert layers.adapter_sdk.path_allowed("../etc/passwd") is False
    assert layers.adapter_sdk.path_allowed("/etc/passwd") is False


# ---------- 14 章：六层缓存 ----------
def test_six_layer_cache_invalidation_and_trust():
    c = layers.cache.SixLayerCache()
    assert len(c.stats()["layers"]) == 6
    c.put("L2_RESULT_MEMO", "k", {"v": 1})
    hit = c.get("k")
    assert hit["status"] == "HIT" and hit["verified"] is False
    assert hit["cache_hit_is_not_trusted"] is True
    inv = c.invalidate("backend_version")
    assert inv["status"] == "PASS" and "L2_RESULT_MEMO" in inv["layers_invalidated"]
    assert c.get("k")["status"] == "MISS"
    assert c.invalidate("unknown")["status"] == "FAIL"


def test_execution_fingerprint_is_stable_and_sensitive():
    kw = {"input_hash": "h", "backend_id": "z3", "backend_version": "1",
          "ir_schema_version": "ir/1", "config": {"seed": 0},
          "environment": "cpu"}
    a = layers.cache.execution_fingerprint(**kw)
    b = layers.cache.execution_fingerprint(**{**kw, "backend_version": "2"})
    assert len(a) == 64 and a != b


# ---------- 15 章：事件模型 ----------
def test_task_event_log_rejects_illegal_transition():
    log = layers.events.TaskEventLog("run-1")
    for s in ("VALIDATED", "RUNNING", "FINALIZING", "COMPLETED"):
        assert log.transition(s)["status"] == "PASS"
    assert log.transition("RUNNING")["status"] == "FAIL"
    assert log.summary()["is_terminal"] is True
    assert len(log.envelope().splitlines()) == 5


# ---------- 43.2 阶段 II ----------
def test_scheduler_admission_oversell_degrades():
    b = {"cpu_cores": 8, "memory_mb": 4096, "io_mb_s": 200}
    avail = {"cpu_cores": 4, "memory_mb": 2048, "io_mb_s": 100}
    r = layers.scheduler.admit(b, avail)
    assert r["status"] == "DEGRADED" and r["allowed_concurrency"] == 1
    assert layers.scheduler.admit({"cpu_cores": 1}, {})["status"] == "FAIL"


def test_batch_runner_resume_and_duplicate_guard():
    br = layers.scheduler.BatchRunner()
    tasks = [{"run_id": "a"}, {"run_id": "b"}]
    first = br.run_batch(tasks, lambda x: {"ok": True})
    assert first["completed"] == 2
    second = br.run_batch(tasks, lambda x: {"ok": True})
    assert all(p["state"] == "RESUMED" for p in second["progress"])
    dup = br.run_batch([{"run_id": "a"}, {"run_id": "a"}], lambda x: {})
    assert dup["status"] == "FAIL"


def test_analytics_rejects_mixed_environment():
    recs = [
        {"environment": "m1", "backend": "z3", "total_ms": 1.0,
         "timings_ms": {"solve": 1.0}},
        {"environment": "m2", "backend": "z3", "total_ms": 2.0,
         "timings_ms": {"solve": 2.0}}]
    assert layers.scheduler.analytics(recs)["status"] == "FAIL"
    recs[1]["environment"] = "m1"
    r = layers.scheduler.analytics(recs)
    assert r["status"] == "PASS" and "solve" in r["stage_distributions"]


# ---------- 43.3 阶段 III ----------
def test_fuzz_harness_budget_and_crash_archive():
    r = layers.fuzz.run_fuzz(lambda x: 1 // 0 if x % 3 == 0 else x,
                             seeds=3, iterations=40, budget_ms=300.0)
    assert r["status"] == "PASS"
    assert r["isolation"] == "SOFT_BUDGET_SAME_PROCESS"
    assert any(c["exception"] == "ZeroDivisionError" for c in r["crashes"])


def test_counterexample_reducer_is_one_minimal():
    r = layers.fuzz.shrink([1, 2, 3, 4, 5], lambda xs: 3 in xs)
    assert r["status"] == "PASS" and r["reproduced"] is True
    assert r["reduced"] == [3]
    assert layers.fuzz.shrink([1, 2], lambda xs: 99 in xs)["status"] == "FAIL"


# ---------- 43.4 阶段 IV + 45.1 ----------
def test_benchmark_registry_and_ranking():
    br = layers.benchmark.BenchmarkRegistry()
    assert br.register("b", instances=[{}], source_url="", license_expression="MIT",
                       content_hash="h")["status"] == "FAIL"
    ok = br.register("b", instances=[{}], source_url="urn:internal",
                     license_expression="MIT", content_hash="0" * 64,
                     split={"train": 1, "dev": 0, "test": 0, "hidden": 0,
                            "seed": 7})
    assert ok["status"] == "PASS"
    assert br.manifest()["entries"][0]["dataset_manifest"]["status"] == "PASS"
    runs = [{"run_id": "a", "backend": "z3", "total_ms": 2.0,
             "raw_run_ref": "bundle-a", "verified": True},
            {"run_id": "b", "backend": "dfs", "total_ms": 0.8,
             "raw_run_ref": "bundle-b", "verified": True}]
    assert layers.benchmark.rank(runs)["table"][0]["backend"] == "dfs"
    assert layers.benchmark.rank([{"verified": False}])["status"] == "FAIL"


def test_dataset_manifest_requires_all_ten_fields():
    assert layers.dataset.dataset_manifest(dataset_id="x")["status"] == "FAIL"
    assert layers.dataset.dataset_manifest(
        dataset_id="x", version="1", source_url="u", source_name="n",
        license_expression="UNKNOWN", downloaded_at="d", snapshot_date="s",
        content_hash="h", preprocessing_version="p",
        split_manifest={})["status"] == "FAIL"


# ---------- 42 / 44：L6 框架 ----------
def test_perf_measure_and_claim_gate():
    r = layers.perf.measure(lambda: sum(range(100)), repeats=3, warmups=1)
    assert r["status"] == "PASS" and r["formal_performance_conclusion"] is False
    assert len(r["samples_ms"]) == 3
    c = layers.perf.performance_claim_complete({"cpu": "x"})
    assert c["formal_conclusion_allowed"] is False
    assert "numa_topology" in c["missing"]


# ---------- 43.5 阶段 V ----------
def test_science_bundle_validation_and_convergence():
    s = layers.science.solve(32)
    assert s["status"] == "PASS" and s["accepted"] is True
    assert s["validation"]["analytic_reference"] is True
    c = layers.science.convergence_study(16)
    assert c["status"] == "PASS" and c["accepted"] is True
    assert 1.6 <= c["convergence_order"] <= 2.4
    b = layers.science.reproducible_bundle(16)
    assert b["status"] == "PASS" and b["can_restore"] is True
    assert len(b["solution_digest"]) == 64


# ---------- 7.2 文本工作台 ----------
def test_workbench_is_not_opentui():
    snap = layers.workbench.render({"tokens": []})
    assert snap["renderer"] == "TEXT_WORKBENCH_NOT_OPENTUI"
    assert snap["interactive_tty"] is False
    assert len(snap["panels"]) == 4
    assert "NOT OpenTUI" in layers.workbench.text(snap)


# ---------- 4.1 第六范式：等价饱和 ----------
def test_egraph_workbench_and_egglog_boundary():
    r = layers.egraph.saturation_demo()
    assert r["status"] == "PASS"
    assert "add_zero" in r["rules_applied"] or "mul_one" in r["rules_applied"]
    assert r["engine"] == "PLATFORM_REFERENCE_EGraph"
    assert any("egglog" in x for x in r["honest_boundary"])


# ---------- 4.1 ASP 范式：真接入与四路径差分 ----------
def test_clingo_registered_but_not_default_path():
    assert "clingo" in ADAPTERS
    assert "clingo" in ASP_BACKENDS
    assert "clingo" not in FAMILY_BACKENDS["graph-coloring"]
    assert capability.manifest("clingo")["evidence_status"] == "ACCEPTED"


def test_clingo_g3_health_and_asp_four_path_differential():
    pytest.importorskip("clingo")
    from polyglotlab.adapters.base import RunConfig
    from polyglotlab.diff import compare_all
    from polyglotlab.frontend import load_problem
    from polyglotlab.ir import build_ir
    ad = get_adapter("clingo")
    ok, _ = ad.health_check()
    assert ok is True
    prob = load_problem(str(ROOT / "examples" / "map-coloring-001.json"))
    ir = build_ir(prob)
    cfg = RunConfig()
    results = []
    for bid in ASP_BACKENDS:
        a = get_adapter(bid)
        results.append(a.run(a.lower(ir, cfg), cfg))
    assert len(results) == 4
    assert all(r.status.value in ("SAT", "UNSAT") for r in results)
    cmp_ = compare_all(ir, results)
    assert cmp_["comparable"] is True


# ---------- 24 章：实验数据仓库 ----------
def test_warehouse_duckdb_pyarrow_roundtrip(tmp_path):
    pytest.importorskip("duckdb")
    pytest.importorskip("pyarrow")
    hp = layers.warehouse.health_check()
    assert hp["status"] == "PASS"
    recs = [
        {"run_id": "a", "backend": "z3", "status": "SAT", "total_ms": 2.0,
         "verified": True, "timings_ms": {"parse": 0.2, "solve": 1.8}},
        {"run_id": "b", "backend": "dfs", "status": "SAT", "total_ms": 0.8,
         "verified": True, "timings_ms": {"parse": 0.1, "solve": 0.7}}]
    assert layers.warehouse.analyze(recs)["status"] == "PASS"
    out = layers.warehouse.archive(recs, str(tmp_path / "r.parquet"))
    assert out["roundtrip_ok"] is True and out["rows_written"] == 2


# ---------- Evidence Card 与 G3 spike 证据 ----------
def test_round33_evidence_cards_exist():
    br = ROOT / "backend-references"
    assert (br / "clingo.yaml").is_file()
    assert (br / "duckdb_pyarrow.yaml").is_file()
    w = (br / "egglog_withdrawn.yaml").read_text(encoding="utf-8")
    assert "REJECTED" in w and "43.6" in w
    assert (ROOT / "spikes" / "round33_g3_spikes.py").is_file()


def test_cli_l3_actions_smoke():
    from types import SimpleNamespace

    from polyglotlab.cli import _l3
    for action in ("semantic", "registry", "cache", "events", "batch", "fuzz",
                   "rank", "dataset", "perf", "science", "workbench", "egraph",
                   "warehouse"):
        out = _l3(SimpleNamespace(action=action, problem=None, out_dir=None))
        assert isinstance(out, dict), action
    assert _l3(SimpleNamespace(action="asp", problem=None, out_dir=None)) \
        ["differential"]["comparable"] is True


def test_existing_differential_baseline_not_regressed():
    """三路径默认组不变：新增第四路径不得改变已验收基线。"""
    assert FAMILY_BACKENDS["graph-coloring"] == ("native-dfs", "z3", "ortools")
    assert FAMILY_BACKENDS["reachability"] == ("native-bfs", "souffle")
