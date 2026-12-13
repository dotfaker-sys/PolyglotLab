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
