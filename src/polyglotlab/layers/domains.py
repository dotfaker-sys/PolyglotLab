"""第 40 轮 · 阶段 V 领域 Adapter：FEniCSx / OpenFOAM / LAMMPS 各自独立契约。

基线五写的是「逐个领域建立独立 Adapter + 单位契约 + 验证方案」，不是把三套
科学计算套件打包。本模块把这句话落成可运行、可验收的工程件：每个领域一份
独立契约（方程 / 单位 / 离散 / 输出 / 验证 / 停止条件）+ 一个纯 CPU 参考实现
+ 数值验证。

**限制与边界**：实现是 `REFERENCE_PURE_PYTHON_NOT_NATIVE_STACK`，用于验证
契约与单位口径，**不冒充** dolfinx / OpenFOAM / LAMMPS 原生栈已接入。
原生栈的可取得性由 spikes/round40_candidate_evidence.json 实测记录。
"""
from __future__ import annotations

import hashlib
import json
import math

IMPLEMENTATION_KIND = "REFERENCE_PURE_PYTHON_NOT_NATIVE_STACK"

DOMAIN_CONTRACTS: dict[str, dict] = {
    "FEniCSx": {
        "schema": "polyglotlab-domain-contract/1.0",
        "domain": "poisson-1d-fem",
        "native_stack": "FEniCSx / dolfinx",
        "equation": "-u''(x) = pi^2 sin(pi x), x in (0,1)",
        "boundary": "u(0)=u(1)=0 (Dirichlet)",
        "units": "无量纲；x 为归一化坐标",
        "discretization": "一维线性 Lagrange 有限元，均匀网格，集中载荷（lumped）",
        "outputs": ["grid", "numeric_solution", "analytic_solution",
                    "max_abs_error", "convergence_order"],
        "validation": "解析解 u=sin(pi x) 对照 + 网格加倍 L_inf 误差比 → 收敛阶",
        "stop_condition": "仅凭程序退出码不能通过；须收敛阶在 [1.6, 2.4] 且误差单调下降",
        "reference_impl": IMPLEMENTATION_KIND,
    },
    "OpenFOAM": {
        "schema": "polyglotlab-domain-contract/1.0",
        "domain": "steady-diffusion-1d-fvm",
        "native_stack": "OpenFOAM",
        "equation": "-Gamma phi''(x) = 0, x in (0,1)",
        "boundary": "phi(0)=0, phi(1)=1 (Dirichlet)",
        "units": "Gamma=1（归一化扩散系数）；phi 为无量纲标量",
        "discretization": "有限体积，单元中心变量，面通量 -Gamma*(phi_E-phi_P)/d",
        "outputs": ["cell_centers", "phi", "face_fluxes", "global_balance_residual",
                    "analytic_solution", "max_abs_error"],
        "validation": "解析解 phi=x 对照 + 全局通量守恒残差 + 面通量反对称性",
        "stop_condition": "守恒残差 < 1e-10 且 max_abs_error < 1e-12，否则 FAIL",
        "reference_impl": IMPLEMENTATION_KIND,
    },
    "LAMMPS": {
        "schema": "polyglotlab-domain-contract/1.0",
        "domain": "spring-chain-1d-statics",
        "native_stack": "LAMMPS",
        "equation": "K u = f，K 为 N 质点弹簧链刚度矩阵（两端固定）",
        "boundary": "u_0=0, u_{N-1}=0，中间点受外力 f_i",
        "units": "k=1（归一化弹簧常数）；位移与力为一致单位",
        "discretization": "线性弹簧 + 直接三对角解（静力平衡，非 MD 时间积分）",
        "outputs": ["positions", "displacements", "forces", "residual_force_max",
                    "strain_energy"],
        "validation": "残力 max|K u - f| < 1e-10 + 应变能 0.5*f·u >= 0",
        "stop_condition": "残力或能量任一不达标即 FAIL，不靠退出码",
        "reference_impl": IMPLEMENTATION_KIND,
    },
}


def _tridiagonal(a: float, b: float, c: float, d: list[float]) -> list[float]:
    """Thomas 算法解常系数三对角，返回含 0 边界的全长向量。"""
    m = len(d)
    cp = [0.0] * m
    dp = [0.0] * m
    cp[0] = c / b
    dp[0] = d[0] / b
    for i in range(1, m):
        denom = b - a * cp[i - 1]
        cp[i] = c / denom
        dp[i] = (d[i] - a * dp[i - 1]) / denom
    x = [0.0] * m
    x[-1] = dp[-1]
    for i in range(m - 2, -1, -1):
        x[i] = dp[i] - cp[i] * x[i + 1]
    return [0.0] + x + [0.0]


def _thomas_general(lower: list[float], diag: list[float],
                    upper: list[float], rhs: list[float]) -> list[float]:
    """变系数三对角（FVM 首末行含半单元边界距离，系数不同）。"""
    m = len(rhs)
    cp = [0.0] * m
    dp = [0.0] * m
    cp[0] = upper[0] / diag[0]
    dp[0] = rhs[0] / diag[0]
    for i in range(1, m):
        denom = diag[i] - lower[i] * cp[i - 1]
        cp[i] = upper[i] / denom
        dp[i] = (rhs[i] - lower[i] * dp[i - 1]) / denom
    x = [0.0] * m
    x[-1] = dp[-1]
    for i in range(m - 2, -1, -1):
        x[i] = dp[i] - cp[i] * x[i + 1]
    return x


def _fem_poisson(n: int) -> dict:
    """FEniCSx 域：线性元集中载荷，解析解对照 + 网格加倍收敛阶。"""
    def one(nn: int) -> tuple[list[float], float]:
        h = 1.0 / nn
        d = [h * math.pi ** 2 * math.sin(math.pi * i / nn)
             for i in range(1, nn)]
        u = _tridiagonal(-1.0 / h, 2.0 / h, -1.0 / h, d)
        exact = [math.sin(math.pi * i / nn) for i in range(nn + 1)]
        err = max(abs(a - b) for a, b in zip(u, exact))
        return u, err
    u1, e1 = one(n)
    _, e2 = one(n * 2)
    order = math.log2(e1 / e2) if e2 > 0 and e1 > 0 else 0.0
    return {
        "grid": n, "numeric_solution": u1,
        "analytic_solution": [math.sin(math.pi * i / n) for i in range(n + 1)],
        "max_abs_error": e1, "max_abs_error_half_grid": e2,
        "convergence_order": order,
        "error_decreased": e2 < e1,
        "order_in_band": 1.6 <= order <= 2.4,
    }


def _fvm_diffusion(n: int) -> dict:
    """OpenFOAM 域：有限体积面通量 + 全局守恒残差。

    边界面距单元中心为 h/2（Dirichlet 值给在面心），内部面为 h。
    无源稳态要求 F_left == F_right，且每个单元净通量为 0。
    """
    h = 1.0 / n
    lower = [0.0] + [-1.0] * (n - 1)
    diag = [3.0] + [2.0] * (n - 2) + [3.0]
    upper = [-1.0] * (n - 1) + [0.0]
    rhs = [2.0 * 0.0] + [0.0] * (n - 2) + [2.0 * 1.0]
    phi = _thomas_general(lower, diag, upper, rhs)  # 长度 n，单元中心值
    # 面通量（Gamma=1）：边界面用 h/2，内部面用 h
    faces = [-(phi[0] - 0.0) / (h / 2.0)]
    faces += [-(phi[i + 1] - phi[i]) / h for i in range(n - 1)]
    faces += [-(1.0 - phi[-1]) / (h / 2.0)]
    cell_balance = [faces[i] - faces[i + 1] for i in range(n)]
    local_residual = max(abs(x) for x in cell_balance)
    global_residual = abs(faces[0] - faces[-1])
    analytic = [(i + 0.5) * h for i in range(n)]
    err = max(abs(a - b) for a, b in zip(phi, analytic))
    return {
        "cell_centers": [(i + 0.5) * h for i in range(n)],
        "phi": phi, "face_fluxes": faces,
        "cell_balance": cell_balance,
        "local_balance_residual": local_residual,
        "global_balance_residual": global_residual,
        "analytic_solution": analytic, "max_abs_error": err,
        "boundary_face_distance": h / 2.0, "interior_face_distance": h,
        "conservation_ok": (local_residual < 1e-10
                            and global_residual < 1e-10),
        "analytic_ok": err < 1e-12,
        "face_count_ok": len(faces) == n + 1,
    }


def _spring_chain(n: int) -> dict:
    """LAMMPS 域：弹簧链静力平衡，残力 + 应变能校验。"""
    k = 1.0
    f = [1.0 if i == n // 2 else 0.0 for i in range(1, n)]
    u = _tridiagonal(-k, 2.0 * k, -k, f)
    # 残力 K u - f（内部点）
    residual = []
    for i in range(1, n):
        ku = 2.0 * k * u[i] - k * u[i - 1] - k * u[i + 1]
        residual.append(ku - f[i - 1])
    rmax = max(abs(x) for x in residual)
    energy = 0.5 * sum(a * b for a, b in zip(f, u[1:-1]))
    return {
        "positions": [i / (n - 1) for i in range(n + 1)],
        "displacements": u, "forces": [0.0] + f + [0.0],
        "residual_force_max": rmax, "strain_energy": energy,
        "residual_ok": rmax < 1e-10, "energy_ok": energy >= 0.0,
    }


_SOLVERS = {"FEniCSx": _fem_poisson, "OpenFOAM": _fvm_diffusion,
            "LAMMPS": _spring_chain}


def domain_manifest() -> dict:
    return {"schema": "polyglotlab-domain-manifest/1.0",
            "count": len(DOMAIN_CONTRACTS),
            "implementation_kind": IMPLEMENTATION_KIND,
            "domains": DOMAIN_CONTRACTS,
            "not_claimed": [
                "不声称 dolfinx / OpenFOAM / LAMMPS 原生二进制已安装或可运行",
                "不把纯 Python 参考解冒充 HPC 求解器结果",
                "不发布任何跨领域性能结论",
            ]}


def solve_domain(name: str, n: int = 32) -> dict:
    """按契约跑一个领域，返回验证判定（不靠退出码）。"""
    if name not in DOMAIN_CONTRACTS:
        return {"status": "FAIL", "reason": "UNKNOWN_DOMAIN",
                "allowed": sorted(DOMAIN_CONTRACTS)}
    if n < 8 or n % 2:
        return {"status": "FAIL", "reason": "INVALID_GRID",
                "note": "网格必须 >=8 且为偶数，便于加倍比较"}
    contract = DOMAIN_CONTRACTS[name]
    out = _SOLVERS[name](n)
    if name == "FEniCSx":
        checks = {"error_decreased": out["error_decreased"],
                  "order_in_band": out["order_in_band"]}
    elif name == "OpenFOAM":
        checks = {"conservation_ok": out["conservation_ok"],
                  "analytic_ok": out["analytic_ok"],
                  "face_count_ok": out["face_count_ok"]}
    else:
        checks = {"residual_ok": out["residual_ok"],
                  "energy_ok": out["energy_ok"]}
    passed = all(checks.values())
    body = json.dumps({"name": name, "n": n, "out": out},
                      ensure_ascii=False, sort_keys=True).encode("utf-8")
    return {"status": "PASS" if passed else "FAIL", "domain": name,
            "contract": contract, "grid": n, "checks": checks, "result": out,
            "evidence_sha256": hashlib.sha256(body).hexdigest(),
            "note": "验证依据是契约里的数值判据，不是进程退出码（43.5 V-D）"}


def run_all_domains(n: int = 32) -> dict:
    rows = {name: solve_domain(name, n) for name in DOMAIN_CONTRACTS}
    return {"schema": "polyglotlab-domain-validation/1.0",
            "implementation_kind": IMPLEMENTATION_KIND,
            "count": len(rows), "passed": sum(
                1 for r in rows.values() if r["status"] == "PASS"),
            "all_pass": all(r["status"] == "PASS" for r in rows.values()),
            "records": rows}
