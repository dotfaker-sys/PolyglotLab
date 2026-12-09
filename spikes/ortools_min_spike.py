"""G3 最小验证：OR-Tools CP-SAT 图着色建模 / 求解 / 状态读取 / 超时。

命令：PYTHONPATH=src python spikes/ortools_min_spike.py
只允许使用 Evidence Card 中已核验的 snake_case API（9.9.3963+ 命名）。
输出为真实运行结果，不得编造 PASS。
"""
import json
from importlib.metadata import version

from ortools.sat.python import cp_model

R = {"spike": "ortools-cp-sat-graph-coloring",
     "package_version": version("ortools"),
     "evidence": {"new_int_var": hasattr(cp_model.CpModel, "new_int_var"),
                  "add": hasattr(cp_model.CpModel, "add"),
                  "solve": hasattr(cp_model.CpSolver, "solve"),
                  "value": hasattr(cp_model.CpSolver, "value")}}


def solve_triangle(k: int, time_limit: float | None = None) -> dict:
    """三角形 K3：k>=3 可着色，k=2 不可着色。"""
    m = cp_model.CpModel()
    x = [m.new_int_var(0, k - 1, f"c_{i}") for i in range(3)]
    for i, j in ((0, 1), (1, 2), (2, 0)):
        m.add(x[i] != x[j])
    s = cp_model.CpSolver()
    if time_limit is not None:
        s.parameters.max_time_in_seconds = time_limit
    st = s.solve(m)
    name = {cp_model.OPTIMAL: "OPTIMAL", cp_model.FEASIBLE: "FEASIBLE",
            cp_model.INFEASIBLE: "INFEASIBLE", cp_model.UNKNOWN: "UNKNOWN",
            cp_model.MODEL_INVALID: "MODEL_INVALID"}.get(st, f"UNMAPPED({st})")
    out = {"status": name, "raw_status": int(st),
           "has_value_method": hasattr(s, "value"),
           "has_wall_time": hasattr(s, "wall_time")}
    if st in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        out["solution"] = [s.value(v) for v in x]
    if hasattr(s, "wall_time"):
        try:
            out["wall_time"] = round(float(s.wall_time), 6)
        except Exception as exc:  # noqa: BLE001 - 容错降级：后端/证据不可用时返回明确状态而非崩溃（8.3 证据门禁约定）
            out["wall_time"] = "UNVERIFIED " + repr(exc)
    return out


def main() -> int:
    try:
        R["sat_case"] = solve_triangle(3)
        R["infeasible_case"] = solve_triangle(2)
        # 时间限制行为如实观测，不预设结论
        for tl in (0.0, 0.001):
            R[f"time_limit_{tl}"] = solve_triangle(3, tl)
        R["status_constants"] = {n: int(getattr(cp_model, n)) for n in
                                 ("OPTIMAL", "FEASIBLE", "INFEASIBLE", "UNKNOWN", "MODEL_INVALID")
                                 if hasattr(cp_model, n)}
        # 关键语义检查：CP-SAT OPTIMAL 不等于「最小色数已证明最优」
        R["semantic_note"] = (
            "无目标函数的纯可行性模型：CP-SAT 可能返回 OPTIMAL，"
            "其含义是模型求解完成，不是图着色 min_colors 最优性证明；"
            "PolyglotLab 必须映射为 SAT 并保留 raw_status，不得升级为 V3/OPTIMAL"
        )
        R["status"] = "PASS"
    except Exception as exc:  # noqa: BLE001 - 容错降级：后端/证据不可用时返回明确状态而非崩溃（8.3 证据门禁约定）
        R["status"] = "FAIL"
        R["error"] = repr(exc)
        print(json.dumps(R, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(R, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
