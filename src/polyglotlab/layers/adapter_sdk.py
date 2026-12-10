"""Adapter SDK（23 章）：最小参考适配器、契约测试与安全执行边界。"""
from __future__ import annotations

from typing import Any

from ..checksums import is_safe_rel
from ..contracts import ResultStatus

REQUIRED_METHODS = ("health_check", "solve")
ALLOWED_STATUSES = tuple(s.value for s in ResultStatus)
SANDBOX_BOUNDARY = {
    "network": "DENIED",
    "filesystem": "WORKDIR_ONLY",
    "subprocess": "WORKER_RUNNER_ONLY",
    "resource_budget": "MANDATORY",
    "state_folding": "FORBIDDEN",
}


class ReferenceAdapter:
    """最小参考适配器：纯标准库，供 SDK 契约测试与示例使用。"""

    backend_id = "reference-adapter"
    version = "1.0.0"

    def health_check(self) -> tuple[bool, str]:
        return True, "OK"

    def solve(self, problem: dict) -> dict:
        nodes = sorted(problem.get("nodes", []))
        edges = [tuple(sorted(e)) for e in problem.get("edges", [])]
        k = int(problem.get("k", 1))
        if k < 1 or not nodes:
            return {"status": "UNSUPPORTED", "reason": "EMPTY_DOMAIN_OR_NEGATIVE_K"}
        assignment = {n: 0 for n in nodes}
        conflict = any(assignment[u] == assignment[v] for u, v in edges)
        if conflict and k == 1:
            return {"status": "UNSAT", "witness": None, "reason": "K1_CONFLICT"}
        return {"status": "SAT", "witness": assignment,
                "backend": {"id": self.backend_id, "version": self.version}}


def contract_check(adapter: Any) -> dict:
    """23.1 / 11.8：适配器契约测试，逐项显式结果，不抛异常。"""
    missing = [m for m in REQUIRED_METHODS if not callable(getattr(adapter, m, None))]
    if missing:
        return {"status": "FAIL", "reason": "MISSING_METHODS", "missing": missing}
    ok, reason = adapter.health_check()
    if not ok:
        return {"status": "FAIL", "reason": "HEALTH_CHECK_FAILED", "detail": reason}
    sat = adapter.solve({"nodes": ["a"], "edges": [], "k": 1})
    uns = adapter.solve({"nodes": ["a", "b"], "edges": [["a", "b"]], "k": 1})
    bad = adapter.solve({"nodes": [], "edges": [], "k": 0})
    results = {"sat": sat, "unsat": uns, "invalid": bad}
    statuses = {k: v.get("status") for k, v in results.items()}
    valid = all(s in ALLOWED_STATUSES for s in statuses.values())
    no_folding = statuses["invalid"] != "UNSAT" and statuses["unsat"] != "TIMEOUT"
    return {"status": "PASS" if valid and no_folding else "FAIL",
            "statuses": statuses, "allowed_statuses": list(ALLOWED_STATUSES),
            "state_folding_forbidden": no_folding,
            "sandbox_boundary": dict(SANDBOX_BOUNDARY),
            "sdk_version": "adapter-sdk/1.0"}


def path_allowed(rel: str) -> bool:
    """23.2：只接受相对安全路径；绝对路径 / .. / 反斜杠一律拒绝。"""
    return is_safe_rel(rel)
