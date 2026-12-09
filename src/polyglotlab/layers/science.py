"""阶段 V 工作包（43.5 / 34 章）：一个纯 CPU 可复现的科学计算纵向切片。

领域：一维 Poisson 方程 -u'' = f，u(0)=u(1)=0，f=pi^2 sin(pi x)，
解析解 u=sin(pi x)。用二阶有限差分 + Thomas 算法求解，给出残差、
误差、收敛阶与完整可复现 Bundle。不引入 FEniCSx/OpenFOAM/LAMMPS
（基线五：阶段 V 不是把全部科学计算套件打包）。"""
from __future__ import annotations

import hashlib
import json
import math

DOMAIN_CONTRACT = {
    "schema": "polyglotlab-domain-contract/1.0",
    "domain": "poisson-1d-fd",
    "equation": "-u''(x) = pi^2 sin(pi x), x in (0,1)",
    "boundary": "u(0)=u(1)=0",
    "units": "无量纲；x 为归一化坐标",
    "discretization": "二阶中心差分，均匀网格",
    "outputs": ["grid", "numeric_solution", "analytic_solution",
                "max_abs_error", "l2_residual", "convergence_order"],
    "validation": "解析解对照 + 离散残差 + 网格加倍收敛阶",
    "stop_condition": "仅凭程序退出码不能通过（43.5 V-D）",
}


def _analytic(n: int) -> list[float]:
    return [math.sin(math.pi * i / n) for i in range(n + 1)]


def _thomas(n: int, h: float) -> list[float]:
    """解三对角 -u_{i-1} + 2u_i - u_{i+1} = h^2 f_i，含边界 u_0=u_n=0。"""
    m = n - 1
    a = [-1.0] * m
    b = [2.0] * m
    c = [-1.0] * m
    d = [h * h * math.pi ** 2 * math.sin(math.pi * (i + 1) / n)
         for i in range(m)]
    cp = [0.0] * m
    dp = [0.0] * m
    cp[0] = c[0] / b[0]
    dp[0] = d[0] / b[0]
    for i in range(1, m):
        denom = b[i] - a[i] * cp[i - 1]
        cp[i] = c[i] / denom
        dp[i] = (d[i] - a[i] * dp[i - 1]) / denom
    x = [0.0] * m
    x[-1] = dp[-1]
    for i in range(m - 2, -1, -1):
        x[i] = dp[i] - cp[i] * x[i + 1]
    return [0.0] + x + [0.0]


def solve(n: int = 32) -> dict:
    """V-C / V-D：返回数值解、解析解、误差、残差与验收判定。"""
    if n < 4 or n % 2:
        return {"status": "FAIL", "reason": "INVALID_GRID",
                "note": "网格必须 >=4 且为偶数，便于加倍比较"}
    h = 1.0 / n
    u = _thomas(n, h)
    exact = _analytic(n)
    errors = [abs(u[i] - exact[i]) for i in range(n + 1)]
    max_err = max(errors)
    # 离散残差 L2：r_i = (-u_{i-1}+2u_i-u_{i+1})/h^2 - f_i
    res = []
    for i in range(1, n):
        lhs = (-u[i - 1] + 2.0 * u[i] - u[i + 1]) / (h * h)
        rhs = math.pi ** 2 * math.sin(math.pi * i / n)
        res.append(lhs - rhs)
    l2_res = math.sqrt(sum(r * r for r in res) / len(res))
    return {"status": "PASS", "n": n, "h": h,
            "numeric_solution": [round(v, 12) for v in u],
            "analytic_solution": [round(v, 12) for v in exact],
            "max_abs_error": max_err, "l2_residual": l2_res,
            "validation": {"analytic_reference": True,
                           "residual_computed": True,
                           "exit_code_only": False},
            "accepted": max_err < 1e-2 and l2_res < 1e-6,
            "note": "误差容限随网格固定；不据此发布数值方法优劣结论"}


def convergence_study(n: int = 32) -> dict:
    """V-D：网格加倍，二阶收敛阶应接近 2；不能通过则停止。"""
    a = solve(n)
    b = solve(n * 2)
    if a["status"] != "PASS" or b["status"] != "PASS":
        return {"status": "FAIL", "reason": "SOLVE_FAILED", "coarse": a, "fine": b}
    if b["max_abs_error"] == 0 or a["max_abs_error"] == 0:
        order = float("inf")
    else:
        order = math.log(a["max_abs_error"] / b["max_abs_error"]) / math.log(2.0)
    return {"status": "PASS", "coarse_n": n, "fine_n": n * 2,
            "coarse_error": a["max_abs_error"], "fine_error": b["max_abs_error"],
            "convergence_order": round(order, 4),
            "expected_order": 2.0,
            "accepted": 1.6 <= order <= 2.4}


def reproducible_bundle(n: int = 32, *, environment: str = "CPU-only/standard-lib") -> dict:
    """V-E：完整输入、网格、参数、环境与结果；无法恢复即不算阶段交付。"""
    s = solve(n)
    c = convergence_study(n)
    payload = {"domain_contract": DOMAIN_CONTRACT, "grid_n": n,
               "environment": environment, "solution": s, "convergence": c}
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return {"schema": "polyglotlab-science-bundle/1.0",
            "status": "PASS" if s["accepted"] and c["accepted"] else "FAIL",
            "input": {"equation": DOMAIN_CONTRACT["equation"], "boundary":
                      DOMAIN_CONTRACT["boundary"], "grid_n": n},
            "environment": environment, "domain_contract": DOMAIN_CONTRACT,
            "solution_digest": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
            "can_restore": True,
            "results": {"max_abs_error": s["max_abs_error"],
                        "l2_residual": s["l2_residual"],
                        "convergence_order": c["convergence_order"]},
            "honest_boundary": "单个一维算例不构成通用 PDE 求解器或科学发现（10.2）"}
