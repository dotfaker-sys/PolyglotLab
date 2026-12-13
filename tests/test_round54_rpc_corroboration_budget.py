"""第 54 轮：RPC 佐证预算——请求超时传入佐证器 + 启动前写明预算消息。

第 53 轮评审指出：佐证器在请求处理中同步运行且用自己默认预算，期间 cancel 不生效，
界面可能停在「独立验证 88%」。本轮修复：(a) 把请求 timeout_ms 传给
cadical_certificate_runner（子进程硬超时受请求预算约束）；(b) 佐证启动前发
diagnostic 写明预算。本文件用 monkeypatch 验证接线，不依赖真实求解结果。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from polyglotlab import cli, rpc

PROBLEM = str(ROOT / "examples" / "triangle-k2-unsat.json")
_REQ = "req-r54-1"


def _core():
    return rpc.ComputeCore(stdout=open(os.devnull, "w"))


def _require_cadical_binary() -> None:
    """与 test_round53_rpc_corroboration 同口径：缺二进制带原因跳过。"""
    from polyglotlab.adapters.cadical_adapter import CadicalAdapter
    ok, reason = CadicalAdapter().health_check()
    if not ok:
        pytest.skip(f"CADICAL_BINARY_UNAVAILABLE_IN_CLEAN_CLONE: {reason}")


def test_runner_closure_passes_timeout_to_cli_runner(monkeypatch):
    """_corroboration_runner 返回的闭包须把 timeout_ms 传给 cli 佐证器。"""
    seen: list[dict] = []

    def spy(ir, *, timeout_ms=None):
        seen.append({"timeout_ms": timeout_ms})

    monkeypatch.setattr(cli, "cadical_certificate_runner", spy)
    runner = rpc._corroboration_runner("native-dfs", timeout_ms=12345)
    assert callable(runner)
    runner(ir=None)
    assert seen == [{"timeout_ms": 12345}]


def test_runner_closure_default_timeout_is_none(monkeypatch):
    """不传 timeout_ms 时闭包不注入预算（CLI 直调路径保持默认行为）。"""
    seen: list[dict] = []

    def spy(ir, *, timeout_ms=None):
        seen.append({"timeout_ms": timeout_ms})

    monkeypatch.setattr(cli, "cadical_certificate_runner", spy)
    rpc._corroboration_runner("z3")(ir=None)
    assert seen == [{"timeout_ms": None}]


def test_run_emits_budget_message_before_corroboration(monkeypatch):
    """UNSAT + 非 cadical 后端：佐证启动前必有写明预算的 diagnostic。"""
    core = _core()
    msgs: list[str] = []
    real_diag = core.diagnostic

    def spy_diag(request_id, severity, message):
        msgs.append(message)
        return real_diag(request_id, severity, message)

    monkeypatch.setattr(core, "diagnostic", spy_diag)
    out = core.method_run({"problem": PROBLEM, "backend": "native-dfs",
                           "timeout_ms": 9000}, _REQ)
    assert out["status"] == "UNSAT"
    budget_msgs = [m for m in msgs if "机检佐证启动" in m]
    assert len(budget_msgs) == 1, msgs
    assert "timeout_ms=9000" in budget_msgs[0], budget_msgs[0]
    assert "同步运行" in budget_msgs[0]
    # 预算消息必须出现在任何 INFO 级别的验证结论之前
    first_budget_idx = msgs.index(budget_msgs[0])
    evidence_msgs = [i for i, m in enumerate(msgs) if "evidence=" in m]
    assert evidence_msgs and first_budget_idx < evidence_msgs[0]


def test_run_no_budget_message_for_cadical(monkeypatch):
    """cadical 走结果自带证书路径，不启动现场佐证，不发预算消息。"""
    _require_cadical_binary()
    core = _core()
    msgs: list[str] = []
    real_diag = core.diagnostic

    def spy_diag(request_id, severity, message):
        msgs.append(message)
        return real_diag(request_id, severity, message)

    monkeypatch.setattr(core, "diagnostic", spy_diag)
    out = core.method_run({"problem": PROBLEM, "backend": "cadical"}, _REQ)
    assert out["status"] == "UNSAT"
    assert not [m for m in msgs if "机检佐证启动" in m], msgs


def test_compare_emits_budget_message_per_backend(monkeypatch):
    """compare：每个非 cadical 且 UNSAT 的后端各发一条预算消息。"""
    _require_cadical_binary()
    core = _core()
    msgs: list[str] = []
    real_diag = core.diagnostic

    def spy_diag(request_id, severity, message):
        msgs.append(message)
        return real_diag(request_id, severity, message)

    monkeypatch.setattr(core, "diagnostic", spy_diag)
    out = core.method_compare({"problem": PROBLEM,
                               "backends": ["native-dfs", "cadical"],
                               "timeout_ms": 7000}, _REQ)
    assert out["statuses"] == ["UNSAT", "UNSAT"]
    budget_msgs = [m for m in msgs if "机检佐证启动" in m]
    assert len(budget_msgs) == 1, msgs
    assert "timeout_ms=7000" in budget_msgs[0]


def test_compare_cadical_backend_never_gets_runner(monkeypatch):
    """cadical 结果在 compare 中也不注入佐证器（自证循环防护不回归）。"""
    _require_cadical_binary()
    seen: list[tuple[str, bool]] = []
    real = rpc.verify_result

    def spy(ir, result, *, certificate_runner=None):
        backend_id = (result.backend.get("id")
                      if isinstance(result.backend, dict) else result.backend)
        seen.append((backend_id, certificate_runner is not None))
        return real(ir, result, certificate_runner=certificate_runner)

    monkeypatch.setattr(rpc, "verify_result", spy)
    core = _core()
    out = core.method_compare({"problem": PROBLEM,
                               "backends": ["native-dfs", "cadical"]}, _REQ)
    assert out["statuses"] == ["UNSAT", "UNSAT"]
    by_backend = {b: inj for b, inj in seen}
    assert by_backend == {"native-dfs": True, "cadical": False}


def test_cli_runner_accepts_timeout_kwarg():
    """cadical_certificate_runner 签名接受 timeout_ms（None 走默认预算不报错）。"""
    import inspect
    sig = inspect.signature(cli.cadical_certificate_runner)
    assert "timeout_ms" in sig.parameters
    assert sig.parameters["timeout_ms"].default is None
