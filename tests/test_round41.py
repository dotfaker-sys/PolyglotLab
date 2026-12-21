"""第 41 轮 · 剩余项核实：把 8 类剩余事实推到本机可证实的极限。

背景：「核实并推进第 40 轮列出的剩余事实」。
本测试守住：本机证据全真、外部事实不伪造、历史段不涂改、产品边界不改变既有结论。
"""
from __future__ import annotations

import errno
import json
import os
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import pytest  # 第48轮:制品缺失skip守卫

from polyglotlab import dsl
from polyglotlab.layers import faults, native_contract

DSL_TEXT = (
    "problem map-coloring-001 {\n"
    "  family graph-coloring;\n  mode decision;\n  colors 3;\n"
    "  nodes A B C;\n  edge A -> B;\n  edge B -> C;\n"
    "  edge C -> A;\n  seed 20261207;\n}\n")


def _j(rel: str) -> dict:
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


# ---------- A. 真实故障演练 ----------
def test_fault_drill_is_real_not_injected():
    d = _j("spikes/round41_fault_drill.json")
    assert d["status"] == "PASS"
    assert d["fake_injection_count"] == 0
    assert d["bundle_enospc_propagated"] is True
    c = d["checks"]
    assert c["kernel_enospc"]["errno"] == errno.ENOSPC
    assert c["kernel_enospc"]["simulated"] is False
    assert c["kernel_enospc"]["source"] == "KERNEL_DEVICE_/dev/full"
    assert c["rlimit_fsize"]["child_stdout"].startswith("ERRNO=27")
    assert c["rlimit_fsize"]["actual_file_bytes"] == 4096
    assert c["real_segfault"]["child_returncode"] == -11
    assert c["real_timeout_cancel"]["timeout_expired"] is True
    assert c["real_timeout_cancel"]["cancel_returned"] is True
    assert c["bundle_enospc_contract"]["status"] == "ERROR"
    assert c["bundle_enospc_contract"]["errno"] == errno.ENOSPC


def test_fault_module_live_run():
    d = faults.run_all_faults()
    assert d["status"] == "PASS"
    assert d["checks"]["kernel_enospc"]["status"] == "PASS"
    assert d["checks"]["rlimit_fsize"]["status"] == "PASS"
    assert d["checks"]["real_segfault"]["main_process_alive"] is True


# ---------- B. L6 真实重复观测 ----------
def test_l6_observation_is_real_repeated_and_publishes_no_conclusion():
    d = _j("spikes/round41_l6_observation.json")
    assert d["measurement_kind"] == "REAL_REPEATED_EXECUTION"
    assert d["repeats_per_backend"] == 20
    assert d["warmup_iterations"] == 3
    assert d["performance_conclusion"] == "NONE"
    assert d["comparative_ranking"] == "NOT_PUBLISHED"
    assert d["sla_or_capacity_commitment"] == "NONE"
    assert d["scope"].startswith("SANDBOX_ONLY")
    assert d["environment"]["cpu_frequency_pinned"] is False
    assert d["environment"]["second_host"] is False
    for backend in ("native-dfs", "z3"):
        s = d["backends"][backend]["statistics"]
        assert s["n"] == 20
        assert s["min_ms"] <= s["median_ms"] <= s["max_ms"]
        # 第 42 轮：>= 0 是数学恒真断言，等于没检查。改为按原始样本重算比对。
        # 报告里的 stdev 基于未舍入原始样本算完再 round(4)；raw_ms 是展示用的
        # 4 位小数舍入值，重算会有 <=1e-4 的舍入差（实测 4.6e-05），不是算错。
        import statistics
        raw = d["backends"][backend]["raw_ms"]
        assert abs(s["stdev_ms"] - round(statistics.stdev(raw), 4)) <= 1e-4
        assert s["max_ms"] - s["min_ms"] >= s["stdev_ms"]
        assert len(s["bootstrap_ci95_mean_ms"]) == 2
        assert s["bootstrap_resamples"] == 2000
        assert len(d["backends"][backend]["raw_ms"]) == 20


# ---------- C. lark 可选能力 ----------
def test_lark_optional_all_five_strategies_and_standalone():
    d = _j("spikes/round41_lark_optional.json")
    assert d["status"] == "PASS"
    assert all(d["checks"].values())
    s = d["strategies"]
    assert s["count"] == 5 and s["passed"] == 5 and s["all_pass"] is True
    assert d["standalone"]["status"] == "PASS"
    assert d["standalone"]["generated_bytes"] > 100000
    assert d["save_load_roundtrip"]["status"] == "PASS"
    assert all(not r["enabled"] for r in d["extras"]["rows"].values())
    assert d["extras"]["policy"].startswith("lark.yaml G1")


def test_dsl_strategies_live_and_two_layer_provenance():
    rows = dsl.all_optional_strategies(DSL_TEXT)
    assert rows["all_pass"] is True
    assert rows["propagate_positions_comparison"][
        "token_level_always_positioned"] is True
    assert dsl.parse_with_strategy(DSL_TEXT, "not-a-strategy")["status"] == "FAIL"


def test_lark_evidence_card_appends_round41_and_keeps_history():
    card = yaml.safe_load(
        (ROOT / "backend-references" / "lark.yaml").read_text(encoding="utf-8"))
    assert card["status"] == "INTEGRATED"
    assert len(card["round41_optional_capabilities"]["strategies_verified"]) == 5
    assert "not_started_historical_round9" in card
    assert "round40_g4_g6" in card
    assert "honest_boundary_historical_round9" in card


# ---------- D. 供应链全量链接图与目标机契约 ----------
def test_full_linkage_map_covers_all_shared_objects():
    d = _j("spikes/round41_linkage_map.json")
    assert d["so_count"] == 116
    assert len(d["rows"]) == 116
    assert d["total_needed_edges"] > 0
    assert d["total_defined_symbols"] > 0
    assert d["legal_opinion"] == "NOT_RENDERED"
    assert any("不把动态链接事实写成" in x for x in d["not_claimed"])
    for r in d["rows"][:5]:
        assert r["sha256_16"] and r["package_hint"]


def test_target_contract_and_verify_script():
    if not Path("/dev/kvm").exists():
        pytest.skip("KVM_BOUNDARY: 沙箱无 /dev/kvm，跨内核预检如实 FAIL（环境边界非源码缺陷）")
    d = _j("spikes/round41_target_contract.json")
    assert d["second_host_status"] == "NOT_EXECUTED_REQUIRES_PHYSICAL_HOST"
    assert d["requirements"]["min_glibc_symbol_version"].startswith("GLIBC_")
    assert (ROOT / "tools" / "target_verify.py").is_file()
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    p = subprocess.run([sys.executable, str(ROOT / "tools" / "target_verify.py")],
                       cwd=ROOT, env=env, capture_output=True, text=True,
                       check=False, timeout=60)
    assert p.returncode == 0, p.stderr[-200:]
    out = json.loads(p.stdout)
    assert out["all_pass"] is True
    assert out["second_host"] is False
    assert out["self_check_on_build_host"] is True


# ---------- E. 原生栈注入 / 外部信任根 ----------
def test_native_injection_drill():
    d = _j("spikes/round41_native_injection.json")
    assert d["status"] == "PASS" and all(d["checks"].values())
    assert d["absent"]["count"] == 4
    assert d["injected"]["stacks"]["LAMMPS"]["native_stack_integrated"] is False
    assert d["system_binaries_measured"]["minizinc"] == "NOT_FOUND"


def test_native_contract_rejects_missing_and_bad_path():
    assert native_contract.native_status("LAMMPS", env={})[
        "status"] == "NOT_AVAILABLE"
    assert native_contract.native_status("Unknown", env={})[
        "status"] == "UNKNOWN_STACK"
    assert native_contract.native_status(
        "LAMMPS", env={"POLYGLOTLAB_LAMMPS_BIN": "/nonexistent/x"})[
        "status"] == "INVALID_INJECTED_PATH"


def test_external_trust_drill_does_not_claim_real_root():
    d = _j("spikes/round41_external_trust_drill.json")
    assert d["status"] == "PASS"
    assert d["current_trust_level"] == "DEMO_SELF_SIGNED"
    assert d["drill_only_no_file_written"] is True
    assert "SIMULATED" in d["switch_drill"]["trust_level"]
    c = d["kms_integration_contract"]
    assert len(c["required_files"]) == 3
    assert "revocation" in c and "governance" in c


# ---------- F. 台账 / CLI / 文档 ----------
def test_completion_ledger_honest_boundary():
    c = _j("spikes/round41_coverage.json")
    assert c["items_total"] == 8
    assert c["items_with_local_evidence"] == 8
    assert len(c["external_facts_still_missing"]) == 7
    assert c["round39_var_tmp_recheck"]["verdict"] == "PARTIAL_PERSISTENCE"
    assert c["round39_var_tmp_recheck"]["runtime_dir_present"] is True
    assert any("不把本轮写成" in x for x in c["not_claimed"])
    assert c["verification"]["l6_conclusion"] == "NONE"
    assert c["verification"]["fake_injections"] == 0


def test_cli_two_new_actions():
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    for action in ("faults", "remaining"):
        p = subprocess.run(
            [sys.executable, "-m", "polyglotlab.cli", "l3", action],
            cwd=ROOT, env=env, capture_output=True, text=True,
            check=False, timeout=120)
        assert p.returncode == 0, (action, p.stderr[-300:])
        d = json.loads(p.stdout)
        if action == "faults":
            assert d["status"] == "PASS" and d["fake_injection_count"] == 0
        else:
            assert d["items_total"] == 8


def test_docs_and_primary_license_unchanged():
    assert (ROOT / "docs" / "第四十一轮_剩余项核实完成.md").is_file()
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "第 41 轮" in readme
    lic = _j("supply_chain/primary_license.json")
    assert "LicenseRef-MITNC-1.0" in json.dumps(lic, ensure_ascii=False)
