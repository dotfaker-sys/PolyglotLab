"""第 52 轮：DSJC125.5 颜色数曲线证据完整性测试（含评审修订）。

纪律：
  - 曲线证据是真实子进程结果（spikes/drat_k_sweep_result.json），本测试只做结构
    与诚实性断言，不重新求解、不外推达标区间。
  - 评审修订：不写死预算数值（120/180）与 stop_reason，改为断言「结果里记录的
    预算与每级实际 timeout_limit_seconds 一致」「语义字段与曲线自洽」——这样
    用不同预算重跑、或 k=10 在长预算下转为 UNSAT，测试仍成立。
  - 编码保真：每一级 encoding_fidelity 必须从 CNF 文本反解核对与原图边一一对应。
  - deep_probe：首个超时点的加长预算结果必须按结论分支断言——检查超时不得有反例守卫，
    已证明必须同时有检查通过+守卫；不写死「本次一定是 CHECK_TIMEOUT」，否则加长检查
    预算把 k=10 查完后测试会红。k≥timeout+1 明确未测试。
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
VALID_STOP_VERDICTS = {
    "TIMEOUT", "CHECK_TIMEOUT", "UNSAT_CERTIFIED_TAMPER_OK", "UNSAT_UNVERIFIED",
}


def _load() -> dict:
    return json.loads(RESULT.read_text(encoding="utf-8"))


def _assert_honest_record(r: dict) -> None:
    """对停止级/加长探测记录按结论分支断言诚实性，不绑定本次具体 verdict。

    这样当检查预算加长、k=10 从 CHECK_TIMEOUT 转为已证明时，测试仍成立：
      - 求解超时(TIMEOUT)：不得有检查/守卫，不得推断 UNSAT/SAT；
      - 检查超时(CHECK_TIMEOUT)：可有检查(超时)，但绝不得有反例守卫，且不得声称已证明；
      - 已证明(UNSAT_CERTIFIED_TAMPER_OK)：必须同时有「检查通过」与「反例守卫拒绝」两样；
      - UNSAT_UNVERIFIED：检查未达证明口径，不得冒充已证明。
    """
    v = r["verdict"]
    assert v in VALID_STOP_VERDICTS, v
    solve = r["solve"]
    if v == "TIMEOUT":
        assert solve["timed_out"] is True
        assert solve["returncode"] == "TIMEOUT"
        assert solve["wall_seconds"] >= solve["timeout_limit_seconds"]
        assert "不推断" in r["note"]
        assert "independent_check" not in r
        assert "tamper_guard" not in r
    elif v == "CHECK_TIMEOUT":
        assert solve["timed_out"] is False
        chk = r["independent_check"]
        assert chk["timed_out"] is True
        assert chk["verified"] is False
        assert "不得声称已证明" in r["note"]
        # 检查超时时守卫不适用：这条正是评审要求「不得有反例守卫记录」的点
        assert "tamper_guard" not in r
    elif v == "UNSAT_CERTIFIED_TAMPER_OK":
        assert solve["timed_out"] is False
        chk = r["independent_check"]
        assert chk["timed_out"] is False
        assert chk["verified"] is True
        assert chk["returncode"] == 0
        # 已证明必须「检查通过 + 反例守卫」两样齐全
        assert r["tamper_guard"]["rejected"] is True
        assert r["proof_bytes"] > 0
    else:  # UNSAT_UNVERIFIED
        assert solve["timed_out"] is False
        assert r["independent_check"]["verified"] is False
        assert "已证明" not in r["verdict"]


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
    """评审修订：按结论分支断言，不再写死「本次一定是求解超时」。"""
    d = _load()
    b = d["curve"][-1]
    assert b["k"] == d["first_timeout_k"]
    _assert_honest_record(b)


def test_proof_size_grows_monotonically_until_timeout():
    d = _load()
    certified = [r for r in d["curve"]
                 if r["verdict"] == "UNSAT_CERTIFIED_TAMPER_OK"]
    sizes = [r["proof_bytes"] for r in certified]
    assert sizes == sorted(sizes), "证明大小应随 k 单调不减（难度曲线证据）"


def test_deep_probe_present_and_honest():
    """评审修订：加长探测按结论分支断言——检查超时/已证明两种走向都必须诚实。

    不写死「本次一定 CHECK_TIMEOUT」「瓶颈在检查」：把检查预算加长把 k=10 查完后，
    若结论转为 UNSAT_CERTIFIED_TAMPER_OK，本测试仍须通过（且强制要求守卫记录）。
    """
    d = _load()
    assert "deep_probe" in d, "须包含首个超时点的加长预算探测"
    dp = d["deep_probe"]
    assert dp["k"] == d["first_timeout_k"]
    assert dp["encoding_fidelity"]["verdict"] == "PASS"
    assert dp["budget"]["solve_timeout_seconds"] > d["budget"]["solve_timeout_seconds"]
    _assert_honest_record(dp)
    # 加长预算确实把这次求解跑完了（无论后续检查结论如何，这是 deep probe 的前提）
    if dp["verdict"] in ("CHECK_TIMEOUT", "UNSAT_CERTIFIED_TAMPER_OK", "UNSAT_UNVERIFIED"):
        assert dp["solve"]["returncode"] == 20
        assert dp["proof_bytes"] > 0
    # 预算字段自洽：不写死 600/300 数值
    assert dp["solve"]["timeout_limit_seconds"] == dp["budget"]["solve_timeout_seconds"]
    if "independent_check" in dp:
        assert dp["independent_check"]["timeout_limit_seconds"] == dp["budget"]["check_timeout_seconds"]


def test_no_performance_claims_in_result():
    d = _load()
    assert "不排名" in d["discipline"]["performance"]
    assert "不声明色数" in d["discipline"]["scope"]


# ---------- 评审修订：无 --deep 重跑不得抹掉加长探测证据 ----------
def test_merge_deep_probe_keeps_prior_when_compatible():
    """无 --deep 重跑、实例/工具/超时点一致时沿用既有 deep_probe 并标注来源。"""
    from drat_k_sweep import merge_deep_probe

    prior = _load()
    fresh = {k: v for k, v in prior.items() if k != "deep_probe"}
    out = merge_deep_probe(fresh, prior)
    assert out["deep_probe"] == prior["deep_probe"]
    assert out["deep_probe_reused_from_prior"] is True
    assert out["deep_probe_prior_generated_at_utc"] == prior["generated_at_utc"]


def test_merge_deep_probe_rejects_instance_or_tool_drift():
    """实例或工具变了：旧 deep_probe 不再适用，必须丢弃，不得张冠李戴。"""
    from drat_k_sweep import merge_deep_probe

    prior = _load()
    fresh = {k: v for k, v in prior.items() if k != "deep_probe"}
    fresh["tools"] = dict(fresh["tools"], cadical_sha256="0" * 64)
    out = merge_deep_probe(fresh, prior)
    assert "deep_probe" not in out
    assert out["deep_probe_reused_from_prior"] is False

    fresh2 = {k: v for k, v in prior.items() if k != "deep_probe"}
    fresh2["first_timeout_k"] = (prior["first_timeout_k"] or 10) - 1
    out2 = merge_deep_probe(fresh2, prior)
    assert "deep_probe" not in out2


def test_merge_deep_probe_noop_when_fresh_has_probe():
    """本次已跑 --deep 得到 deep_probe：merge 不得覆盖它、不得标沿用。"""
    from drat_k_sweep import merge_deep_probe

    prior = _load()
    fresh = dict(prior)  # 含 deep_probe
    fresh["generated_at_utc"] = "2026-01-01T00:00:00+00:00"
    out = merge_deep_probe(fresh, prior)
    assert out["deep_probe"] == prior["deep_probe"]
    assert out["deep_probe_reused_from_prior"] is False
