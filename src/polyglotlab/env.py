"""环境指纹（9 第 1 周 / 43.1 I-A）：关键字段缺失时不开始性能比较。"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, version


def _v(pkg: str) -> str:
    try:
        return version(pkg)
    except PackageNotFoundError:
        return "NOT_INSTALLED"


def _probe(cmd: list[str], timeout_s: int = 5) -> dict:
    """跑一条探测命令；失败/缺失一律结构化如实返回，不抛异常。"""
    if shutil.which(cmd[0]) is None:
        return {"status": "UNAVAILABLE", "reason": f"{cmd[0]} 不在 PATH"}
    try:
        p = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=timeout_s, check=False)
    except subprocess.TimeoutExpired:
        return {"status": "UNAVAILABLE", "reason": f"{cmd[0]} 探测超时"}
    except OSError as exc:
        return {"status": "UNAVAILABLE", "reason": f"{cmd[0]} 启动失败: {exc}"}
    if p.returncode != 0:
        detail = (p.stderr or p.stdout or "").strip().splitlines()
        return {"status": "UNAVAILABLE",
                "reason": f"{cmd[0]} rc={p.returncode}" +
                          (f": {detail[0][:200]}" if detail else "")}
    return {"status": "AVAILABLE", "output": (p.stdout or "").strip()[:500]}


def runtime_capabilities() -> dict:
    """算力/容器运行时的现场探测（doctor 用）。

    诚实原则：探测失败、守卫拒绝、未安装一律标 UNAVAILABLE 并给原因，
    绝不把"没探到"写成"可用"。本函数不改环境指纹（指纹用于跨机对照，保持稳定）。
    """
    gpu = _probe(["nvidia-smi", "--query-gpu=name,memory.total,driver_version",
                  "--format=csv,noheader"])
    return {
        "gpu": gpu,
        "container_runtimes": {
            "docker": _probe(["docker", "version", "--format",
                              "{{.Server.Version}}"], timeout_s=10),
            "podman": _probe(["podman", "--version"]),
            "apptainer": _probe(["apptainer", "--version"]),
        },
        "note": ("AVAILABLE 仅表示本机探测命令成功；能否在容器内用 GPU 还取决于"
                 "NVIDIA Container Toolkit 与运行时参数，未在此处断言。"),
    }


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
