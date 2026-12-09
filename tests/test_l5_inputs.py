"""第 19 轮 · L5 输入台账回归。

守住：
  1. 台账只描述输入，绝不冒充 SBOM / SPDX 判定 / L5 转正；
  2. 数量与四类源文件自洽（19 声明 / 13 原文 / 749 bun / 204 cargo / 16 内嵌许可）；
  3. Cargo.lock 不含 license 字段这一硬事实必须留案，不许凭空填许可证；
  4. lock 文件哈希与第 15 轮 LOCKS.json 记录一致；
  5. 输出确定性、无本机绝对路径；脚本可重放。
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INV = ROOT / "supply_chain" / "l5_input_inventory.json"
SCRIPT = ROOT / "tools" / "build_l5_inputs.py"


def _d():
    return json.loads(INV.read_text(encoding="utf-8"))


def _sha(rel):
    return hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()


def _load_builder():
    spec = importlib.util.spec_from_file_location("pl_build_l5_inputs", SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_status_is_input_only_and_l5_still_unverified():
    d = _d()
    assert d["schema"] == "polyglotlab-l5-input-inventory/1.0"
    assert d["status"] == "INPUT_INVENTORY_ONLY"
    assert d["l5_status"] == "UNVERIFIED"
    audit = json.loads(
        (ROOT / "supply_chain" / "native_component_audit.json").read_text(encoding="utf-8"))
    assert audit["layers"]["L5_static_linked_full_inventory"]["status"] == "UNVERIFIED"
    purpose = d["purpose"]
    for required in ("不是 SBOM", "不是 SPDX 判定", "不证明静态链接关系"):
        assert required in purpose


def test_counts_are_self_consistent_with_sources():
    d = _d()
    s, t = d["sources"], d["totals"]
    assert t["ortools_declared"] == 19 == len(d["ortools_declared"])
    assert t["ortools_license_texts"] == 13 == s["ortools_dependencies"]["license_texts_fetched"]
    assert t["bun_packages"] == 749 == len(d["bun_packages"]) == s["bun_lock"]["packages"]
    assert t["cargo_packages"] == 204 == len(d["cargo_packages"]) == s["cargo_lock"]["packages"]
    assert t["opentui_license_files"] == 16 == len(d["opentui_license_files"])
    assert t["review_entries"] == sum(
        len(d[k]) for k in ("ortools_declared", "bun_packages",
                            "cargo_packages", "opentui_license_files"))
    assert s["bun_lock"]["workspaces"] >= 8


def test_every_entry_requires_manual_review_and_no_license_is_guessed():
    d = _d()
    for key in ("ortools_declared", "bun_packages", "cargo_packages",
                "opentui_license_files"):
        for x in d[key]:
            assert x["spdx_status"] == "REQUIRES_MANUAL_REVIEW", (key, x)
    # Cargo.lock / bun.lock 本身不带许可证，台账不得凭空生成 license 字段
    for key in ("cargo_packages", "bun_packages"):
        assert all("license" not in x for x in d[key]), f"{key} 出现猜测的 license"
    assert any("不做任何许可证自动判定" in x for x in d["honest_boundary"])


def test_cargo_lock_has_no_license_field_and_absence_is_documented():
    d = _d()
    c = d["sources"]["cargo_lock"]
    assert c["license_field_present"] is False
    assert "不含 license 字段" in c["license_field_note"]
    assert "cargo deny" in c["license_field_note"]
    assert any("cargo deny" in x for x in d["not_done"])
    assert any("静态链接" in x for x in d["honest_boundary"])


def test_lock_hashes_match_round15_records():
    d = _d()
    locks = json.loads(
        (ROOT / "third_party/opentui_licenses/locks/LOCKS.json").read_text(encoding="utf-8"))
    rec = d["sources"]["locks_meta"]["recorded_hashes"]
    for name, meta in locks["files"].items():
        saved = meta["saved_as"]
        rel = "third_party/opentui_licenses/" + saved
        assert _sha(rel) == meta["sha256"], name
        assert rec[name]["sha256"] == meta["sha256"]
    assert _sha("third_party/opentui_licenses/locks/bun.lock") == d["sources"]["bun_lock"]["sha256"]
    assert _sha("third_party/opentui_licenses/locks/packages__rust__Cargo.lock") == \
        d["sources"]["cargo_lock"]["sha256"]
    assert d["sources"]["ortools_dependencies"]["sha256"] == \
        _sha("third_party/ortools_upstream/Dependencies.txt")


def test_ortools_evidence_status_accounting():
    d = _d()
    from collections import Counter
    c = Counter(x["evidence_status"] for x in d["ortools_declared"])
    assert c["FETCHED"] == 13
    assert c["NOT_IN_CACHE"] == 3 and c["NO_UPSTREAM_MAPPING"] == 3
    fetched = [x for x in d["ortools_declared"] if x["evidence_status"] == "FETCHED"]
    assert all(x["license_file"] and x["license_sha256"] for x in fetched)
    assert all(x["license_file"] is None for x in d["ortools_declared"]
               if x["evidence_status"] != "FETCHED")


def test_embedded_license_hashes_match_extracted_files():
    d = _d()
    for x in d["opentui_license_files"]:
        rel = "third_party/opentui_licenses/" + x["file"]
        assert (ROOT / rel).is_file(), rel
        assert x["bytes"] == (ROOT / rel).stat().st_size
        assert x["sha256"] == _sha(rel)


def test_no_host_absolute_paths_and_output_is_deterministic():
    t = INV.read_text(encoding="utf-8")
    for bad in ("/tmp/pl_", "/data/workspace", "/opt/yb", "/home/"):
        assert bad not in t, f"泄漏本机路径 {bad}"
    before = INV.read_bytes()
    r = subprocess.run([sys.executable, str(SCRIPT)], cwd=str(ROOT),
                       capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    assert INV.read_bytes() == before, "两次生成必须字节一致"


def test_builder_build_matches_on_disk_file():
    b = _load_builder()
    assert json.dumps(b.build(), ensure_ascii=False, indent=2, sort_keys=True) + "\n" == \
        INV.read_text(encoding="utf-8")


def test_tui_integration_state_is_not_overclaimed():
    card = (ROOT / "backend-references" / "opentui.yaml").read_text(encoding="utf-8")
    # 第 34 轮：真交互式 TUI 已按 7.3 接入（Bun 1.4.0），不再宣称 NOT_INTEGRATED。
    assert "status: INTEGRATED" in card
    assert "G3_SPIKE_PASS_NOT_INTEGRATED" not in card
    # 但逐项 SPDX 与 L5 静态链接组件仍 UNVERIFIED，不得因接入而转正
    assert "逐项 SPDX 判定仍 UNVERIFIED" in card
    # 历史 L5 台账的「G4–G6 未做」是当时快照，按只追加不改写保留
    assert any("G4–G6 未做" in x for x in _d()["honest_boundary"])
