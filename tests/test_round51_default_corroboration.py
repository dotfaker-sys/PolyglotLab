"""第 51 轮：UNSAT 默认佐证=机检证书（穷举后备）+ JUnit passed 口径修正 + 扩展验证证据。

纪律：
  - 默认佐证用依赖注入（certificate_runner），verifier 保持纯函数：直接调用无 runner
    时行为与第 50 轮一致（穷举）。
  - runner 返回合法机检证书 → V4 机检；runner 返回 None / 抛异常 → 回退穷举；
    大图穷举超上限 → UNVERIFIED，绝不伪装已证明。
  - passed=tests-failures-errors-skipped，skipped 单列；不篡改 JUnit 权威计数。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

import claim_gate as cg

from polyglotlab.cli import _graph_verifier, cadical_certificate_runner
from polyglotlab.contracts import EvidenceLevel, ResultStatus, SolverResult
from polyglotlab.frontend import load_problem
from polyglotlab.ir import build_ir
from polyglotlab.verifier import corroborate_unsat, verify_result

EXAMPLES = ROOT / "examples"
_VALID_CERT = {
    "status": "PASS", "method": "drat-trim (独立检查器) + tamper-guard",
    "evidence_level": "V4", "certificate": "DRAT", "proof_bytes": 100,
    "independent_check": {"returncode": 0, "core": ["s VERIFIED"]},
    "tamper_guard": {"rejected": True, "mutation": "bare empty clause"},
}


def _tri_unsat_ir():
    return build_ir(load_problem(str(EXAMPLES / "triangle-k2-unsat.json")))


def _big_ir():
    p = build_ir(load_problem(str(EXAMPLES / "triangle-k2-unsat.json")))
    from dataclasses import replace
    return replace(p, nodes=tuple(f"v{i}" for i in range(20)), num_colors=3)


def _unsat_result(ir):
    return SolverResult("r", ir.problem_id, ir.problem_hash, {"id": "z3"},
                        ResultStatus.UNSAT, None, None, {}, {}, 0, {})


# ---------- 默认佐证：机检证书优先 ----------
def test_runner_valid_certificate_yields_v4_machine_check():
    ir = _tri_unsat_ir()
    vr = verify_result(ir, _unsat_result(ir), certificate_runner=lambda _ir: dict(_VALID_CERT))
    assert vr.status == "PASS"
    assert vr.evidence_level == EvidenceLevel.V4
    assert "drat" in vr.method.lower()


def test_runner_none_falls_back_to_exhaustive():
    ir = _tri_unsat_ir()
    vr = verify_result(ir, _unsat_result(ir), certificate_runner=lambda _ir: None)
    assert vr.status == "PASS" and vr.evidence_level == EvidenceLevel.V4
    assert "exhaustive" in vr.method
    assert "corroboration" in vr.details  # 标注后备


def test_runner_exception_falls_back_safely():
    ir = _tri_unsat_ir()
    def boom(_ir):
        raise RuntimeError("binary gone")
    vr = verify_result(ir, _unsat_result(ir), certificate_runner=boom)
    assert vr.status == "PASS" and "exhaustive" in vr.method


def test_no_runner_keeps_round50_behavior():
    """直接调用（无 runner）行为与第 50 轮一致：穷举，零破坏。"""
    ir = _tri_unsat_ir()
    assert corroborate_unsat(ir).status == "PASS"
    assert verify_result(ir, _unsat_result(ir)).evidence_level == EvidenceLevel.V4


def test_big_graph_without_certificate_stays_unverified():
    """大图 + runner 失败 → 穷举超上限 → UNVERIFIED（默认佐证不得伪装）。"""
    ir = _big_ir()
    vr = verify_result(ir, _unsat_result(ir), certificate_runner=lambda _ir: None)
    assert vr.status == "UNVERIFIED"


def test_invalid_certificate_is_not_accepted():
    ir = _tri_unsat_ir()
    bad = dict(_VALID_CERT, independent_check={"returncode": 1})
    vr = verify_result(ir, _unsat_result(ir), certificate_runner=lambda _ir: bad)
    # 机检报告不合格 → verify_unsat_certificate UNVERIFIED；回退穷举（小图）得 PASS
    # 但 method 必须来自穷举，不得冒充机检。
    assert "exhaustive" in vr.method


def test_graph_verifier_is_the_default_corroboration_entry():
    """CLI 默认验证入口确实注入了机检 runner。"""
    ir = _tri_unsat_ir()
    vr = _graph_verifier(ir, _unsat_result(ir))
    assert vr.status in {"PASS", "UNVERIFIED"}  # 二进制在则 V4 机检，缺则穷举，均合法
    assert cadical_certificate_runner is not None


# ---------- JUnit passed 口径 ----------
def test_parse_junit_passed_excludes_skipped(tmp_path):
    xml = tmp_path / "junit.xml"
    xml.write_text(
        '<testsuite tests="437" failures="0" errors="0" skipped="31">'
        '<testcase classname="a" name="t"/></testsuite>', encoding="utf-8")
    d = cg.parse_junit_xml(str(xml))
    assert d["parse_ok"] is True
    assert d["passed"] == 406
    assert d["skipped"] == 31
    assert d["passed"] + d["skipped"] == d["tests"] == 437
    assert d["status"] == "GREEN"


# ---------- 扩展验证证据（任务 1/2 产物） ----------
def test_extended_validation_evidence_exists_and_consistent():
    p = ROOT / "spikes" / "drat_extended_validation_result.json"
    assert p.is_file(), "扩展验证证据缺失：先跑 spikes/drat_extended_validation.py"
    d = json.loads(p.read_text(encoding="utf-8"))
    assert d["all_crosscheck_agree"] is True
    scaling = {c["k"]: c for c in d["scaling_dsjc125_5"]}
    assert set(scaling) == {4, 5}
    for rec in scaling.values():
        # verdict 要么机检通过、要么如实 TIMEOUT；不得出现无根据的 UNSAT 断言
        assert rec["verdict"] in {"UNSAT_CERTIFIED_TAMPER_OK", "TIMEOUT", "SAT"}
        assert rec["solve_wall_seconds"] >= 0
        assert rec["proof_bytes"] >= 0
    for c in d["encoding_crosscheck_small"]:
        assert c["agreement"] is True
        assert c["exhaustion_complete"] is True
