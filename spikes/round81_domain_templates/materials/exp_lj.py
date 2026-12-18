"""跨域模板 · 材料：二维晶格 Lennard-Jones 体系的能量守恒（NVE，velocity Verlet）。

判据（容差级，非位级）：两次独立运行的总能量漂移一致（|ΔE/E0| 相对差 < 1e-9），
且能量漂移本身 < 1e-3（物理上可信的时间步）。
"""
from __future__ import annotations

import argparse
import hashlib
import json

import numpy as np


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=6, help="每边粒子数（n×n）")
    ap.add_argument("--steps", type=int, default=2000)
    ap.add_argument("--dt", type=float, default=0.001)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    n, steps, dt = args.n, args.steps, args.dt
    eps, cutoff = 1.0, 2.5  # sigma=1.0（LJ 约化单位）
    pos = np.array([[i + 0.5 * (j % 2), j * 0.8660254]
                    for j in range(n) for i in range(n)], dtype=np.float64) * 1.122
    pos -= pos.mean(axis=0)
    vel = np.zeros_like(pos)
    rs = np.random.RandomState(20261207)
    vel += rs.standard_normal(vel.shape) * 0.01

    def forces(p):
        f = np.zeros_like(p)
        e = 0.0
        m = len(p)
        for i in range(m):
            d = p[i] - p
            r2 = np.einsum("ij,ij->i", d, d)
            mask = (r2 > 0) & (r2 < cutoff ** 2)
            inv2 = 1.0 / r2[mask]
            inv6 = inv2 ** 3
            inv12 = inv6 ** 2
            e += 4 * eps * np.sum(inv12 - inv6)
            coeff = 24 * eps * (2 * inv12 - inv6) * inv2
            # F_i = coeff * (p_i - p_j)：r < 2^(1/6) 时 coeff>0 = 排斥（第 81 轮修符号）
            f[i] += np.einsum("i,ij->j", coeff, d[mask])
        return f, e

    f, epot = forces(pos)
    ekin = 0.5 * np.sum(vel ** 2)
    e0 = epot + ekin
    for _ in range(steps):
        vel += 0.5 * dt * f
        pos += dt * vel
        f, epot = forces(pos)
        vel += 0.5 * dt * f
        ekin = 0.5 * np.sum(vel ** 2)
    e1 = epot + ekin
    metrics = {
        "experiment": "lj2d-nve",
        "n": n, "steps": steps, "dt": dt,
        "e0": float(e0), "e1": float(e1),
        "energy_drift_rel": float(abs(e1 - e0) / abs(e0)),
        "final_pos_sha256": hashlib.sha256(pos.tobytes()).hexdigest(),
    }
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(metrics, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    print(f"drift={metrics['energy_drift_rel']:.3e}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
