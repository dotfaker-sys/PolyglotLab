"""第 75 轮 GPU 试点实验：固定种子的 f32 矩阵乘，位级复现判定用。

输入由 CPU 端 numpy 固定种子生成（消除 cuRAND 版本差异），再搬上 GPU 计算；
输出 metrics.json：结果字节的 SHA-256（位级指纹）+ Frobenius 范数 + 设备信息。
--sabotage 用于阴性对照：把 B 的一个元素乘 (1+1e-6)。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=2048)
    ap.add_argument("--seed", type=int, default=20261207)
    ap.add_argument("--sabotage", action="store_true")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    import cupy as cp
    import numpy as np

    dev = cp.cuda.runtime.getDeviceProperties(0)
    name = dev["name"].decode() if isinstance(dev["name"], bytes) else str(dev["name"])

    rs = np.random.RandomState(args.seed)
    a_np = rs.standard_normal((args.n, args.n)).astype(np.float32)
    b_np = rs.standard_normal((args.n, args.n)).astype(np.float32)
    if args.sabotage:
        b_np[0, 0] *= np.float32(1.0 + 1e-6)

    a = cp.asarray(a_np)
    b = cp.asarray(b_np)
    cp.cuda.Device().synchronize()
    t0 = time.time()
    c = a @ b
    cp.cuda.Device().synchronize()
    secs = round(time.time() - t0, 3)

    c_host = cp.asnumpy(c)
    metrics = {
        "experiment": "gpu-gemm-f32",
        "device": name,
        "driver": "nvidia-smi 见 doctor",
        "cupy_version": cp.__version__,
        "cuda_runtime": cp.cuda.runtime.runtimeGetVersion(),
        "n": args.n, "seed": args.seed, "sabotage": args.sabotage,
        "seconds": secs,
        "fro_norm": float(np.linalg.norm(c_host)),
        "result_sha256": hashlib.sha256(c_host.tobytes()).hexdigest(),
        "inputs_sha256": hashlib.sha256(a_np.tobytes() + b_np.tobytes()).hexdigest(),
    }
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"fro_norm={metrics['fro_norm']:.6f} secs={secs}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
