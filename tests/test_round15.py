"""第 15 轮 · 归因修正、独立 userland 验证、SBOM 输入与跨内核边界。

守住：
  1. 解包计时数据不许被改写成「proot 是主因」；
  2. 官方 2404 二进制在独立 24.04 userland 内 G3 与三方差分必须 PASS；
  3. 跨内核维度仍 UNVERIFIED（四项前置全缺）；
  4. OR-Tools / OpenTUI 的 SPDX 一律 REQUIRES_MANUAL_REVIEW，L5 不许转正；
  5. TUI 仍 G3_SPIKE_PASS_NOT_INTEGRATED。

注：第 5 条是第 15 轮当时的口径。第 77 轮已按 backend-references/opentui.yaml
（G0–G6 全 PASS，Bun 1.4.0，锁版 0.9.17）确认 OpenTUI 处于 INTEGRATED；
本文件内的断言未涉及该项，此注释仅防止旧口径被误读为现状。
"""
from __future__ import annotations

import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _j(rel):
    return json.load(open(os.path.join(ROOT, rel), encoding="utf-8"))


def _t(rel):
    return open(os.path.join(ROOT, rel), encoding="utf-8").read()


# ---------- 1. 归因 ----------
def test_attribution_correction_is_data_backed():
    d = _j("third_party/round15_evidence/MEASUREMENTS.json")
    a = d["attribution_correction"]
    assert a["verdict"].startswith("对本沙盒该次事件不成立")
    assert "virtiofs 不支持 hard link" in a["real_root_cause"]
    assert "proot 只负责进入执行" in a["adopted_principle"]
    assert any("命令里没有任何 proot" in e for e in a["evidence"])


def test_unpack_benchmark_three_cases():
    d = _j("third_party/round15_evidence/MEASUREMENTS.json")
    cs = {c["id"]: c for c in d["unpack_benchmark"]["cases"]}
    assert d["unpack_benchmark"]["image_sha256_verified"] is True
    assert all(c["proot"] is False for c in cs.values())
    assert cs["A"]["fs"] == "virtiofs" and cs["A"]["rc"] == 124
    assert "hard link" in cs["A"]["error"]
    assert cs["B"]["fs"] == "overlay2" and cs["B"]["rc"] == 0
    assert cs["B"]["elapsed_s"] < 5 and cs["B"]["files"] == 2554
    assert cs["C"]["elapsed_s"] < 5


def test_proot_sigsys_and_bwrap_equivalent():
    d = _j("third_party/round15_evidence/MEASUREMENTS.json")
    p = d["proot_probe"]
    assert p["version_probe"].startswith("PASS")
    assert p["exec_bin_echo"]["signal"] == "SIGSYS"
    assert p["exec_with_rootfs"]["signal"] == "SIGSYS"
    assert "seccomp" in p["root_cause"]
    assert p["equivalent_verified"] is True


def test_environment_spec_doc_exists_with_division():
    t = _t("docs/环境规范_批量IO与跨内核分工.md")
    assert "proot" in t and "批量 I/O" in t
    assert "共享宿主内核" in t
    assert "reflink" in t and "manifest" in t
    assert "bwrap" in t and "resolv.conf" in t


# ---------- 2. 独立 24.04 userland ----------
def test_official_2404_userland_g3_and_three_way():
    d = _j("third_party/souffle_official_release/official_2404_userland.json")
    assert d["status"] == "PASS_IN_INDEPENDENT_2404_USERLAND"
    assert d["cases"]["sat"]["exit"] == 0 and d["cases"]["sat"]["row_count"] == 6
    assert d["cases"]["unsat"]["exit"] == 0 and d["cases"]["unsat"]["row_count"] == 3
    assert d["cases"]["error"]["exit"] != 0
    assert "Error:" in d["cases"]["error"]["stderr_head"]
    assert d["three_way_sat_identical"] is True
    assert d["three_way_unsat_identical"] is True
    assert d["error_nonzero_with_diagnostic"] is True
    assert "共享宿主内核" in d["boundary"]


def test_evidence_card_2404_and_cross_kernel_status():
    t = _t("backend-references/souffle.yaml")
    assert "independent_2404_userland:" in t
    assert "ABI_INCOMPATIBLE_ON_HOST" in t
    assert "regen_cross_kernel=NOT_EXECUTED" in t
    assert "qemu 四项前置全缺" in t
    # 旧措辞不得残留
    assert "独立 24.04 rootfs 运行验证未开展" not in t


def test_2404_userland_measurements_honest():
    d = _j("third_party/round15_evidence/MEASUREMENTS.json")
    u = d["independent_2404_userland"]
    assert u["status"] == "PASS"
    assert u["official_binary"]["version_output"] == "Version: 2.5 (2.5)"
    assert len(u["libs_added_host_side"]) == 3
    assert "NOT" not in u["ldd_after_patch"]
    assert "共享宿主内核" in u["boundary"]
    assert "-D-" in u["failed_first_attempt_note"]


# ---------- 3. 跨内核边界 ----------
def test_qemu_prerequisites_all_missing():
    d = _j("third_party/round15_evidence/MEASUREMENTS.json")
    q = d["qemu_kernel_dimension"]
    assert q["mkfs_ext4_d"]["supported"] is True
    assert q["mkfs_ext4_d"]["elapsed_s"] < 5
    assert q["mkfs_ext4_d"]["sha256"]
    assert "truncate" in q["mkfs_ext4_d"]["prerequisite"]
    assert "setuid" in q["mkfs_ext4_d"]["setuid_note"]
    assert all("MISSING" in v for v in q["prerequisites"].values())
    assert q["regen_cross_kernel"] == "NOT_EXECUTED"


# ---------- 4. SBOM 输入与 L5 边界 ----------
def test_ortools_upstream_inventory():
    d = _j("third_party/ortools_upstream/upstream_license_inventory.json")
    assert d["declared_dependencies"] == 19
    # 默认缓存重放：确定性 13/19；--refresh 联网时可能更少（上游域偶发限流）
    assert d["mode"] in ("CACHE_REPLAY", "LIVE_FETCH")
    assert 11 <= d["license_files_fetched"] <= 19
    assert d["license_files_fetched"] == len(
        os.listdir(os.path.join(ROOT, "third_party/ortools_upstream/LICENSES")))
    assert d["spdx_requires_manual_review"] == 19
    assert all(r["spdx_status"] == "REQUIRES_MANUAL_REVIEW" for r in d["records"])
    assert any("zlib" in str(x).lower() for x in d["honest_boundary"])
    assert any("Syft/Trivy" in x for x in d["honest_boundary"])
    assert os.path.isfile(os.path.join(ROOT, "third_party/ortools_upstream/Dependencies.txt"))
    assert len(os.listdir(os.path.join(ROOT, "third_party/ortools_upstream/LICENSES"))) == \
        d["license_files_fetched"]


def test_opentui_license_texts_and_locks():
    d = _j("third_party/opentui_licenses/INVENTORY.json")
    assert d["tarball_hash_match"] is True
    assert d["files_expected"] == 16 and d["files_extracted"] == 16
    assert d["all_hashes_match_round9_inventory"] is True
    assert all(r["spdx_status"] == "REQUIRES_MANUAL_REVIEW" for r in d["files"])
    names = {r["file"] for r in d["files"]}
    assert {"FFMPEG-SOURCE.md", "PATENTS-LIBWEBP", "LICENSE-FFMPEG",
            "LICENSE-LLVM", "LICENSE-ZLIB"} <= names
    l = _j("third_party/opentui_licenses/locks/LOCKS.json")
    assert "bun.lock" in l["files"] and "packages/rust/Cargo.lock" in l["files"]
    assert "NOT_EXECUTED" in json.dumps(l["note"], ensure_ascii=False) or \
        "未开展" in l["note"]


def test_l5_still_unverified_and_tui_not_integrated():
    # RELEASE.md 是 git-ignored 生成物：存在时校验其诚实措辞（语义断言），
    # 干净克隆里缺失属正常，只跳过这一段，不跳过 TUI/L5 的源码级断言。
    rel_md = os.path.join(ROOT, "supply_chain", "RELEASE.md")
    if os.path.isfile(rel_md):
        rel = _t("supply_chain/RELEASE.md")
        assert "原生二进制内嵌第三方组件许可证 | **UNVERIFIED**" in rel
        assert "跨真实机器 / 跨内核" in rel
    card = _t("backend-references/opentui.yaml")
    # 第 34 轮：TUI 已接入；L5 与发布信任链结论不变（函数名保留历史语义）
    assert "status: INTEGRATED" in card
    assert "G3_SPIKE_PASS_NOT_INTEGRATED" not in card
    assert "L5 静态链接组件许可证仍 UNVERIFIED" in card
    src = _t("tools/fetch_upstream_licenses.py")
    assert "L5" in src and "REQUIRES_MANUAL_REVIEW" in src


def test_replay_scripts_exist():
    for p in ("tools/fetch_upstream_licenses.py",
              "tools/extract_opentui_licenses.py",
              "docs/第十五轮_归因修正与SBOM输入补齐.md",
              "third_party/round15_evidence/MEASUREMENTS.json",
              "third_party/souffle_official_release/official_2404_userland.json"):
        assert os.path.isfile(os.path.join(ROOT, p)), p
