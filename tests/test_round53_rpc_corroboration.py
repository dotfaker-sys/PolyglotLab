"""第 53 轮：RPC 图形入口（run/compare）接入 UNSAT 默认机检佐证 + 自证循环防护。

纪律：
  - 佐证器只在「被测后端不是 cadical」时注入；cadical 自带 V4 证书走结果自带优先路径，
    不给自己佐证（避免自证循环）。
  - 用 monkeypatch 替换 rpc.verify_result 捕获实际传入的 certificate_runner，
    端到端验证两条入口的接线；monkeypatch 类测试不依赖真实求解。
  - 真实跑 CaDiCaL 的 3 项测试依赖 third_party/ 下二进制：干净克隆缺二进制或
    sha256 不符时带原因跳过（pytest.skip），不判失败。
  - 同时验证 cadical 结果自带的 V4 证书路径依旧被 verify_result 优先采用。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from polyglotlab import rpc
from polyglotlab.adapters.cadical_adapter import CadicalAdapter

PROBLEM = str(ROOT / "examples" / "triangle-k2-unsat.json")
_REQ = "req-r53-1"


def _require_cadical_binary() -> None:
    """真实跑 CaDiCaL 的测试前置：二进制缺失/哈希不符时带原因跳过。"""
    ok, reason = CadicalAdapter().health_check()
    if not ok:
        pytest.skip(f"CADICAL_BINARY_UNAVAILABLE_IN_CLEAN_CLONE: {reason}")


def _core():
    return rpc.ComputeCore(stdout=open(os.devnull, "w"))


def _capture(monkeypatch):
    """替换 rpc.verify_result，记录每个 (backend, runner) 调用。"""
    seen: list[tuple[str, bool]] = []
    real = rpc.verify_result

    def spy(ir, result, *, certificate_runner=None):
        backend_id = result.backend.get("id") if isinstance(result.backend, dict) else result.backend
        seen.append((backend_id, certificate_runner is not None))
        return real(ir, result, certificate_runner=certificate_runner)

    monkeypatch.setattr(rpc, "verify_result", spy)
    return seen


# ---------- 佐证器选择：cadical 不自我佐证 ----------
def test_corroboration_runner_skips_cadical():
    assert rpc._corroboration_runner("cadical") is None


def test_corroboration_runner_injected_for_other_backends():
    for b in ("native-dfs", "z3", "ortools", "clingo"):
        assert callable(rpc._corroboration_runner(b)), b


# ---------- 端到端：method_run 接线 ----------
def test_run_injects_corroboration_for_non_cadical(monkeypatch):
    seen = _capture(monkeypatch)
    core = _core()
    out = core.method_run({"problem": PROBLEM, "backend": "native-dfs"}, _REQ)
    assert out["status"] == "UNSAT"
    assert len(seen) == 1
    backend, injected = seen[0]
    assert backend == "native-dfs"
    assert injected is True, "非 cadical 后端 UNSAT 必须注入机检佐证器"


def test_run_cadical_does_not_self_corroborate(monkeypatch):
    _require_cadical_binary()
    seen = _capture(monkeypatch)
    core = _core()
    out = core.method_run({"problem": PROBLEM, "backend": "cadical"}, _REQ)
    assert out["status"] == "UNSAT"
    assert len(seen) == 1
    backend, injected = seen[0]
    assert backend == "cadical"
    assert injected is False, "cadical 后端不得注入佐证器给自己佐证"


# ---------- 端到端：method_compare 逐后端接线 ----------
def test_compare_wires_corroboration_per_backend(monkeypatch):
    _require_cadical_binary()
    seen = _capture(monkeypatch)
    core = _core()
    out = core.method_compare(
        {"problem": PROBLEM, "backends": ["native-dfs", "cadical"]}, _REQ)
    assert out["statuses"] == ["UNSAT", "UNSAT"]
    by_backend = {b: inj for b, inj in seen}
    assert by_backend == {"native-dfs": True, "cadical": False}


# ---------- cadical 自带 V4 证书仍走结果自带优先路径 ----------
def test_cadical_own_v4_certificate_still_verified():
    """不注入 runner 时，cadical 结果自带的 V4 证书仍被 verify_result 采用。"""
    _require_cadical_binary()
    core = _core()
    out = core.method_run({"problem": PROBLEM, "backend": "cadical"}, _REQ)
    verification = out["verification"]
    assert verification["status"] == "PASS"
    assert verification["evidence_level"] == "V4", verification
    assert "drat" in verification["method"].lower(), verification
    assert verification["details"]["tamper_guard"]["rejected"] is True
