"""第 69 轮：doctor 运行时能力探测（GPU/容器）的诚实降级单测。"""
from __future__ import annotations

import subprocess
from pathlib import Path

from polyglotlab import env

ROOT = Path(__file__).resolve().parent.parent


def test_missing_binary_reports_unavailable(monkeypatch):
    monkeypatch.setattr(env.shutil, "which", lambda _: None)
    cap = env.runtime_capabilities()
    assert cap["gpu"]["status"] == "UNAVAILABLE"
    for name in ("docker", "podman", "apptainer"):
        assert cap["container_runtimes"][name]["status"] == "UNAVAILABLE"
        assert "PATH" in cap["container_runtimes"][name]["reason"]


def test_available_path(monkeypatch):
    monkeypatch.setattr(env.shutil, "which", lambda name: f"/usr/bin/{name}")

    def fake_run(cmd, capture_output=True, text=True, timeout=5, check=False):
        return subprocess.CompletedProcess(cmd, 0, stdout="NVIDIA A100, 40960 MiB, 550.54\n",
                                           stderr="")

    monkeypatch.setattr(env.subprocess, "run", fake_run)
    cap = env.runtime_capabilities()
    assert cap["gpu"]["status"] == "AVAILABLE"
    assert "A100" in cap["gpu"]["output"]
    assert cap["container_runtimes"]["docker"]["status"] == "AVAILABLE"


def test_nonzero_rc_is_unavailable_with_reason(monkeypatch):
    monkeypatch.setattr(env.shutil, "which", lambda name: f"/usr/bin/{name}")

    def fake_run(cmd, capture_output=True, text=True, timeout=5, check=False):
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="daemon not running\n")

    monkeypatch.setattr(env.subprocess, "run", fake_run)
    cap = env.runtime_capabilities()
    assert cap["gpu"]["status"] == "UNAVAILABLE"
    assert "rc=1" in cap["gpu"]["reason"]


def test_timeout_is_unavailable(monkeypatch):
    monkeypatch.setattr(env.shutil, "which", lambda name: f"/usr/bin/{name}")

    def fake_run(cmd, capture_output=True, text=True, timeout=5, check=False):
        raise subprocess.TimeoutExpired(cmd, timeout)

    monkeypatch.setattr(env.subprocess, "run", fake_run)
    cap = env.runtime_capabilities()
    assert cap["gpu"]["status"] == "UNAVAILABLE"
    assert "超时" in cap["gpu"]["reason"]


def test_doctor_includes_runtime_section(monkeypatch):
    """MCP/CLI doctor 必须带 runtime 段（真探测，结果可为 UNAVAILABLE）。"""
    from polyglotlab import mcp_server
    out = mcp_server._tool_doctor({})
    assert "runtime" in out and "gpu" in out["runtime"]
    assert out["runtime"]["gpu"]["status"] in ("AVAILABLE", "UNAVAILABLE")


def test_fingerprint_not_polluted_by_runtime(monkeypatch):
    """环境指纹保持稳定：不得混入 GPU/容器等宿主易变事实。"""
    fp = env.environment_fingerprint()
    assert "gpu" not in fp
    assert "container_runtimes" not in fp
    assert fp["gpu_required"] is False
