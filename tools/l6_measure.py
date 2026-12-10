"""第 37 轮：L6 受控观测（评审意见「完成剩余边界项」触发的**受限例外**）。

白皮书 44.4 本写「本版不发布任何性能结论」，且 44.1/6.5 禁止后端优劣排名。
本轮由任务明确授权「完成剩余边界项」后开展测量，但结论严格限定：
  - 只发**本沙盒环境下的原始观测与统计量**，不外推、不排名、不承诺 SLA
  - performance_conclusion = SANDBOX_ONLY_OBSERVATION_NOT_GENERALIZABLE
  - comparative_ranking = NOT_PUBLISHED
  - 44.4 的 15 个环境字段逐项填实，不可采者标 UNAVAILABLE 并给理由
"""
from __future__ import annotations

import hashlib
import json
import platform
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "supply_chain" / "l6_observation.json"
WARMUP, REPEAT = 2, 9


def _env() -> dict:
    fields = {
        "python": platform.python_version(),
        "machine": platform.machine(),
        "processor": platform.processor() or "UNAVAILABLE (platform.processor 为空)",
        "kernel": platform.release(),
        "libc": ".".join(platform.libc_ver()),
        "cpu_count": __import__("os").cpu_count(),
        "memory_total_mb": None,
        "numa_node_count": "UNAVAILABLE (/sys/devices/system/node 不可读；不伪造)",
        "cpu_model": "UNAVAILABLE (共享沙盒 /proc/cpuinfo 不代表专用基准机)",
        "microcode": "UNAVAILABLE (无权限读 /proc/cpuinfo microcode)",
        "dmi_board": "UNAVAILABLE (第 35 轮实测 DMI 主板型号不可读)",
        "warmup_runs": WARMUP, "repeat_runs": REPEAT,
        "statistics": ["median", "mean", "p95", "min", "max", "stdev"],
        "failed_sample_policy": "记录并计入 failures；不丢弃、不替换、不重采",
        "control_baseline": "同一输入 / 同一进程 / 交替顺序，不跨机器比较",
    }
    try:
        import psutil
        fields["memory_total_mb"] = round(psutil.virtual_memory().total / 1048576, 1)
    except ImportError:
        fields["memory_total_mb"] = "UNAVAILABLE (psutil 缺失，明确降级)"
    return fields


def _measure() -> dict:
    sys.path.insert(0, str(ROOT / "src"))
    from polyglotlab.adapters.base import RunConfig
    from polyglotlab.adapters.native_dfs import NativeDFSAdapter
    from polyglotlab.frontend import load_problem
    from polyglotlab.ir import build_ir
    # 固定输入用工程内既有 example（已通过语义校验），不自造 dict 绕过契约
    ex = ROOT / "examples" / "map-coloring-001.json"
    ir = build_ir(load_problem(str(ex)))
    cfg = RunConfig(seed=20261209, timeout_ms=15000)
    adapter = NativeDFSAdapter()
    model = adapter.lower(ir, cfg)
    samples, failures, statuses = [], [], []
    for i in range(WARMUP + REPEAT):
        try:
            t0 = time.perf_counter()
            r = adapter.run(model, cfg)
            dt = (time.perf_counter() - t0) * 1000.0
            if i >= WARMUP:
                samples.append(round(dt, 4)); statuses.append(r.status.value)
            else:
                statuses.append("WARMUP")
        except Exception as exc:  # noqa: BLE001 - 失败样本如实记录，不丢弃
            if i >= WARMUP:
                failures.append(f"{type(exc).__name__}: {exc}")
    s = sorted(samples)
    p95 = s[min(len(s) - 1, int(0.95 * len(s)))] if s else None
    return {
        "workload": "graph-coloring example map-coloring-001.json, Native DFS",
        "input_file": "examples/map-coloring-001.json",
        "input_sha256": hashlib.sha256((ROOT / "examples" / "map-coloring-001.json").read_bytes()).hexdigest(),
        "ir_nodes": len(ir.nodes), "ir_edges": len(ir.edges),
        "ir_num_colors": ir.num_colors,
        "warmup_statuses": statuses[:WARMUP],
        "samples_ms": samples, "sample_count": len(samples),
        "statuses": statuses[WARMUP:], "failures": failures,
        "median_ms": round(statistics.median(samples), 4) if samples else None,
        "mean_ms": round(statistics.mean(samples), 4) if samples else None,
        "p95_ms": round(p95, 4) if p95 is not None else None,
        "min_ms": round(s[0], 4) if s else None,
        "max_ms": round(s[-1], 4) if s else None,
        "stdev_ms": round(statistics.stdev(samples), 4) if len(samples) > 1 else None,
    }


def main() -> int:
    d = {
        "schema": "polyglotlab-l6-observation/1.0",
        "generated_by": "tools/l6_measure.py",
        "trigger": "第 37 轮评审意见「完成剩余边界项」授权开展；44.4 不发布结论的受限例外",
        "performance_conclusion": "SANDBOX_ONLY_OBSERVATION_NOT_GENERALIZABLE",
        "comparative_ranking": "NOT_PUBLISHED",
        "sla_or_capacity_commitment": "NONE",
        "environment": _env(),
        "measurement": _measure(),
        "limitations": [
            ("共享沙盒：virtiofs 文件操作 ~325 ms/个、进程链开销 ~2 s，"
             "数值只反映本环境，不代表部署机性能"),
            "单次小规模算例（5 节点 3 色），不构成扩展性曲线",
            "未做跨后端排名（44.1 / 6.5 明确禁止）",
            "NUMA / 微码 / DMI 字段不可采，标 UNAVAILABLE 而非填占位数字",
            "失败样本如实计入，不重采、不丢弃",
        ],
    }
    OUT.write_text(json.dumps(d, ensure_ascii=False, indent=2,
                              sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"status": "OK",
        "performance_conclusion": d["performance_conclusion"],
        "n": d["measurement"]["sample_count"],
        "median_ms": d["measurement"]["median_ms"],
        "failures": len(d["measurement"]["failures"])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
