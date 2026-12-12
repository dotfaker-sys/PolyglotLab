"""第 32 轮：失败项复跑证据与最终制品跨内核重放的守门测试。"""
import hashlib
import json
import platform
import re
from pathlib import Path

import pytest  # 第48轮:制品缺失skip守卫

ROOT = Path(__file__).resolve().parent.parent
BASE = "e41258050667f8bb31ee4a9eb09ac0a977b87a78bb0f1d3dfcf20a06167ff000"


def _j(rel):
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def test_round32_boot_log_markers_and_tsc_fix():
    t = (ROOT / "spikes" / "round32_cross_kernel_boot.log").read_text(
        encoding="utf-8", errors="replace")
    for marker in ("Linux version 6.8.0-155-generic", "Fast TSC calibration using PIT",
                   "Run /init", "POLYGLOTLAB_CROSS_KERNEL_BOOT_MARKER", "BOOT_OK",
                   "REGEN_RESULT_BEGIN", "PYTHON_EXIT=0", "MARKER_END",
                   "reboot: Power down"):
        assert marker in t, marker
    assert "Unable to calibrate against PIT" not in t


def test_round32_v3_root_cause_and_fix():
    d = _j("spikes/round32_v3_root_cause.json")
    assert d["result"] == "TIMEOUT_420S"          # 原失败保留
    assert d["qemu_exit"] == 124
    r = d["round32_resolution"]
    assert r["status"] == "REPLAYED_PASS"
    assert "pit=on" in r["fix"]
    assert "microvm" in r["root_cause"]
    assert r["original_failure_kept"] is True
    assert r["outcomes"]["v3_aggregate_sha"].startswith("PASS")


def test_round32_aggregate_sha_matches_host():
    d = _j("spikes/round32_guest_replay.json")
    a = d["v3_aggregate_sha_experiment"]
    assert a["match"] is True
    assert a["guest_files"] == a["host_files"] == 419
    assert a["guest_sha256"] == a["host_sha256"]


def test_round32_f1_encodings_fixed():
    d = _j("spikes/round32_guest_replay.json")
    assert d["v1_encodings_fix"] == "PASS"
    assert d["environment"]["encodings_import"] == "PASS"
    assert d["environment"]["pythonhome"] == "/python"


def test_round32_final_artifact_replay_same():
    d = _j("spikes/round32_guest_replay.json")
    c = d["comparison"]
    assert c["status"] == "SAME"
    assert c["base_member_count"] == c["guest_member_count"] == 234
    assert c["content_changed"] == []
    assert d["replay"]["sha256"] == BASE
    assert d["environment"]["guest_kernel"] == "6.8.0-155-generic"
    assert d["environment"]["guest_kernel"] != platform.release()


def test_round32_failure_replay_all_green():
    if not (ROOT.parent / "PolyglotLab_第三十二轮_失败项复跑全绿.log").is_file():
        pytest.skip("ROUND32_LOG_ABSENT: 历史复跑日志在仓外持久层，不入库")
    d = _j("spikes/round32_failure_replay.json")
    assert d["status"] == "PASS"
    assert d["passed"] == 4 and d["failed"] == 0
    assert len(d["tests"]) == 4
    log = ROOT.parent / "PolyglotLab_第三十二轮_失败项复跑全绿.log"
    assert log.is_file()
    t = log.read_text(encoding="utf-8")
    assert not re.search(r"^(FAILED|ERROR)", t, re.MULTILINE)


def test_round32_souffle_license_filled():
    p = ROOT / "third_party" / "souffle" / "LICENSE"
    assert p.is_file()
    h = hashlib.sha256(p.read_bytes()).hexdigest()
    assert h.startswith("a8fa2b59b71f")
    b = (ROOT / "third_party" / "souffle" / "BUILD.md").read_text(encoding="utf-8")
    assert "a8fa2b59b71f4bf1aaf8" in b


def test_round32_evidence_boundaries():
    e = _j("spikes/round32_cross_kernel_evidence.json")
    assert len(e["failures_replayed"]) == 4
    assert all(x["status"] == "PASS" for x in e["failures_replayed"])
    assert e["final_artifact_replay"]["status"] == "SAME"
    assert e["gap_filled"]["status"] == "FILLED"
    joined = " ".join(e["boundaries"])
    assert "跨真实机器" in joined and "UNVERIFIED" in joined
    assert "不是环境漂移" in joined
