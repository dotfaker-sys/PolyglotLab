"""Native BFS：关系可达性问题的参考执行器（第二问题族唯一真实执行路径）。

与独立验证器的 Floyd–Warshall 传递闭包实现不同，避免共享同一错误源（2.1 / 6.3）。
预算耗尽必须映射为 TIMEOUT，绝不写成 UNSAT（BudgetExceeded 纪律）。
"""
from __future__ import annotations

import time
import uuid
from collections import deque
from typing import cast

from .. import capability
from ..contracts import ReachabilityIR, ResultStatus, SolverResult
from .base import BackendAdapter, BudgetExceeded, LoweredModel, RunConfig


class NativeBFSAdapter(BackendAdapter):
    backend_id = "native-bfs"
    version = "1.0.0"

    def __init__(self):
        self._metrics: dict = {}

    def health_check(self) -> tuple[bool, str]:
        return True, "OK: 纯标准库 BFS，无外部依赖"

    def validate_capability(self, ir) -> tuple[bool, str]:
        return capability.check(self.backend_id, ir)

    def lower(self, ir, config: RunConfig) -> LoweredModel:
        return LoweredModel(
            backend_id=self.backend_id, ir=ir,
            variables=[f"reachable({ir.source},{ir.target})"],
            constraints=[f"edge({u},{v})" for u, v in ir.edges] + [
                "BFS forward from source; witness = shortest path in edges",
            ],
            metadata={
                "algorithm": "forward BFS over directed adjacency list",
                "source": ir.source, "target": ir.target,
                "directed": True,
                "note": "lowering 仅用于后端执行；独立验证器使用 Floyd–Warshall，不复用此编码",
            },
        )

    def run(self, model: LoweredModel, config: RunConfig) -> SolverResult:
        ir = cast(ReachabilityIR, model.ir)
        t0 = time.monotonic()
        deadline = t0 + config.timeout_ms / 1000.0
        adj: dict[str, list[str]] = {v: [] for v in ir.nodes}
        for u, v in ir.edges:
            adj[u].append(v)
        for neighbours in adj.values():
            neighbours.sort()

        explored = 0
        prev: dict[str, str | None] = {ir.source: None}
        q = deque([ir.source])
        found = ir.source == ir.target
        diagnostics: list[dict] = []
        budget_exhausted = False

        try:
            while q and not found:
                if time.monotonic() > deadline:
                    raise BudgetExceeded("BFS 超出 max_time_in_seconds 预算")
                if explored >= config.max_nodes_explored:
                    raise BudgetExceeded("BFS 超出 max_nodes_explored 预算")
                cur = q.popleft()
                explored += 1
                for nxt in adj[cur]:
                    if nxt not in prev:
                        prev[nxt] = cur
                        if nxt == ir.target:
                            found = True
                            break
                        q.append(nxt)
        except BudgetExceeded:
            # 第 77 轮修复：旧写法让 BudgetExceeded 直接冒到调用方，与 native-dfs
            # 的处置不对称。预算耗尽必须在适配器内落成 TIMEOUT，绝不写成 UNSAT。
            found = False
            budget_exhausted = True

        solution = None
        if budget_exhausted:
            status = ResultStatus.TIMEOUT
            diagnostics.append({
                "diagnostic_id": "T001", "stage": "solver", "severity": "WARNING",
                "message": "预算耗尽：TIMEOUT 不等于 UNSAT",
            })
        elif found:
            path: list[str] = []
            node: str | None = ir.target
            while node is not None:
                path.append(node)
                node = prev[node]
            path.reverse()
            status = ResultStatus.SAT
            solution = {"path": path}
        else:
            status = ResultStatus.UNSAT
            diagnostics.append({
                "diagnostic_id": "B010", "stage": "solver", "severity": "INFO",
                "message": "正向 BFS 未找到目标；须经独立传递闭包佐证才标注 V4",
            })
        elapsed_ms = (time.monotonic() - t0) * 1000.0

        self._metrics = {
            "solver_wall_time_ms": round(elapsed_ms, 3),
            "nodes_explored": explored,
            "path_length": (len(solution["path"]) - 1) if solution else None,
            "enforcement": "deadline + max_nodes_explored (algorithmic budget)",
            "budget_exhausted": budget_exhausted,
            "algorithm": "forward BFS",
        }
        return SolverResult(
            run_id=f"run-{uuid.uuid4().hex[:12]}",
            problem_id=ir.problem_id, problem_hash=ir.problem_hash,
            backend={"id": self.backend_id, "version": self.version},
            status=status, solution=solution, objective=None, metrics=dict(self._metrics),
            verification={"status": "PENDING", "method": "independent-transitive-closure"},
            seed=config.seed, parameters=config.to_dict(), diagnostics=diagnostics,
        )

    def normalize(self, raw: dict) -> dict:
        return {"status": raw.get("status"), "witness": raw.get("path")}

    def collect_metrics(self) -> dict:
        return dict(self._metrics)
