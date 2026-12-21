"""第 40 轮 · 第三层完结：把此前「后移 / 排除 / PROPOSED」的项固定成证据。

背景：「把没做完的第三层做完」。本测试守住六条结果：
  1. 正式 DSL G4–G6 接入，完整 token stream 与 Bundle 内嵌
  2. 8 个候选从 PROPOSED 清零，且零候选进主锁
  3. 阶段 I–V 验收 5/5（不以接入库数量替代）
  4. 三领域独立契约 + 纯 CPU 参考实现（不冒充原生栈）
  5. 产品边界守卫（明确排除项机器可校验）
  6. 只追加不改写：lark G0–G3 历史、egglog 43.6 撤回案保留
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from polyglotlab import dsl
from polyglotlab.layers import boundary, domains, registry

DSL_TEXT = (
    "problem map-coloring-001 {\n"
    "  family graph-coloring;\n  mode decision;\n  colors 3;\n"
    "  nodes A B C;\n  edge A -> B;\n  edge B -> C;\n"
    "  edge C -> A;\n  seed 20261207;\n}\n")


def _j(rel: str) -> dict:
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


# ---------- A. DSL G4–G6 ----------
def test_dsl_formal_grammar_and_full_token_stream():
    r = dsl.parse_dsl(DSL_TEXT, "examples/map-coloring-001.pgl")
    assert r["status"] == "PASS"
    assert r["token_count"] == 36
    assert r["token_violations"] == []
    assert r["spec_signature"]["nodes"] == ["A", "B", "C"]
    assert len(r["spec_signature"]["edges"]) == 3
    for tok in r["token_ledger"]:
        assert tok["slice_matches"] is True
        assert tok["line_col_matches"] is True
        assert tok["start_pos"] is not None and tok["end_pos"] is not None
    assert dsl.GRAMMAR.count("->") >= 1


def test_token_explorer_filters_and_bundle_embedding():
    r = dsl.parse_dsl(DSL_TEXT)
    led = r["token_ledger"]
    names = dsl.token_explorer(led, token_type="NAME")
    assert names["total"] == 36 and names["matched"] == 12
    line6 = dsl.token_explorer(led, line=6)
    assert line6["matched"] > 0
    span = dsl.token_explorer(led, span=(0, 12))
    assert "problem" in "".join(x["value"] for x in span["rows"])
    stream = dsl.ledger_jsonl(led)
    assert len(stream.strip().splitlines()) == 36
    assert dsl.ledger_violations(led) == []
    bundle = _j("spikes/round40_dsl_bundle.json")
    assert bundle["token_stream_jsonl"] == stream
    assert bundle["embedded_in_experiment_bundle"] is True
    assert bundle["token_violations"] == []


def test_dsl_two_layer_provenance_and_differential():
    r = dsl.parse_dsl(DSL_TEXT)
    rp = r["rule_level_provenance"]
    assert rp["propagate_positions"] is True
    assert rp["meta_empty"] is False
    assert rp["meta_end_pos"] > rp["meta_start_pos"]
    d = dsl.differential_json_vs_dsl(
        str(ROOT / "examples" / "map-coloring-001.json"), DSL_TEXT)
    assert d["equivalent"] is True and d["semantic_equivalent"] is True
    assert "problem_hash" in d["provenance_differences"]
    assert "source_provenance" in d["provenance_differences"]


def test_dsl_negative_cases_are_structured_not_silent():
    cases = [
        ("problem x { family graph-coloring; mode decision; colors 3; "
         "nodes A B; edge ?? -> A; }"),
        "problem y { family graph-coloring; mode decision; colors 0; nodes A B; }",
        "problem z { family graph-coloring; mode decision; colors 3; nodes A A; }",
    ]
    kinds = set()
    for text in cases:
        r = dsl.parse_dsl(text)
        assert r["status"] == "ERROR"
        assert r["error"]["code"] in ("E040", "E042")
        kinds.add(r["error"]["kind"])
    assert "UNEXPECTED_CHARACTERS" in kinds
    assert "SEMANTIC_VALIDATION_FAILED" in kinds


def test_load_problem_dsl_is_parallel_json_entry():
    import tempfile

    from polyglotlab.contracts import ProblemValidationError
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "sample.pgl"
        f.write_text(DSL_TEXT, encoding="utf-8")
        spec = dsl.load_problem_dsl(str(f))
        assert spec.problem_id == "map-coloring-001" and spec.colors == 3
        bad = Path(td) / "bad.pgl"
        bad.write_text("problem q { colors 3; }", encoding="utf-8")
        with pytest.raises(ProblemValidationError):
            dsl.load_problem_dsl(str(bad))


def test_lark_evidence_card_promoted_without_rewriting_history():
    import yaml
    text = (ROOT / "backend-references" / "lark.yaml").read_text(encoding="utf-8")
    assert "status: INTEGRATED" in text
    d = yaml.safe_load(text)
    assert d["status"] == "INTEGRATED"
    assert "round40_g4_g6" in d
    assert d["round40_g4_g6"]["g6_supply_chain"]["no_new_dependency"]
    assert len(d["not_started_historical_round9"]) == 8
    assert "honest_boundary_historical_round9" in d
    assert "不发布任何解析性能结论" in d["honest_boundary"]


# ---------- B. 组件状态机 ----------
def test_registry_proposed_and_spike_are_zero():
    m = registry.default_registry().manifest()
    assert m["counts"]["PROPOSED"] == 0
    assert m["counts"]["SPIKE"] == 0
    assert m["counts"]["INTEGRATED"] == 9
    assert m["counts"]["ACCEPTED"] == 8
    assert m["counts"]["REJECTED"] == 1
    by = {c["name"]: c for c in m["components"]}
    assert by["lark"]["state"] == "INTEGRATED"
    assert by["egglog"]["state"] == "REJECTED"
    for name in ("cvc5", "PySAT", "MiniZinc", "Atheris", "OpenTelemetry",
                 "FEniCSx", "OpenFOAM", "LAMMPS"):
        assert by[name]["state"] == "ACCEPTED"


def test_illegal_state_transition_rejected():
    r = registry.ComponentRegistry()
    r.register("drill", state="PROPOSED")
    bad = r.transition("drill", "INTEGRATED")
    assert bad["status"] == "FAIL" and bad["reason"] == "ILLEGAL_TRANSITION"
    assert r.transition("drill", "SPIKE")["status"] == "PASS"
    assert r.transition("drill", "ACCEPTED")["status"] == "PASS"
    drill = _j("spikes/round40_coverage.json")["state_machine_drill"]
    assert drill["status"] == "PASS"
    assert drill["history"] == ["PROPOSED", "SPIKE", "ACCEPTED"]


# ---------- C. 8 个候选 G0–G3 ----------
def test_all_eight_candidates_have_evidence_and_no_lock_leak():
    d = _j("spikes/round40_candidate_evidence.json")
    assert d["candidate_count"] == 8 and d["probe_completed"] is True
    assert d["states"] == {"ACCEPTED": 8, "REJECTED": 0}
    for name, r in d["records"].items():
        assert r["registry_state"] == "ACCEPTED"
        assert r["spike_depth"]
        assert r["not_in_main_lock"] is True
        assert (ROOT / "backend-references" /
                f"round40_{name.lower()}.json").is_file()


def test_domain_candidates_are_contract_only_not_native_stack():
    d = _j("spikes/round40_candidate_evidence.json")
    for name in ("FEniCSx", "OpenFOAM", "LAMMPS"):
        dc = d["records"][name]["domain_contract"]
        assert dc["contract_only"] is True
        assert dc["native_stack_integrated"] is False
        assert dc["contract_status"] == "PASS"
    assert d["records"]["FEniCSx"]["g0"]["http_status"] == 404
    assert d["records"]["OpenFOAM"]["g0"]["status"] == "NOT_IN_PYPI_INDEX"
    assert d["records"]["MiniZinc"]["native_driver_available"] is False


def test_no_candidate_written_into_main_lock():
    lines = [ln.split("#", 1)[0].strip().lower()
             for ln in (ROOT / "requirements.lock.txt").read_text(
                 encoding="utf-8").splitlines()
             if ln.strip() and not ln.lstrip().startswith("#")]
    for pkg in ("cvc5", "python-sat", "minizinc", "atheris",
                "opentelemetry-api", "lammps", "fenics-dolfinx", "egglog"):
        assert not any(ln.startswith(pkg + "==") for ln in lines), pkg
    assert any(ln.startswith("lark==") for ln in lines)


# ---------- D. 阶段 I–V ----------
def test_stage_acceptance_is_five_of_five_with_real_checks():
    d = _j("spikes/round40_stage_acceptance.json")
    assert d["phases_ratio"] == "5/5" and d["all_pass"] is True
    assert len(d["stages"]) == 5
    total = sum(len(s["checks"]) for s in d["stages"])
    passed = sum(sum(1 for v in s["checks"].values() if v)
                 for s in d["stages"])
    assert total == passed == 31
    assert any("SIMULATED" in s.get("disk_full_mode", "")
               for s in d["stages"])
    assert any("不以接入库数量" in x for x in d["discipline"])


# ---------- E. 领域契约与产品边界 ----------
def test_three_domain_contracts_and_reference_impl():
    man = domains.domain_manifest()
    assert man["count"] == 3
    assert man["implementation_kind"] == "REFERENCE_PURE_PYTHON_NOT_NATIVE_STACK"
    d = domains.run_all_domains(32)
    assert d["all_pass"] is True
    for name in ("FEniCSx", "OpenFOAM", "LAMMPS"):
        c = domains.DOMAIN_CONTRACTS[name]
        assert c["validation"] and c["stop_condition"] and c["units"]
        assert c["reference_impl"] == man["implementation_kind"]


def test_product_boundary_is_machine_enforced():
    man = boundary.boundary_manifest()
    assert man["implementation_status"] == "GUARDED_NOT_IMPLEMENTED"
    assert man["excluded_count"] >= 12
    for name in ("multi-user-service", "slurm", "ray", "dask", "kubernetes",
                 "distributed-solver"):
        assert boundary.guard(name)["status"] == "OUT_OF_SCOPE"
    with pytest.raises(boundary.OutOfScopeError):
        boundary.assert_in_scope("slurm")
    assert boundary.guard("unknown-thing")["status"] == "UNKNOWN_CAPABILITY"


# ---------- F. egglog 复核 / CLI / 文档 ----------
def test_egglog_withdrawal_reconfirmed_not_reopened():
    d = _j("spikes/round40_egglog_recheck.json")
    assert d["status"] == "REJECTED_CONFIRMED"
    assert d["in_main_lock"] is False and d["card_present"] is True
    assert (ROOT / "backend-references" / "egglog_withdrawn.yaml").is_file()


def test_cli_four_new_l3_actions():
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    for action in ("dsl", "domains", "boundary", "stages"):
        p = subprocess.run([sys.executable, "-m", "polyglotlab.cli", "l3", action],
                           cwd=ROOT, env=env, capture_output=True, text=True,
                           check=False, timeout=90)
        assert p.returncode == 0, (action, p.stderr[-300:])
        d = json.loads(p.stdout)
        assert d.get("status") != "EVIDENCE_MISSING", (action, list(d)[:5])
        assert "schema" in d or d.get("status") == "PASS", (action, list(d)[:5])
        if action == "dsl":
            assert d["status"] == "PASS" and d["token_count"] == 36
            assert d["bundle_embedded"] is True
        if action == "domains":
            assert d["all_pass"] is True
        if action == "boundary":
            assert d["implementation_status"] == "GUARDED_NOT_IMPLEMENTED"
            assert d["excluded_count"] >= 12
            assert "slurm" in d["exclusions"]
        if action == "stages":
            assert d["phases_ratio"] == "5/5"


def test_round40_docs_and_coverage_honest_boundary():
    assert (ROOT / "docs" / "第四十轮_第三层完结.md").is_file()
    assert "LicenseRef-MITNC-1.0" in (ROOT / "README.md").read_text(encoding="utf-8")
    c = _j("spikes/round40_coverage.json")
    assert c["third_layer_after"]["phases"] == "5/5"
    assert c["third_layer_after"]["component_registry"]["PROPOSED"] == 0
    assert c["candidate_not_in_main_lock"] is True
    assert len(c["remaining_external_facts"]) >= 8
    assert any("不把第三层完结写成" in x for x in c["not_claimed"])
