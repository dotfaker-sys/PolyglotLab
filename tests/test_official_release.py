"""第 14 轮 · 官方 Soufflé 2.5 release 全套资产的回归测试。

守住四条：
  1. 官方 sha512sum.txt 逐项校验 6/6 OK，7 资产字节数与双源清单一致；
  2. 官方 ubuntu-2204 二进制与 vendored 构建行为差分 PASS、G3 四项全过；
  3. 官方 ubuntu-2404 二进制在宿主 ABI 不兼容必须如实标注，不许伪装运行成功；
  4. 拿到官方 deb **不等于**跨机器字节级可复现构建，UNVERIFIED 不许被改写。
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = os.path.join(ROOT, "third_party", "souffle_official_release")

EXPECTED = {
    "sha512sum.txt": (1022, 240325973),
    "x86_64-ubuntu-2204-souffle-2.5-Linux.deb": (4662682, 240325974),
    "x86_64-oraclelinux-9-souffle-2.5-Linux.rpm": (3066712, 240325975),
    "x86_64-fedora-39-souffle-2.5-Linux.rpm": (3060271, 240325976),
    "x86_64-ubuntu-2404-souffle-2.5-Linux.deb": (4759908, 240325977),
    "x86_64-fedora-41-souffle-2.5-Linux.rpm": (3144628, 240325978),
    "x86_64-fedora-40-souffle-2.5-Linux.rpm": (3126116, 240325979),
}


def _ver():
    return json.loads(Path(os.path.join(D, "VERIFICATION.json")).read_text(encoding="utf-8"))


def _diff():
    return json.loads(Path(os.path.join(D, "official_binary_differential.json")).read_text(encoding="utf-8"))


# ---------- 1. 官方校验链 ----------
def test_verification_status_and_official_checksum_file():
    d = _ver()
    assert d["status"] == "VERIFIED"
    assert d["sha512sum_txt"]["all_six_ok"] is True
    assert d["sha512sum_txt"]["verification_exit"] == 0
    assert d["sha512sum_txt"]["bytes"] == 1022
    assert d["sha512sum_txt"]["lines"] == 6
    assert d["all_bytes_match_dual_source"] is True
    assert d["all_sha512_official_match"] is True
    assert d["files_count"] == 7
    b = Path(os.path.join(D, "sha512sum.txt")).read_bytes()
    assert hashlib.sha256(b).hexdigest() == d["sha512sum_txt"]["sha256"]
    assert hashlib.sha512(b).hexdigest() == d["sha512sum_txt"]["sha512"]


def test_sha512sum_c_replays_6_of_6_ok():
    """不信任 VERIFICATION.json 的自述，现场重跑一次官方校验命令。"""
    r = subprocess.run(["sha512sum", "-c", "sha512sum.txt"], cwd=D,
                       capture_output=True, text=True, timeout=180, check=False)
    assert r.returncode == 0, r.stderr
    oks = [l for l in r.stdout.splitlines() if l.endswith(": OK")]
    assert len(oks) == 6
    assert not any("FAILED" in l for l in r.stdout.splitlines())


def test_all_seven_assets_match_dual_source_bytes_and_asset_ids():
    d = _ver()
    for name, (nbytes, aid) in EXPECTED.items():
        p = os.path.join(D, name)
        assert os.path.isfile(p), f"缺资产 {name}"
        assert os.path.getsize(p) == nbytes
        rec = d["files"][name]
        assert rec["asset_id"] == aid
        assert rec["bytes_match"] is True
        assert rec["sha512sum_c"] == ("NOT_IN_SUMS" if name == "sha512sum.txt" else "OK")
        assert hashlib.sha512(Path(p).read_bytes()).hexdigest() == rec["sha512"]


def test_official_deb_control_and_copyright_extracted():
    c = Path(os.path.join(D, "copyright")).read_text(encoding="utf-8")
    assert "Universal Permissive License (UPL), Version 1.0" in c
    assert "Oracle" in c
    ctrl = Path(os.path.join(D, "control")).read_text(encoding="utf-8")
    assert "Version: 2.5" in ctrl and "Package: souffle" in ctrl


# ---------- 2. 行为差分 ----------
def test_official_binary_differential_and_g3():
    d = _diff()
    x = d["differential"]
    assert x["scope"].startswith("vendored userland build")
    assert x["sat_all_identical"] is True and len(x["sat_rows"]) == 6
    assert x["unsat_all_identical"] is True and len(x["unsat_rows"]) == 3
    assert x["error_all_nonzero"] is True
    assert x["error_all_diagnostic"] is True
    assert all(d["g3"].values()), d["g3"]


def test_two_binaries_are_different_builds_not_byte_identical():
    """关键诚实断言：官方 deb 与 vendored 产物必须是不同字节。"""
    d = _diff()
    a = d["exes"]["vendored_userland"]
    b = d["exes"]["official_ubuntu_2204"]
    assert a["sha256"] != b["sha256"]
    assert a["bytes"] != b["bytes"]
    assert a["version_line"] == "Version:  (UNKNOWN)"
    assert b["version_line"] == "Version: 2.5 (2.5)"
    assert a["cases"]["sat"]["exit"] == 0 and b["cases"]["sat"]["exit"] == 0


def test_first_round_environment_failures_are_documented():
    d = _diff()
    assert "libmcpp.so.0" in d["environment_correction"]
    assert "exit=-6" in d["environment_correction"]


# ---------- 3. 2404 ABI 不许伪装 ----------
def test_2404_abi_incompatibility_is_honest():
    d = _diff()
    a = d["abi_incompatible"]["official_ubuntu_2404"]
    assert a["status"] == "ABI_INCOMPATIBLE_ON_HOST"
    assert "GLIBC_2.38" in a["required"]
    assert "GLIBCXX_3.4.32" in a["required"]
    assert "不参与宿主运行期 G3" in a["verification_scope"]
    # 2404 绝不能出现在 exes（运行差分）里
    assert "official_ubuntu_2404" not in d["exes"]


# ---------- 4. 边界与文档 ----------
def test_evidence_card_turned_verified_without_overclaiming():
    card = Path(os.path.join(ROOT, "backend-references", "souffle.yaml")).read_text(encoding="utf-8")
    assert 'official_sha512_status: "VERIFIED' in card
    assert "official_release_evidence:" in card
    assert "6/6 OK" in card
    assert "round14_user_provided:" in card
    assert "RESOLVED_BY_USER_DOWNLOAD" in card
    # L5 与跨机器可复现仍必须保留 UNVERIFIED
    assert "跨机器/跨内核字节级可复现构建" in card


def test_readme_states_no_runtime_replacement_and_no_reproducibility_claim():
    t = Path(os.path.join(D, "README.md")).read_text(encoding="utf-8")
    assert "不替换运行期二进制" in t
    assert "跨机器 / 跨内核字节级可复现构建仍 UNVERIFIED" in t
    assert "不同构建、不同字节" in t


def test_replay_script_and_evidence_files_exist():
    for f in ("README.md", "VERIFICATION.json", "official_binary_differential.json",
              "REPLAY_diff.py", "sha512sum.txt", "control", "copyright"):
        assert os.path.isfile(os.path.join(D, f)), f"缺 {f}"
