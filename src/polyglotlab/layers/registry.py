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
    """第 33 轮实测后的真实准入状态，不把候选写成已接入。"""
    r = ComponentRegistry()
    for name, state, tier, evidence in (
        ("native-dfs", "INTEGRATED", "core", "backend-references/z3.yaml + tests"),
        ("z3", "INTEGRATED", "core", "backend-references/z3.yaml G3 PASS"),
        ("ortools", "INTEGRATED", "second_batch", "backend-references/ortools.yaml"),
        ("souffle", "INTEGRATED", "second_batch", "backend-references/souffle.yaml G5"),
        ("clingo", "INTEGRATED", "second_batch", "backend-references/clingo.yaml G3–G5"),
        ("duckdb", "INTEGRATED", "second_batch", "backend-references/duckdb_pyarrow.yaml"),
        ("pyarrow", "INTEGRATED", "second_batch", "backend-references/duckdb_pyarrow.yaml"),
        ("lark", "SPIKE", "second_batch", "backend-references/lark.yaml G3 NOT_INTEGRATED"),
        ("opentui", "INTEGRATED", "second_batch",
         ("backend-references/opentui.yaml G0–G6 PASS on Bun 1.4.0 / JSONL RPC / "
          "pty 真交互；Node26 FFI 负例保留不外推")),
        ("egglog", "REJECTED", "candidate",
         ("43.6 撤回：传递依赖链 black+graphviz 及原生 FFI 风险 > 本版收益；"
          "等价饱和由平台自研参考 egraph 工作台提供")),
        ("cvc5", "PROPOSED", "candidate", "基线三后续候选，未做 spike"),
        ("PySAT", "PROPOSED", "candidate", "基线三后续候选，未做 spike"),
        ("MiniZinc", "PROPOSED", "candidate", "基线三后续候选，未做 spike"),
        ("Atheris", "PROPOSED", "candidate", "基线三后续候选；III-C 用自研 fuzz harness"),
        ("OpenTelemetry", "PROPOSED", "candidate", "基线三后续候选，未做 spike"),
        ("FEniCSx", "PROPOSED", "candidate", "阶段 V 候选，未接入"),
        ("OpenFOAM", "PROPOSED", "candidate", "阶段 V 候选，未接入"),
        ("LAMMPS", "PROPOSED", "candidate", "阶段 V 候选，未接入"),
    ):
        r.register(name, state=state, tier=tier, evidence=evidence)
    return r
