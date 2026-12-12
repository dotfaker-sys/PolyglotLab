"""第十二轮 · 可复现构建第一层的不变式回归。

守住三个真实修复：
  1. 锁文件必须自足（实际在用的辅助依赖都精确锁定），否则重装重建不出同一环境。
  2. 供应链证据不得含 site-packages 绝对路径，L4 许可扫描不得扫全环境。
  3. sbom.py 的 coverage 不得读下游产物状态（跨步骤状态依赖会让首次生成漂移）。

跨真实机器/跨内核的字节级可复现仍 UNVERIFIED，本文件不宣称已覆盖。
"""
from __future__ import annotations

import json
import os
import re
import zipfile
from pathlib import Path

import pytest  # 第48轮:制品缺失skip守卫

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SC = os.path.join(ROOT, "supply_chain")
ZIP = os.path.join(os.path.dirname(ROOT), "PolyglotLab_release.zip")


def _load(rel: str) -> dict:
    return json.loads(Path(os.path.join(SC, rel)).read_text(encoding="utf-8"))


# ---------- 1. 锁文件自足 ----------
def test_lockfile_pins_all_rebuild_dependencies():
    text = Path(os.path.join(ROOT, "requirements.lock.txt")).read_text(encoding="utf-8")
    pins = {}
    for line in text.splitlines():
        m = re.match(r"^([A-Za-z0-9_.-]+)==([^\s#]+)", line.strip())
        if m:
            pins[m.group(1).lower()] = m.group(2)
    # 第 12 轮补齐的 5 个：此前实际在用却没锁，导致按 -r 重装环境不一致
    for name, ver in {
        "psutil": "7.2.2", "networkx": "3.7", "jsonschema": "4.26.0",
        "pyyaml": "6.0.4", "lark": "1.3.1",
    }.items():
        assert pins.get(name) == ver, f"锁文件缺 {name}=={ver}"
    # 运行期与发布工具依赖仍在
    for name in ("z3-solver", "ortools", "pytest", "hypothesis",
                 "cryptography", "packaging"):
        assert name in pins
    assert "从零重建命令" in text


def test_lockfile_marks_lark_integrated_and_psutil_optional():
    """第 40 轮：lark 注释从「未接入运行时」改为「G0-G6 INTEGRATED」。

    原断言已过期，但纪律不放松：锁文件必须仍标注 psutil 为可选降级依赖，
    且 lark 的历史 G3 记录必须留在 evidence card 里而非被涂改。
    """
    text = Path(os.path.join(ROOT, "requirements.lock.txt")).read_text(encoding="utf-8")
    assert "lark==1.3.1" in text
    assert "INTEGRATED" in text and "lark==1.3.1" in text
    assert "可选" in text and "降级" in text
    card = Path(os.path.join(ROOT, "backend-references", "lark.yaml")).read_text(
        encoding="utf-8")
    assert "not_started_historical_round9:" in card
    assert "G3 spike" in card or "g3_spike:" in card
    assert "status: INTEGRATED" in card


# ---------- 2. 无绝对路径泄漏 ----------
def test_supply_chain_evidence_has_no_site_packages_absolute_path():
    for rel in ("native_inventory.json", "native_component_audit.json", "sbom.json"):
        d = _load(rel)
        assert "site_packages" not in d, f"{rel} 仍写入绝对路径字段"
        assert d.get("site_packages_path") == "EXCLUDED_FOR_REPRODUCIBILITY" \
            or rel == "sbom.json"


def test_dependency_fingerprint_is_stable_hex_and_consistent():
    a = _load("native_inventory.json")
    b = _load("native_component_audit.json")
    fp = a["dependency_fingerprint_sha256"]
    assert re.fullmatch(r"[0-9a-f]{64}", fp)
    assert fp == b["dependency_fingerprint_sha256"]
    # 指纹只基于被审计包的精确版本，不含路径
    pairs = a["dependency_fingerprint_pairs"]
    assert pairs == [["ortools", "9.15.6755"], ["z3-solver", "4.15.3.0"]]


def test_l4_license_scan_is_scoped_to_audited_packages():
    d = _load("native_component_audit.json")
    files = d["license_files"]
    assert files, "L4 不应为空"
    assert d["l4_license_scan_scope"].startswith("仅被审计包")
    for x in files:
        p = x["path"].lower()
        assert "ortools" in p or "z3" in p, f"L4 混入环境其它包: {x['path']}"
    # 旧版会扫出 50+ 条（含 numpy/pandas/lark 等）；收窄后只应剩被审计包
    assert len(files) <= 5
    assert len(d["layers"]["L4_license_texts"]["z3_wheel_license"]) == 0


# ---------- 3. 无跨步骤状态依赖 ----------
def test_sbom_coverage_has_no_downstream_state_dependency():
    d = _load("sbom.json")
    cov = d["coverage"]
    for key in ("full_transitive_wheel_hashes", "cyclonedx_or_spdx_standard_export",
                "reproducible_build_and_signing"):
        assert key not in cov, f"coverage 仍读下游产物状态: {key}"
    assert d["coverage"]["python_distribution_metadata"] is True
    assert d["coverage"]["native_binary_third_party_inventory"] is False
    arts = [x["artifact"] for x in d["downstream_evidence"]]
    assert "supply_chain/native_component_audit.json" in arts
    assert "supply_chain/cyclonedx.json" in arts


def test_downstream_evidence_paths_are_relative():
    for x in _load("sbom.json")["downstream_evidence"]:
        assert not x["artifact"].startswith("/")
        assert x["produced_by"]


# ---------- 4. 制品内无本机绝对路径 ----------
def test_release_zip_contains_no_host_absolute_paths():
    if not os.path.isfile(ZIP):
        pytest.skip("RELEASE_ZIP_ABSENT_IN_CLEAN_CLONE: 跑 tools/g6_release.py 可重建")
    with zipfile.ZipFile(ZIP) as z:
        blobs = [(n, z.read(n)) for n in z.namelist()
                 if n.endswith((".json", ".md", ".yaml", ".py", ".txt"))]
    bad = []
    for name, data in blobs:
        text = data.decode("utf-8", errors="replace")
        # 只查供应链/证据类文件，避免误伤文档里对历史路径的「说明文字」
        if "supply_chain/" in name or "backend-references/" in name:
            for pat in ("/tmp/pl_deps", "/data/workspace/polyglotlab", "/opt/yb/runtimes"):
                if pat in text:
                    bad.append((name, pat))
    assert not bad, f"制品含本机绝对路径: {bad}"


# ---------- 5. 五层诚实状态未被可复现性工作改写 ----------
def test_layer_statuses_still_honest():
    if not Path(os.path.join(SC, "RELEASE.md")).is_file():
        pytest.skip("RELEASE_MD_ABSENT: git-ignored 生成物，跑 tools/g6_release.py 可重建")
    d = _load("native_component_audit.json")
    assert d["layers"]["L5_static_linked_full_inventory"]["status"] == "UNVERIFIED"
    assert _load("native_inventory.json")["third_party_license_status"] == "UNVERIFIED"
    release = Path(os.path.join(SC, "RELEASE.md")).read_text(encoding="utf-8")
    assert "原生二进制内嵌第三方组件许可证 | **UNVERIFIED**" in release


def test_reproducibility_claim_is_bounded():
    if not Path(os.path.join(SC, "RELEASE.md")).is_file():
        pytest.skip("RELEASE_MD_ABSENT: git-ignored 生成物，跑 tools/g6_release.py 可重建")
    """跨真实机器仍 UNVERIFIED：不得把本机扰动实验写成跨机器 PASS。"""
    release = Path(os.path.join(SC, "RELEASE.md")).read_text(encoding="utf-8")
    assert "跨机器" in release or "可复现构建" in release
    assert "DEMO" in release  # 正式发布信任链仍未建立

# ---------- 6. 第 22 轮：离线运行时引导（换依赖位置仍不改制品） ----------
def test_offline_bootstrap_is_self_contained_and_path_independent():
    import subprocess
    p = Path(ROOT) / "tools" / "bootstrap_env.sh"
    assert p.is_file()
    src = p.read_text(encoding="utf-8")
    for must in ("requirements.lock.txt", "runtime.tar.zst", "RUNTIME.sha256",
                 "restore", "build_and_pack", "--verify", "--rebuild"):
        assert must in src, must
    # 脚本必须靠相对推导定位仓库与持久层，不得写死本机绝对路径
    for bad in ("/data/workspace/polyglotlab", "/tmp/pl_deps", "/opt/yb/runtimes"):
        assert bad not in src, f"bootstrap 含本机绝对路径 {bad}"
    r = subprocess.run(["sh", "-n", str(p)], capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    # 不实际执行 --verify：那会依赖运行时目录是否已解包，属于环境状态而非源码不变式


def test_bootstrap_does_not_change_release_inventory_rules():
    src = (Path(ROOT) / "tools" / "g6_release.py").read_text(encoding="utf-8")
    # 归档在仓库外，不能被扫进制品；引导脚本本身是工程工具，可以入库/进制品
    assert "EXCLUDE_DIR_PREFIXES" in src and "_dir_excluded" in src
    if os.path.isfile(ZIP):
        with zipfile.ZipFile(ZIP) as z:
            names = z.namelist()
        assert "polyglotlab/tools/bootstrap_env.sh" in names
        assert not [x for x in names
                    if "runtime.tar.zst" in x or ".polyglotlab_env" in x]
