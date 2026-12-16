"""第 54 轮：扫描结果 ↔ 加长检查结果的交叉引用。

第 53 轮评审：扫描结果里 10 色是主预算超时、加长检查里是已证明，两份证据不互引，
只看扫描结果的人会停在旧结论。本轮在扫描结果加 cross_reference 字段，如实拷贝
加长检查的结论；断言两份证据对同一 k 的说法彼此一致、可互相追溯。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "spikes"))

from drat_k_sweep import annotate_cross_ref

SWEEP = ROOT / "spikes" / "drat_k_sweep_result.json"
LONGCHECK = ROOT / "spikes" / "drat_k10_longcheck_result.json"


def test_cross_reference_present_and_available():
    d = json.loads(SWEEP.read_text(encoding="utf-8"))
    ref = d["cross_reference"]
    assert ref["status"] == "AVAILABLE"
    assert ref["longcheck_result"] == "drat_k10_longcheck_result.json"


def test_cross_reference_matches_longcheck_file():
    """cross_reference 里的结论/耗时必须与加长检查结果文件逐字段一致（拷贝不漂移）。"""
    sweep = json.loads(SWEEP.read_text(encoding="utf-8"))
    lc = json.loads(LONGCHECK.read_text(encoding="utf-8"))
    chk = lc["check"]
    ref = sweep["cross_reference"]
    assert ref["k"] == chk["k"] == sweep["first_timeout_k"]
    assert ref["longcheck_verdict"] == chk["verdict"]
    assert ref["longcheck_check_wall_seconds"] == chk["check_wall_seconds"]
    assert ref["longcheck_check_timeout_seconds"] == chk["check_timeout_seconds"]
    # 第 55 轮：哈希核对必须实际发生（至少实例哈希），字段如实登记
    assert "instance_sha256" in ref["compared_fields"]
    if ref["status"] == "AVAILABLE":
        assert ref["longcheck_verdict"] == chk["verdict"]


def test_annotate_stale_on_instance_hash_mismatch(tmp_path, monkeypatch):
    """实例哈希不一致 → STALE_MISMATCH，不拷贝结论（评审问题 3）。"""
    import drat_k_sweep as ds
    lc = {"check": {"k": 10, "verdict": "UNSAT_CERTIFIED_TAMPER_OK",
                    "instance_sha256": "deadbeef" * 8,
                    "check_wall_seconds": 1.0,
                    "check_timeout_seconds": 60}}
    p = tmp_path / "longcheck.json"
    p.write_text(json.dumps(lc), encoding="utf-8")
    monkeypatch.setattr(ds, "LONGCHECK_OUT", p)
    out = annotate_cross_ref({"instance_sha256": "86c44d3d" * 8})
    ref = out["cross_reference"]
    assert ref["status"] == "STALE_MISMATCH"
    assert "longcheck_verdict" not in ref, "过期时不得拷贝结论"
    assert "instance_sha256 不一致" in "".join(ref["stale_reasons"])


def test_annotate_stale_on_tools_mismatch(tmp_path, monkeypatch):
    """工具哈希双方都有且不一致 → STALE_MISMATCH，不拷贝结论。"""
    import drat_k_sweep as ds
    sha = "86c44d3da8aa58a544b58ef3b248ff342fcd37d04f3aaea11eb793251f69a746"
    lc = {"check": {"k": 10, "verdict": "UNSAT_CERTIFIED_TAMPER_OK",
                    "instance_sha256": sha, "tools": {"cadical_sha256": "a" * 64,
                                                      "drat_trim_sha256": "b" * 64}}}
    p = tmp_path / "longcheck.json"
    p.write_text(json.dumps(lc), encoding="utf-8")
    monkeypatch.setattr(ds, "LONGCHECK_OUT", p)
    out = annotate_cross_ref({"instance_sha256": sha,
                              "tools": {"cadical_sha256": "c" * 64,
                                        "drat_trim_sha256": "d" * 64}})
    ref = out["cross_reference"]
    assert ref["status"] == "STALE_MISMATCH"
    assert "longcheck_verdict" not in ref


def test_annotate_instance_hash_unavailable_is_recorded_not_faked(tmp_path, monkeypatch):
    """第 56 轮：加长检查记录缺实例哈希时，必须标注 UNAVAILABLE 并限定效力。

    此前该分支既不比对也不标注就落进 AVAILABLE 照抄结论；测试此前没覆盖，
    评审问题 3 指出后补此断言。缺哈希比工具哈希缺失更根本（无法确认同一实例），
    故要求 note 明确效力受限，且 compared_fields 不含 instance_sha256。
    """
    import drat_k_sweep as ds
    lc = {"check": {"k": 10, "verdict": "UNSAT_CERTIFIED_TAMPER_OK",
                    # 故意不写 instance_sha256
                    "tools": {"cadical_sha256": "a" * 64,
                              "drat_trim_sha256": "b" * 64}}}
    p = tmp_path / "longcheck.json"
    p.write_text(json.dumps(lc), encoding="utf-8")
    monkeypatch.setattr(ds, "LONGCHECK_OUT", p)
    out = annotate_cross_ref({"instance_sha256": "86c44d3d" * 8,
                              "tools": {"cadical_sha256": "a" * 64,
                                        "drat_trim_sha256": "b" * 64}})
    ref = out["cross_reference"]
    assert "UNAVAILABLE_IN_LONGCHECK_RECORD" in ref["instance_hash_comparison"]
    assert "instance_sha256" not in ref["compared_fields"], "缺哈希不得登记为已比对"
    assert "效力" in ref["note"], "note 必须限定结论效力"
    # 工具哈希一致仍可比对，但实例无法核对这一点必须显式写入 note
    assert "缺实例哈希" in ref["note"]


def test_annotate_tools_unavailable_is_recorded_not_faked(tmp_path, monkeypatch):
    """旧版记录无工具哈希：如实记 UNAVAILABLE，不假装核对过。"""
    import drat_k_sweep as ds
    sha = "86c44d3da8aa58a544b58ef3b248ff342fcd37d04f3aaea11eb793251f69a746"
    lc = {"check": {"k": 10, "verdict": "UNSAT_CERTIFIED_TAMPER_OK",
                    "instance_sha256": sha}}
    p = tmp_path / "longcheck.json"
    p.write_text(json.dumps(lc), encoding="utf-8")
    monkeypatch.setattr(ds, "LONGCHECK_OUT", p)
    out = annotate_cross_ref({"instance_sha256": sha})
    ref = out["cross_reference"]
    assert ref["status"] == "AVAILABLE"
    assert "UNAVAILABLE_IN_LONGCHECK_RECORD" in ref["tools_comparison"]


def test_annotate_does_not_touch_curve_or_timings():
    """annotate_cross_ref 只加交叉引用字段，不得改动曲线/结论。"""
    before = json.loads(SWEEP.read_text(encoding="utf-8"))
    annotated = annotate_cross_ref(json.loads(json.dumps(before)))
    # 除 cross_reference 外所有字段逐一相等
    for key, val in before.items():
        assert annotated.get(key) == val, key


def test_annotate_missing_longcheck_is_honest(tmp_path, monkeypatch):
    """加长检查文件缺失时记 NOT_AVAILABLE，不虚构结论。"""
    import drat_k_sweep as ds
    monkeypatch.setattr(ds, "LONGCHECK_OUT", tmp_path / "no_such_file.json")
    out = annotate_cross_ref({})
    ref = out["cross_reference"]
    assert ref["status"] == "NOT_AVAILABLE"
    assert "verdict" not in ref
    assert "不代表" in ref["note"]


# ---------- 第 54 轮：严格口径 mypy 证据必须自带版本登记 ----------
def test_round36_rigor_records_locked_mypy_version():
    """round36_code_rigor.json 的 mypy 记录须登记实际执行的版本（锁定 1.18.2），
    且文件数与真实源码树一致（评审：手工更新的证据须由门禁自己重跑绑定）。"""
    d = json.loads((ROOT / "spikes" / "round36_code_rigor.json").read_text(
        encoding="utf-8"))
    m = d["audits"]["mypy"]
    assert m["status"] == "PASS"
    assert m["mypy_version"].startswith("mypy 1.18.2"), m["mypy_version"]
    assert m["error_count"] == 0
    assert m["files_checked_reported"] == m["source_files_in_tree"]
