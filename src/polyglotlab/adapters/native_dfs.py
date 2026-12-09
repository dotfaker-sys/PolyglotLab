"""Native DFS 参考执行器（4.1 / 6.1 / 9 第 2 周）。

透明、确定性、仅依赖标准库。穷举完成且无解才返回 UNSAT；
预算耗尽一律 TIMEOUT，不把 UNKNOWN / TIMEOUT 写成 UNSAT。
"""
from __future__ import annotations

import time
import uuid

from .. import capability
from ..contracts import GraphIR, ResultStatus, SolverResult
from .base import BackendAdapter, BudgetExceeded, LoweredModel, RunConfig


class NativeDFSAdapter(BackendAdapter):
    backend_id = "native-dfs"
    version = "1.0.0"

    def __init__(self):
        self._metrics: dict = {}

    def health_check(self) -> tuple[bool, str]:
        return True, "stdlib-only; no external dependency"

    def validate_capability(self, ir: GraphIR) -> tuple[bool, str]:
        return capability.check(self.backend_id, ir)

    def lower(self, ir: GraphIR, config: RunConfig) -> LoweredModel:
        return LoweredModel(
            backend_id=self.backend_id,
            ir=ir,
            variables=[f"c[{v}]" for v in ir.nodes],
            constraints=[f"0 <= c[v] < {ir.num_colors} for v in V"]
                        + [f"c[{u}] != c[{v}]" for u, v in ir.edges],
            metadata={"strategy": "deterministic backtracking DFS (vertex order = IR node order)",
                      "seed": config.seed, "exhaustive_for_unsat": True},
        )

    def run(self, model: LoweredModel, config: RunConfig) -> SolverResult:
        ir = model.ir
        adj: dict[str, set[str]] = {v: set() for v in ir.nodes}
        for u, v in ir.edges:
            adj[u].add(v)
            adj[v].add(u)
        order = list(ir.nodes)
        assignment: dict[str, int] = {}
        explored = 0
        deadline = time.monotonic() + config.timeout_ms / 1000.0
        t0 = time.monotonic()

        def rec(i: int) -> dict | None:
            nonlocal explored
            if explored >= config.max_nodes_explored or time.monotonic() > deadline:
                raise BudgetExceeded("native-dfs budget exhausted")
            if i == len(order):
                return dict(assignment)
            v = order[i]
            for c in range(ir.num_colors):
                if all(assignment.get(n) != c for n in adj[v]):
                    assignment[v] = c
                    explored += 1
                    found = rec(i + 1)
                    if found is not None:
                        return found
                    del assignment[v]
            return None

        try:
            sol = rec(0)
            elapsed_ms = (time.monotonic() - t0) * 1000.0
            status = ResultStatus.SAT if sol is not None else ResultStatus.UNSAT
        except BudgetExceeded:
            sol = None
            elapsed_ms = (time.monotonic() - t0) * 1000.0
            status = ResultStatus.TIMEOUT

        peak_rss_mb = None
        try:
            import resource
            peak_rss_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 3)
        except Exception:  # noqa: BLE001, S110 - 容错降级：后端/证据不可用时返回明确状态而非崩溃（8.3 证据门禁约定）；有意忽略：探测失败即视为该能力不可用，不改变主流程
            pass
        self._metrics = {
            "solver_wall_time_ms": round(elapsed_ms, 3),
            "nodes_explored": explored,
            "peak_rss_mb": peak_rss_mb,
            "enforcement": "in-process deadline + node cap (soft; no OS-level cgroup)",
        }
        run_id = f"run-{uuid.uuid4().hex[:12]}"
        return SolverResult(
            run_id=run_id,
            problem_id=ir.problem_id,
            problem_hash=ir.problem_hash,
            backend={"id": self.backend_id, "version": self.version, "adapter_version": self.version},
            status=status,
            solution=sol,
            objective=None,
            metrics=dict(self._metrics),
            verification={"status": "PENDING", "method": "independent-checker"},
            seed=config.seed,
            parameters=config.to_dict(),
            diagnostics=[] if status != ResultStatus.TIMEOUT else [
                {"diagnostic_id": "T001", "stage": "solver", "severity": "WARNING",
                 "message": "预算耗尽：TIMEOUT 不等于 UNSAT"}
            ],
        )

    def normalize(self, raw: dict) -> dict:
        return {"status": raw.get("status"), "solution": raw.get("solution")}

    def collect_metrics(self) -> dict:
        return dict(self._metrics)
