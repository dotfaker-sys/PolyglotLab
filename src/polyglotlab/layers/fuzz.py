"""阶段 III 工作包（43.3）：Fuzz Harness（资源预算 + 崩溃归档）与
Counterexample Reducer（1-minimal delta debugging）。"""
from __future__ import annotations

import hashlib
import json
import random
import time
from collections.abc import Callable
from typing import Any


def run_fuzz(target: Callable[[int], Any], *, seeds: int = 64,
             iterations: int = 256, max_input_bytes: int = 4096,
             budget_ms: float = 2000.0) -> dict:
    """III-C：无资源隔离或崩溃归档机制不启动长时 fuzz。
    这里是软预算 + 同进程隔离（不做真进程沙箱），如实标注边界。"""
    if iterations <= 0 or budget_ms <= 0 or max_input_bytes <= 0:
        return {"status": "FAIL", "reason": "INVALID_BUDGET"}
    rng = random.Random(seeds)
    started = time.monotonic()
    crashes: list[dict] = []
    executed = 0
    for i in range(iterations):
        elapsed = (time.monotonic() - started) * 1000.0
        if elapsed > budget_ms:
            break
        candidate = rng.getrandbits(min(32, max(1, max_input_bytes * 8)))
        try:
            target(candidate)
        except (TypeError, ValueError, KeyError, IndexError, OverflowError,
                ZeroDivisionError) as exc:
            crashes.append({"iteration": i, "input": candidate,
                            "exception": type(exc).__name__, "message": str(exc)[:200]})
        executed += 1
    return {"status": "PASS", "executed": executed, "iterations_requested": iterations,
            "crashes": crashes, "elapsed_ms": round((time.monotonic() - started) * 1000.0, 3),
            "budget_ms": budget_ms, "isolation": "SOFT_BUDGET_SAME_PROCESS",
            "honest_boundary": [
                "无真进程隔离与崩溃归档机制不启动长时 fuzz（43.3 III-C）",
                "仅覆盖受控纯 Python target，不覆盖原生扩展崩溃",
                "崩溃样本必须缩减并复现后才能标记 confirmed（43.3 III-D）"],
            "run_hash": hashlib.sha256(json.dumps(
                {"seeds": seeds, "iterations": iterations, "crashes": crashes},
                sort_keys=True).encode("utf-8")).hexdigest()[:16]}


def shrink(items: list[Any], predicate: Callable[[list[Any]], bool]) -> dict:
    """III-D：delta debugging 到 1-minimal；缩减后必须复现才可用。"""
    current = list(items)
    if not predicate(current):
        return {"status": "FAIL", "reason": "ORIGINAL_DOES_NOT_REPRODUCE"}
    n = 2
    while len(current) >= 2:
        chunk = max(1, len(current) // n)
        # 第 48 轮修复：改用索引集合删除。旧写法按值过滤
        # （complement = [x for x in current if x not in sub]）在重复元素上会多删。
        subsets = [set(range(i, min(i + chunk, len(current))))
                   for i in range(0, len(current), chunk)]
        reduced = False
        for idx_set in subsets:
            complement = [x for j, x in enumerate(current) if j not in idx_set]
            if complement != current and predicate(complement):
                current = complement
                n = max(n - 1, 2)
                reduced = True
                break
        if not reduced:
            if n >= len(current):
                break
            n = min(len(current), n * 2)
    reproduced = predicate(current)
    return {"status": "PASS" if reproduced else "FAIL",
            "original_size": len(items), "reduced_size": len(current),
            "reduced": current, "reproduced": reproduced,
            "confirmed": reproduced,
            "note": "缩减后未复现的样例不能标记为 confirmed（43.3 III-D）"}
