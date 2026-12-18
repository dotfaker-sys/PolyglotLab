"""第 78 轮：RLIMIT_NPROC 必须按线程数计数（回归测试）。

背景：全量 pytest 时 OpenBLAS/ortools 线程数超过 prlimit --nproc 上限，
bwrap clone 报 "Creating new namespace failed: Resource temporarily unavailable"，
沙箱测试在合跑时全挂、单跑却过。修复：_uid_process_count 改为累加 psutil num_threads。
本测试：开 40+ 线程后运行沙箱命令，必须成功。
"""
from __future__ import annotations

import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from polyglotlab.worker import sandbox as sbx


def test_nproc_counts_threads_not_just_processes():
    psutil = pytest.importorskip("psutil")
    base = sbx._uid_process_count()
    stop = threading.Event()
    threads = [threading.Thread(target=stop.wait, daemon=True) for _ in range(40)]
    for t in threads:
        t.start()
    try:
        after = sbx._uid_process_count()
    finally:
        stop.set()
        for t in threads:
            t.join(timeout=5)
    assert after >= base + 40, (base, after)
    comp = psutil.Process()
    assert comp.num_threads() >= 1


def test_sandbox_runs_with_many_threads():
    if not sbx.sandbox_available()[0]:
        pytest.skip("bwrap 不可用")
    stop = threading.Event()
    threads = [threading.Thread(target=stop.wait, daemon=True) for _ in range(40)]
    for t in threads:
        t.start()
    try:
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            r = sbx.run(["/bin/echo", "threads-ok"],
                        spec=sbx.SandboxSpec(workdir=str(Path(td) / "w")),
                        limits=sbx.RunLimits(timeout_ms=10000))
        assert r["exit_code"] == 0, r
        assert "threads-ok" in r["stdout_tail"]
    finally:
        stop.set()
        for t in threads:
            t.join(timeout=5)
