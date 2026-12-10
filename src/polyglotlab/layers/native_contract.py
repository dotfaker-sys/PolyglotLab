"""第 41 轮 · 外部原生栈注入契约。

第 40 轮给了三领域独立契约 + 纯 CPU 参考实现，并实测 FEniCSx PyPI 404、
OpenFOAM 无包、MiniZinc 无 driver。本模块把「缺原生栈」从一句结论变成
**可对接的运行时契约**：外部一旦提供二进制，通过环境变量注入即可被平台
识别；缺失时返回结构化 NOT_AVAILABLE，不写成待办、不静默降级。

不安装、不下载、不冒充原生栈已接入。
"""
from __future__ import annotations

import os
from pathlib import Path

NATIVE_STACKS: dict[str, dict[str, str]] = {
    "FEniCSx": {
        "env": "POLYGLOTLAB_FENICSX_PY",
        "expect": "可 import 的 dolfinx Python 包路径",
        "round40_finding": "PyPI 镜像 /simple/fenics-dolfinx/ 实测 HTTP 404",
    },
    "OpenFOAM": {
        "env": "POLYGLOTLAB_OPENFOAM_BIN",
        "expect": "simpleFoam 等求解器可执行文件",
        "round40_finding": "系统级 CFD 软件，无 PyPI 发行包；command -v 实测 NOT_FOUND",
    },
    "LAMMPS": {
        "env": "POLYGLOTLAB_LAMMPS_BIN",
        "expect": "lmp / lmp_serial 可执行文件",
        "round40_finding": "PyPI 包可装且 import 通过；系统二进制 command -v NOT_FOUND",
    },
    "MiniZincDriver": {
        "env": "POLYGLOTLAB_MINIZINC_DRIVER",
        "expect": "minizinc 系统求解器 driver 可执行文件",
        "round40_finding": "Python 包装器 import 通过，default_driver=None（实测）",
    },
}


def native_status(name: str, *, env: dict[str, str] | None = None) -> dict:
    """查询某个外部原生栈的可用性；注入路径必须真实存在且可执行。"""
    if name not in NATIVE_STACKS:
        return {"status": "UNKNOWN_STACK", "allowed": sorted(NATIVE_STACKS)}
    spec = NATIVE_STACKS[name]
    env = dict(os.environ if env is None else env)
    injected = env.get(spec["env"])
    if not injected:
        return {"status": "NOT_AVAILABLE", "stack": name,
                "env_var": spec["env"], "expect": spec["expect"],
                "round40_finding": spec["round40_finding"],
                "native_stack_integrated": False,
                "note": "实测不可得；不是待办，是外部条件"}
    p = Path(injected)
    if not p.exists():
        return {"status": "INVALID_INJECTED_PATH", "stack": name,
                "path": injected, "native_stack_integrated": False}
    if not os.access(str(p), os.X_OK):
        return {"status": "INJECTED_NOT_EXECUTABLE", "stack": name,
                "path": injected, "native_stack_integrated": False}
    return {"status": "AVAILABLE_INJECTED", "stack": name,
            "path": injected, "native_stack_integrated": False,
            "note": "仅表示外部二进制可被调用；领域契约验收仍须重跑，"
                    "不把路径存在冒充求解器已集成"}


def all_status(*, env: dict[str, str] | None = None) -> dict:
    rows = {k: native_status(k, env=env) for k in NATIVE_STACKS}
    return {"schema": "polyglotlab-native-stack-contract/1.0",
            "count": len(rows), "stacks": rows,
            "available": sum(1 for r in rows.values()
                             if r["status"] == "AVAILABLE_INJECTED"),
            "implementation_status": "INJECTABLE_NOT_BUNDLED",
            "not_claimed": [
                "不把注入路径存在写成原生栈已集成",
                "不下载 / 不安装任何系统级软件",
                "不把 NOT_AVAILABLE 改写成待办",
            ]}
