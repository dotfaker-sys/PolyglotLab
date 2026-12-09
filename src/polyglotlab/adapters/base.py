"""Adapter Contract（5.2 / 23.1）：统一生命周期，不统一求解器语义。"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from ..contracts import SolverResult


class BudgetExceeded(Exception):
    """时间/节点预算耗尽：必须映射为 TIMEOUT，绝不可写成 UNSAT。"""


@dataclass(frozen=True)
class RunConfig:
    seed: int = 20261207
    timeout_ms: int = 5000
    max_nodes_explored: int = 500000
    enumerate_solutions: bool = False

    def to_dict(self) -> dict:
        return {"seed": self.seed, "timeout_ms": self.timeout_ms,
                "max_nodes_explored": self.max_nodes_explored,
                "enumerate_solutions": self.enumerate_solutions}


@dataclass
class LoweredModel:
    backend_id: str
    ir: Any
    variables: list[str]
    constraints: list[str]
    metadata: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"backend_id": self.backend_id, "variables": self.variables,
                "constraints": self.constraints, "metadata": self.metadata}


class BackendAdapter(ABC):
    backend_id: str = "abstract"
    version: str = "0"

    @abstractmethod
    def health_check(self) -> tuple[bool, str]: ...

    @abstractmethod
    def validate_capability(self, ir: Any) -> tuple[bool, str]: ...

    @abstractmethod
    def lower(self, ir: Any, config: RunConfig) -> LoweredModel: ...

    @abstractmethod
    def run(self, model: LoweredModel, config: RunConfig) -> SolverResult: ...

    @abstractmethod
    def normalize(self, raw: dict) -> dict: ...

    @abstractmethod
    def collect_metrics(self) -> dict: ...

    def cleanup(self) -> None:
        """进程内适配器无外部资源；外部后端须在此释放工作目录与句柄。"""
        return

    def contract_check(self) -> list[str]:
        """L2 契约自检：生命周期方法齐全。"""
        missing = [m for m in ("health_check", "validate_capability", "lower", "run",
                               "normalize", "collect_metrics", "cleanup")
                   if not callable(getattr(self, m, None))]
        return missing
