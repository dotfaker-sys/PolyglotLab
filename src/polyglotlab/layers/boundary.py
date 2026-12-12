"""第 40 轮 · 产品边界守卫（v1.5 / v1.6 / 46 章明确排除项）。

此前「多用户服务 / Slurm / Ray / Dask / K8s 明确排除」只是文档里一句话，
依赖人工记忆。本模块把它变成机器会拒绝的规则：任何试图启用被排除能力的调用都
返回结构化 `OUT_OF_SCOPE`，并有测试与证据固定住清单。

这不是「偷偷实现了服务化」，恰恰相反：它保证这些能力**不会被误当成已完成**，
也不会被悄悄加进默认运行时。
"""
from __future__ import annotations

EXCLUDED_CAPABILITIES: dict[str, dict[str, str]] = {
    "multi-user-service": {"chapter": "46 / v1.5", "reason": "当前产品边界：单用户本地研究原型"},
    "accounts": {"chapter": "46", "reason": "账号体系属服务端能力，不在本版"},
    "tenancy": {"chapter": "46", "reason": "租户隔离属服务端能力，不在本版"},
    "billing": {"chapter": "46", "reason": "计费属服务端能力，不在本版"},
    "remote-submission": {"chapter": "46", "reason": "远程提交属服务端能力，不在本版"},
    "cluster-control-plane": {"chapter": "46", "reason": "集群控制面不在本版"},
    "sla": {"chapter": "46", "reason": "本版不承诺 SLA；L6 结论为 SANDBOX_ONLY"},
    "slurm": {"chapter": "43.5 / 46", "reason": "未来研究对象，不是本版调度器"},
    "ray": {"chapter": "43.5 / 46", "reason": "未来研究对象，不是本版调度器"},
    "dask": {"chapter": "43.5 / 46", "reason": "未来研究对象，不是本版调度器"},
    "kubernetes": {"chapter": "43.5 / 46", "reason": "未来研究对象，不是本版调度器"},
    "distributed-solver": {"chapter": "9.2", "reason": "9.2 暂不承诺分布式求解性能"},
    "universal-compiler": {"chapter": "9.2", "reason": "9.2 暂不承诺通用编译器"},
    "arbitrary-language-translation": {"chapter": "9.2", "reason": "9.2 暂不承诺任意语言互译"},
    "unified-optimality-proof": {"chapter": "9.2", "reason": "9.2 暂不承诺统一最优性证明"},
}


class OutOfScopeError(RuntimeError):
    """试图启用白皮书明确排除的能力。"""


def guard(capability: str) -> dict:
    """返回结构化判定；被排除项一律 OUT_OF_SCOPE，不抛裸异常、不静默放行。"""
    if capability in EXCLUDED_CAPABILITIES:
        meta = EXCLUDED_CAPABILITIES[capability]
        return {"status": "OUT_OF_SCOPE", "capability": capability,
                "chapter": meta["chapter"], "reason": meta["reason"],
                "note": "由 v1.5/v1.6/46 章 / 9.2 明确排除；不得写成已完成或后移待办"}
    return {"status": "UNKNOWN_CAPABILITY", "capability": capability,
            "known_exclusions": sorted(EXCLUDED_CAPABILITIES),
            "note": "不在排除清单 ≠ 已实现；未知能力须先走准入流程，不默认允许"}


def assert_in_scope(capability: str) -> dict:
    """程序化硬拒绝：被排除项直接抛错，防止调用方忽略返回值。"""
    rec = guard(capability)
    if rec["status"] == "OUT_OF_SCOPE":
        raise OutOfScopeError(
            f"{capability} 被 {rec['chapter']} 明确排除：{rec['reason']}")
    return rec


def boundary_manifest() -> dict:
    return {
        "schema": "polyglotlab-product-boundary/1.0",
        "purpose": "把文档中的排除项变成机器可校验的显式拒绝",
        "excluded_count": len(EXCLUDED_CAPABILITIES),
        "exclusions": EXCLUDED_CAPABILITIES,
        "implementation_status": "GUARDED_NOT_IMPLEMENTED",
        "not_claimed": [
            "不声称这些能力已实现或已验收",
            "不把它们列成第三层待办（它们是产品边界，不是欠账）",
            "不把 OUT_OF_SCOPE 静默降级成 PROPOSED",
        ],
    }
