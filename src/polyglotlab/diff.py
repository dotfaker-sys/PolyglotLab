"""Differential Engine（6.4 / 20.1）：比较共同规范下的语义，不要求赋值逐项相同。"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from .contracts import GraphIR, ResultStatus, SolverResult
from .verifier import verify_reachability_witness, verify_solution

TERMINAL_INCOMPARABLE = {
    ResultStatus.TIMEOUT, ResultStatus.UNKNOWN, ResultStatus.ERROR, ResultStatus.UNSUPPORTED,
}


def compare(ir: GraphIR, a: SolverResult, b: SolverResult) -> dict:
    report = {
        "comparable": False,
        "agreement": None,
        "reason": "",
        "status_a": a.status.value,
        "status_b": b.status.value,
        "backend_a": a.backend.get("id"),
        "backend_b": b.backend.get("id"),
        "evidence_levels": [a.verification.get("evidence_level"), b.verification.get("evidence_level")],
    }
    if a.status in TERMINAL_INCOMPARABLE or b.status in TERMINAL_INCOMPARABLE:
        report["reason"] = "存在 TIMEOUT/UNKNOWN/ERROR/UNSUPPORTED，状态口径不可比；不推断 UNSAT"
        return report

    if a.status in (ResultStatus.SAT, ResultStatus.FEASIBLE) and \
       b.status in (ResultStatus.SAT, ResultStatus.FEASIBLE):
        va = verify_solution(ir, a.solution)
        vb = verify_solution(ir, b.solution)
        report["comparable"] = True
        report["agreement"] = va.status == "PASS" and vb.status == "PASS"
        report["reason"] = ("两条路径的解都满足同一问题契约（不要求变量赋值逐项相同）"
                            if report["agreement"] else "至少一个解未通过独立验证")
        report["solutions_may_differ"] = a.solution != b.solution
        return report

    if a.status == b.status == ResultStatus.UNSAT:
        report["comparable"] = True
        report["agreement"] = True
        # 第 50 轮：若两路都带 V4 机检证书，状态一致有独立证明背书；否则
        # 保留原保守口径（是否可信取决于各自 V4 佐证等级），不夸大一致性。
        def _machine_checked(v: dict) -> bool:
            """识别 V4 机检证明：兼容 adapter 原始 dict 与 VerificationReport dict。"""
            level = v.get("evidence_level")
            if isinstance(level, dict):  # VerificationReport.to_dict() 形态
                level = level.get("value")
            return (v.get("status") == "PASS" and level == "V4"
                    and "drat-trim" in str(v.get("method", "")))
        ver_a: dict = a.verification or {}
        ver_b: dict = b.verification or {}
        both_certified = _machine_checked(ver_a) and _machine_checked(ver_b)
        report["both_machine_certified"] = both_certified
        report["reason"] = (
            "两条路径均声明 UNSAT，且各有独立 drat-trim 机检证明背书（V4）"
            if both_certified
            else "两条路径均声明 UNSAT；是否可信取决于各自 V4 佐证等级"
        )
        return report

    report["comparable"] = True
    report["agreement"] = False
    report["reason"] = f"状态分歧: {a.status.value} vs {b.status.value}；需排除 timeout/目标差异后再裁定"
    return report


def compare_all(ir, results: list[SolverResult], compare_fn=None) -> dict:
    """多路径差分（26 章 P1）：两两比较共同规范，不做「速度排名」。

    compare_fn 允许第二问题族注入自己的规范比较器；默认仍为图着色 compare。
    单路径返回 comparable=false / agreement=None，绝不声称「差分验收通过」。
    """
    from itertools import combinations

    cf = compare_fn or compare
    pairwise = []
    for a, b in combinations(results, 2):
        c = cf(ir, a, b)
        c["pair"] = [a.backend.get("id"), b.backend.get("id")]
        pairwise.append(c)
    backends = [r.backend.get("id") for r in results]
    if not pairwise:
        return {"comparable": False, "agreement": None,
                "reason": ("只有一条执行路径：单路径不构成差分验收；"
                           "第二个后端须先通过 G3 安装 spike 与 G5 契约测试"),
                "pairwise": [], "backends": backends,
                "single_path": True}
    # 只要有一条路径处于 TIMEOUT/ERROR/UNSUPPORTED 等状态，整体就不可判定
    incomparable = any(r.status in TERMINAL_INCOMPARABLE for r in results)
    comparable = all(p["comparable"] for p in pairwise) and not incomparable
    agreement = all(p["agreement"] is True for p in pairwise) if comparable else None
    return {
        "comparable": comparable,
        "agreement": agreement,
        "reason": (f"{len(results)} 条执行路径在同一问题契约下两两一致（不要求赋值逐项相同）"
                   if comparable and agreement
                   else "存在不可比或不一致的路径；按 6.4/20 章先排除 timeout、目标差异与状态口径问题"),
        "pairwise": pairwise,
        "backends": backends,
        "single_path": False,
        "incomparable_terminal": incomparable,
    }


def compare_reachability(ir, a: SolverResult, b: SolverResult) -> dict:
    """关系可达性的共同规范：状态一致 + SAT 路径见证各自通过独立验证。"""
    report = {
        "comparable": False, "agreement": None, "reason": "",
        "status_a": a.status.value, "status_b": b.status.value,
        "backend_a": a.backend.get("id"), "backend_b": b.backend.get("id"),
        "evidence_levels": [a.verification.get("evidence_level"), b.verification.get("evidence_level")],
    }
    if a.status in TERMINAL_INCOMPARABLE or b.status in TERMINAL_INCOMPARABLE:
        report["reason"] = "存在 TIMEOUT/UNKNOWN/ERROR/UNSUPPORTED；不推断为不可达"
        return report
    if a.status in (ResultStatus.SAT, ResultStatus.FEASIBLE) and \
       b.status in (ResultStatus.SAT, ResultStatus.FEASIBLE):
        va = verify_reachability_witness(ir, a.solution)
        vb = verify_reachability_witness(ir, b.solution)
        report["comparable"] = True
        report["agreement"] = va.status == "PASS" and vb.status == "PASS"
        report["reason"] = ("两条路径的路径见证都通过独立逐边检查（不要求同一条路径）"
                            if report["agreement"] else "至少一条路径见证未通过独立验证")
        report["witnesses_may_differ"] = a.solution != b.solution
        return report
    if a.status == b.status == ResultStatus.UNSAT:
        report["comparable"] = True
        report["agreement"] = True
        report["reason"] = "两条路径均声明不可达；是否可信取决于各自 V4 独立传递闭包佐证"
        return report
    report["comparable"] = True
    report["agreement"] = False
    report["reason"] = f"状态分歧: {a.status.value} vs {b.status.value}；需人工裁定"
    return report


def minimize_counterexample(ir: GraphIR, predicate: Callable[[GraphIR], bool]) -> tuple[GraphIR, int]:
    """Delta debugging：逐条删除边，保留仍能复现分歧的最小实例。"""
    edges = list(ir.edges)
    rounds = 0
    changed = True
    while changed:
        changed = False
        for e in list(edges):
            trial = [x for x in edges if x != e]
            rounds += 1
            if predicate(replace(ir, edges=tuple(trial))):
                edges = trial
                changed = True
    return replace(ir, edges=tuple(edges)), rounds
