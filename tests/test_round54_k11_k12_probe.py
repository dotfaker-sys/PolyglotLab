"""第 54/55 轮：k=11/12 探针证据的诚实性断言（按结论分支，不写死本次结果）。

第 55 轮评审：文件头写着"结论变化不得破坏本文件"，但断言写死了预算==1800 与
"当前结论是超时"——以后任何一级跑通就会失败。现照第 52 轮写法按结论分支：
  - 求解 TIMEOUT：不得有检查/守卫记录，不得推断 UNSAT/SAT；
  - PROOF_GENERATED：求解完成、证明哈希在案，尚未检查，不得声称已证明；
  - CHECK_TIMEOUT：检查超时不得有守卫记录，不得声称已证明；
  - UNSAT_CERTIFIED_TAMPER_OK：检查通过与守卫拒绝两样必须齐全；
  - UNSAT_UNVERIFIED / CHECK_FAILED：不得声称已证明。
预算断言只查一致性（记录的预算与实际耗时/字段相符），不写死数值。
"""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RESULT = ROOT / "spikes" / "drat_k11_k12_result.json"
PROVENANCE = ROOT / "spikes" / "dsjc125_5_provenance.json"


def _load() -> dict:
    return json.loads(RESULT.read_text(encoding="utf-8"))


def _assert_honest_probe(rec: dict) -> None:
    """按结论分支断言单条探针记录的诚实性（求解阶段字段在顶层）。"""
    verdict = rec["verdict"]
    solve = rec["solve"]
    # 任何结论都要求：编码保真 PASS、实例哈希与溯源一致、预算自洽
    assert rec["encoding_fidelity"]["verdict"] == "PASS", rec["k"]
    prov = json.loads(PROVENANCE.read_text(encoding="utf-8"))
    assert rec["instance_sha256"] == prov["local_sha256"], rec["k"]
    assert rec["nodes"] == 125 and rec["edges"] == 3891, rec["k"]
    if solve["timed_out"]:
        assert verdict == "TIMEOUT"
        assert solve["wall_seconds"] >= rec["timeout_limit_seconds"]
        assert "不得推断" in rec["note"]
        assert "independent_check" not in rec and "tamper_guard" not in rec
    else:
        assert solve["wall_seconds"] <= rec["timeout_limit_seconds"]
        if verdict == "PROOF_GENERATED":
            assert solve["returncode"] == 20
            assert rec["proof_sha256"] and rec["proof_bytes"] > 0
            assert "independent_check" not in rec and "tamper_guard" not in rec, \
                "PROOF_GENERATED 阶段不得携带检查结论"
        elif verdict == "SAT":
            assert solve["returncode"] == 10
            assert "不据此推断色数" in rec["note"]
        else:
            raise AssertionError(f"k={rec['k']}: 非预期求解结论 {verdict}")
    # 检查阶段（未来跑 check 后出现）单独按结论分支
    check = rec.get("independent_check")
    if check is not None:
        if check["timed_out"]:
            assert verdict == "CHECK_TIMEOUT"
            assert check["verified"] is False
            assert "tamper_guard" not in rec
            assert "不得声称已证明" in rec["note"]
        else:
            if check["verified"]:
                assert verdict in ("UNSAT_CERTIFIED_TAMPER_OK", "UNSAT_UNVERIFIED")
                guard = rec.get("tamper_guard")
                if verdict == "UNSAT_CERTIFIED_TAMPER_OK":
                    assert guard is not None and guard["rejected"] is True, \
                        "已证明必须同时有检查通过与守卫拒绝"
                else:
                    assert guard is None or guard["rejected"] is not True
            else:
                assert verdict == "CHECK_FAILED"
                assert "不得声称已证明" in rec["note"]


def test_probes_present_for_11_and_12():
    """两级探针必须都在，且 stage 字段与结论自洽——不写死"停在求解阶段"。

    第 56 轮评审：原断言写死 stage=="solve"，以后任一级推进到 check 阶段
    （PROOF_GENERATED / CHECK_TIMEOUT / UNSAT_CERTIFIED_*）就会被这条测试
    误判失败。改为按结论分支核对 stage，与 _assert_honest_probe 同一纪律：
      - 求解期结论（TIMEOUT / SAT / PROOF_GENERATED）→ stage 必须是 solve；
      - 检查期结论（CHECK_TIMEOUT / UNSAT_* / CHECK_FAILED）→ stage 必须是 check。
    """
    d = _load()
    assert set(d["probes"]) >= {"11", "12"}
    solve_verdicts = {"TIMEOUT", "SAT", "PROOF_GENERATED"}
    check_verdicts = {"CHECK_TIMEOUT", "UNSAT_CERTIFIED_TAMPER_OK",
                      "UNSAT_UNVERIFIED", "CHECK_FAILED"}
    for k in ("11", "12"):
        rec = d["probes"][k]
        stage = rec["stage"]
        verdict = rec["verdict"]
        if verdict in solve_verdicts:
            assert stage == "solve", (k, verdict, stage)
        elif verdict in check_verdicts:
            assert stage == "check", (k, verdict, stage)
        else:
            raise AssertionError(f"k={k}: 未识别的结论 {verdict}")


def test_records_honest_by_verdict_branch():
    d = _load()
    for k in ("11", "12"):
        _assert_honest_probe(d["probes"][k])


def test_partial_proof_disposition_recorded():
    """截断证明的去向必须记账（已删除且只留字节数，或仍在仓库外持久目录）。"""
    d = _load()
    for k in ("11", "12"):
        r = d["probes"][k]
        if r["verdict"] == "TIMEOUT":
            assert "partial_proof_disposition" in r, r["k"]
            assert "DELETED" in r["partial_proof_disposition"]["status"] or \
                "KEPT" in r["partial_proof_disposition"]["status"], r["k"]


def test_concurrency_recorded():
    """并发情况必须记账（并行/串行及重叠时长）。"""
    d = _load()
    assert "execution" in d
    assert d["execution"]["overlap_seconds"] >= 0
    assert d["execution"]["mode"] in ("SERIAL", "OVERLAPPED")
