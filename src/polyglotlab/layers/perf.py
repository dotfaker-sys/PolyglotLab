"""L6 框架（42 / 44）：受控重复测量与 44.4 声明完整性检查。
本版不发布任何性能结论；缺硬件/微码/NUMA 字段时 formal_conclusion_allowed=False。"""
from __future__ import annotations

import statistics
import time
from collections.abc import Callable
from typing import Any

REQUIRED_CLAIM_FIELDS = (
    "cpu", "motherboard", "memory", "numa_topology", "os_kernel",
    "software_versions", "dataset_hash", "input_hash", "threads",
    "resource_limits", "warmup_policy", "repeats", "statistics",
    "failed_sample_policy", "baseline_reference",
)


def measure(fn: Callable[[], Any], *, repeats: int = 5, warmups: int = 1) -> dict:
    """44.1：固定输入由调用方保证；这里只做重复测量与分布，不做优化建议。"""
    if repeats < 2 or warmups < 0:
        return {"status": "FAIL", "reason": "INSUFFICIENT_REPEATS"}
    for _ in range(warmups):
        fn()
    samples = []
    for _ in range(repeats):
        t0 = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - t0) * 1000.0)
    s = sorted(samples)
    return {"status": "PASS", "repeats": repeats, "warmups": warmups,
            "samples_ms": [round(x, 3) for x in s],
            "min_ms": round(s[0], 3), "median_ms": round(statistics.median(s), 3),
            "mean_ms": round(statistics.fmean(s), 3), "max_ms": round(s[-1], 3),
            "p95_ms": round(s[min(len(s) - 1, int(0.95 * len(s)))], 3),
            "stdev_ms": round(statistics.pstdev(s), 3),
            "formal_performance_conclusion": False,
            "note": "缺少 44.4 全部字段的数字只能作为内部观察，不能作为正式性能结论"}


def performance_claim_complete(meta: dict) -> dict:
    missing = [k for k in REQUIRED_CLAIM_FIELDS if k not in meta or meta[k] in (None, "")]
    return {"status": "PASS" if not missing else "FAIL",
            "missing": missing, "required": list(REQUIRED_CLAIM_FIELDS),
            "formal_conclusion_allowed": not missing,
            "note": "任何公开性能声明必须包含 44.4 全部字段；缺失即只能内部观察"}
