"""第 74 轮试点实验：一维热方程（显式 FTCS），与解析解对照。

u_t = alpha * u_xx, x∈(0,1), u(0,t)=u(1,t)=0, u(x,0)=sin(pi x)
解析解：u(x,t) = exp(-alpha*pi^2*t) * sin(pi x)
输出 metrics.json（含参数指纹与误差指标），供容差比较器使用。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math

import numpy as np


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=101)
    ap.add_argument("--alpha", type=float, default=0.1)
    ap.add_argument("--tfinal", type=float, default=0.1)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    n, alpha, tfinal = args.n, args.alpha, args.tfinal
    dx = 1.0 / (n - 1)
    dt = 0.4 * dx * dx / alpha          # 显式稳定性：alpha*dt/dx^2 = 0.4 < 0.5
    steps = math.ceil(tfinal / dt)
    dt = tfinal / steps

    x = np.linspace(0.0, 1.0, n)
    u = np.sin(math.pi * x)
    r = alpha * dt / (dx * dx)
    for _ in range(steps):
        u[1:-1] = u[1:-1] + r * (u[2:] - 2 * u[1:-1] + u[:-2])

    exact = np.exp(-alpha * math.pi ** 2 * tfinal) * np.sin(math.pi * x)
    err = np.abs(u - exact)
    metrics = {
        "experiment": "heat1d-ftcs",
        "n": n, "alpha": alpha, "tfinal": tfinal,
        "dx": dx, "dt": dt, "steps": steps, "r": r,
        "max_error": float(err.max()),
        "l2_error": float(np.sqrt(np.mean(err ** 2))),
        "u_checksum_sha256": hashlib.sha256(
            u.astype(np.float64).tobytes()).hexdigest(),
        "params_sha256": hashlib.sha256(
            json.dumps({"n": n, "alpha": alpha, "tfinal": tfinal},
                       sort_keys=True).encode()).hexdigest(),
    }
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"max_error={metrics['max_error']:.3e}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
