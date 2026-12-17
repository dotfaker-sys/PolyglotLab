"""已知界对照与结果定位（第 64 轮）。

按 benchmarks/known_bounds.json 的登记与 classify_rules，把任意
(实例, k, UNSAT/SAT) 机器结论定位为：
  REPRODUCES_KNOWN_UNSAT / REPRODUCES_KNOWN_SAT / IMPROVES_LOWER_BOUND /
  IMPROVES_UPPER_BOUND / UNCLASSIFIABLE_BOUNDS_MISSING

纪律：登记表字段带出处；未核实的界是 null，绝不猜（null 时拒绝给"改进"标签）。
命令：python tools/known_bounds.py DSJC125.5 [--k 11 --result UNSAT]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REG = ROOT / "benchmarks" / "known_bounds.json"


def load() -> dict:
    return json.loads(REG.read_text(encoding="utf-8"))


def classify(instance: str, k: int, result: str, reg: dict | None = None) -> dict:
    """定位一条机器结论；result ∈ {UNSAT, SAT}。"""
    r = reg or load()
    inst = (r.get("instances") or {}).get(instance)
    if not inst:
        return {"instance": instance, "label": "UNKNOWN_INSTANCE",
                "note": "未登记：先补 benchmarks/known_bounds.json"}
    lb = (inst.get("lower_bound") or {}).get("value")
    ub = (inst.get("upper_bound") or {}).get("value")
    base = {"instance": instance, "k": k, "result": result,
            "lower_bound": lb, "upper_bound": ub}
    # 单边界支持：SAT 只需上界已知即可判"复现已知上界"；UNSAT 同理只需下界。
    if result.upper() == "SAT" and lb is None and ub is not None:
        if k >= ub:
            return {**base, "label": "REPRODUCES_KNOWN_SAT",
                    "note": f"k={k} ≥ 文献上界 {ub}：复现已知着色（下界未登记）"}
        return {**base, "label": "IMPROVES_UPPER_BOUND",
                "note": f"k={k} < 文献上界 {ub} 且找到合法着色：上界可压到 {k}（下界未登记）"}
    if result.upper() == "UNSAT" and ub is None and lb is not None:
        if k <= lb:
            return {**base, "label": "REPRODUCES_KNOWN_UNSAT",
                    "note": f"k={k} ≤ 文献下界 {lb}：复现已知（上界未登记）"}
        return {**base, "label": "IMPROVES_LOWER_BOUND",
                "note": f"k={k} > 文献下界 {lb} 且机检 UNSAT：下界可抬到 {k + 1}（上界未登记）"}
    if lb is None or ub is None:
        return {**base, "label": "UNCLASSIFIABLE_BOUNDS_MISSING",
                "note": "登记表存在未核实的界（null），拒绝给出改进标签"}
    if not (lb <= ub):
        return {**base, "label": "REGISTRY_INCONSISTENT",
                "note": f"参考界不一致：LB={lb} > UB={ub}"}
    if result.upper() == "UNSAT":
        if k <= lb:
            return {**base, "label": "REPRODUCES_KNOWN_UNSAT",
                    "note": f"k={k} ≤ 文献下界 {lb}：复现已知，不构成改进"}
        if k < ub:
            return {**base, "label": "IMPROVES_LOWER_BOUND",
                    "note": f"k={k} ∈ ({lb},{ub}) 且机检 UNSAT：下界可抬到 {k + 1}"
                            f"（若第三方按你的证明复核通过）"}
        return {**base, "label": "INCONSISTENT_WITH_LITERATURE",
                "note": f"k={k} ≥ 文献上界 {ub} 却 UNSAT——文献上界或我们的证明有错，必须复核"}
    if result.upper() == "SAT":
        if k >= ub:
            return {**base, "label": "REPRODUCES_KNOWN_SAT",
                    "note": f"k={k} ≥ 文献上界 {ub}：复现已知着色"}
        if k > lb:
            return {**base, "label": "IMPROVES_UPPER_BOUND",
                    "note": f"k={k} ∈ ({lb},{ub}) 且找到合法着色：上界可压到 {k}"}
        return {**base, "label": "INCONSISTENT_WITH_LITERATURE",
                "note": f"k={k} ≤ 文献下界 {lb} 却 SAT——文献下界或我们的解有错，必须复核"}
    return {**base, "label": "INVALID_RESULT",
            "note": "result 必须是 SAT 或 UNSAT"}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="known_bounds")
    p.add_argument("instance")
    p.add_argument("--k", type=int, default=None)
    p.add_argument("--result", choices=["SAT", "UNSAT"], default=None)
    args = p.parse_args(argv)
    reg = load()
    if args.k is None or args.result is None:
        inst = (reg.get("instances") or {}).get(args.instance)
        print(json.dumps(inst or {"error": "UNKNOWN_INSTANCE"},
                         ensure_ascii=False, indent=2))
        return 0 if inst else 1
    out = classify(args.instance, args.k, args.result, reg)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["label"] not in ("UNKNOWN_INSTANCE", "REGISTRY_INCONSISTENT",
                                     "UNCLASSIFIABLE_BOUNDS_MISSING",
                                     "INCONSISTENT_WITH_LITERATURE") else 1


if __name__ == "__main__":
    raise SystemExit(main())
