"""Domain IR（5.1）：GraphSpec 的最小版本化实现。

不做万能 IR；图、约束、关系、表达式分别建模，本版只有图着色。
"""
from __future__ import annotations

from .contracts import (
    IR_SCHEMA_VERSION,
    REACHABILITY_IR_VERSION,
    REACHABILITY_SEMANTIC_CONTRACT,
    SEMANTIC_CONTRACT,
    GraphIR,
    ProblemSpec,
    ReachabilityIR,
    ReachabilitySpec,
    content_hash,
)


def semantic_contract_hash() -> str:
    return content_hash(SEMANTIC_CONTRACT)


def build_ir(problem: ProblemSpec) -> GraphIR:
    # 无向边规范化：端点排序、去重、整体排序，保证 problem_hash 与 IR hash 稳定。
    norm = sorted({tuple(sorted((u, v))) for u, v in problem.edges})
    return GraphIR(
        domain_name="graph-coloring",
        ir_schema_version=IR_SCHEMA_VERSION,
        problem_id=problem.problem_id,
        problem_hash=problem.source_hash,
        semantic_contract_hash=semantic_contract_hash(),
        nodes=tuple(problem.nodes),
        edges=tuple((p[0], p[1]) for p in norm),
        num_colors=problem.colors,
        mode=problem.mode,
        seed=problem.seed,
        source_provenance={
            "source_path": problem.source_path,
            "source_hash": problem.source_hash,
            "node_field": "nodes",
            "edge_field": "edges",
            "colors_field": "colors",
            "note": "v1.7 first slice: structured JSON; DSL/Token provenance deferred (12 章)",
        },
    )


def reachability_contract_hash() -> str:
    return content_hash(REACHABILITY_SEMANTIC_CONTRACT)


def build_reachability_ir(problem: ReachabilitySpec) -> ReachabilityIR:
    # 有向边去重但保留方向；整体排序，保证 problem_hash / IR hash 稳定。
    norm = tuple(sorted({(u, v) for u, v in problem.edges}))
    return ReachabilityIR(
        domain_name="reachability",
        ir_schema_version=REACHABILITY_IR_VERSION,
        problem_id=problem.problem_id,
        problem_hash=problem.source_hash,
        semantic_contract_hash=reachability_contract_hash(),
        nodes=tuple(problem.nodes),
        edges=norm,
        source=problem.source,
        target=problem.target,
        mode=problem.mode,
        seed=problem.seed,
        source_provenance={
            "source_path": problem.source_path,
            "source_hash": problem.source_hash,
            "node_field": "nodes",
            "edge_field": "edges",
            "query_fields": ["source", "target"],
            "note": "有向图；s=t 视为长度 0 路径可达；DSL/Token provenance 后移 (12 章)",
        },
    )
