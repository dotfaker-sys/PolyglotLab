"""跨域模板 · 金融：蒙特卡洛欧式看涨期权定价（固定种子）对 Black–Scholes 闭式解。

判据：种子固定 → 两次独立运行价位级一致；与 BS 闭式解的偏差在统计容差内
（|mc - bs| ≤ 4·SE）。这是"确定性复现 + 统计正确性"的双重核查。
"""
from __future__ import annotations

import argparse
import json
import math

import numpy as np


def bs_call(s0: float, k: float, r: float, sigma: float, t: float) -> float:
    from math import erf, sqrt
    d1 = (math.log(s0 / k) + (r + 0.5 * sigma ** 2) * t) / (sigma * sqrt(t))
    d2 = d1 - sigma * sqrt(t)
    nd1 = 0.5 * (1 + erf(d1 / sqrt(2)))
    nd2 = 0.5 * (1 + erf(d2 / sqrt(2)))
    return s0 * nd1 - k * math.exp(-r * t) * nd2


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--paths", type=int, default=200000)
    ap.add_argument("--s0", type=float, default=100.0)
    ap.add_argument("--strike", type=float, default=105.0)
    ap.add_argument("--rate", type=float, default=0.03)
    ap.add_argument("--vol", type=float, default=0.2)
    ap.add_argument("--t", type=float, default=1.0)
    ap.add_argument("--seed", type=int, default=20261207)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    rs = np.random.RandomState(args.seed)
    z = rs.standard_normal(args.paths)
    st = args.s0 * np.exp((args.rate - 0.5 * args.vol ** 2) * args.t
                          + args.vol * math.sqrt(args.t) * z)
    payoffs = np.maximum(st - args.strike, 0.0)
    disc = math.exp(-args.rate * args.t)
    price = disc * payoffs.mean()
    se = disc * payoffs.std(ddof=1) / math.sqrt(args.paths)
    bs = bs_call(args.s0, args.strike, args.rate, args.vol, args.t)
    metrics = {
        "experiment": "bs-mc-call",
        "paths": args.paths, "seed": args.seed,
        "params": {"s0": args.s0, "strike": args.strike, "rate": args.rate,
                   "vol": args.vol, "t": args.t},
        "mc_price": float(price), "stderr": float(se),
        "bs_price": float(bs),
        "abs_error_vs_bs": float(abs(price - bs)),
        "within_4se": bool(abs(price - bs) <= 4 * se),
    }
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(metrics, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    print(f"mc={price:.6f} bs={bs:.6f} se={se:.6f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
