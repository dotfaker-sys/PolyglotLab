"""阶段 II 工作包（43.2 / 31 章）：Scheduler Admission、Batch Runner、
Result Analytics。串行执行优先可复现，不引入线程不确定性。"""
from __future__ import annotations

import hashlib
import json
import statistics
import time
from collections.abc import Callable
from typing import Any


def admit(budget: dict, available: dict) -> dict:
    """II-B：CPU/内存/I/O 预算准入；超卖则降低并发而非硬塞（43.2 停止条件）。"""
    required = ("cpu_cores", "memory_mb", "io_mb_s")
    missing = [k for k in required if k not in budget or k not in available]
    if missing:
        return {"status": "FAIL", "reason": "INCOMPLETE_BUDGET", "missing": missing}
    # 第 48 轮修复：必需资源可用量为 0 而预算有需求时必须 FAIL。
    # 旧写法把 available==0 的键从 ratios 里静默剔除，全为 0 时 ratios 为空、
    # oversell 回落 1.0 判 PASS——零资源下放行任务。
    zero_needed = [k for k in required if available[k] <= 0 and budget[k] > 0]
    if zero_needed:
        return {"status": "FAIL", "reason": "ZERO_AVAILABLE_RESOURCE",
                "zero_resources": zero_needed}
    ratios = {k: budget[k] / available[k] for k in required if available[k] > 0}
    oversell = max(ratios.values()) if ratios else 1.0
    allowed_concurrency = max(1, int(1.0 / oversell)) if oversell > 0 else 1
    return {"status": "PASS" if oversell <= 1.0 else "DEGRADED",
            "ratios": ratios, "oversell": oversell,
            "allowed_concurrency": allowed_concurrency,
            "note": "超卖导致系统不稳定则降低并发（43.2 II-B）"}


class BatchRunner:
    """II-C：批量创建、进度、取消、恢复；状态与 run_id 严格关联。"""

    def __init__(self) -> None:
        self.completed: dict[str, dict] = {}
        self.cancelled: set[str] = set()
        self.errors: dict[str, str] = {}

    def run_batch(self, tasks: list[dict], fn: Callable[[dict], dict], *,
                  resume: bool = True, cancel_after: int | None = None) -> dict:
        ids = [t["run_id"] for t in tasks]
        if len(ids) != len(set(ids)):
            return {"status": "FAIL", "reason": "DUPLICATE_RUN_ID",
                    "note": "状态与 run_id 关联错误则停止（43.2 II-C）"}
        progress = []
        for idx, task in enumerate(tasks):
            rid = task["run_id"]
            if cancel_after is not None and idx >= cancel_after:
                self.cancelled.add(rid)
                progress.append({"run_id": rid, "state": "CANCELLED"})
                continue
            if resume and rid in self.completed:
                progress.append({"run_id": rid, "state": "RESUMED"})
                continue
            try:
                out = fn(task)
            except (TypeError, ValueError, KeyError, OverflowError) as exc:
                self.errors[rid] = repr(exc)
                progress.append({"run_id": rid, "state": "FAILED"})
                continue
            self.completed[rid] = out
            progress.append({"run_id": rid, "state": "COMPLETED"})
        return {"status": "PASS", "submitted": len(tasks),
                "completed": len(self.completed), "cancelled": len(self.cancelled),
                "failed": len(self.errors), "progress": progress,
                "errors": dict(self.errors)}


def analytics(records: list[dict]) -> dict:
    """II-D：指标拆分、分布统计、对照报告；不同硬件/资源策略不得混排。"""
    if not records:
        return {"status": "FAIL", "reason": "NO_RECORDS"}
    env_keys = {r.get("environment") for r in records}
    if len(env_keys) > 1:
        return {"status": "FAIL", "reason": "MIXED_ENVIRONMENT_FORBIDDEN",
                "environments": sorted(str(x) for x in env_keys),
                "note": "不同硬件/资源策略不得混排（43.2 II-D）"}
    stages: dict[str, list[float]] = {}
    by_backend: dict[str, list[float]] = {}
    for r in records:
        for k, v in r.get("timings_ms", {}).items():
            stages.setdefault(k, []).append(float(v))
        by_backend.setdefault(str(r.get("backend", "UNKNOWN")), []).append(
            float(r.get("total_ms", 0.0)))
    def dist(xs: list[float]) -> dict:
        s = sorted(xs)
        return {"n": len(s), "min": s[0], "median": statistics.median(s),
                "mean": round(statistics.fmean(s), 3), "max": s[-1],
                "p95": s[min(len(s) - 1, int(0.95 * len(s)))]}
    return {"status": "PASS", "environment": next(iter(env_keys)),
            "stage_distributions": {k: dist(v) for k, v in sorted(stages.items())},
            "backend_total_distributions": {k: dist(v)
                                            for k, v in sorted(by_backend.items())},
            "boundary": "平台阶段开销与求解器耗时分开报告；不构成速度排名（6.5 / 44.1）",
            "report_hash": hashlib.sha256(json.dumps(
                {"stages": stages, "by": by_backend}, sort_keys=True,
                ensure_ascii=False).encode("utf-8")).hexdigest()[:16]}


def timed(fn: Callable[[], Any]) -> tuple[Any, float]:
    t0 = time.perf_counter()
    out = fn()
    return out, round((time.perf_counter() - t0) * 1000.0, 3)
