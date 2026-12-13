"""第 53 轮：k=10 加长检查证据完整性（10 色 UNSAT 已机检查完）。

纪律：
  - 证据来自 spikes/drat_k10_longcheck_result.json 的真实 solve/check 两阶段子进程
    结果；本测试只做结构与诚实性断言，不重新求解、不外推性能。
  - 已证明（UNSAT_CERTIFIED_TAMPER_OK）必须同时满足：drat-trim 独立验证通过 +
    反例守卫拒绝 + 编码保真 PASS + 检查在预算内完成；缺一即不成立。
  - 证明大文件留在仓库外持久目录；结果 JSON 只记哈希/元数据，不得含证明正文。
  - 不写死 410/484/1200 等本次数值，只断言字段自洽与结论口径。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULT = ROOT / "spikes/drat_k10_longcheck_result.json"

CADICAL_SHA = "7b73df0a6d9cf3c751a1948300e5baff8e82c4d39bcd88f0c063b5f5cfb8b33e"
DRAT_SHA = "a48ebed7b4b6b373d3ddbeb3368dae7622a9e17bab7fe6eb751ab996757f9fbe"


def _load() -> dict:
    return json.loads(RESULT.read_text(encoding="utf-8"))


def test_result_exists_and_two_stages():
    assert RESULT.is_file()
    d = _load()
    assert d["schema"] == "polyglotlab-drat-k10-longcheck/1.0"
    assert d["k"] == 10
    assert "solve" in d and "check" in d
    assert d["solve"]["stage"] == "solve"
    assert d["check"]["stage"] == "check"


def test_solve_stage_generated_full_proof():
    d = _load()
    s = d["solve"]
    assert s["verdict"] == "PROOF_GENERATED"
    assert s["solve"]["returncode"] == 20  # UNSAT
    assert s["solve"]["timed_out"] is False
    assert s["solve_wall_seconds"] < s["timeout_limit_seconds"]
    assert s["proof_bytes"] > 0
    assert len(s["proof_sha256"]) == 64
    assert len(s["cnf_sha256"]) == 64
    assert s["encoding_fidelity"]["verdict"] == "PASS"


def test_check_stage_is_certified_with_guard():
    """10 色已机检查完：已证明必须检查通过 + 反例守卫 + 编码保真三样齐全。"""
    d = _load()
    c = d["check"]
    assert c["verdict"] == "UNSAT_CERTIFIED_TAMPER_OK"
    chk = c["independent_check"]
    assert chk["verified"] is True
    assert chk["timed_out"] is False
    assert chk["returncode"] == 0
    assert c["tamper_guard"]["rejected"] is True
    assert c["encoding_fidelity"]["verdict"] == "PASS"
    assert c["check_wall_seconds"] < c["check_timeout_seconds"]


def test_certificate_hash_links_solve_to_check():
    """check 阶段核对的证明必须与 solve 阶段生成的是同一份（哈希相连）。"""
    d = _load()
    s, c = d["solve"], d["check"]
    assert s["proof_sha256"] == c["proof_sha256"]
    assert s["cnf_sha256"] == c["cnf_sha256"]
    assert c["proof_bytes"] == s["proof_bytes"]


def test_honest_note_has_no_single_run_bottleneck_claim():
    """评审修订：不写「瓶颈在检查」这类别次运行才成立的定性。"""
    d = _load()
    note = d["check"]["note"]
    assert "瓶颈" not in note
    assert "验证通过" in note


def test_check_budget_self_consistent_not_hardcoded():
    """检查预算字段自洽：记录值 == 实际 timeout_limit，不写死 1200。"""
    d = _load()
    c = d["check"]
    assert c["check_timeout_seconds"] > 0
    assert c["independent_check"]["timeout_limit_seconds"] == c["check_timeout_seconds"]
    assert c["check_timeout_seconds"] > d["solve"]["solve"]["timeout_limit_seconds"]


def test_no_proof_body_in_result_and_core_summary_present():
    """结果 JSON 不含证明正文；core 摘要须有真实检查统计。"""
    raw = RESULT.read_text(encoding="utf-8")
    assert len(raw) < 100_000, "结果 JSON 不得夹带 1.64GB 证明正文"
    core = _load()["check"]["independent_check"]["core_summary"]
    assert any("verification time" in ln for ln in core)
    assert any("lemmas in core" in ln for ln in core)


def test_longer_budget_recheck_is_reproducible_without_resolve():
    """仓库外持久证明 + 复用命令存在：加长检查无需重新求解七分钟。"""
    script = (ROOT / "spikes/drat_k10_longcheck.py").read_text(encoding="utf-8")
    assert "stage_solve" in script and "stage_check" in script
    assert "REUSED_EXISTING_PROOF" in script
    assert "--check-timeout" in script
    # 无证明时诚实拒绝，不伪造结论
    assert "NO_PROOF" in script and "PROOF_MISMATCH" in script
