"""Semantic Observatory（18 章）：语义契约、规范化结构摘要、来源映射与
带证据等级的 Semantic Diff Report。区分等价 / 仅表示差异 / 未验证。"""
from __future__ import annotations

import hashlib
import json
from typing import Any

EVIDENCE_LEVELS = ("V1", "V2", "V4", "UNVERIFIED")


def canonical(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def structural_hash(obj: Any) -> str:
    return hashlib.sha256(canonical(obj).encode("utf-8")).hexdigest()


def semantic_contract(family: str, statement: str, *,
                      invariants: list[str] | None = None) -> dict:
    return {"schema": "polyglotlab-semantic-contract/1.0", "family": family,
            "statement": statement, "invariants": list(invariants or []),
            "contract_hash": structural_hash({"family": family, "statement": statement,
                                              "invariants": invariants or []})}


def mapping_record(source_ids: list[str], target_ids: list[str], *,
                   kind: str = "many_to_many", loss: str = "none") -> dict:
    """18.2 第 9 步：记录每个源变量/约束/目标项的多对多映射与语义损失声明。"""
    return {"schema": "polyglotlab-semantic-mapping/1.0", "kind": kind,
            "source_ids": sorted(source_ids), "target_ids": sorted(target_ids),
            "semantic_loss": loss,
            "mapping_hash": structural_hash({"s": source_ids, "t": target_ids,
                                             "k": kind, "l": loss})}


def static_contract_checks(source: dict, target: dict) -> dict:
    """18.2 第 10–11 步：类型、边界、约束计数、目标方向、解集等价（可枚举时）。"""
    checks = {
        "family_match": source.get("family") == target.get("family"),
        "constraint_count_match": source.get("constraint_count") == target.get("constraint_count"),
        "objective_direction_match": source.get("objective") == target.get("objective"),
        "domain_bound_match": source.get("domain_bound") == target.get("domain_bound"),
    }
    if "solution_set" in source and "solution_set" in target:
        a = {canonical(x) for x in source["solution_set"]}
        b = {canonical(x) for x in target["solution_set"]}
        checks["solution_set_equal"] = a == b
        checks["solution_set_size"] = len(a)
    return {"checks": checks,
            "all_pass": all(v for k, v in checks.items() if isinstance(v, bool)),
            "checks_hash": structural_hash(checks)}


def semantic_diff_report(source: dict, target: dict, mappings: list[dict], *,
                         evidence_level: str = "UNVERIFIED") -> dict:
    """18.2 第 12 步：明确区分语义等价 / 仅表示差异 / 未验证，绑定证据等级。"""
    if evidence_level not in EVIDENCE_LEVELS:
        return {"status": "FAIL", "reason": "INVALID_EVIDENCE_LEVEL",
                "allowed": list(EVIDENCE_LEVELS)}
    checks = static_contract_checks(source, target)
    src_hash = structural_hash(source)
    tgt_hash = structural_hash(target)
    if not checks["all_pass"]:
        verdict = "UNVERIFIED"
    elif src_hash == tgt_hash:
        verdict = "IDENTICAL_REPRESENTATION"
    elif evidence_level in ("V1", "V2", "V4") and mappings:
        verdict = "SEMANTIC_EQUIVALENCE_EVIDENCED"
    else:
        verdict = "REPRESENTATION_ONLY"   # 结构检查过了但无等价证据，不冒充等价
    return {"schema": "polyglotlab-semantic-diff/1.0", "status": "PASS",
            "verdict": verdict, "evidence_level": evidence_level,
            "source_hash": src_hash, "target_hash": tgt_hash,
            "checks": checks["checks"], "all_static_checks_pass": checks["all_pass"],
            "mapping_count": len(mappings),
            "mapping_hashes": [m["mapping_hash"] for m in mappings],
            "honest_boundary": [
                "结构摘要相同不等于语义等价；等价结论必须绑定独立验证与证据等级",
                "UNVERIFIED 不得写成 PASS 的等价声明",
                "大规模实例未做解集枚举时不得声称解集等价（18.2）"]}
