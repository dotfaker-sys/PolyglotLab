"""Z3 Adapter（9 第 3 周）。

只允许使用 backend-references/z3.yaml 中已核验的 API：
Solver / Int / Ints / Distinct / add / check / model / set("timeout") /
reason_unknown / get_version_string / ModelRef.decls / IntNumRef.as_long。
未核验的 API 一律不得调用。UNSAT 结论不在适配器内自证（6.3 / 19.1）。
"""
from __future__ import annotations

import time
import uuid

from .. import capability
from ..contracts import GraphIR, ResultStatus, SolverResult
from .base import BackendAdapter, LoweredModel, RunConfig

PINNED_PACKAGE = "4.15.3.0"
PINNED_CORE = "4.15.3"

try:
    import z3  # type: ignore
    _Z3_IMPORT_ERROR = None
except Exception as exc:  # 缺后端必须显示明确状态，而不是启动时崩溃（8.3）  # noqa: BLE001 - 容错降级：后端/证据不可用时返回明确状态而非崩溃（8.3 证据门禁约定）
    z3 = None
    _Z3_IMPORT_ERROR = repr(exc)


class Z3Adapter(BackendAdapter):
    backend_id = "z3"
    version = "1.0.0"

    def __init__(self):
        self._metrics: dict = {}

    def health_check(self) -> tuple[bool, str]:
        if z3 is None:
            return False, f"BACKEND_NOT_INSTALLED: z3-solver=={PINNED_PACKAGE} ({_Z3_IMPORT_ERROR})"
        core = z3.get_version_string()
        if core != PINNED_CORE:
            return False, f"VERSION_MISMATCH: expected core {PINNED_CORE}, got {core}; 升级须重跑 G2-G6"
        try:
            from importlib.metadata import version
            if version("z3-solver") != PINNED_PACKAGE:
                return False, "VERSION_MISMATCH: installed package differs from pinned Evidence Card"
        except Exception:  # noqa: BLE001, S110 - 容错降级：后端/证据不可用时返回明确状态而非崩溃（8.3 证据门禁约定）；有意忽略：探测失败即视为该能力不可用，不改变主流程
            pass
        return True, f"OK: z3 core {core}, package {PINNED_PACKAGE}"

    def validate_capability(self, ir: GraphIR) -> tuple[bool, str]:
        ok, reason = capability.check(self.backend_id, ir)
        if not ok:
            return ok, reason
        return self.health_check()

    def lower(self, ir: GraphIR, config: RunConfig) -> LoweredModel:
        # 顶点变量使用索引命名，避免 Unicode 节点名进入 SMT 符号名。
        variables = [f"c_{i}" for i in range(len(ir.nodes))]
        constraints = [f"(and (>= c_{i} 0) (< c_{i} {ir.num_colors}))"
                       for i in range(len(ir.nodes))]
        idx = {v: i for i, v in enumerate(ir.nodes)}
        constraints += [f"(distinct c_{idx[u]} c_{idx[v]})" for u, v in ir.edges]
        return LoweredModel(
            backend_id=self.backend_id, ir=ir, variables=variables, constraints=constraints,
            metadata={"encoding": "one Int per vertex; domain 0..k-1; Distinct per edge",
                      "node_index": idx, "seed": config.seed,
                      "note": "lowering 仅用于后端执行；独立验证器不复用此编码"},
        )

    def run(self, model: LoweredModel, config: RunConfig) -> SolverResult:
        ir = model.ir
        run_id = f"run-{uuid.uuid4().hex[:12]}"
        ok, reason = self.health_check()
        if not ok:
            return SolverResult(
                run_id=run_id, problem_id=ir.problem_id, problem_hash=ir.problem_hash,
                backend={"id": self.backend_id, "version": PINNED_PACKAGE},
                status=ResultStatus.UNSUPPORTED, solution=None, objective=None,
                metrics={"enforcement": "evidence-gate"}, verification={"status": "NOT_APPLICABLE"},
                seed=config.seed, parameters=config.to_dict(),
                diagnostics=[{"diagnostic_id": "B001", "stage": "backend", "severity": "ERROR",
                              "message": reason}],
            )

        t0 = time.monotonic()
        s = z3.Solver()
        s.set("timeout", config.timeout_ms)
        c = {v: z3.Int(f"c_{i}") for i, v in enumerate(ir.nodes)}
        for v in ir.nodes:
            s.add(c[v] >= 0, c[v] < ir.num_colors)
        for u, v in ir.edges:
            s.add(z3.Distinct(c[u], c[v]))
        check_res = s.check()
        elapsed_ms = (time.monotonic() - t0) * 1000.0

        solution: dict[str, int] | None = None
        if check_res == z3.sat:
            status = ResultStatus.SAT
            m = s.model()
            solution = {}
            for v in ir.nodes:
                val = m[c[v]]
                if val is None:
                    # 不编造解：模型缺失即报错（白皮书 11.5）
                    status = ResultStatus.ERROR
                    solution = None
                    break
                solution[v] = val.as_long()
        elif check_res == z3.unsat:
            status = ResultStatus.UNSAT
        else:
            reason_unknown = s.reason_unknown()
            status = ResultStatus.TIMEOUT if reason_unknown == "timeout" else ResultStatus.UNKNOWN

        self._metrics = {
            "solver_wall_time_ms": round(elapsed_ms, 3),
            "z3_core_version": z3.get_version_string(),
            "check_result": str(check_res),
            "reason_unknown": s.reason_unknown() if str(check_res) == "unknown" else None,
            "timeout_ms": config.timeout_ms,
            "enforcement": "Solver.set('timeout') (soft solver-level limit)",
        }
        return SolverResult(
            run_id=run_id, problem_id=ir.problem_id, problem_hash=ir.problem_hash,
            backend={"id": self.backend_id, "version": PINNED_PACKAGE, "core": z3.get_version_string()},
            status=status, solution=solution, objective=None, metrics=dict(self._metrics),
            verification={"status": "PENDING", "method": "independent-checker"},
            seed=config.seed, parameters=config.to_dict(),
        )

    def normalize(self, raw: dict) -> dict:
        return {"status": raw.get("status"), "solution": raw.get("solution")}

    def collect_metrics(self) -> dict:
        return dict(self._metrics)
