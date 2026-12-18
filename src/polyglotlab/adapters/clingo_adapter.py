"""ASP 后端（4.1 / 4.2）：clingo 5.8.3 稳定模型求解图着色。

按 v1.7 基线三「第二批按验收接入」：G2 Evidence Card + G3 最小 spike +
G4 契约 + G5 与 Native/Z3/OR-Tools 差分通过后才注册。
UNSAT 绝不单独作为结论：由平台侧独立穷举佐证（6.3 / 19.1）。
"""
from __future__ import annotations

import time
import uuid

from .. import capability
from ..contracts import GraphIR, ResultStatus, SolverResult
from .base import BackendAdapter, BudgetExceeded, LoweredModel, RunConfig

ASP_TEMPLATE = """#const k={k}.
color(1..k).
node(0..{n_minus}).
{edge_facts}
{{ assign(V,C) : color(C) }} = 1 :- node(V).
:- edge(U,V), assign(U,C), assign(V,C).
#show assign/2.
"""


class ClingoAdapter(BackendAdapter):
    backend_id = "clingo"
    version = "5.8.3"

    def __init__(self) -> None:
        self._metrics: dict = {}

    def health_check(self) -> tuple[bool, str]:
        try:
            import clingo
        except ImportError as exc:
            return False, f"CLINGO_NOT_INSTALLED: {exc!r}"
        return True, f"clingo {clingo.__version__} (ASP grounder+solver ready)"

    def validate_capability(self, ir: GraphIR) -> tuple[bool, str]:
        return capability.check(self.backend_id, ir)

    def lower(self, ir: GraphIR, config: RunConfig) -> LoweredModel:
        index = {v: i for i, v in enumerate(ir.nodes)}
        edges = sorted({tuple(sorted((index[u], index[v])))
                        for u, v in ir.edges if u in index and v in index})
        facts = "\n".join(f"edge({u},{v})." for u, v in edges)
        program = ASP_TEMPLATE.format(k=ir.num_colors, n_minus=len(ir.nodes) - 1,
                                      edge_facts=facts)
        return LoweredModel(
            backend_id=self.backend_id, ir=ir,
            variables=[f"assign({index[v]},C)" for v in ir.nodes],
            constraints=["{ assign(V,C) : color(C) } = 1 :- node(V).",
                         ":- edge(U,V), assign(U,C), assign(V,C)."],
            metadata={"asp_program": program, "node_index": index,
                      "seed": config.seed, "semantics": "stable-model/choice-rule",
                      "unsat_policy": "requires independent corroboration"})

    def run(self, model: LoweredModel, config: RunConfig) -> SolverResult:
        import clingo

        ir = model.ir
        program = model.metadata["asp_program"]
        index = model.metadata["node_index"]
        reverse = {i: v for v, i in index.items()}
        t0 = time.monotonic()
        ctl = clingo.Control(["--models=1"])
        # clingo 5.8.3 的 Control 不接受 --time-limit 命令行选项（实测 unknown option）；
        # 改用 configuration.solve.time_limit，仍不支持则如实标为平台侧软预算。
        # clingo.Configuration 用动态属性实现，类型存根把 solve 标成
        # str | Configuration | None；先取对象并判空，再赋值。运行时由
        # try/except 兜底「该 build 不支持」，不把预算失败伪装成求解失败。
        try:
            solve_cfg = getattr(ctl.configuration, "solve", None)
            if solve_cfg is None or isinstance(solve_cfg, str):
                raise AttributeError("clingo solve configuration unavailable")
            solve_cfg.time_limit = max(1, int(config.timeout_ms / 1000))
            limit_note = "clingo.configuration.solve.time_limit"
        except (AttributeError, KeyError, TypeError):
            limit_note = "NOT_SUPPORTED_BY_THIS_CLINGO_BUILD (platform-side budget only)"
        try:
            ctl.add("base", [], program)
            ctl.ground([("base", [])])
            with ctl.solve(yield_=True) as handle:
                models = [m.symbols(shown=True) for m in handle]
                # 第 77 轮修复：必须读 SolveResult，不能把「没有模型」直接当 UNSAT。
                # clingo 的 SolveResult.satisfiable 为 True/False/None，None 表示
                # UNKNOWN（被打断 / 资源耗尽 / 未穷举）。旧写法 `if not models:
                # UNSAT` 会把 UNKNOWN 的零模型求解记成 UNSAT——正是本项目
                # 最不能犯的错（不确定绝不写成确定）。取不到 SolveResult 时
                # 同样按 UNKNOWN 处理，不猜。
                getter = getattr(handle, "get", None)
                solve_result = getter() if callable(getter) else None
        except (RuntimeError, ValueError, TypeError) as exc:
            # 第 48 轮修复：旧写法把 RuntimeError/ValueError/TypeError 一律映射成
            # BudgetExceeded（→TIMEOUT），把真实求解错误伪装成预算耗尽。
            # 现只把明确超时（墙钟已过预算或异常明确指向限时中断）映射为
            # TIMEOUT；其余异常原样上抛，由平台容错降级为 ERROR 并保留原始异常。
            elapsed_ms = (time.monotonic() - t0) * 1000.0
            timed_out = (elapsed_ms >= config.timeout_ms
                         or "interrupt" in str(exc).lower()
                         or "time limit" in str(exc).lower())
            if timed_out:
                raise BudgetExceeded(f"clingo solve budget exceeded: {exc!r}") from exc
            raise
        elapsed = (time.monotonic() - t0) * 1000.0
        satisfiable = getattr(solve_result, "satisfiable", None)
        exhausted = bool(getattr(solve_result, "exhausted", False))
        diagnostics: list[dict] = []
        solution = None
        if satisfiable is False:
            # 只有求解器明确报告「不满足且已穷举」才是 UNSAT；未穷举的 False
            # 理论上不出现，但出现时仍按 UNKNOWN 处理（见下）。
            if exhausted:
                status = ResultStatus.UNSAT
            else:
                status = ResultStatus.UNKNOWN
                diagnostics.append({
                    "diagnostic_id": "ASP002", "stage": "solver", "severity": "WARNING",
                    "message": "clingo 报告 unsatisfiable 但未穷举搜索空间；按 UNKNOWN 处理，不写 UNSAT",
                })
        elif satisfiable is True:
            if not models:
                status = ResultStatus.ERROR
                diagnostics.append({
                    "diagnostic_id": "ASP003", "stage": "solver", "severity": "ERROR",
                    "message": "clingo 报告 SAT 却未交出模型；按 ERROR 处理，不写 UNSAT",
                })
            else:
                assignment: dict[str, int] = {}
                for sym in models[0]:
                    if sym.name == "assign" and len(sym.arguments) == 2:
                        node_i = sym.arguments[0].number
                        color = sym.arguments[1].number - 1
                        assignment[reverse[node_i]] = color
                status = (ResultStatus.SAT if len(assignment) == len(ir.nodes)
                          else ResultStatus.ERROR)
                solution = assignment if status is ResultStatus.SAT else None
        else:
            # UNKNOWN：无模型且求解器自述不确定（或拿不到 SolveResult）。
            # 墙钟已过预算则归 TIMEOUT，否则保持 UNKNOWN——两者都不是 UNSAT。
            if elapsed >= config.timeout_ms:
                raise BudgetExceeded(
                    f"clingo 求解超出预算且无确定结论（UNKNOWN, {elapsed:.0f} ms）")
            status = ResultStatus.UNKNOWN
            diagnostics.append({
                "diagnostic_id": "ASP002", "stage": "solver", "severity": "WARNING",
                "message": "clingo 未给出确定结论（UNKNOWN）；零模型不等于 UNSAT",
            })
        if status is ResultStatus.UNSAT:
            diagnostics.append({
                "diagnostic_id": "ASP001", "stage": "solver", "severity": "INFO",
                "message": "ASP 无稳定模型不等于独立 UNSAT 证明；须平台侧佐证"})
        self._metrics = {"solver_wall_time_ms": round(elapsed, 3),
                         "models_found": len(models),
                         "clingo_satisfiable": satisfiable,
                         "clingo_exhausted": exhausted,
                         "ground_program_atoms": len(program.splitlines()),
                         "enforcement": limit_note}
        return SolverResult(
            run_id=f"run-{uuid.uuid4().hex[:12]}",
            problem_id=ir.problem_id, problem_hash=ir.problem_hash,
            backend={"id": self.backend_id, "version": self.version,
                     "adapter_version": "1.0.0"},
            status=status, solution=solution, objective=None,
            metrics=dict(self._metrics),
            verification={"status": "PENDING", "method": "independent-checker"},
            seed=config.seed, parameters=config.to_dict(),
            diagnostics=diagnostics)

    def normalize(self, raw: dict) -> dict:
        return {"status": raw.get("status"), "solution": raw.get("solution")}

    def collect_metrics(self) -> dict:
        return dict(self._metrics)
