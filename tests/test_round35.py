"""第 35 轮：干净树可复现重放 + 44.4 性能声明字段清单。

本轮不发布任何性能结论，只把「公开性能声明需要哪些字段、本机哪些可采」
核实清楚，并修掉干净树重放暴露的一个真实缺陷：
制品曾夹带 3 份未入库、仅靠本机残留生成的派生 Markdown。
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import zipfile
from functools import partial
from pathlib import Path

import pytest  # 第48轮:制品缺失skip守卫

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "supply_chain" / "l6_environment_manifest.json"
ZIP = ROOT.parent / "PolyglotLab_release.zip"
_run = partial(subprocess.run, check=False)


def _git(*args: str) -> bytes:
    p = _run(["git", "-c", "safe.directory=" + str(ROOT),
              "-c", "core.quotepath=false", "-C", str(ROOT), *args],
             capture_output=True)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[:300]
    return p.stdout


def _load(name: str):
    path = ROOT / "tools" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"pl_r35_{name}", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


# ---------- 44.4 字段清单 ----------
def test_l6_manifest_covers_all_44_4_fields_without_claiming_performance():
    d = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert d["gate"] == "L6_NOT_CLAIMED"
    assert d["performance_conclusion"] == "NONE"
    expected = {
        "cpu_model", "cpu_topology", "motherboard", "memory", "numa_topology",
        "os_kernel", "software_versions", "dataset_input_hashes", "thread_count",
        "resource_limits", "warmup_policy", "repetitions", "statistics",
        "failure_sample_handling", "control_baseline",
    }
    assert set(d["fields"]) == expected
    assert d["field_count"] == len(expected) == 15
    assert sum(d["status_counts"].values()) == 15
    # 受控实验相关的五项必须诚实留空，不许填占位数字
    for key in ("warmup_policy", "repetitions", "statistics",
                "failure_sample_handling", "control_baseline"):
        f = d["fields"][key]
        assert f["status"] == "NOT_CONDUCTED" and f["value"] is None
        assert f["reason"]
    # 任何可读字段都要有来源；不可读字段要有理由
    for key, f in d["fields"].items():
        if f["status"] == "AVAILABLE":
            assert f["source"], key
            assert f["value"] is not None, key
        else:
            assert f["reason"], key
    assert "不能作为正式性能结论" in d["honest_statement"]


def _l6_stable_view(d: dict) -> dict:
    """跨环境稳定子集：去掉宿主可用性字段（status/value/source/reason 与计数）后比较。
    清单对硬件字段的 AVAILABLE/UNAVAILABLE 是**按事实**标记的（读不到就 UNAVAILABLE），
    这不是不确定性——跨机断言只能比结构，不能比宿主事实（第 67 轮 CI 修复）。"""
    import copy
    d = copy.deepcopy(d)
    d.pop("status_counts", None)

    def scrub(obj):
        if isinstance(obj, dict):
            for key in ("value", "status", "source", "reason", "volatility"):
                obj.pop(key, None)
            for v in obj.values():
                scrub(v)
        elif isinstance(obj, list):
            for v in obj:
                scrub(v)

    for f in d.get("fields", {}).values():
        scrub(f)
    return d


def test_l6_manifest_is_deterministic_and_has_no_host_specific_paths():
    if not MANIFEST.is_file():
        pytest.skip("L6_MANIFEST_ABSENT_IN_CLEAN_CLONE: 跑 tools/l6_env_manifest.py 可重建")
    mod = _load("l6_env_manifest")
    before = MANIFEST.read_bytes()
    assert mod.main() == 0
    run1 = MANIFEST.read_bytes()
    assert mod.main() == 0
    run2 = MANIFEST.read_bytes()
    # 同环境确定性：连续两次重算必须字节一致（"进制品"的前提是这个）
    assert run1 == run2, "同一环境重跑清单必须字节确定（进制品）"
    # 跨环境：与已提交清单只比稳定子集（宿主硬件字段按事实标记，允许合法差异）
    assert json.loads(before)["fields"].keys() == json.loads(run2)["fields"].keys()
    assert _l6_stable_view(json.loads(before)) == _l6_stable_view(json.loads(run2)), \
        "除宿主可用性字段外，清单必须跨环境一致"
    text = MANIFEST.read_text(encoding="utf-8")
    assert "<workspace>" not in text
    assert "/home/" not in text
    assert "hostname" not in text.lower()
    # 不出现任何性能结论式数字
    for forbidden in ("speedup", "speedup_ratio", "mean_latency_ms", "p95",
                      "throughput", "ns/op"):
        assert forbidden not in text.lower()


def test_l6_manifest_python_is_lock_target_not_runtime_interpreter():
    """第 56 轮：清单 python 必须是锁文件目标版本（稳定、满足锁要求），
    不能是运行它的解释器版本（易变量，否则 3.12 下重跑字节漂移、合锁名不副实）。"""
    import re
    d = json.loads(MANIFEST.read_text(encoding="utf-8"))
    python_field = d["fields"]["software_versions"]
    target = python_field["value"]["python"]
    assert target != "UNRESOLVED"
    # 与锁文件头部声明一致（可核对，不是自说自话）
    head = (ROOT / "requirements.lock.txt").read_text(encoding="utf-8")[:400]
    m = re.search(r"Python\s+(\d+\.\d+(?:\.\d+)?)", head)
    assert m and target == m.group(1), (target, m.group(1) if m else None)
    # 满足锁文件要求 >= 3.12
    nums = tuple(int(x) for x in target.split("."))
    assert nums >= (3, 12), target
    # 来源与口径分离写清楚
    assert "requirements.lock.txt" in python_field["source"]
    assert "目标版本" in python_field["note"]
    # 运行解释器版本不写进清单，只在仓外快照留痕
    text = MANIFEST.read_text(encoding="utf-8")
    assert '"python": "3.11' not in text  # 施工机版本不得混入权威清单
    assert "runtime.interpreter_python" in python_field["note"]  # 说明剥离去向


def test_l6_manifest_input_hashes_match_examples():
    import hashlib
    d = json.loads(MANIFEST.read_text(encoding="utf-8"))
    hashes = d["fields"]["dataset_input_hashes"]
    assert hashes["status"] == "AVAILABLE"
    files = hashes["value"]["sha256"]
    assert hashes["value"]["count"] == len(files) == len(list((ROOT / "examples").glob("*.json")))
    for name, digest in files.items():
        actual = hashlib.sha256((ROOT / "examples" / name).read_bytes()).hexdigest()
        assert digest == actual


def test_l6_manifest_unavailable_fields_are_not_faked():
    d = json.loads(MANIFEST.read_text(encoding="utf-8"))
    # 主板在容器里读不到 DMI，必须标 UNAVAILABLE 而不是猜一个型号
    mb = d["fields"]["motherboard"]
    assert mb["status"] in ("AVAILABLE", "UNAVAILABLE")
    if mb["status"] == "UNAVAILABLE":
        assert mb["value"] is None and "不得伪造" in mb["reason"]
    # NUMA 硬件计数器永远不得伪造（44.3）
    numa = d["fields"]["numa_topology"]
    if numa["status"] == "AVAILABLE":
        assert numa["numa_remote_access"]["status"] == "UNAVAILABLE"


# ---------- 制品只含入库文件 ----------
def _allowed_members() -> set[str]:
    """Only Git-indexed files are eligible for the release archive."""
    return {x.decode("utf-8") for x in _git("ls-files", "-z").split(b"\0") if x}


def test_release_zip_contains_only_repository_files():
    if not ZIP.is_file():
        pytest.skip("RELEASE_ZIP_ABSENT_IN_CLEAN_CLONE: 跑 tools/g6_release.py 可重建")
    """第 35 轮修复：不再夹带 SBOM.md / NOTICE.md / native_component_audit.md。"""
    allowed = _allowed_members()
    with zipfile.ZipFile(ZIP) as z:
        members = [n[len("polyglotlab/"):] for n in z.namelist()
                   if n.startswith("polyglotlab/")]
    leaked = [m for m in members if m not in allowed]
    assert not leaked, f"制品夹带未入库文件: {leaked}"
    for forbidden in ("supply_chain/SBOM.md", "supply_chain/NOTICE.md",
                      "supply_chain/native_component_audit.md",
                      "supply_chain/RELEASE.md", "supply_chain/VERIFY.md",
                      "supply_chain/SHA256SUMS", "supply_chain/release_manifest.json"):
        assert forbidden not in members


def test_exclude_files_covers_all_generated_documents():
    t = (ROOT / "tools" / "g6_release.py").read_text(encoding="utf-8")
    for name in ("SBOM.md", "NOTICE.md", "native_component_audit.md",
                 "RELEASE.md", "VERIFY.md", "release_manifest.json"):
        assert f'"{name}"' in t, name


# ---------- 干净树重放 ----------
def test_clean_room_replay_passes_and_is_byte_deterministic(tmp_path):
    if not ZIP.is_file():
        pytest.skip("RELEASE_ZIP_ABSENT_IN_CLEAN_CLONE: 跑 tools/g6_release.py 可重建")
    mod = _load("clean_room_replay")
    if not mod.worktree_clean():
        pytest.skip("CLEAN_ROOM_REQUIRES_COMMITTED_HEAD: 先提交源码改动，再对 HEAD 重放")
    d = mod.replay(reference=ZIP)
    assert d["status"] == "PASS", json.dumps(d, ensure_ascii=False)[:600]
    assert d["l0_offline_gate"]["status"] == "PASS"
    assert d["two_builds_identical"] is True
    assert d["first_build_sha256"] == d["zip"]["sha256"]
    assert d["export"]["has_g6_release"] and d["export"]["has_l0_evidence"]
    assert d["export"]["member_count"] > 250
    assert d["clean_tree"]["no_git_dir"] is True
    assert d["clean_tree"]["forbidden_dirs_found"] == []
    assert d["zip"]["members"] > 250
    # 工作树干净时必须与主仓制品逐字节一致；脏时允许 MISMATCH（HEAD 落后于工作树）
    if d["worktree_clean_at_replay"]:
        assert d["reference"]["status"] == "MATCH", d["reference"].get("diff_members")
        assert d["reference"]["byte_identical"] is True
        assert d["reference"]["clean_sha256"] == d["reference"]["reference_sha256"]
    else:
        assert d["reference"]["status"] in ("MATCH", "MISMATCH")


def test_release_allowlist_git_mode_ignores_untracked_file():
    """In a Git worktree, only indexed files are eligible for the archive."""
    mod = _load("g6_release")
    canary = ROOT / ".release-allowlist-canary"
    assert not canary.exists()
    canary.write_text("CANARY\n", encoding="utf-8")
    try:
        members = dict(mod._tracked_release_members())
    finally:
        canary.unlink(missing_ok=True)
    assert canary.name not in members


def test_release_archive_fallback_excludes_generated_state(tmp_path, monkeypatch):
    """An exported tree must not contribute caches, virtualenvs, or build output."""
    mod = _load("g6_release")
    files = {
        "src/kept.py": "VALUE = 1\n",
        ".git": "gitdir: ../repo/.git/worktrees/example\n",
        ".venv/lib/python/site-packages/leak.py": "LEAK = 1\n",
        "__pycache__/leak.pyc": "LEAK",
        "node_modules/leak.js": "LEAK",
        "demo_runs_1/output.json": "{}\n",
        "runs_workspace/output.json": "{}\n",
        "supply_chain/RELEASE.md": "generated\n",
    }
    for rel, content in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    monkeypatch.setattr(mod, "ROOT", str(tmp_path))
    monkeypatch.setattr(mod, "_release_members_from_git", lambda: None)
    members = dict(mod._tracked_release_members())
    assert set(members) == {"src/kept.py"}


def test_release_zip_excludes_private_material_and_credentials():
    """The published archive must not carry local paths or secret canaries."""
    import zipfile

    mod = _load("g6_release")
    zip_path = Path(mod.ZIP_PATH)
    if not zip_path.is_file():
        pytest.skip("RELEASE_ARTIFACTS_ABSENT_IN_CLEAN_CLONE")
    private_terms = (
        "大" + "创",
        "申报" + "材料",
        "完整" + "介绍和答辩",
    )
    markers = (
        b"/home/" + b"administrator",
        b"/data/" + b"workspace",
        b"/root/" + b"miniconda",
        b"gh" + b"p_",
        b"github_" + b"pat_",
        b"BEGIN OPENSSH " + b"PRIVATE KEY",
    )
    with zipfile.ZipFile(zip_path) as archive:
        names = archive.namelist()
        assert names
        assert not [n for n in names if n == ".git" or n.startswith(".git/")
                    or "/.git/" in n]
        assert not [n for n in names if n.rsplit("/", 1)[-1] in {
            ".public_rewrite.py",
            ".build_public_history.py",
            ".audit_public_text.py",
        }]
        assert not [n for n in names if any(t in n for t in private_terms)]
        hits = []
        for name in names:
            body = archive.read(name)
            for marker in markers:
                if marker in body:
                    hits.append((name, marker.decode("ascii", "replace")))
        assert not hits


def test_release_installer_verifies_sha256_before_running_installer():
    """The release bootstrap must verify the archive before executing it."""
    installer = Path(ROOT) / "install-release.sh"
    if not installer.is_file():
        pytest.skip("INSTALLER_ADDED_IN_RELEASE_COMMIT")
    text = installer.read_text(encoding="utf-8")
    assert "releases/download/${TAG}" in text
    assert "SHA256SUMS" in text
    assert 'test "${#EXPECTED}" -eq 64' in text
    assert 'test "$ACTUAL" = "$EXPECTED"' in text
    checksum = text.index('sha256sum "$ZIP"')
    execute = text.index("bash tools/install.sh")
    assert checksum < execute


def test_legacy_one_line_installer_delegates_to_verified_release_installer():
    """旧入口不得再直接安装未校验的 tag 源码包。"""
    text = (Path(ROOT) / "tools" / "one_line_install.sh").read_text(encoding="utf-8")
    assert "releases/download/${TAG}/install-release.sh" in text
    assert "archive/refs/tags" not in text
    assert "unzip" not in text
    assert 'bash "$TMP"' in text
    doc = (Path(ROOT) / "docs" / "部署与MCP接入指南.md").read_text(encoding="utf-8")
    assert "tools/one_line_install.sh \\| bash" not in doc
    assert "releases/download/v0.1.0/install-release.sh" in doc


def test_clean_room_replay_boundary_is_honest():
    mod = _load("clean_room_replay")
    if not mod.worktree_clean():
        pytest.skip("CLEAN_ROOM_REQUIRES_COMMITTED_HEAD: 先提交源码改动，再对 HEAD 重放")
    d = mod.replay(reference=ZIP, compare_reference=False)
    text = json.dumps(d["boundary"], ensure_ascii=False)
    assert "同机" in text and "不冒充" in text
    assert "DEMO_SELF_SIGNED" in text
    assert "UNVERIFIED" in text
    assert d["reference"]["status"] == "SKIPPED"


# ---------- 留痕 ----------
def test_round35_coverage_and_docs_exist():
    assert (ROOT / "docs" / "第三十五轮_干净重放与L6字段清单.md").is_file()
    assert (ROOT / "tools" / "clean_room_replay.py").is_file()
    assert (ROOT / "tools" / "l6_env_manifest.py").is_file()
    cov = json.loads((ROOT / "spikes" / "round35_coverage.json").read_text(encoding="utf-8"))
    assert cov["performance_conclusion"] == "NONE"
    assert "clean_room_replay" in cov["gates"]
    assert "KMS" in json.dumps(cov["remaining_gaps"], ensure_ascii=False)
    # 44.4 字段清单仍是「不发布结论」，不因本轮推进而越线
    assert cov["l6_status"] == "FIELD_INVENTORY_ONLY"
