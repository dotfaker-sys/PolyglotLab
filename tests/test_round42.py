"""第 42 轮 · 代码严谨度审查的回归防线。

背景：「那你就检查代码严谨程度」。本轮不复述绿灯，而是主动找并修了 8 个
真问题；这个文件把每一条都钉成测试，防止以后又退化成「读旧快照 + 硬编码 PASS」。
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))


def _j(rel: str) -> dict:
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def _src_py_count() -> int:
    return len([p for p in (ROOT / "src/polyglotlab").rglob("*.py")
                if "__pycache__" not in str(p)])


def _load(rel: str):
    spec = importlib.util.spec_from_file_location("pl_" + rel.replace("/", "_"),
                                                  ROOT / rel)
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


# ---------- 1. 审查器自己必须实际执行、且过期会阻断 ----------
def test_rigor_auditor_really_ran_mypy_and_matches_source_tree():
    d = _j("spikes/round36_code_rigor.json")
    assert d["overall_status"] == "PASS"
    mypy = d["audits"]["mypy"]
    assert mypy["status"] == "PASS"
    assert mypy["error_count"] == 0
    assert mypy["files_checked_reported"] == mypy["source_files_in_tree"]
    assert mypy["files_checked_reported"] == _src_py_count()
    assert d["audits"]["contract"]["stale_evidence_detected"] is False
    assert d["audits"]["contract"]["status"] == "PASS"
    txt = (ROOT / "spikes/round36/mypy_strict.txt").read_text(encoding="utf-8")
    assert f"{_src_py_count()} source files" in txt
    assert hashlib.sha256(
        (ROOT / "spikes/round36/mypy_strict.txt").read_bytes()
    ).hexdigest() == mypy["evidence_sha256"]


def test_contract_audit_blocks_stale_evidence():
    """直接注入一个过期的 mypy 报告，overall 必须 FAIL（第 36–41 轮不会）。"""
    import code_rigor_audit as audit
    stale = audit.contract_audit({"files_checked_reported": 1,
                                  "source_files_in_tree": _src_py_count()})
    assert stale["stale_evidence_detected"] is True
    assert stale["status"] == "FAIL"
    good = audit.contract_audit({"files_checked_reported": _src_py_count(),
                                 "source_files_in_tree": _src_py_count()})
    assert good["status"] == "PASS"
    src = (ROOT / "tools/code_rigor_audit.py").read_text(encoding="utf-8")
    i = src.find("def contract_audit")
    j = src.find("def build()")
    assert '"status": "FAIL" if stale else "PASS"' in src[i:j]
    assert "run_mypy_strict" in src


def test_mypy_strict_tool_missing_is_fail_not_silent_pass(monkeypatch):
    import code_rigor_audit as audit
    monkeypatch.delenv("POLYGLOTLAB_MYPY", raising=False)
    r = audit.run_mypy_strict()
    assert r["status"] == "TOOL_UNAVAILABLE"
    m = audit.mypy_audit()
    assert m["status"] == "FAIL"


# ---------- 2. 确定性清单不得含易变宿主值 ----------
def test_l6_manifest_excludes_volatile_host_values():
    text = (ROOT / "supply_chain/l6_environment_manifest.json").read_text(
        encoding="utf-8")
    d = json.loads(text)
    assert '"mem_total_kib":' not in text          # 键名可列，原值不可出现
    assert "cube.guest" not in text
    assert "Linux-6.6.69" not in text
    assert "HOST_DEPENDENT_EXCLUDED_FROM_RELEASE" in text
    for k in ("memory", "os_kernel", "cpu_topology", "thread_count"):
        f = d["fields"][k]
        assert f["volatility"] == "HOST_DEPENDENT"
        assert f["value"]["stability"] == "HOST_DEPENDENT_EXCLUDED_FROM_RELEASE"
        assert isinstance(f["value"]["observed_keys"], list)
    snap = ROOT.parent / "PolyglotLab_第42轮_宿主快照.json"
    assert snap.is_file()
    s = json.loads(snap.read_text(encoding="utf-8"))
    assert isinstance(s["captured"]["memory"]["value"]["mem_total_kib"], int)
    assert isinstance(s["captured"]["os_kernel"]["value"]["release"], str)


def test_l6_manifest_stable_under_simulated_host_drift(monkeypatch):
    """宿主 MemTotal / kernel release / 标量 cpu_model 漂移后，清单字节仍须一致。"""
    mod = _load("tools/l6_env_manifest.py")
    before = (ROOT / "supply_chain/l6_environment_manifest.json").read_bytes()
    orig_read = mod._read_text
    orig_release = mod.platform.release
    orig_platform = mod.platform.platform
    monkeypatch.setattr(mod.platform, "release", lambda: "DRIFTED-9.9.9-fake")
    monkeypatch.setattr(mod.platform, "platform", lambda: "DRIFTED-FAKE")
    monkeypatch.setattr(
        mod, "_read_text",
        lambda p: "MemTotal:  9999999 kB\n" if p == "/proc/meminfo"
        else ("model name : DRIFTED-FAKE-CPU\n" if p == "/proc/cpuinfo"
              else orig_read(p)))
    # 第 44 轮：旧漂移用例只覆盖 dict 字段，漏了标量 cpu_model；
    # 宿主 CPU 型号一变，清单字节就变。这里把标量漂移也钉成回归。
    assert mod.main() == 0
    assert (ROOT / "supply_chain/l6_environment_manifest.json").read_bytes() == before
    # 漂移用例会把仓外快照写成假值；必须恢复真实宿主再跑一次，避免污染证据。
    mod.platform.release = orig_release
    mod.platform.platform = orig_platform
    mod._read_text = orig_read
    assert mod.main() == 0


def test_l6_manifest_main_builds_only_once(monkeypatch):
    """旧 main() 调两次 build()，宿主漂移时写文件与打印会不一致。"""
    mod = _load("tools/l6_env_manifest.py")
    calls = {"n": 0}
    orig = mod.build

    def counting():
        calls["n"] += 1
        return orig()

    monkeypatch.setattr(mod, "build", counting)
    assert mod.main() == 0
    assert calls["n"] == 1


# ---------- 3. 状态机：真实 history，不是硬写 ----------
def test_default_registry_histories_are_real_transitions():
    from polyglotlab.layers.registry import default_registry
    m = default_registry().manifest()
    assert m["counts"]["PROPOSED"] == 0 and m["counts"]["SPIKE"] == 0
    for c in m["components"]:
        h = c["history"]
        assert len(h) > 1, (c["name"], h)
        assert h[0] == "PROPOSED" and h[-1] == c["state"]
    cov = _j("spikes/round40_coverage.json")
    assert cov["state_machine_drill"]["default_registry_histories_real"] is True
    assert cov["state_machine_drill"]["status"] == "PASS"


# ---------- 4. 候选证据防篡改 ----------
def test_candidate_verify_detects_content_tamper(monkeypatch, tmp_path):
    import round40_candidate_spikes as s
    cards = tmp_path / "cards"
    cards.mkdir()
    out = tmp_path / "evidence.json"
    hashes = tmp_path / "evidence.sha256"
    shutil.copy(s.OUT, out)
    for c in s.CANDIDATES:
        src = s.CARDS / f"round40_{c['name'].lower()}.json"
        shutil.copy(src, cards / src.name)
    for name, path in (("OUT", out), ("HASHES", hashes), ("CARDS", cards)):
        monkeypatch.setattr(s, name, path)
    s.write_hashes()
    assert s.verify()["status"] == "PASS"
    # 篡改一张卡的内容（保持 JSON 合法、字段不变，只改一个字符串）
    card = cards / "round40_cvc5.json"
    d = json.loads(card.read_text(encoding="utf-8"))
    d["registry_reason"] = "TAMPERED-BUT-STILL-ACCEPTED"
    card.write_text(json.dumps(d, ensure_ascii=False, indent=2,
                               sort_keys=True) + "\n", encoding="utf-8")
    v = s.verify()
    assert v["status"] == "FAIL"
    assert v["reason"] == "CONTENT_HASH_MISMATCH"


# ---------- 5. 真类型错误不得复发 ----------
def test_cli_dsl_branch_uses_distinct_source_variable():
    src = (ROOT / "src/polyglotlab/cli.py").read_text(encoding="utf-8")
    i = src.find('if a == "dsl"')
    j = src.find('if a == "domains"')
    seg = src[i:j]
    assert "dsl_source" in seg
    assert "text, src = default_text" not in seg


def test_mypy_strict_clean_on_current_tree():
    """实际执行一次严格口径（环境由 bootstrap 提供），0 错且文件数对齐。"""
    mypy_root = os.environ.get("POLYGLOTLAB_MYPY")
    if not mypy_root:
        pytest.skip("POLYGLOTLAB_MYPY 未引导")
    env = dict(os.environ)
    env.pop("MYPYPATH", None)
    env["PYTHONPATH"] = os.pathsep.join(filter(None, (
        mypy_root, os.environ.get("POLYGLOTLAB_DEPS", ""),
        os.environ.get("POLYGLOTLAB_DEVTOOLS", ""), str(ROOT / "src"))))
    # 第 44 轮：virtiofs 上 mypy 的 SQLite 缓存写事务极慢（L0 证据早有记录），
    # 不带 --cache-dir 实测超过 180s 超时；改指向本地盘缓存，
    # 不放宽超时、不改严格口径，只修正工具落盘位置。
    cache_dir = (Path(os.environ.get("POLYGLOTLAB_RUNTIME_BASE", "/var/tmp"))
                 / "pl_mypy_cache_r44")
    cache_dir.mkdir(parents=True, exist_ok=True)
    p = subprocess.run([sys.executable, "-m", "mypy", "src/polyglotlab",
                        "--ignore-missing-imports", "--show-error-codes",
                        "--check-untyped-defs", "--cache-dir", str(cache_dir)],
                       cwd=ROOT, env=env,
                       capture_output=True, text=True, timeout=180, check=False)
    out = p.stdout + p.stderr
    assert p.returncode == 0, out[-800:]
    assert f"{_src_py_count()} source files" in out


# ---------- 6. 弱断言与硬编码 PASS 不得回来 ----------
def test_no_vacuous_stdev_assertion():
    t = (ROOT / "tests/test_round41.py").read_text(encoding="utf-8")
    assert 'assert s["stdev_ms"] >= 0' not in t
    assert "round(statistics.stdev(raw), 4)" in t


def test_round41_completion_status_is_computed():
    t = (ROOT / "tools/round41_completion.py").read_text(encoding="utf-8")
    assert "all_done = evidence_ok and declared_ok and honesty_ok" in t
    assert 'print(json.dumps({"status": "PASS",' not in t


def test_round40_cli_assertions_are_specific():
    t = (ROOT / "tests/test_round40.py").read_text(encoding="utf-8")
    assert 'd.get("status") != "EVIDENCE_MISSING"' in t
    assert 'd["implementation_status"] == "GUARDED_NOT_IMPLEMENTED"' in t


# ---------- 7. 故障演练真实性（核实通过，不算缺陷） ----------
def test_fault_drill_uses_real_kernel_mechanisms():
    src = (ROOT / "src/polyglotlab/layers/faults.py").read_text(encoding="utf-8")
    for token in ("/dev/full", "RLIMIT_FSIZE", "string_at(0)",
                  "timeout=", ".cancel()"):
        assert token in src, token
    d = _j("spikes/round41_fault_drill.json")
    assert d["fake_injection_count"] == 0
    assert d["status"] == "PASS"


# ---------- 8. 本轮证据与文档落盘 ----------
def test_round42_evidence_and_docs_exist():
    cov = _j("spikes/round42_coverage.json")
    assert cov["schema"] == "polyglotlab-round42-rigor/1.0"
    assert len(cov["findings"]) == 8
    assert all(f["fixed"] is True for f in cov["findings"])
    assert (ROOT / "docs/第四十二轮_代码严谨审查.md").is_file()
