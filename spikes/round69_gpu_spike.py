"""第 69 轮 G3 spike：WSL2 GPU 直算的确定性边界（CuPy 双跑）。

目的：在接入 Snakemake/容器之前，先用最小事实回答"本机 GPU 能不能作为
复现执行面、以及复现等级该定在哪一档"：
  - 两次相同 seed + 相同输入的矩阵乘，结果是否位一致？
  - 若不一致，最大绝对误差是多少（决定容差比较器的量级）？

纪律：不写"看似通过"；位不一致就如实记为 TOLERANCE 级，并给出实测误差。
输出：spikes/round69_gpu_spike_result.json
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "spikes" / "round69_gpu_spike_result.json"


def main() -> int:
    import cupy as cp

    dev = cp.cuda.runtime.getDeviceProperties(0)
    name = dev["name"].decode() if isinstance(dev["name"], bytes) else str(dev["name"])
    props = {
        "device": name,
        "memory_total_mb": round(dev["totalGlobalMem"] / 1024 / 1024),
        "cupy_version": cp.__version__,
        "cuda_runtime": cp.cuda.runtime.runtimeGetVersion(),
    }

    seed = 20261207
    n = 2048
    rs = cp.random.RandomState(seed)
    a = rs.standard_normal((n, n)).astype(cp.float32)
    b = rs.standard_normal((n, n)).astype(cp.float32)

    def run_once():
        t0 = time.time()
        c = a @ b
        cp.cuda.Device().synchronize()
        return c, round(time.time() - t0, 3)

    c1, t1 = run_once()
    c2, t2 = run_once()
    max_abs = float(cp.max(cp.abs(c1 - c2)))
    bitwise = bool(cp.array_equal(c1, c2))
    verdict = ("BITWISE_IDENTICAL" if bitwise else
               "TOLERANCE_IDENTICAL" if max_abs <= 1e-3 else "MISMATCH")

    result = {
        "schema": "polyglotlab-gpu-spike/1.0",
        "generated_by": "spikes/round69_gpu_spike.py",
        "purpose": "GPU 复现等级边界（双跑同输入）",
        "hardware": props,
        "workload": {"op": "matmul f32", "n": n, "seed": seed},
        "run1_seconds": t1, "run2_seconds": t2,
        "bitwise_identical": bitwise,
        "max_abs_diff": max_abs,
        "verdict": verdict,
        "implication": ("若 BITWISE_IDENTICAL 可宣称位级复现；否则 GPU 实验只能走"
                        "'种子+容差'等级，容差下限以 max_abs_diff 实测为据（不得拍脑袋）"),
        "honest_note": "单卡单次双跑；未覆盖多流并发/atom 操作等更强非确定性源。",
    }
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    print(json.dumps({k: result[k] for k in
                      ("verdict", "bitwise_identical", "max_abs_diff",
                       "run1_seconds", "run2_seconds")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
