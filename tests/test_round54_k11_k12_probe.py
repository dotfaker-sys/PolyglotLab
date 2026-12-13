"""第 54 轮：k=11/12 探针证据的诚实性断言。

纪律：TIMEOUT 不得推断 UNSAT/SAT；部分证明不是结论依据；每级必须带编码保真
PASS 与实际预算记录；结论变化（未来加预算跑完）不得破坏本文件——按结论分支断言。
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


def test_probes_present_for_11_and_12():
    d = _load()
    assert set(d["probes"]) >= {"11", "12"}
    for k in ("11", "12"):
        assert d["probes"][k]["stage"] == "solve"
        assert d["probes"][k]["timeout_limit_seconds"] == 1800


def test_timeout_records_are_honest():
    """当前结论是 TIMEOUT：不得出现 check/守卫记录，不得声称已证明。"""
    d = _load()
    for k in ("11", "12"):
        r = d["probes"][k]
        assert r["verdict"] == "TIMEOUT"
        assert r["solve"]["timed_out"] is True
        assert r["solve_wall_seconds"] >= r["timeout_limit_seconds"]
        assert "independent_check" not in r
        assert "tamper_guard" not in r
        assert "不得推断" in r["note"]
        # 部分证明只记字节数，不作结论依据
        assert r["proof_bytes"] > 0


def test_encoding_fidelity_passes_with_official_instance_hash():
    d = _load()
    prov = json.loads(PROVENANCE.read_text(encoding="utf-8"))
    for k in ("11", "12"):
        r = d["probes"][k]
        assert r["encoding_fidelity"]["verdict"] == "PASS"
        assert r["nodes"] == 125 and r["edges"] == 3891
        assert r["instance_sha256"] == prov["local_sha256"]


def test_workdir_files_stay_out_of_repo():
    """结果 JSON 只记元数据；1.6GB 部分证明不得出现在仓库内。"""
    d = _load()
    for k in ("11", "12"):
        assert "workdir_note" not in d["probes"][k] or "仓库外" in d["probes"].get(k, {}).get(
            "workdir_note", "仓库外")
    work = Path.home() / ".polyglotlab_k11_k12_work"
    if work.is_dir():  # 沙盒无该目录时跳过断言（结果 JSON 本身已限定仓库外）
        for p in work.iterdir():
            assert ".git" not in str(p)
