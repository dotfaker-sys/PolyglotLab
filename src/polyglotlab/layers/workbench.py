"""7.2 页面结构的无 TTY 文本工作台（Token Explorer / AST-IR / Backend Matrix /
Run Diff）。这是 CLI 快照，不是 OpenTUI 接入；不冒充交互式 TUI。"""
from __future__ import annotations

from typing import Any

PANELS = ("Token Explorer", "AST-IR", "Backend Matrix", "Run Diff")


def render(problem: dict, *, ir: dict | None = None,
           backends: list[dict] | None = None,
           runs: list[dict] | None = None) -> dict:
    panels: dict[str, Any] = {}
    panels["Token Explorer"] = {
        "mode": "TEXT_SNAPSHOT",
        "tokens": [{"index": i, "text": str(tok), "span": [i, i + 1]}
                   for i, tok in enumerate(problem.get("tokens", []))] or
                  [{"index": 0, "text": "NO_TOKEN_STREAM",
                    "note": "本版采用 JSON 输入，未启用完整 token stream（9.1）"}],
    }
    panels["AST-IR"] = {"mode": "TEXT_SNAPSHOT",
                        "ir_schema_version": (ir or {}).get("ir_schema_version", "UNSET"),
                        "nodes": (ir or {}).get("nodes", []),
                        "note": "完整 Token→AST→IR provenance 属后续前端阶段（9.1）"}
    panels["Backend Matrix"] = {
        "mode": "TEXT_SNAPSHOT",
        "rows": [{"backend": b.get("id", "?"), "evidence": b.get("evidence_status", "?"),
                  "problems": b.get("supported_problem_kinds", [])}
                 for b in (backends or [])],
    }
    panels["Run Diff"] = {
        "mode": "TEXT_SNAPSHOT",
        "runs": [{"run_id": r.get("run_id", "?"), "backend": r.get("backend", "?"),
                  "status": r.get("status", "?")} for r in (runs or [])],
    }
    return {"schema": "polyglotlab-workbench-snapshot/1.0",
            "renderer": "TEXT_WORKBENCH_NOT_OPENTUI",
            "interactive_tty": False, "panels": panels,
            "honest_boundary": [
                # 第 77 轮修复：此条原写「OpenTUI 仍为 G3_SPIKE_PASS_NOT_INTEGRATED」，
                # 是第 34 轮接入前的旧口径，与 backend-references/opentui.yaml
                # （G0–G6 全过、status: INTEGRATED）和 layers/registry.py 直接矛盾。
                # 现按现状陈述：接入已完成，但本模块渲染的是文本快照，不是 TUI。
                ("OpenTUI 已接入（backend-references/opentui.yaml G0–G6，Bun 1.4.0，"
                 "锁版 0.9.17）；Node 26 路径实测 RUNTIME_UNSUPPORTED，负例外推。"
                 "本模块输出的是无 TTY 文本快照，不替代交互验收"),
                "文本快照不等于 TUI 接入，不用于替代交互验收",
                "无 TTY 时普通 CLI 子命令仍可运行（9.1）"]}


def text(snapshot: dict) -> str:
    lines = ["PolyglotLab workbench (text snapshot, NOT OpenTUI)"]
    for name in PANELS:
        lines.append(f"[{name}]")
        for k, v in snapshot["panels"][name].items():
            lines.append(f"  {k}: {v}")
    return "\n".join(lines)
