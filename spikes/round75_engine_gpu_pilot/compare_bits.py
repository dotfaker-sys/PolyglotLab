"""GPU 位级比较器：确定性算子（cuBLAS gemm，同机同参数）要求结果指纹一致。

判定：
  输入指纹不同 → PARAMS_DIFFER（不是复现失败，是实验不同）；
  输入相同、结果指纹相同 → REPRODUCED_BITWISE；
  输入相同、结果指纹不同 → MISMATCH（附带范数差，说明差异大小）。
"""
from __future__ import annotations

import argparse
import json
import sys


def compare(a: dict, b: dict) -> dict:
    if a.get("inputs_sha256") != b.get("inputs_sha256"):
        return {"verdict": "PARAMS_DIFFER"}
    same = a.get("result_sha256") == b.get("result_sha256")
    na, nb = float(a.get("fro_norm", 0.0)), float(b.get("fro_norm", 0.0))
    return {
        "verdict": "REPRODUCED_BITWISE" if same else "MISMATCH",
        "result_sha256_equal": same,
        "fro_norm": {"a": na, "b": nb, "abs_diff": abs(na - nb),
                     "rel_diff": abs(na - nb) / max(abs(na), 1e-30)},
        "note": "确定性算子（单流、固定形状）要求位级一致；不一致如实暴露",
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
    return 0 if out["verdict"] == "REPRODUCED_BITWISE" else 2


if __name__ == "__main__":
    sys.exit(main())
