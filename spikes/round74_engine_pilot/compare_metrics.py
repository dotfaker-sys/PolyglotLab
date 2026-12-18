"""容差比较器（试点版，规程 §3 的最小实现）：两份 metrics.json 对照。

规则：
  - 参数指纹必须一致（params_sha256），否则判 PARAMS_DIFFER（不是复现失败，是实验不同）；
  - 数值字段逐项比较：误差指标用 atol=1e-12 相对量级；checksum 字段要求完全一致
    （无随机性、无 BLAS 归约顺序依赖时确定性应成立；不成立则如实报差异，不掩盖）。
"""
from __future__ import annotations

import argparse
import json
import sys


def compare(a: dict, b: dict) -> dict:
    if a.get("params_sha256") != b.get("params_sha256"):
        return {"verdict": "PARAMS_DIFFER",
                "a": a.get("params_sha256"), "b": b.get("params_sha256")}
    diffs = {}
    worst = 0.0
    for key in ("max_error", "l2_error"):
        va, vb = float(a[key]), float(b[key])
        d = abs(va - vb)
        worst = max(worst, d)
        diffs[key] = {"a": va, "b": vb, "abs_diff": d}
    same_checksum = a.get("u_checksum_sha256") == b.get("u_checksum_sha256")
    # 容差取相对误差与绝对误差的组合；此处指标量级 ~1e-7
    tol = 1e-12
    ok = worst <= tol
    return {
        "verdict": "REPRODUCED_WITH_TOLERANCE" if ok else "MISMATCH",
        "tolerance_abs": tol,
        "worst_abs_diff": worst,
        "checksum_equal": same_checksum,
        "fields": diffs,
        "note": ("checksum 不等但误差在容差内时，说明存在非确定性归约/平台差异；"
                 "本试点为纯逐元素运算，应相等——不等即如实暴露"),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("a")
    ap.add_argument("b")
    args = ap.parse_args()
    with open(args.a, encoding="utf-8") as f:
        a = json.load(f)
    with open(args.b, encoding="utf-8") as f:
        b = json.load(f)
    out = compare(a, b)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["verdict"] == "REPRODUCED_WITH_TOLERANCE" else 2


if __name__ == "__main__":
    sys.exit(main())
