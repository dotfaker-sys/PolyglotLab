"""环境指纹（9 第 1 周 / 43.1 I-A）：关键字段缺失时不开始性能比较。"""
from __future__ import annotations

import os
import platform
import sys
from importlib.metadata import PackageNotFoundError, version


def _v(pkg: str) -> str:
    try:
        return version(pkg)
    except PackageNotFoundError:
        return "NOT_INSTALLED"


def environment_fingerprint() -> dict:
    mem_mb = None
    try:
        import psutil  # 开发辅助，已在环境内
        mem_mb = round(psutil.virtual_memory().total / 1024 / 1024, 1)
    except Exception:  # noqa: BLE001, S110 - 容错降级：后端/证据不可用时返回明确状态而非崩溃（8.3 证据门禁约定）；有意忽略：探测失败即视为该能力不可用，不改变主流程
        pass
    return {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor() or "UNVERIFIED",
        "cpu_count": os.cpu_count(),
        "memory_total_mb": mem_mb,
        "os": platform.system(),
        "kernel": platform.release(),
        "z3_package_version": _v("z3-solver"),
        "pytest_version": _v("pytest"),
        "hypothesis_version": _v("hypothesis"),
        "thread_env": {k: os.environ.get(k) for k in
                       ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")},
        "gpu_required": False,
        "note": ("CPU-first；Z3 core 精确版本记录在 result.backend.core；"
                 "NUMA 拓扑与 affinity 未采集（阶段 I 工作包，本版不发布性能图表）"),
    }
