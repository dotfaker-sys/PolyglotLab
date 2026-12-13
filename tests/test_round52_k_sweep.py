"""第 52 轮：DSJC125.5 颜色数曲线证据完整性测试（含评审修订）。

纪律：
  - 曲线证据是真实子进程结果（spikes/drat_k_sweep_result.json），本测试只做结构
    与诚实性断言，不重新求解、不外推达标区间。
  - 评审修订：不写死预算数值（120/180）与 stop_reason，改为断言「结果里记录的
    预算与每级实际 timeout_limit_seconds 一致」「语义字段与曲线自洽」——这样
    用不同预算重跑、或 k=10 在长预算下转为 UNSAT，测试仍成立。
  - 编码保真：每一级 encoding_fidelity 必须从 CNF 文本反解核对与原图边一一对应。
  - deep_probe：首个超时点的加长预算结果必须诚实（求解完成但检查超时=CHECK_TIMEOUT，
    不得写成已证明）；k≥timeout+1 明确未测试。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "spikes"))

RESULT = ROOT / "spikes/drat_k_sweep_result.json"
LOCKS = ROOT / "third_party/SHA256SUMS.cadical_drat.txt"

CADICAL_SHA = "7b73df0a6d9cf3c751a1948300e5baff8e82c4d39bcd88f0c063b5f5cfb8b33e"
DRAT_SHA = "a48ebed7b4b6b373d3ddbeb3368dae7622a9e17bab7fe6eb751ab996757f9fbe"
VALID_STOP_REASONS = {
    "FIRST_SOLVE_TIMEOUT", "FIRST_CHECK_TIMEOUT", "UNEXPECTED_RC", "K_HARD_CAP_REACHED",
}


def _load() -> dict:
    return json.loads(RESULT.read_text(encoding="utf-8"))


def test_result_exists_and_schema():
    assert RESULT.is_file()
    d = _load()
    assert d["schema"] == "polyglotlab-drat-k-sweep/1.0"
    assert d["round"] == 52
    assert d["instance"] == "DSJC125.5.col"
    # 评审修订：不写死 stop_reason 字面值，只要求合法且与曲线末级自洽
    assert d["stop_reason"] in VALID_STOP_REASONS
    last = d["curve"][-1]
    if d["stop_reason"] == "FIRST_SOLVE_TIMEOUT":
        assert last["verdict"] == "TIMEOUT"
    elif d["stop_reason"] == "FIRST_CHECK_TIMEOUT":
        assert last["verdict"] in ("CHECK_TIMEOUT", "UNSAT_UNVERIFIED")
    elif d["stop_reason"] == "UNEXPECTED_RC":
        assert last["verdict"].startswith("UNEXPECTED_RC")


def test_tools_sha256_match_lockfile():
    d = _load()
    assert d["tools"]["cadical_sha256"] == CADICAL_SHA
    assert d["tools"]["drat_trim_sha256"] == DRAT_SHA
    lock = LOCKS.read_text(encoding="utf-8")
    assert CADICAL_SHA in lock and DRAT_SHA in lock


def test_budget_consistent_with_every_level():
    """评审修订：断言记录的预算与每级实际使用的 timeout_limit_seconds 一致，不写死数值。"""
    d = _load()
    b = d["budget"]
    assert b["solve_timeout_seconds"] > 0
    assert b["check_timeout_seconds"] > 0
    assert b["k_start"] >= 1
    assert b["k_hard_cap"] >= b["k_start"]
    for r in d["curve"]:
        assert r["solve"]["timeout_limit_seconds"] == b["solve_timeout_seconds"]
        if "independent_check" in r:
            assert r["independent_check"]["timeout_limit_seconds"] == b["check_timeout_seconds"]
        if "tamper_guard" in r and "independent_check" not in r:
            # 守卫在 UNSAT 路径上总与检查同预算；此处仅确保字段存在时不矛盾
            assert isinstance(r["tamper_guard"], dict)


def test_instance_identity():
    d = _load()
    assert d["nodes"] == 125
    assert d["edges"] == 3891
    assert len(d["instance_sha256"]) == 64


def test_curve_is_contiguous_from_k_start():
    d = _load()
    ks = [r["k"] for r in d["curve"]]
    assert ks == list(range(d["budget"]["k_start"], d["budget"]["k_start"] + len(ks)))


def test_last_certified_and_first_timeout_consistent():
    d = _load()
    last = d["last_certified_k"]
    ft = d["first_timeout_k"]
    assert last is not None and ft is not None
    assert ft == last + 1
    certified = [r["k"] for r in d["curve"]
                 if r["verdict"] == "UNSAT_CERTIFIED_TAMPER_OK"]
    assert certified == list(range(d["budget"]["k_start"], last + 1))


def test_higher_k_not_tested_is_explicit():
    """评审修订：首个超时点 ≠ 能力边界，k>=ft+1 必须显式标注未测试。"""
    d = _load()
    assert d["higher_k_tested"] is False
    ft = d["first_timeout_k"]
    assert any(f"k≥{ft + 1}" in r.get("note", "") or f"k>={ft + 1}" in r.get("note", "")
               for r in d["curve"]), "超时点记录须显式写明更高 k 未测试"
    # scope 必须明确否定「能力边界」这一定性（允许「≠能力边界 / 不是能力边界」的否定式）
    scope = d["discipline"]["scope"]
    assert ("≠能力边界" in scope or "不是能力边界" in scope
            or "非能力边界" in scope), scope


def test_every_level_encoding_fidelity_matches_graph():
    """编码核对：每一级都从 CNF 反解并确认与原图边一一对应（证明+原图双支撑）。"""
    d = _load()
    for r in d["curve"]:
        ef = r["encoding_fidelity"]
        assert ef["verdict"] == "PASS", f"k={r['k']} 编码核对未通过: {ef}"
        assert ef["header_vars"] == d["nodes"] * r["k"]
        assert ef["header_clauses"] == d["nodes"] + d["edges"] * r["k"]
        assert ef["extra_edges_not_in_graph"] == []
        assert ef["missing_edges_from_graph"] == []
        assert ef["edges_with_wrong_color_count"] == []
        assert ef["malformed_clause_count"] == 0
        assert all(ef["checks"].values())


def test_all_certified_points_have_independent_check_and_tamper_guard():
    d = _load()
    for r in d["curve"]:
        if r["verdict"] != "UNSAT_CERTIFIED_TAMPER_OK":
            continue
        assert r["independent_check"]["verified"] is True
        assert r["tamper_guard"]["rejected"] is True
        assert r["independent_check"]["returncode"] == 0
        assert r["cnf_vars"] == r["nodes"] * r["k"]
        assert r["proof_bytes"] > 0
        assert r["solve_wall_seconds"] >= 0
        assert r["check_wall_seconds"] >= 0


def test_first_timeout_is_honest():
    d = _load()
    b = d["curve"][-1]
    assert b["k"] == d["first_timeout_k"]
    assert b["verdict"] == "TIMEOUT"
    assert b["solve"]["timed_out"] is True
    assert b["solve"]["returncode"] == "TIMEOUT"
    assert b["solve"]["wall_seconds"] >= d["budget"]["solve_timeout_seconds"]
    assert "不推断" in b["note"]
    assert "independent_check" not in b
    assert "tamper_guard" not in b


def test_proof_size_grows_monotonically_until_timeout():
    d = _load()
    certified = [r for r in d["curve"]
                 if r["verdict"] == "UNSAT_CERTIFIED_TAMPER_OK"]
    sizes = [r["proof_bytes"] for r in certified]
    assert sizes == sorted(sizes), "证明大小应随 k 单调不减（难度曲线证据）"


def test_deep_probe_present_and_honest():
    """评审修订：k=10 用加长预算重跑的结果必须在证据里，且诚实反映求解/检查瓶颈。"""
    d = _load()
    assert "deep_probe" in d, "须包含首个超时点的加长预算探测"
    dp = d["deep_probe"]
    assert dp["k"] == d["first_timeout_k"]
    assert dp["encoding_fidelity"]["verdict"] == "PASS"
    assert dp["budget"]["solve_timeout_seconds"] > d["budget"]["solve_timeout_seconds"]
    assert dp["solve"]["timed_out"] is False, "加长预算下求解应完成（实测 UNSAT）"
    assert dp["solve"]["returncode"] == 20
    assert dp["proof_bytes"] > d["curve"][-1]["proof_bytes"]
    # 实测：求解完成但大证明检查超预算 -> CHECK_TIMEOUT；不得写成 UNSAT_CERTIFIED
    assert dp["verdict"] == "CHECK_TIMEOUT"
    assert "不得声称已证明" in dp["note"]
    assert "瓶颈在检查" in dp["note"]
    assert dp["independent_check"]["timed_out"] is True
    assert "tamper_guard" not in dp


def test_no_performance_claims_in_result():
    d = _load()
    assert "不排名" in d["discipline"]["performance"]
    assert "不声明色数" in d["discipline"]["scope"]
