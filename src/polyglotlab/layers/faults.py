"""第 41 轮 · 真实故障演练（把"注入式模拟"升级为内核/进程级真实错误）。

第 40 轮阶段 I 的磁盘满是 `ValueError("ENOSPC_INJECTED")` 注入，明确标了
SIMULATED。本模块用 Linux 的 `/dev/full` 设备（写它**内核真实返回 ENOSPC**）、
`RLIMIT_FSIZE`（超限**内核真实返回 EFBIG/SIGXFSZ**）、空指针解引用（**真实
SIGSEGV**）、`subprocess` 真超时，把能在本机真发生的故障全部实际执行一遍。

限制与边界：
  - 集群故障 / 多机网络分区仍属 46 章产品边界，不在本模块伪装演练。
  - `/dev/full` 是 Linux 内核设备；非 Linux 目标机返回 KERNEL_DEVICE_UNAVAILABLE。
  - 所有演练在独立子进程或受控作用域内，不影响主流程。
"""
from __future__ import annotations

import errno
import os
import platform
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

FULL_DEVICE = Path("/dev/full")

RLIMIT_CHILD = r'''
import os, resource, signal, sys
limit = int(sys.argv[1]); count = int(sys.argv[2])
signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))
with open(os.environ["PL_RLIMIT_TMP"], "wb") as f:
    try:
        f.write(b"x" * count); f.flush()
        print("UNEXPECTED_SUCCESS")
    except OSError as exc:
        print("ERRNO=%d:%s" % (exc.errno, exc.strerror))
        sys.stdout.flush()
        os._exit(0)
'''

SEGFAULT_CHILD = r'''
import ctypes
ctypes.string_at(0)   # 真实空指针解引用 → SIGSEGV
'''


def real_enospc(payload_bytes: int = 8192) -> dict:
    """写 /dev/full：内核真实返回 ENOSPC，不是 ValueError 注入。"""
    if platform.system() != "Linux" or not FULL_DEVICE.exists():
        return {"status": "KERNEL_DEVICE_UNAVAILABLE",
                "simulated": False,
                "note": "非 Linux 或无 /dev/full，本机无法产生内核级 ENOSPC"}
    try:
        with FULL_DEVICE.open("wb") as f:
            f.write(b"x" * payload_bytes)
            f.flush()
        return {"status": "FAIL", "reason": "UNEXPECTED_SUCCESS",
                "simulated": False,
                "note": "写 /dev/full 未报错，环境异常"}
    except OSError as exc:
        ok = exc.errno == errno.ENOSPC
        return {"status": "PASS" if ok else "FAIL",
                "source": "KERNEL_DEVICE_/dev/full",
                "errno": exc.errno, "strerror": exc.strerror,
                "expected_errno": errno.ENOSPC,
                "simulated": False,
                "note": ("内核真实返回 ENOSPC；这是真实设备故障路径，"
                         "不是第 40 轮的 ValueError 注入")}


def rlimit_fsize_exceeded(limit_bytes: int = 4096,
                          write_bytes: int = 8192) -> dict:
    """子进程设 RLIMIT_FSIZE 后超写：内核真实给 EFBIG（忽略 SIGXFSZ 才能捕获）。"""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        target = str(Path(td) / "over.bin")
        env = dict(os.environ, PL_RLIMIT_TMP=target)
        p = subprocess.run(
            [sys.executable, "-c", RLIMIT_CHILD, str(limit_bytes),
             str(write_bytes)],
            env=env, capture_output=True, text=True, timeout=30, check=False)
        out = p.stdout.strip()
        # 子进程用 os._exit(0) 退出，避免退出时 flush 二次触发 EFBIG；
        # 判定只看内核真实给出的 errno。
        ok = (out.startswith("ERRNO=")
              and int(out.split(":", 1)[0].split("=")[1]) == errno.EFBIG)
        return {"status": "PASS" if ok else "FAIL",
                "source": "KERNEL_RLIMIT_FSIZE", "simulated": False,
                "limit_bytes": limit_bytes, "write_bytes": write_bytes,
                "child_rc": p.returncode, "child_stdout": out[:200],
                "expected_errno": errno.EFBIG,
                "actual_file_bytes": (os.path.getsize(target)
                                      if os.path.isfile(target) else 0),
                "note": "真实文件大小上限触发，不是模拟返回值"}


def real_process_crash() -> dict:
    """独立子进程空指针解引用 → 真实 SIGSEGV，验证主流程不受影响。"""
    p = subprocess.run([sys.executable, "-c", SEGFAULT_CHILD],
                       capture_output=True, text=True, timeout=30, check=False)
    # Linux 上 SIGSEGV → returncode -11；部分运行时为 139
    ok = p.returncode in (-11, 139)
    return {"status": "PASS" if ok else "FAIL",
            "source": "REAL_SIGNAL_SIGSEGV", "simulated": False,
            "child_returncode": p.returncode,
            "stderr_tail": p.stderr.strip()[-160:],
            "main_process_alive": True,
            "note": "崩溃隔离在子进程；主流程继续，不把退出码当成功"}


def real_timeout_and_cancel() -> dict:
    """真超时（subprocess.timeout）+ 真取消（Future.cancel）。"""
    t0 = time.perf_counter()
    try:
        subprocess.run([sys.executable, "-c", "import time; time.sleep(2)"],
                       timeout=0.15, capture_output=True, check=False)
        timed_out = False
    except subprocess.TimeoutExpired:
        timed_out = True
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    import threading
    gate = threading.Event()
    with ThreadPoolExecutor(max_workers=1) as pool:
        blocker = pool.submit(gate.wait, 5)   # 占住唯一 worker
        pending = pool.submit(time.sleep, 5)  # 排队中，尚未启动
        cancelled = pending.cancel()          # 真实取消排队任务
        gate.set()
        blocker.result(timeout=10)
    return {"status": "PASS" if timed_out and cancelled else "FAIL",
            "source": "REAL_TIMEOUT_AND_FUTURE_CANCEL", "simulated": False,
            "timeout_expired": timed_out, "cancel_returned": cancelled,
            "elapsed_ms": round(elapsed_ms, 2),
            "note": "真实超时与真实取消；不是 sleep(0) 假演"}


def write_bundle_or_error(path: str, payload: bytes) -> dict:
    """Bundle 写出路径的真实错误契约：ENOSPC 必须显式返回，不许静默吞掉。"""
    try:
        with open(path, "wb") as f:
            f.write(payload)
            f.flush()
        return {"status": "PASS", "written": len(payload), "simulated": False}
    except OSError as exc:
        return {"status": "ERROR", "errno": exc.errno,
                "strerror": exc.strerror, "written": 0,
                "simulated": False,
                "note": "磁盘错误显式上抛，绝不降级为空 Bundle 或静默成功"}


def run_all_faults() -> dict:
    checks = {
        "kernel_enospc": real_enospc(),
        "rlimit_fsize": rlimit_fsize_exceeded(),
        "real_segfault": real_process_crash(),
        "real_timeout_cancel": real_timeout_and_cancel(),
    }
    # 把真实 ENOSPC 喂给 Bundle 写出路径，验证契约
    if FULL_DEVICE.exists():
        checks["bundle_enospc_contract"] = write_bundle_or_error(
            "/dev/full", b"POLYGLOTLAB_BUNDLE_PROBE" * 32)
    passed = all(c.get("status") in ("PASS", "ERROR") for c in checks.values())
    bundle = checks.get("bundle_enospc_contract", {})
    return {
        "schema": "polyglotlab-fault-drill/1.0",
        "status": "PASS" if passed else "FAIL",
        "checks": checks,
        "fake_injection_count": 0,
        "real_mechanisms": ["/dev/full", "RLIMIT_FSIZE", "SIGSEGV",
                            "subprocess.timeout", "Future.cancel"],
        "out_of_scope": [
            "集群故障 / 多机网络分区属 46 章产品边界，不在本机伪装演练",
            "真实磁盘写满需独占文件系统配额，沙盒不具备；用 /dev/full 等价内核路径",
        ],
        "note": "第 40 轮的 SIMULATED_INJECTION 由本轮真实内核/进程错误升级",
        "bundle_enospc_propagated": (
            bundle.get("status") == "ERROR"
            and bundle.get("errno") == errno.ENOSPC),
    }
