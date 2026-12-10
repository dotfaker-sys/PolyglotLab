"""第 20 轮 · 自行下载 / Node 运行时 / 跨内核启动 回归。

守住：
  1. 下载证据自洽，且明确「全部自行下载、由程序自行取得」；
  2. Node 26.4.0 的结论是负面证据（RUNTIME_UNSUPPORTED），不得被改写成 PASS；
  3. 两个陷阱（engines 满足≠可用、负例假通过）必须留案；
  4. 跨内核 guest 启动 PASS，但 regen_cross_kernel 仍 NOT_EXECUTED；
  5. L5 / 发布信任链 / TUI 接入状态一字未改。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DL = ROOT / "spikes" / "round20_self_download_evidence.json"
NODE = ROOT / "spikes" / "opentui_spike" / "node26_g3_result.json"
BOOT = ROOT / "spikes" / "round20_cross_kernel_boot.log"
CARD = ROOT / "backend-references" / "opentui.yaml"


def _d():
    return json.loads(DL.read_text(encoding="utf-8"))


def _node():
    return json.loads(NODE.read_text(encoding="utf-8"))


def test_download_evidence_is_self_contained_and_self_downloaded():
    d = _d()
    assert d["schema"] == "polyglotlab-self-download-round20/1.0"
    assert d["status"] == "PARTIAL_ADVANCE"
    assert d["download_totals"]["files"] == len(d["downloads"])
    assert d["download_totals"]["bytes"] == sum(x["bytes"] for x in d["downloads"])
    assert d["download_totals"]["bytes"] > 100 * 1024 * 1024
    for x in d["downloads"]:
        assert len(x["sha256"]) == 64 and x["bytes"] > 0
        assert x["url"] and x["role"]
    assert any("由程序自行取得" in x for x in [d["source_policy"]["note"]])
    names = {x["file"] for x in d["downloads"]}
    for must in ("node-v26.4.0-linux-x64.tar.xz", "SHASUMS256.txt",
                 "qemu-6.2.deb", "pl_initrd.gz"):
        assert must in names


def test_node_verdict_is_negative_not_a_pass():
    n = _node()
    assert n["status"] == "NODE_RUNTIME_FFI_UNAVAILABLE"
    assert n["verdict"].startswith("Node 26.4.0 路径已实测完毕")
    assert "RUNTIME_UNSUPPORTED" in n["verdict"]
    assert n["card_status_unchanged"] == "G3_SPIKE_PASS_NOT_INTEGRATED"
    assert n["spike"]["positive"]["status"] == "FAIL"
    assert n["spike"]["probe"]["node_v26_4_0"]["ffi"] == "UNAVAILABLE"
    assert n["spike"]["probe"]["bun_1_4_0"]["ffi"] == "AVAILABLE"


def test_node_binary_was_verified_against_same_source_shasums():
    n = _node()
    b = n["node_binary"]
    assert b["version"] == "v26.4.0"
    assert b["shasums_match"] is True
    assert b["sha256"] == "5c4286dcd5bbd5acb1ccc7eb0e088bd5eb1e3affad671ee9364004f8f6a4a431"
    assert "nodejs.org" in " ".join(_d()["source_policy"]["direct_blocked"])


def test_two_traps_are_documented():
    n = _node()
    text = n["verdict"] + " " + n["engines_check"]["verdict"] + " " + \
        " ".join(n["honest_boundary"])
    assert "engines 满足" in text
    assert "负例假通过" in text
    assert n["engines_check"]["node_version_satisfies_minimum"] is True
    assert n["engines_check"]["runtime_actually_usable"] is False
    assert n["spike"]["negative"]["status"] == "FALSE_PASS"
    why = n["spike"]["negative"]["why"]
    assert "FFI 不可用" in why and "width=-1" in why and "不得计为" in why


def test_source_level_ffi_evidence_is_pinned():
    n = _node()
    s = n["source_level_evidence"]
    assert s["ffi_unavailable_defined_at_line"] == 2771
    assert s["ffi_unavailable_thrown_at_line"] == 2797
    assert s["testing_has_no_node_condition"] is True
    assert s["core_exports_has_node_condition"] is True


def test_opentui_card_still_not_integrated_but_node_path_is_tested():
    card = CARD.read_text(encoding="utf-8")
    # 第 34 轮：Bun 路径 G4–G6 通过并接入；Node 负例与第 20 轮快照原样保留
    assert "status: INTEGRATED" in card
    assert "RUNTIME_UNSUPPORTED" in card
    assert "已实测" in card
    assert "round20_note" in card
    assert "MIT AND LGPL-2.1-or-later" in card  # 第 9 轮的许可发现原文未改


def test_cross_kernel_boot_passed_with_distinct_kernels():
    d = _d()
    b = d["stream_b_cross_kernel"]
    assert b["kernel_boot"] == "PASS"
    assert b["initrd_init_executed"] == "PASS"
    assert b["qemu_exit_code"] == 0
    assert b["host_kernel"] != b["guest_kernel"]
    assert b["guest_kernel"].startswith("6.8.0-155-generic")
    assert "TCG" in b["accel"] and "KVM" in b["accel"]
    assert len(b["troubleshooting"]) >= 6
    assert any("accel-tcg-x86_64.so" in x["result"] for x in b["troubleshooting"])


def test_cross_kernel_boot_log_contains_all_markers():
    t = BOOT.read_text(encoding="utf-8", errors="replace")
    for marker in ("Linux version 6.8.0-155-generic", "Run /init as init process",
                   "POLYGLOTLAB_CROSS_KERNEL_BOOT_MARKER", "MARKER_END",
                   "reboot: Power down"):
        assert marker in t, marker
    assert "Linux (none) 6.8.0-155-generic" in t


def test_regen_and_other_boundaries_are_still_open():
    d = _d()
    b = " ".join(d["honest_boundary"])
    assert "regen_cross_kernel 仍 NOT_EXECUTED" in b
    assert "跨真实机器" in b and "UNVERIFIED" in b
    assert "L5" in b
    audit = json.loads(
        (ROOT / "supply_chain" / "native_component_audit.json").read_text(encoding="utf-8"))
    assert audit["layers"]["L5_static_linked_full_inventory"]["status"] == "UNVERIFIED"
    assert any("TUI" in x and "G3_SPIKE_PASS_NOT_INTEGRATED" in x
               for x in d["honest_boundary"])
