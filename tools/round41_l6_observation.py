"""第 41 轮 · L6 真实受控重复测量（把「框架/字段清单」变成实测数据）。

第 35 轮只给 44.4 字段清单，第 37 轮给 SANDBOX_ONLY 的单次观测，都明确
「正式 L6 结论不发布」。本工具**真的跑** N 次受控重复，给出中位数、均值、
标准差、p95 与确定性 bootstrap 置信区间。

限制与边界（写死在输出里）：
  - performance_conclusion = NONE；scope = SANDBOX_ONLY_OBSERVATION
  - 不跨机器、不跨架构、不固定 CPU 频率/NUMA/电源策略 → 不构成性能结论
  - 不构成求解器优劣排名，不构成 SLA / 容量承诺
  - 正式 L6 仍需立项 + 受控环境与对照基线
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import random
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
OUT = ROOT / "spikes" / "round41_l6_observation.json"

from polyglotlab.adapters.base import RunConfig
from polyglotlab.adapters.native_dfs import NativeDFSAdapter
from polyglotlab.adapters.z3_adapter import Z3Adapter
from polyglotlab.frontend import load_problem
from polyglotlab.ir import build_ir

EXAMPLE = ROOT / "examples" / "map-coloring-001.json"


def _env() -> dict:
    env = {"platform": platform.platform(), "machine": platform.machine(),
           "python": platform.python_version(), "processor": platform.processor()}
    try:
        lines = Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines()
        for l in lines:
            if l.startswith("model name"):
                env["cpu_model"] = l.split(":", 1)[1].strip()
                break
    except OSError:
        env["cpu_model"] = "UNAVAILABLE"
    try:
        import os
        env["cpu_count"] = os.cpu_count()
    except Exception:  # noqa: BLE001 - 环境探测失败明确降级
        env["cpu_count"] = None
    env.update({"cpu_frequency_pinned": False, "numa_pinned": False,
                "power_policy_locked": False,
                "warmup": "fixed_3_iterations", "second_host": False})
    return env


def _one(backend: str, ir, cfg) -> float:
    ad = NativeDFSAdapter() if backend == "native-dfs" else Z3Adapter()
    t0 = time.perf_counter()
    model = ad.lower(ir, cfg)
    result = ad.run(model, cfg)
    elapsed = (time.perf_counter() - t0) * 1000.0
    if result.status.value not in ("SAT", "UNSAT", "OPTIMAL", "FEASIBLE"):
        raise RuntimeError(f"unexpected status {result.status.value}")
    return elapsed


def _stats(values: list[float], seed: int) -> dict:
    s = sorted(values)
    n = len(s)
    mean = statistics.fmean(s)
    stdev = statistics.stdev(s) if n > 1 else 0.0
    p95 = s[min(n - 1, math.ceil(0.95 * n) - 1)]
    rng = random.Random(seed)
    boots = []
    for _ in range(2000):
        sample = [s[rng.randrange(n)] for _ in range(n)]
        boots.append(statistics.fmean(sample))
    boots.sort()
    lo = boots[int(0.025 * len(boots))]
    hi = boots[int(0.975 * len(boots)) - 1]
    return {"n": n, "min_ms": round(s[0], 4),
            "max_ms": round(s[-1], 4),
            "mean_ms": round(mean, 4), "stdev_ms": round(stdev, 4),
            "median_ms": round(statistics.median(s), 4),
            "p95_ms": round(p95, 4),
            "bootstrap_ci95_mean_ms": [round(lo, 4), round(hi, 4)],
            "bootstrap_resamples": 2000, "bootstrap_seed": seed}


def build(repeats: int = 20, seed: int = 20261210) -> dict:
    ir = build_ir(load_problem(str(EXAMPLE)))
    cfg = RunConfig(seed=seed, timeout_ms=15000)
    rows: dict = {}
    for backend in ("native-dfs", "z3"):
        for _ in range(3):  # 固定预热，不计时
            _one(backend, ir, cfg)
        vals = [_one(backend, ir, cfg) for _ in range(repeats)]
        rows[backend] = {"statistics": _stats(vals, seed),
                         "raw_ms": [round(v, 4) for v in vals],
                         "status": "MEASURED"}
    body = json.dumps(rows, sort_keys=True).encode("utf-8")
    return {
        "schema": "polyglotlab-l6-controlled-observation/1.0",
        "generated_by": "tools/round41_l6_observation.py",
        "status": "OBSERVED",
        "measurement_kind": "REAL_REPEATED_EXECUTION",
        "repeats_per_backend": repeats, "warmup_iterations": 3,
        "seed": seed, "environment": _env(),
        "backends": rows,
        "raw_digest_sha256": hashlib.sha256(body).hexdigest(),
        "performance_conclusion": "NONE",
        "scope": "SANDBOX_ONLY_OBSERVATION_NOT_GENERALIZABLE",
        "comparative_ranking": "NOT_PUBLISHED",
        "sla_or_capacity_commitment": "NONE",
        "limitations": [
            "未固定 CPU 频率 / NUMA / 电源策略 / 微码版本",
            "单机同解释器，无第二台物理机与跨架构对照",
            "无外部对照基线与独立 profiling 复核",
            "统计量仅描述这 N 次本机执行，不推断总体性能",
        ],
        "still_required_for_formal_l6": [
            "立项授权与受控实验环境", "44.4 全部硬件字段可采",
            "对照基线与重复实验跨日复现", "由有权主体发布结论",
        ],
        "not_claimed": ["不发布性能结论", "不发布求解器优劣排名",
                        "不把本机观测写成正式 L6 已验收"],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repeats", type=int, default=20)
    ap.add_argument("--seed", type=int, default=20261210)
    a = ap.parse_args()
    d = build(a.repeats, a.seed)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(d, ensure_ascii=False, indent=2,
                              sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"status": d["status"],
                      "repeats": d["repeats_per_backend"],
                      "medians": {k: v["statistics"]["median_ms"]
                                  for k, v in d["backends"].items()},
                      "conclusion": d["performance_conclusion"]},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
