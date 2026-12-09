"""Adapter Contract（5.2 / 23.1）：统一生命周期，不统一求解器语义。"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from ..contracts import SolverResult


class BudgetExceeded(Exception):
    """时间/节点预算耗尽：必须映射为 TIMEOUT，绝不可写成 UNSAT。"""


# 第 23 轮：默认预算要覆盖「平台侧进程开销」，不只是求解器本身。
# 实测 Worker（Soufflé）单次端到端 2.0–2.2 s，其中独立 Python Worker 启动、
# import、psutil 采样、进程组 SIGTERM→SIGKILL 收割、tempfile 建删约占 1.7 s，
# souffle -D- 本体仅 ~40 ms；而 virtiofs 上一次小文件抖动可达 325 ms/个
# （20 个小文件写+删实测 6.5 s）。原 5000 ms 只剩 2.8 s 余量，连续 100+ 次
# 调用时偶发越线 → 假 TIMEOUT（状态纪律仍正确，但验收被中断）。
# 提到 15000 ms 只放宽「默认预算数值」，不改任何映射规则：
#   - 所有 TIMEOUT 故障注入用例都显式传 timeout_ms=0 / 400 / 2000，不依赖默认值
#   - Z3 / OR-Tools / DFS 的求解上限随之同步，正常用例仍远快于上限
#   - TIMEOUT 绝不推断为 UNSAT 的规则一字未动
DEFAULT_TIMEOUT_MS = 15000


@dataclass(frozen=True)
class RunConfig:
    seed: int = 20261207
    timeout_ms: int = DEFAULT_TIMEOUT_MS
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
