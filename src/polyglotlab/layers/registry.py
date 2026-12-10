"""组件状态机（46 章 / 39 章）：PROPOSED / SPIKE / ACCEPTED / INTEGRATED /
DEPRECATED / REJECTED。候选不等于依赖，状态由证据卡与 spike 结果驱动。"""
from __future__ import annotations

STATES = ("PROPOSED", "SPIKE", "ACCEPTED", "INTEGRATED", "DEPRECATED", "REJECTED")
ALLOWED_TRANSITIONS = {
    "PROPOSED": ("SPIKE", "REJECTED"),
    "SPIKE": ("ACCEPTED", "REJECTED", "DEPRECATED"),
    "ACCEPTED": ("INTEGRATED", "DEPRECATED", "REJECTED"),
    "INTEGRATED": ("DEPRECATED",),
    "DEPRECATED": ("PROPOSED",),
    "REJECTED": ("PROPOSED",),
}


class ComponentRegistry:
    def __init__(self) -> None:
        self._items: dict[str, dict] = {}

    def register(self, name: str, *, state: str = "PROPOSED", reason: str = "",
                 evidence: str = "", tier: str = "candidate") -> dict:
        if state not in STATES:
            return {"status": "FAIL", "reason": "INVALID_STATE", "allowed": list(STATES)}
        if name in self._items:
            return {"status": "FAIL", "reason": "DUPLICATE_COMPONENT", "name": name}
        self._items[name] = {"name": name, "state": state, "reason": reason,
                             "evidence": evidence, "tier": tier, "history": [state]}
        return {"status": "PASS", "component": dict(self._items[name])}

    def transition(self, name: str, target: str, *, reason: str = "") -> dict:
        if name not in self._items:
            return {"status": "FAIL", "reason": "UNKNOWN_COMPONENT", "name": name}
        item = self._items[name]
        if target not in ALLOWED_TRANSITIONS.get(item["state"], ()):
            return {"status": "FAIL", "reason": "ILLEGAL_TRANSITION",
                    "from": item["state"], "to": target,
                    "allowed": list(ALLOWED_TRANSITIONS.get(item["state"], ()))}
        item["state"] = target
        item["reason"] = reason or item["reason"]
        item["history"].append(target)
        return {"status": "PASS", "component": dict(item)}

    def manifest(self) -> dict:
        return {"schema": "polyglotlab-component-registry/1.0",
                "allowed_states": list(STATES),
                "counts": {s: sum(1 for x in self._items.values() if x["state"] == s)
                           for s in STATES},
                "components": [dict(v) for v in sorted(self._items.values(),
                                                       key=lambda x: x["name"])]}


def default_registry() -> ComponentRegistry:
    """第 40 轮实测后的真实准入状态：PROPOSED 清零，候选全部有 G0–G3 结论。

    注意 `ACCEPTED` 对三个科学计算领域只代表「独立 Adapter 契约 + 纯 CPU
    参考实现验收通过」，**不代表** FEniCSx / OpenFOAM / LAMMPS 原生栈已接入；
    证据见 backend-references/round40_*.json。
    """
    r = ComponentRegistry()
    # 第 42 轮：此前是 register(state=...) 直接硬写终态，而 round40_completion
    # 却声称「走合法迁移路径，不是硬写」。改为每个组件从 PROPOSED 起步，
    # 按状态机允许的边逐次 transition，history 真实可核对。
    legal_paths = {
        "INTEGRATED": ("SPIKE", "ACCEPTED", "INTEGRATED"),
        "ACCEPTED": ("SPIKE", "ACCEPTED"),
        "REJECTED": ("REJECTED",),
        "SPIKE": ("SPIKE",),
        "DEPRECATED": ("SPIKE", "ACCEPTED", "INTEGRATED", "DEPRECATED"),
    }
    for name, state, tier, evidence in (
        ("native-dfs", "INTEGRATED", "core", "backend-references/z3.yaml + tests"),
        ("z3", "INTEGRATED", "core", "backend-references/z3.yaml G3 PASS"),
        ("ortools", "INTEGRATED", "second_batch", "backend-references/ortools.yaml"),
        ("souffle", "INTEGRATED", "second_batch", "backend-references/souffle.yaml G5"),
        ("clingo", "INTEGRATED", "second_batch", "backend-references/clingo.yaml G3–G5"),
        ("duckdb", "INTEGRATED", "second_batch", "backend-references/duckdb_pyarrow.yaml"),
        ("pyarrow", "INTEGRATED", "second_batch", "backend-references/duckdb_pyarrow.yaml"),
        ("lark", "INTEGRATED", "second_batch",
           ("backend-references/lark.yaml G4-G6：正式文法 / frontend 契约 / "
            "Token Ledger+Explorer / Bundle 内嵌 / G5 JSON-DSL 差分 / G6 lock+SBOM")),
        ("opentui", "INTEGRATED", "second_batch",
         ("backend-references/opentui.yaml G0–G6 PASS on Bun 1.4.0 / JSONL RPC / "
          "pty 真交互；Node26 FFI 负例保留不外推")),
        ("egglog", "REJECTED", "candidate",
           ("43.6 撤回，第 40 轮复核维持：传递依赖链 black+graphviz 及原生 FFI "
            "风险 > 本版收益；等价饱和由平台自研参考 egraph 工作台提供；"
            "见 spikes/round40_egglog_recheck.json")),
        ("cvc5", "ACCEPTED", "candidate",
           "backend-references/round40_cvc5.json G0–G3 PASS（cvc5 1.5.0 TermManager API 实测）"),
        ("PySAT", "ACCEPTED", "candidate",
           "backend-references/round40_pysat.json G0–G3 PASS（最小 UNSAT）"),
        ("MiniZinc", "ACCEPTED", "candidate",
           "backend-references/round40_minizinc.json；仅包装器 import，系统 driver 不可用"),
        ("Atheris", "ACCEPTED", "candidate",
           "backend-references/round40_atheris.json G0–G3 import PASS；III-C 仍用自研 harness"),
        ("OpenTelemetry", "ACCEPTED", "candidate",
           "backend-references/round40_opentelemetry.json G0–G3 tracer 构造 PASS"),
        ("FEniCSx", "ACCEPTED", "candidate",
           "backend-references/round40_fenicsx.json；PyPI 无 dolfinx 包，契约+参考实现验收"),
        ("OpenFOAM", "ACCEPTED", "candidate",
           "backend-references/round40_openfoam.json；系统级软件，契约+参考实现验收"),
        ("LAMMPS", "ACCEPTED", "candidate",
           "backend-references/round40_lammps.json；PyPI 包可装，契约+参考实现验收"),
    ):
        r.register(name, state="PROPOSED", tier=tier, evidence=evidence)
        for step in legal_paths[state]:
            moved = r.transition(name, step, reason=evidence)
            if moved["status"] != "PASS":
                raise RuntimeError(f"非法状态迁移: {name} {step} {moved}")
    return r
