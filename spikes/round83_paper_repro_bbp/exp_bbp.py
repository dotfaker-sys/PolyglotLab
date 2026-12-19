"""第 83 轮 · 论文数值复现：BBP 1997（Bailey–Borwein–Plouffe 公式）。

论文：D. Bailey, P. Borwein, S. Plouffe, "On the Rapid Computation of Various
Polylogarithmic Constants", Mathematics of Computation 66(218):903-911, 1997.

公式：π = Σ_{k≥0} 1/16^k · ( 4/(8k+1) − 2/(8k+4) − 1/(8k+5) − 1/(8k+6) )

位提取（论文 §3 的"模 1 分数"做法）：第 n 个十六进制位取
  x = {4·S(n,1) − 2·S(n,4) − S(n,5) − S(n,6)} 的小数部分
  S(n,m) = Σ_{k=0..n} (16^{n−k} mod m)/m + Σ_{k=n+1..n+N} 16^{n−k}/m
  十六进制数字 = floor(16·{x})

本脚本：用论文公式算 n=0 与 n=10^4 起各 8 个十六进制位，与 mpmath 独立展开逐字对照。
输出：spikes/round83_paper_repro_bbp_result.json（由 run_paper_repro.sh 合并 micrograd 结果）
"""
from __future__ import annotations

import argparse
import json
import math


def _powmod16(n: int, m: int) -> int:
    """16^n mod m（论文 S(n,m) 第一段用）。"""
    if n == 0:
        return 1 % m
    result = 1
    base = 16 % m
    e = n
    while e:
        if e & 1:
            result = (result * base) % m
        base = (base * base) % m
        e >>= 1
    return result


def _series(n: int, m: int, tail: int = 120) -> float:
    s = 0.0
    for k in range(n + 1):
        d = 8 * k + m          # 论文：分母与模都是 (8k+m)
        s += _powmod16(n - k, d) / d
    s -= math.floor(s)
    t = 1.0 / 16.0
    for k in range(n + 1, n + 1 + tail):
        s += t / (8 * k + m)
        t /= 16.0
    return s


def bbp_hex_digits(n: int, count: int = 8) -> str:
    digits = []
    for i in range(count):
        pos = n + i
        x = (4.0 * _series(pos, 1) - 2.0 * _series(pos, 4)
             - _series(pos, 5) - _series(pos, 6))
        x -= math.floor(x)
        digits.append("0123456789ABCDEF"[int(x * 16)])
    return "".join(digits)


def mpm_hex_digits(n: int, count: int = 8) -> str:
    """独立路径：mpmath 高精度 π → 十六进制展开。"""
    import mpmath as mp

    mp.mp.dps = int(4 * (n + count) / 3.32) + 128
    frac = mp.pi - 3
    for _ in range(n):
        frac *= 16
        frac -= int(frac)
    digs = []
    for _ in range(count):
        frac *= 16
        d = int(frac)
        frac -= d
        digs.append("0123456789ABCDEF"[d])
    return "".join(digs)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--positions", default="0,10000")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    positions = [int(x) for x in args.positions.split(",")]

    checks = []
    all_ok = True
    for n in positions:
        bbp = bbp_hex_digits(n, 8)
        mpm = mpm_hex_digits(n, 8)
        ok = bbp == mpm
        all_ok = all_ok and ok
        checks.append({"position": n, "bbp_paper_formula": bbp,
                       "mpmath_independent": mpm, "match": ok})

    result = {
        "schema": "polyglotlab-paper-repro-bbp/1.0",
        "paper": {
            "title": "On the Rapid Computation of Various Polylogarithmic Constants",
            "authors": "Bailey, Borwein, Plouffe",
            "venue": "Mathematics of Computation 66(218):903-911 (1997)",
            "formula": ("pi = sum_k 1/16^k (4/(8k+1) - 2/(8k+4) - 1/(8k+5) - 1/(8k+6))；"
                        "位提取用 16^{n-k} mod m 的模 1 分数部分"),
        },
        "method": "论文公式实现（BBP 位提取） vs 独立高精度展开（mpmath）",
        "checks": checks,
        "verdict": "REPRODUCED" if all_ok else "MISMATCH",
        "honest_notes": [
            "双路径一致性检验；不等价于第三方 peer review",
            "浮点位提取在 double 精度下本测试覆盖 n=0 与 n=10^4；更大 n 未覆盖",
        ],
    }
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(json.dumps({"verdict": result["verdict"],
                      "checks": [{c["position"]: c["bbp_paper_formula"]} for c in checks]},
                     ensure_ascii=False))
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
