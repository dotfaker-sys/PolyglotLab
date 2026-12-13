"""第 52 轮：DSJC125.5 颜色数能力曲线证据完整性测试。

纪律：
  - 曲线证据是真实子进程结果（spikes/drat_k_sweep_result.json），本测试只做结构
    与诚实性断言，不重新求解、不外推达标区间。
  - 核心断言：k=3..last_certified 全部 UNSAT 机检 + 反例守卫通过；首个边界点
    verdict=TIMEOUT 且 timed_out=True，绝不把超时写成 UNSAT/SAT。
  - 工具 sha256 绑定 Evidence Card 锁定值；预算参数如实记录。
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


def _load() -> dict:
    return json.loads(RESULT.read_text(encoding="utf-8"))


def test_result_exists_and_schema():
    assert RESULT.is_file()
    d = _load()
    assert d["schema"] == "polyglotlab-drat-k-sweep/1.0"
    assert d["round"] == 52
    assert d["instance"] == "DSJC125.5.col"
    assert d["stop_reason"] == "FIRST_SOLVE_TIMEOUT"


def test_tools_sha256_match_lockfile():
    d = _load()
    assert d["tools"]["cadical_sha256"] == CADICAL_SHA
    assert d["tools"]["drat_trim_sha256"] == DRAT_SHA
    lock = LOCKS.read_text(encoding="utf-8")
    assert CADICAL_SHA in lock and DRAT_SHA in lock


def test_budget_recorded():
    d = _load()
    b = d["budget"]
    assert b["solve_timeout_seconds"] == 120
    assert b["check_timeout_seconds"] == 180
    assert b["k_start"] == 3
    assert b["k_hard_cap"] >= 10


def test_instance_identity():
    d = _load()
    assert d["nodes"] == 125
    assert d["edges"] == 3891
    assert len(d["instance_sha256"]) == 64


def test_curve_is_contiguous_from_k_start():
    d = _load()
    ks = [r["k"] for r in d["curve"]]
    assert ks == list(range(d["budget"]["k_start"], d["budget"]["k_start"] + len(ks)))


def test_last_certified_and_boundary_consistent():
    d = _load()
    last = d["last_certified_k"]
    boundary = d["first_boundary_k"]
    assert last is not None and boundary is not None
    assert boundary == last + 1
    certified = [r["k"] for r in d["curve"]
                 if r["verdict"] == "UNSAT_CERTIFIED_TAMPER_OK"]
    assert certified == list(range(3, last + 1))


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


def test_boundary_is_honest_timeout():
    d = _load()
    b = d["curve"][-1]
    assert b["k"] == d["first_boundary_k"]
    assert b["verdict"] == "TIMEOUT"
    assert b["solve"]["timed_out"] is True
    assert b["solve"]["returncode"] == "TIMEOUT"
    assert b["solve"]["wall_seconds"] >= d["budget"]["solve_timeout_seconds"]
    assert "不推断" in b["note"]
    # 超时点不得有任何机检/反例字段，避免误读为已证明
    assert "independent_check" not in b
    assert "tamper_guard" not in b


def test_proof_size_grows_monotonically_until_boundary():
    d = _load()
    certified = [r for r in d["curve"]
                 if r["verdict"] == "UNSAT_CERTIFIED_TAMPER_OK"]
    sizes = [r["proof_bytes"] for r in certified]
    assert sizes == sorted(sizes), "证明大小应随 k 单调不减（难度曲线证据）"


def test_no_performance_claims_in_result():
    d = _load()
    assert "不排名" in d["discipline"]["performance"]
    assert "不声明色数" in d["discipline"]["scope"]
