"""OR-Tools CP-SAT Adapter（v1.7 基线三：第二批按验收接入）。

只允许使用 backend-references/ortools.yaml 中已核验的 API。
核心语义纪律（白皮书 2.2 / 6.3 / 19.1）：
  - CP-SAT 的 OPTIMAL/FEASIBLE 一律映射为项目 SAT，绝不升级为项目 OPTIMAL；
  - INFEASIBLE 映射为 UNSAT，但必须经独立穷举佐证才标注 V4；
  - UNKNOWN 在时间预算耗尽时标记 TIMEOUT，绝不推断为 UNSAT。
"""
from __future__ import annotations

import time
import uuid
from typing import Any

from .. import capability
from ..contracts import GraphIR, ResultStatus, SolverResult
from .base import BackendAdapter, LoweredModel, RunConfig

PINNED_PACKAGE = "9.15.6755"

cp_model: Any = None
try:
    from ortools.sat.python import cp_model  # type: ignore
    _IMPORT_ERROR = None
except Exception as exc:  # 8.3：缺后端显示明确状态，不启动时崩溃  # noqa: BLE001 - 容错降级：后端/证据不可用时返回明确状态而非崩溃（8.3 证据门禁约定）
    cp_model = None
    _IMPORT_ERROR = repr(exc)


class ORToolsAdapter(BackendAdapter):
    backend_id = "ortools"
    version = "1.0.0"

    def __init__(self):
        self._metrics: dict = {}

    def health_check(self) -> tuple[bool, str]:
        if cp_model is None:
            return False, f"BACKEND_NOT_INSTALLED: ortools=={PINNED_PACKAGE} ({_IMPORT_ERROR})"
        try:
            from importlib.metadata import version
            if version("ortools") != PINNED_PACKAGE:
                return False, "VERSION_MISMATCH: 安装包版本与 Evidence Card 不一致；升级须重跑 G2-G6"
        except Exception as exc:  # noqa: BLE001 - 容错降级：后端/证据不可用时返回明确状态而非崩溃（8.3 证据门禁约定）
            return False, f"VERSION_UNVERIFIED: {exc!r}"
        required = [("CpModel", "new_int_var"), ("CpModel", "add"),
                    ("CpSolver", "solve"), ("CpSolver", "value")]
        for cls, meth in required:
            if not hasattr(getattr(cp_model, cls), meth):
                return False, f"API_EVIDENCE_MISSING: {cls}.{meth} 不在锁定版本中"
        return True, f"OK: ortools {PINNED_PACKAGE}, CP-SAT snake_case API 已核验"

    def validate_capability(self, ir: GraphIR) -> tuple[bool, str]:
        ok, reason = capability.check(self.backend_id, ir)
        return (ok, reason) if not ok else self.health_check()

    def lower(self, ir: GraphIR, config: RunConfig) -> LoweredModel:
        variables = [f"c_{i}" for i in range(len(ir.nodes))]
        idx = {v: i for i, v in enumerate(ir.nodes)}
        constraints = [f"domain(c_{i}) = [0, {ir.num_colors - 1}]" for i in range(len(ir.nodes))]
        constraints += [f"c_{idx[u]} != c_{idx[v]}" for u, v in ir.edges]
        return LoweredModel(
            backend_id=self.backend_id, ir=ir, variables=variables, constraints=constraints,
            metadata={
                "encoding": "one IntVar per vertex over [0,k-1]; model.add(x_i != x_j) per edge",
                "node_index": idx, "seed": config.seed,
                "num_search_workers": 1,
                "note": "lowering 仅用于后端执行；独立验证器不复用此编码。逐边相异优于全局 all_different，语义更明确",
            },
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
                diagnostics=[{"diagnostic_id": "B002", "stage": "backend", "severity": "ERROR",
                              "message": reason}],
            )

        t0 = time.monotonic()
        m = cp_model.CpModel()
        x = {v: m.new_int_var(0, ir.num_colors - 1, f"c_{i}")
             for i, v in enumerate(ir.nodes)}
        for u, v in ir.edges:
            m.add(x[u] != x[v])

        s = cp_model.CpSolver()
        # 三个参数均已由 spikes/ortools_params_probe.json 实测存在且可赋值
        s.parameters.max_time_in_seconds = config.timeout_ms / 1000.0
        s.parameters.num_search_workers = 1      # 44.2：避免多运行时各自占满全部线程
        s.parameters.random_seed = config.seed    # 5.2 reproducibility：随机种子纳入执行配置
        raw_status = s.solve(m)
        elapsed_ms = (time.monotonic() - t0) * 1000.0

        status_name = {cp_model.OPTIMAL: "OPTIMAL", cp_model.FEASIBLE: "FEASIBLE",
                       cp_model.INFEASIBLE: "INFEASIBLE", cp_model.UNKNOWN: "UNKNOWN",
                       cp_model.MODEL_INVALID: "MODEL_INVALID"}.get(raw_status, "UNMAPPED")
        wall_time = None
        if hasattr(s, "wall_time"):
            try:
                wall_time = float(s.wall_time)
            except Exception:  # noqa: BLE001 - 容错降级：后端/证据不可用时返回明确状态而非崩溃（8.3 证据门禁约定）
                wall_time = None

        solution = None
        diagnostics: list[dict] = []
        if raw_status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            # ⚠️ 绝不升级为项目 OPTIMAL：无目标模型下 CP-SAT 的 OPTIMAL ≠ 最优性证明
            status = ResultStatus.SAT
            solution = {v: s.value(x[v]) for v in ir.nodes}
            diagnostics.append({
                "diagnostic_id": "S001", "stage": "normalize", "severity": "INFO",
                "message": (f"CP-SAT 返回 {status_name}，映射为项目 SAT；"
                            "该状态仅表示模型求解完成，不构成 min_colors 最优性证明（V3 未实现）"),
            })
        elif raw_status == cp_model.INFEASIBLE:
            status = ResultStatus.UNSAT
            diagnostics.append({
                "diagnostic_id": "S002", "stage": "normalize", "severity": "INFO",
                "message": "CP-SAT INFEASIBLE 映射为 UNSAT；须经独立穷举佐证才标注 V4",
            })
        elif raw_status == cp_model.MODEL_INVALID:
            status = ResultStatus.ERROR
            diagnostics.append({"diagnostic_id": "S003", "stage": "solver", "severity": "ERROR",
                                "message": "MODEL_INVALID：模型未通过 CP-SAT 校验"})
        elif raw_status == cp_model.UNKNOWN:
            limit_s = config.timeout_ms / 1000.0
            hit_limit = wall_time is not None and wall_time >= limit_s
            status = ResultStatus.TIMEOUT if hit_limit else ResultStatus.UNKNOWN
            diagnostics.append({
                "diagnostic_id": "S004", "stage": "solver", "severity": "WARNING",
                "message": (f"UNKNOWN → {status.value}；wall_time={wall_time} / limit={limit_s}；"
                            "绝不推断为 UNSAT"),
            })
        else:
            status = ResultStatus.ERROR
            diagnostics.append({"diagnostic_id": "S005", "stage": "normalize", "severity": "ERROR",
                                "message": f"未映射的 CP-SAT 原始状态: {raw_status}"})

        self._metrics = {
            "solver_wall_time_ms": round(elapsed_ms, 3),
            "cp_sat_reported_wall_time_s": wall_time,
            "cp_sat_raw_status": int(raw_status),
            "cp_sat_status_name": status_name,
            "num_search_workers": 1,
            "random_seed": config.seed,
            "max_time_in_seconds": config.timeout_ms / 1000.0,
            "enforcement": "CP-SAT max_time_in_seconds (solver-level limit); single worker",
            "status_mapping": "CP-SAT OPTIMAL/FEASIBLE -> PolyglotLab SAT (NOT OPTIMAL)",
        }
        return SolverResult(
            run_id=run_id, problem_id=ir.problem_id, problem_hash=ir.problem_hash,
            backend={"id": self.backend_id, "version": PINNED_PACKAGE, "engine": "CP-SAT"},
            status=status, solution=solution, objective=None, metrics=dict(self._metrics),
            verification={"status": "PENDING", "method": "independent-checker"},
            seed=config.seed, parameters=config.to_dict(), diagnostics=diagnostics,
        )

    def normalize(self, raw: dict) -> dict:
        return {"status": raw.get("status"), "solution": raw.get("solution")}

    def collect_metrics(self) -> dict:
        return dict(self._metrics)
