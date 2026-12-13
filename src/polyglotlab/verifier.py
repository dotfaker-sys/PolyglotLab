"""Independent Validator（2.1 / 6.3 / 19.1）。

关键纪律：验证器使用 itertools.product 独立穷举，不复用任何 Backend Adapter 的
lowering / 搜索逻辑，避免共享同一错误源。
"""
from __future__ import annotations

import itertools
from collections.abc import Iterable

from .contracts import (
    EvidenceLevel,
    GraphIR,
    ResultStatus,
    SolverResult,
    VerificationReport,
)

MAX_ENUM_ASSIGNMENTS = 200000
MAX_SOLUTIONS = 20000


def _valid(ir: GraphIR, assignment: dict[str, int]) -> tuple[bool, list[str]]:
    errs: list[str] = []
    if set(assignment.keys()) != set(ir.nodes):
        errs.append("赋值未覆盖全部顶点或有额外顶点")
    for v, c in assignment.items():
        if not isinstance(c, int) or isinstance(c, bool) or not (0 <= c < ir.num_colors):
            errs.append(f"顶点 {v} 的颜色 {c} 不在 [0,{ir.num_colors})")
    for u, v in ir.edges:
        if assignment.get(u) is not None and assignment.get(v) is not None \
                and assignment[u] == assignment[v]:
            errs.append(f"边 ({u},{v}) 两端颜色相同: {assignment[u]}")
    return (not errs), errs


def verify_solution(ir: GraphIR, solution: dict | None) -> VerificationReport:
    """V1：解见证验证。只能证明「这个解有效」，不能证明最优或唯一。"""
    if solution is None:
        return VerificationReport("FAIL", "independent-witness-checker", EvidenceLevel.V1,
                                  {"reason": "后端未返回解"},
                                  ["缺少解见证，不能声称 SAT 已验证"])
    ok, errs = _valid(ir, solution)
    return VerificationReport(
        "PASS" if ok else "FAIL", "independent-witness-checker (逐边检查，不复用 lowering)",
        EvidenceLevel.V1, {"errors": errs, "num_colors": ir.num_colors},
        ["V1 不证明没有其他解，也不证明该解最优"],
    )


def _assignments(ir: GraphIR) -> Iterable[dict[str, int]]:
    for combo in itertools.product(range(ir.num_colors), repeat=len(ir.nodes)):
        yield dict(zip(ir.nodes, combo, strict=True))


def enumerate_all_solutions(ir: GraphIR) -> tuple[list[dict], bool]:
    """独立穷举完整解集；返回 (解集, 是否完整穷举)。"""
    if ir.num_colors ** len(ir.nodes) > MAX_ENUM_ASSIGNMENTS:
        return [], False
    sols: list[dict] = []
    for a in _assignments(ir):
        ok, _ = _valid(ir, a)
        if ok:
            sols.append(a)
            if len(sols) >= MAX_SOLUTIONS:
                return sols, False
    return sols, True


def compare_solution_sets(ir: GraphIR) -> VerificationReport:
    """V2：小规模完备对照（本版用于自检与差分测试基线）。"""
    sols, complete = enumerate_all_solutions(ir)
    if not complete:
        return VerificationReport("UNVERIFIED", "independent-exhaustive-enumeration",
                                  EvidenceLevel.V2, {"reason": "超出穷举上限"},
                                  ["不能自动外推到所有规模"])
    return VerificationReport("PASS", "independent-exhaustive-enumeration", EvidenceLevel.V2,
                              {"num_solutions": len(sols)},
                              ["V2 仅在有限小实例上成立"])


def corroborate_unsat(
    ir: GraphIR, *, certificate_runner=None,
) -> VerificationReport:
    """V4：UNSAT corroboration（第 51 轮：机检证书默认、穷举后备）。

    佐证优先级（白皮书 6.3 / 19.1 / 第五十、五十一轮）：
      1. 若注入了 `certificate_runner`，先尝试现场生成 DRAT/LRAT 机检证书并独立验证
         （V4，无规模上限）——这是 UNSAT 的默认佐证方式。
      2. runner 缺失 / 二进制不可用 / 现场机检失败 → 回退小规模独立穷举（V4 后备）。
      3. 穷举也不可用（超上限）→ UNVERIFIED，绝不写成已形式化证明。

    `certificate_runner` 是可选依赖注入：签名 `(ir) -> dict | None`，返回
    cadical_adapter 写入的机检证书摘要（未通过则 None）。verifier 本身仍是纯
    函数——外部二进制只在编排层注入的 runner 内执行，验证器不复用任何被测后端
    的 lowering / 搜索逻辑。直接调用（无 runner）保持原穷举行为，兼容既有测试。
    """
    if certificate_runner is not None:
        try:
            certificate = certificate_runner(ir)
        except Exception:  # noqa: BLE001 - runner 任何异常都当「证书不可用」，回退穷举
            certificate = None
        if isinstance(certificate, dict):
            vr = verify_unsat_certificate(ir, certificate)
            if vr.status == "PASS":
                return vr
    sols, complete = enumerate_all_solutions(ir)
    if not complete:
        return VerificationReport(
            "UNVERIFIED", "independent-exhaustive-enumeration (不可用)", EvidenceLevel.UNVERIFIED,
            {"reason": f"k^|V|={ir.num_colors ** len(ir.nodes)} 超过穷举上限 {MAX_ENUM_ASSIGNMENTS}；"
                       "机检证书默认佐证不可用（runner 缺失/失败）"},
            ["仅有后端 UNSAT 声明，无独立穷举或证明证书；不得写成已形式化证明"],
        )
    if sols:
        return VerificationReport("FAIL", "independent-exhaustive-enumeration", EvidenceLevel.V4,
                                  {"num_solutions": len(sols)},
                                  ["独立穷举发现合法着色，后端 UNSAT 结论可疑"])
    return VerificationReport("PASS", "independent-exhaustive-enumeration", EvidenceLevel.V4,
                              {"num_solutions": 0, "scope": "finite small instance",
                               "corroboration": "exhaustive-fallback (证书默认佐证不可用)"},
                              ["V4 仅对本有限实例成立；本次未导出机检证明证书"])


def verify_unsat_certificate(ir: GraphIR, certificate: dict | None) -> VerificationReport:
    """V4（机检证明）：验证独立检查器出具的 UNSAT 证明报告。

    证书 fabricating 风险纪律（第 49/50 轮）：
      - 只接受「独立检查器 PASS + 反例守卫 rejected」的报告；求解器自证不算。
      - 报告缺字段 / 状态非 PASS / 反例守卫未拒绝 → UNVERIFIED，绝不写成已证明。
      - 不重新执行外部二进制（本函数不碰文件系统）；它验证的是 cadical_adapter
        在受控执行中写入 SolverResult.metrics 的检查器结论摘要。独立性与反例
        守卫由 adapter 的真实子进程执行保证（见 cadical_adapter / 第五十轮文档）。
    """
    if not isinstance(certificate, dict):
        return VerificationReport(
            "UNVERIFIED", "independent-drat-checker (无证书)", EvidenceLevel.UNVERIFIED,
            {"reason": "UNSAT 声明未附机检证书"},
            ["仅有后端声明无独立证明；不得写成已形式化证明"],
        )
    status = certificate.get("status")
    check = certificate.get("independent_check", {}) if isinstance(
        certificate.get("independent_check"), dict) else {}
    guard = certificate.get("tamper_guard", {}) if isinstance(
        certificate.get("tamper_guard"), dict) else {}
    if status != "PASS" or certificate.get("method") != "drat-trim (独立检查器) + tamper-guard":
        return VerificationReport(
            "UNVERIFIED", "independent-drat-checker", EvidenceLevel.UNVERIFIED,
            {"reason": "证书状态/方法字段不满足机检口径", "certificate": certificate},
            ["证书字段不合法；不得冒充机检证明"],
        )
    if check.get("returncode") != 0 or not guard.get("rejected"):
        return VerificationReport(
            "UNVERIFIED", "independent-drat-checker", EvidenceLevel.UNVERIFIED,
            {"reason": "drat-trim 未独立验证通过或反例守卫未拒绝篡改证明",
             "independent_check": check, "tamper_guard": guard},
            ["检查器判别力不足或未独立验证；不得声称 UNSAT 已证明"],
        )
    if certificate.get("evidence_level") != "V4" or certificate.get("certificate") != "DRAT":
        return VerificationReport(
            "UNVERIFIED", "independent-drat-checker", EvidenceLevel.UNVERIFIED,
            {"reason": "证书证据等级/类型字段不符", "certificate": certificate},
            ["证书类型字段不合法；不得冒充 DRAT 机检证明"],
        )
    return VerificationReport(
        "PASS", "independent-drat-checker (drat-trim) + tamper-guard", EvidenceLevel.V4,
        {"method": "DRAT 机检证明（无规模上限）", "core": check.get("core", []),
         "proof_bytes": certificate.get("proof_bytes"),
         "tamper_guard": guard},
        ["V4 机检证明给定 k 下无解；不等于 min_colors 最优性证明（V3 未实现）"],
    )


def _certificate_from_result(result: SolverResult) -> dict | None:
    """从 SolverResult 提取 adapter 写入的机检证书摘要（若有）。"""
    metrics = result.metrics or {}
    v = metrics.get("verification")
    return v if isinstance(v, dict) else None


def verify_result(
    ir: GraphIR, result: SolverResult, *, certificate_runner=None,
) -> VerificationReport:
    """按结果状态分派验证（19.1）。状态不会被压缩成「成功/失败」。

    第 51 轮：UNSAT 分派新增可选 `certificate_runner`（机检证书默认佐证）；
    不传时完全保持第 50 轮行为。编排层（CLI execute）注入现场机检 runner，
    让默认执行路径以机检证书佐证 UNSAT、穷举退为后备。
    """
    if result.status in (ResultStatus.SAT, ResultStatus.FEASIBLE):
        return verify_solution(ir, result.solution)
    if result.status == ResultStatus.UNSAT:
        # 优先：结果自带 V4 机检证书（如 cadical 路径）——直接验证，不重复跑。
        cert = _certificate_from_result(result)
        if isinstance(cert, dict) and cert.get("evidence_level") == "V4":
            vr = verify_unsat_certificate(ir, cert)
            if vr.status == "PASS":
                return vr
            # 证书存在但不合法：诚实返回 UNVERIFIED，不悄悄回退到穷举伪装。
            return vr
        # 否则：默认佐证 = 机检证书（runner）优先，穷举后备。
        return corroborate_unsat(ir, certificate_runner=certificate_runner)
    if result.status == ResultStatus.OPTIMAL:
        return VerificationReport("UNVERIFIED", "optimality-proof-checker (未实现)",
                                  EvidenceLevel.UNVERIFIED, {"reason": "本版不产生 OPTIMAL"},
                                  ["不得将普通 FEASIBLE 状态说成 OPTIMAL"])
    return VerificationReport(
        "NOT_APPLICABLE", "no-witness-to-verify", EvidenceLevel.UNVERIFIED,
        {"status": result.status.value},
        ["TIMEOUT / UNKNOWN / ERROR / UNSUPPORTED 不得推断为 UNSAT，也不得缓存为成功结果"],
    )


# ── 第二个问题族：关系可达性的独立验证器 ─────────────────────────
def independent_reachability_status(ir) -> str:
    """Floyd–Warshall 传递闭包：与 Native BFS 的正向搜索完全独立，不共享 lowering。

    返回 "SAT"（可达）/"UNSAT"（不可达）；s=t 因对角初始化为 True 而可达。
    """
    from .contracts import ReachabilityIR  # 局部导入，避免类型循环
    # 契约守卫不能依赖 assert：python -O 会剥离断言，错误 IR 会变成静默误判
    if not isinstance(ir, ReachabilityIR):
        raise TypeError(f"independent_reachability_status 需要 ReachabilityIR，实际 {type(ir).__name__}")
    idx = {v: i for i, v in enumerate(ir.nodes)}
    n = len(ir.nodes)
    reach = [[False] * n for _ in range(n)]
    for i in range(n):
        reach[i][i] = True                      # 长度 0 路径
    for u, v in ir.edges:
        reach[idx[u]][idx[v]] = True
    for k in range(n):
        rk = reach[k]
        for i in range(n):
            if reach[i][k]:
                ri = reach[i]
                for j in range(n):
                    if rk[j]:
                        ri[j] = True
    return "SAT" if reach[idx[ir.source]][idx[ir.target]] else "UNSAT"


def verify_reachability_witness(ir, solution: dict | None) -> VerificationReport:
    """V1：路径见证检查。只证明「这条路径有效」，不证明最短或唯一。"""
    if not isinstance(solution, dict) or not isinstance(solution.get("path"), list):
        return VerificationReport("FAIL", "independent-path-witness-checker", EvidenceLevel.V1,
                                  {"reason": "后端未返回 {'path': [...]} 见证"},
                                  ["缺少路径见证，不能声称 SAT 已验证"])
    path = solution["path"]
    errs: list[str] = []
    if not path:
        errs.append("路径为空")
    else:
        if path[0] != ir.source:
            errs.append(f"路径起点应为 {ir.source}，实际 {path[0]}")
        if path[-1] != ir.target:
            errs.append(f"路径终点应为 {ir.target}，实际 {path[-1]}")
        if any(not isinstance(v, str) or v not in ir.nodes for v in path):
            errs.append("路径包含不存在的节点")
        edge_set = set(ir.edges)
        for a, b in itertools.pairwise(path):
            if (a, b) not in edge_set:
                errs.append(f"路径含不存在的有向边 ({a},{b})")
    return VerificationReport(
        "PASS" if not errs else "FAIL",
        "independent-path-witness-checker (逐边检查，不复用 BFS lowering)",
        EvidenceLevel.V1,
        {"errors": errs, "path_length": max(0, len(path) - 1)},
        ["V1 不证明该路径最短，也不证明没有其他路径"],
    )


def corroborate_unreachable(ir) -> VerificationReport:
    """V4：不可达佐证。独立传递闭包与正向 BFS 不同实现，避免共享错误源。"""
    status = independent_reachability_status(ir)
    if status == "SAT":
        return VerificationReport("FAIL", "independent-transitive-closure", EvidenceLevel.V4,
                                  {"independent_status": status},
                                  ["独立传递闭包发现可达路径，后端 UNSAT 结论可疑"])
    return VerificationReport("PASS", "independent-transitive-closure (Floyd–Warshall)",
                              EvidenceLevel.V4,
                              {"independent_status": status, "scope": "finite small instance",
                               "num_nodes": len(ir.nodes)},
                              ["V4 仅对本有限实例成立；无导出证明证书"])


def verify_reachability_result(ir, result: SolverResult) -> VerificationReport:
    """按结果状态分派；状态不折叠成「成功/失败」。"""
    if result.status in (ResultStatus.SAT, ResultStatus.FEASIBLE):
        return verify_reachability_witness(ir, result.solution)
    if result.status == ResultStatus.UNSAT:
        return corroborate_unreachable(ir)
    if result.status == ResultStatus.OPTIMAL:
        return VerificationReport("UNVERIFIED", "optimality-proof-checker (未实现)",
                                  EvidenceLevel.UNVERIFIED, {"reason": "本版不产生 OPTIMAL"},
                                  ["最短路径优化不在第二问题族契约内"])
    return VerificationReport(
        "NOT_APPLICABLE", "no-witness-to-verify", EvidenceLevel.UNVERIFIED,
        {"status": result.status.value},
        ["TIMEOUT / UNKNOWN / ERROR / UNSUPPORTED 不得推断为不可达，也不得缓存为成功结果"],
    )
