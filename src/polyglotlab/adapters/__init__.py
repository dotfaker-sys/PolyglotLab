"""Backend Adapters：统一生命周期，各自语义边界（4.3 / 5.2）。"""
from .base import (
    BackendAdapter as BackendAdapter,
)
from .base import (
    BudgetExceeded as BudgetExceeded,
)
from .base import (
    LoweredModel as LoweredModel,
)
from .base import (
    RunConfig as RunConfig,
)
from .cadical_adapter import CadicalAdapter
from .clingo_adapter import ClingoAdapter
from .native_bfs import NativeBFSAdapter
from .native_dfs import NativeDFSAdapter
from .ortools_adapter import ORToolsAdapter
from .souffle_adapter import SouffleAdapter
from .z3_adapter import Z3Adapter

ADAPTERS = {
    "native-dfs": NativeDFSAdapter,
    "z3": Z3Adapter,
    "ortools": ORToolsAdapter,
    "native-bfs": NativeBFSAdapter,
    "souffle": SouffleAdapter,
    "clingo": ClingoAdapter,
    "cadical": CadicalAdapter,
}

# 按问题族分组；只有证据状态通过 G3 的后端才能出现在执行组里
FAMILY_BACKENDS = {
    "graph-coloring": ("native-dfs", "z3", "ortools"),
    "reachability": ("native-bfs", "souffle"),
}

# 第 33 轮：ASP 第四路径单独验收，不并入默认三路径差分（已验收基线不回退）
ASP_BACKENDS = ("native-dfs", "z3", "ortools", "clingo")

# 第 50 轮：DRAT 机检证书路径单独验收，不并入默认三路径差分。
# cadical 提供另外三条路径都没有的 UNSAT 机检证明（V4），由 l3 cert 或
# 显式 --backend cadical 运行；默认三路径保持不变，避免回退已验收基线。
CERT_BACKENDS = ("native-dfs", "z3", "ortools", "cadical")


def get_adapter(backend_id: str) -> BackendAdapter:
    if backend_id not in ADAPTERS:
        raise KeyError(f"backend not registered: {backend_id}")
    return ADAPTERS[backend_id]()  # type: ignore[abstract]  # 注册项均为具体子类
