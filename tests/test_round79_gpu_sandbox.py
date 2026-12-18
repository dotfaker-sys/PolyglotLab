"""第 79 轮：GPU 沙箱（bwrap 命名空间 + 宿主驱动透传）测试。

要点：
  - gpu=True 时沙箱内可见 /dev/dxg；默认沙箱（gpu=False）不可见；
  - 宿主无 /dev/dxg 时 build_bwrap_argv 必须**拒绝**（不宣称 GPU 沙箱可用）；
  - GPU 模式的 results.limits 如实标 as_limited=False（RLIMIT_AS 对 WSL CUDA 不成立）。
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from polyglotlab.worker import sandbox as sbx

DXG = Path("/dev/dxg")


def _have_env() -> bool:
    return sbx.sandbox_available()[0] and DXG.exists()


def test_gpu_spec_requires_dxg(monkeypatch):
    import polyglotlab.worker.sandbox as m
    real = m.os.path.exists
    monkeypatch.setattr(m.os.path, "exists",
                        lambda p: False if p == "/dev/dxg" else real(p))
    with pytest.raises(ValueError):
        sbx.build_bwrap_argv(sbx.SandboxSpec(workdir="/tmp/x", gpu=True))


@pytest.mark.skipif(not _have_env(), reason="无 bwrap 或无 /dev/dxg")
def test_gpu_visible_in_sandbox_and_not_in_default():
    with tempfile.TemporaryDirectory() as td:
        w = str(Path(td) / "w")
        os.makedirs(w)
        r_gpu = sbx.run(["/bin/sh", "-c", "test -c /dev/dxg && echo dxg || echo none"],
                        spec=sbx.SandboxSpec(workdir=w, gpu=True),
                        limits=sbx.RunLimits(timeout_ms=15000))
        r_def = sbx.run(["/bin/sh", "-c", "test -c /dev/dxg && echo dxg || echo none"],
                        spec=sbx.SandboxSpec(workdir=w),
                        limits=sbx.RunLimits(timeout_ms=15000))
    assert "dxg" in r_gpu["stdout_tail"]
    assert "none" in r_def["stdout_tail"]
    assert r_gpu["sandbox"]["limits"]["gpu"] is True
    assert r_gpu["sandbox"]["limits"]["as_limited"] is False
    assert r_def["sandbox"]["limits"]["as_limited"] is True
