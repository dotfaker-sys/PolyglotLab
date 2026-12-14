"""第 52 轮：DSJC125.5 图着色颜色数能力曲线（逐级扫描到超时为止）。

命令：PYTHONPATH=src python3 spikes/drat_k_sweep.py
输出：spikes/drat_k_sweep_result.json（真实运行结果，不编造）

问题：CNF 由 one-hot 编码的 k 色图着色，逐级 k=3,4,5,... 求解并机检 UNSAT。
    随 k 增大，证明通常越长、求解通常越慢；遇到首个超时点即停止向上扫描，
    并对该点用更长预算（deep probe）再跑一次，把整条曲线连同超时点一起固化。

纪律：
- 求解/检查都设硬超时；超时一律写 TIMEOUT，绝不推断 UNSAT/SAT。
- 遇到首个求解超时即停止向上扫描——这不是「能力边界」判定，求解器耗时随 k
  起伏，不能推出更高 k 也超时；更高 k 明确标注「未测试」。
- 每个 UNSAT 结论都必须经 drat-trim 独立验证 + 反例守卫（裸空子句被拒）。
- 每一级都从 CNF 文本独立反解编码，核对生成的公式与原图边一一对应
  （encoding_fidelity），使 UNSAT 结论同时有「机检证明 + 原图核对」支撑。
- 耗时只记录供复现核对，不排名、不发布性能结论。
- 不声明 SAT 侧结论：本扫描针对 UNSAT 机检能力；若求解返回 SAT，
  只记录 witness 字节数并由 verifier 层逐边验证，不据此推断色数。
"""
from __future__ import annotations

import datetime
import json
import subprocess
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CADICAL = ROOT / "third_party/cadical/bin/cadical"
DRAT_TRIM = ROOT / "third_party/drat-trim/bin/drat-trim"
INSTANCE = ROOT / "benchmarks/instances/DSJC125.5.col"
OUT = ROOT / "spikes/drat_k_sweep_result.json"
LONGCHECK_OUT = ROOT / "spikes/drat_k10_longcheck_result.json"  # 第 54 轮交叉引用目标

SOLVE_TIMEOUT_S = 120         # 主曲线求解硬超时：超过即 TIMEOUT，不推断
CHECK_TIMEOUT_S = 180         # 主曲线 drat-trim 检查硬超时
DEEP_SOLVE_TIMEOUT_S = 600    # 首个超时点的加长求解预算（deep probe）
DEEP_CHECK_TIMEOUT_S = 300    # deep probe 的 drat-trim 检查预算
K_START = 3                   # 从最小可证 UNSAT 起点开始
K_HARD_CAP = 30               # 防御性上限：正常会在首个超时点提前停止

RC_SAT = 10
RC_UNSAT = 20


def sha256(path: Path) -> str:
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_dimacs_col_with_header(path: Path) -> tuple[int, list[tuple[int, int]], str]:
    """解析 DIMACS .col 实例，返回 (点数, 边表, 头声明放行口径)。

    第 53 轮评审：此前只读点数，`p edge N M` 的 M 从未被核对。实测事实：
    DSJ 系官方文件（BartMassey/instances 镜像原件，哈希已比对）声明的边数是
    e 行数的两倍（DSJC125.5: 7782 = 2×3891；DSJC125.9: 13922 = 2×6961）。
    第 55 轮评审：放行时必须把按哪种口径放行写进结果，否则一个正好丢一半
    e 行的文件也会被静默放行。故守卫规则：声明数 ∈ {e 行数, 2×e 行数} 才放行，
    口径分别记 DECLARED_EQUALS_PARSED / DECLARED_TWICE_PARSED 并随结果落盘；
    其余头尾不一致、自环、越界顶点、重复边一律抛错拒绝进入编码链。
    （"头按有向弧计数"是对 2× 现象的解释，未查证；证据里只写观察到的事实。）
    """
    n = 0
    declared_edges: int | None = None
    edges: list[tuple[int, int]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("c"):
            continue
        parts = line.split()
        if parts[0] == "p":
            n = int(parts[2])
            declared_edges = int(parts[3]) if len(parts) > 3 else None
        elif parts[0] == "e":
            u, v = int(parts[1]), int(parts[2])
            if u == v:
                raise ValueError(f"{path.name}: 第 {len(edges)+1} 条边是自环 e {u} {v}")
            if not (1 <= u <= n and 1 <= v <= n):
                raise ValueError(f"{path.name}: 边 e {u} {v} 越界（p 声明 {n} 点）")
            edges.append((u, v))
    if declared_edges is None:
        admission = "DECLARED_ABSENT"
    elif declared_edges == len(edges):
        admission = "DECLARED_EQUALS_PARSED"
    elif declared_edges == 2 * len(edges):
        admission = "DECLARED_TWICE_PARSED"
    else:
        raise ValueError(
            f"{path.name}: 文件头声明 {declared_edges} 条边但解析得 {len(edges)} 条"
            f"（既非一致也非 2× 观察口径）；实例头尾不一致，拒绝进入编码链")
    if len(set(edges)) != len(edges):
        raise ValueError(f"{path.name}: 存在重复 e 行；实例结构异常，拒绝进入编码链")
    return n, edges, admission


def parse_dimacs_col(path: Path) -> tuple[int, list[tuple[int, int]]]:
    """兼容封装：只取 (点数, 边表)；需要放行口径时用 parse_dimacs_col_with_header。"""
    n, edges, _admission = parse_dimacs_col_with_header(path)
    return n, edges


def encode_cnf(n: int, edges: list[tuple[int, int]], k: int) -> tuple[str, dict]:
    """与 cadical_adapter.cnf_encoding 同构的 one-hot 编码。"""
    def var(v: int, c: int) -> int:
        return (v - 1) * k + c + 1
    clauses: list[list[int]] = []
    for v in range(1, n + 1):
        clauses.append([var(v, c) for c in range(k)])
    for u, v in edges:
        for c in range(k):
            clauses.append([-var(u, c), -var(v, c)])
    text = (f"p cnf {n * k} {len(clauses)}\n"
            + "".join(" ".join(map(str, cl)) + " 0\n" for cl in clauses))
    return text, {"vars": n * k, "clauses": len(clauses),
                  "encoding": "one-hot x[v,c]=(v-1)*k+c+1"}


def verify_encoding_fidelity(cnf_text: str, n: int, edges: list[tuple[int, int]],
                             k: int) -> dict:
    """从 CNF 文本独立反解 one-hot 编码，核对它编码的正是给定原图。

    本函数不调用 encode_cnf，只解析 CNF 文本本身，避免「用编码器自证编码器」。
    one-hot 约定：x[v,c] = (v-1)*k + c + 1，v∈[1,n]，c∈[0,k-1]。
      - 顶点约束：对每个 v 一个 k 元正文字量子句 [x[v,0..k-1]]（至少一个颜色）
      - 边约束：对每条边 (u,v)、每个颜色 c 一个子句 [-x[u,c], -x[v,c]]（不得同色）
    核对内容：变量/子句头数、顶点约束一一对应、边约束反解出的无向边集合与原图
    双向完全一致（无增边、无缺边）、每条边恰好 k 个颜色约束且无异色配对。
    """
    def decode_var(lit: int) -> tuple[int, int]:
        """把变量编号还原为 (顶点 v, 颜色 c)；lit 为带符号变量。"""
        idx = abs(lit) - 1
        return idx // k + 1, idx % k

    clauses: list[list[int]] = []
    header_vars: int | None = None
    header_clauses: int | None = None
    for raw in cnf_text.splitlines():
        line = raw.strip()
        if not line or line.startswith("c"):
            continue
        parts = line.split()
        if parts[0] == "p":
            header_vars = int(parts[2])
            header_clauses = int(parts[3])
            continue
        lits = [int(x) for x in parts if x != "0"]
        clauses.append(lits)

    # 顶点约束：k 个正文字量且解码后同顶点、颜色集恰为 {0..k-1}
    vertex_colors: dict[int, set[int]] = {}
    vertex_clause_count = 0
    # 边约束：恰好 2 个负文字量；按颜色配对解码
    edge_colors: dict[tuple[int, int], set[int]] = {}
    edge_clause_count = 0
    malformed: list[list[int]] = []
    for cl in clauses:
        if len(cl) == k and all(x > 0 for x in cl):
            decoded = [decode_var(x) for x in cl]
            verts = {v for v, _ in decoded}
            cols = {c for _, c in decoded}
            if len(verts) == 1 and cols == set(range(k)):
                v = next(iter(verts))
                vertex_colors.setdefault(v, set()).update(cols)
                vertex_clause_count += 1
            else:
                malformed.append(cl)
        elif len(cl) == 2 and all(x < 0 for x in cl):
            vu, cu = decode_var(cl[0])
            vv, cv = decode_var(cl[1])
            if cu != cv or vu == vv:
                malformed.append(cl)
                continue
            edge = (min(vu, vv), max(vu, vv))
            edge_colors.setdefault(edge, set()).add(cu)
            edge_clause_count += 1
        else:
            malformed.append(cl)

    original = {(min(u, v), max(u, v)) for u, v in edges}
    decoded_edges = set(edge_colors)
    extra = sorted(decoded_edges - original)   # CNF 有、原图无 = 编码凭空加边
    missing = sorted(original - decoded_edges)  # 原图有、CNF 无 = 编码漏边
    vertices_ok = (set(vertex_colors) == set(range(1, n + 1))
                   and all(cols == set(range(k)) for cols in vertex_colors.values()))
    edges_ok = (not extra and not missing
                and all(cols == set(range(k)) for cols in edge_colors.values()))
    header_ok = (header_vars == n * k
                 and header_clauses == n + len(edges) * k)
    verdict = "PASS" if (header_ok and vertices_ok and edges_ok and not malformed) else "FAIL"
    return {
        "verdict": verdict,
        "method": "independent CNF text parse + one-hot inverse decode (no encode_cnf reuse)",
        "k": k, "nodes": n, "original_edges": len(original),
        "header_vars": header_vars, "expected_vars": n * k,
        "header_clauses": header_clauses, "expected_clauses": n + len(edges) * k,
        "vertex_constraint_clauses": vertex_clause_count,
        "edge_constraint_clauses": edge_clause_count,
        "decoded_edges": len(decoded_edges),
        "extra_edges_not_in_graph": extra,
        "missing_edges_from_graph": missing,
        "edges_with_wrong_color_count": sorted(
            e for e, cols in edge_colors.items() if cols != set(range(k))),
        "malformed_clause_count": len(malformed),
        "checks": {"header_ok": header_ok, "vertices_ok": vertices_ok,
                   "edges_ok": edges_ok, "no_malformed": not malformed},
    }


def run(cmd: list[Path | str], cwd: Path, timeout: int) -> dict:
    t0 = time.monotonic()
    argv = [str(x) for x in cmd]
    try:
        p = subprocess.run(argv, cwd=cwd, capture_output=True, text=True,
                           timeout=timeout, check=False)
        return {"argv": argv, "returncode": p.returncode,
                "stdout_tail": p.stdout[-1500:], "stderr_tail": p.stderr[-800:],
                "wall_seconds": round(time.monotonic() - t0, 3),
                "timed_out": False, "timeout_limit_seconds": timeout}
    except subprocess.TimeoutExpired as exc:
        return {"argv": argv, "returncode": "TIMEOUT",
                "stdout_tail": str(exc.stdout or "")[-800:],
                "stderr_tail": str(exc.stderr or "")[-400:],
                "wall_seconds": round(time.monotonic() - t0, 3),
                "timed_out": True, "timeout_limit_seconds": timeout}


def verify_drat(cnf: Path, proof: Path, work: Path) -> dict:
    check = run([DRAT_TRIM, cnf.name, proof.name], work, CHECK_TIMEOUT_S)
    if check["timed_out"]:
        check["verified"] = False
        check["reason"] = "drat-trim 检查超时，不得声称已证明"
        return check
    core = [ln.strip() for ln in check["stdout_tail"].splitlines()
            if "in core" in ln or "verification time" in ln]
    check["core_summary"] = core
    check["verified"] = (check["returncode"] == 0 and "s VERIFIED" in check["stdout_tail"])
    return check


def tamper_guard(cnf: Path, work: Path) -> dict:
    """反例守卫：裸空子句 `0` 必须被 drat-trim 拒绝，证明检查器非橡皮图章。"""
    bad = work / "bare_empty.drat"
    bad.write_text("0\n", encoding="utf-8")
    g = run([DRAT_TRIM, cnf.name, bad.name], work, CHECK_TIMEOUT_S)
    rejected = (not g["timed_out"] and (
        g["returncode"] != 0 or "s NOT VERIFIED" in g["stdout_tail"]))
    return {"mutation": "以裸空子句 0 替换整份证明", "rejected": rejected,
            "returncode": g["returncode"], "timed_out": g["timed_out"],
            "wall_seconds": g["wall_seconds"]}


def sweep() -> dict:
    n, edges, admission = parse_dimacs_col_with_header(INSTANCE)
    inst_sha = sha256(INSTANCE)
    records: list[dict] = []
    reason = "K_HARD_CAP_REACHED"
    with tempfile.TemporaryDirectory(prefix="pl-k-sweep-") as td:
        work = Path(td)
        for k in range(K_START, K_HARD_CAP + 1):
            text, enc = encode_cnf(n, edges, k)
            cnf = work / f"DSJC125.5_k{k}.cnf"
            proof = work / f"DSJC125.5_k{k}.drat"
            witness = work / f"DSJC125.5_k{k}.witness"
            cnf.write_text(text, encoding="utf-8")
            # 第 52 轮评审项：把生成的公式反解回原图，核对边一一对应。
            # 独立于求解结果，每一级都记录（含超时点），使 UNSAT 结论有「证明+原图核对」双支撑。
            fidelity = verify_encoding_fidelity(text, n, edges, k)

            solve = run([CADICAL, "--no-binary", "-w", witness.name,
                         cnf.name, proof.name], work, SOLVE_TIMEOUT_S)
            rec: dict = {
                "k": k, "instance": INSTANCE.name, "instance_sha256": inst_sha,
                "nodes": n, "edges": len(edges), "cnf_vars": enc["vars"],
                "cnf_clauses": enc["clauses"], "encoding": enc["encoding"],
                "cnf_sha256": sha256(cnf),
                "encoding_fidelity": fidelity,
                "solve": solve, "solve_wall_seconds": solve["wall_seconds"],
                "proof_bytes": proof.stat().st_size if proof.exists() else 0,
            }

            if solve["timed_out"]:
                rec["verdict"] = "TIMEOUT"
                rec["note"] = (f"求解超过硬超时 {SOLVE_TIMEOUT_S}s；"
                               "不推断 UNSAT/SAT，检查/反例守卫不适用。"
                               f"这是首个超时点，k≥{k + 1} 未测试；"
                               "求解器耗时随 k 起伏，不得据此断言更高 k 也超时。")
                records.append(rec)
                reason = "FIRST_SOLVE_TIMEOUT"
                break

            if solve["returncode"] == RC_UNSAT:
                check = verify_drat(cnf, proof, work)
                guard = tamper_guard(cnf, work)
                rec["independent_check"] = check
                rec["check_wall_seconds"] = check["wall_seconds"]
                rec["tamper_guard"] = guard
                if check["timed_out"]:
                    rec["verdict"] = "CHECK_TIMEOUT"
                    rec["note"] = "求解完成但 drat-trim 检查超时，不得声称已证明；停止扫描。"
                    records.append(rec)
                    reason = "FIRST_CHECK_TIMEOUT"
                    break
                rec["verdict"] = ("UNSAT_CERTIFIED_TAMPER_OK"
                                  if check["verified"] and guard["rejected"]
                                  else "UNSAT_UNVERIFIED")
            elif solve["returncode"] == RC_SAT:
                rec["verdict"] = "SAT"
                rec["witness_bytes"] = witness.stat().st_size if witness.exists() else 0
                rec["note"] = ("求解返回 SAT；witness 字节数记录，逐边验证由 verifier 负责。"
                               "本扫描针对 UNSAT 机检能力，不据此推断色数。")
            else:
                rec["verdict"] = f"UNEXPECTED_RC_{solve['returncode']}"
                rec["note"] = "非预期退出码；不推断结论，停止扫描。"
                records.append(rec)
                reason = "UNEXPECTED_RC"
                break
            records.append(rec)

    certified = [r["k"] for r in records if r["verdict"] == "UNSAT_CERTIFIED_TAMPER_OK"]
    boundary = next((r["k"] for r in records
                     if r["verdict"] in ("TIMEOUT", "CHECK_TIMEOUT")), None)
    return {
        "schema": "polyglotlab-drat-k-sweep/1.0",
        "round": 52,
        "generated_at_utc": datetime.datetime.now(datetime.UTC).isoformat(),
        "instance": INSTANCE.name,
        "instance_sha256": inst_sha,
        "nodes": n, "edges": len(edges),
        "tools": {"cadical_sha256": sha256(CADICAL),
                  "drat_trim_sha256": sha256(DRAT_TRIM)},
        "instance_header_admission": admission,
        "budget": {"solve_timeout_seconds": SOLVE_TIMEOUT_S,
                   "k_start": K_START, "k_hard_cap": K_HARD_CAP},
        "discipline": {
            "timeout": "硬超时；超时写 TIMEOUT，不推断 UNSAT/SAT；首个超时即停止向上扫描",
            "certificate": "每个 UNSAT 均经 drat-trim 独立验证 + 裸空子句反例守卫；"
                           "每级 encoding_fidelity 从 CNF 文本反解核对与原图边一一对应",
            "performance": "耗时仅记录供复现核对，不排名、不发布性能结论",
            "scope": "仅测 UNSAT 机检能力；首个超时点≠能力边界，更高 k 未测试；"
                     "不声明色数或 SAT 侧结论",
        },
        "stop_reason": reason,
        "last_certified_k": max(certified) if certified else None,
        "first_timeout_k": boundary,
        "higher_k_tested": False,
        "curve": records,
    }


def deep_probe(first_timeout_k: int, n: int, edges: list[tuple[int, int]],
               inst_sha: str) -> dict:
    """对首个超时点用加长预算重跑，量化「120s 超时」到底卡在求解还是检查。

    这不是「能力边界」证明：只说明在该加长预算下的实测结果。
    若求解完成但检查超时，如实记 CHECK_TIMEOUT，绝不声称已证明。
    """
    k = first_timeout_k
    with tempfile.TemporaryDirectory(prefix="pl-k-deep-") as td:
        work = Path(td)
        text, enc = encode_cnf(n, edges, k)
        cnf = work / f"DSJC125.5_k{k}_deep.cnf"
        proof = work / f"DSJC125.5_k{k}_deep.drat"
        witness = work / f"DSJC125.5_k{k}_deep.witness"
        cnf.write_text(text, encoding="utf-8")
        fidelity = verify_encoding_fidelity(text, n, edges, k)
        solve = run([CADICAL, "--no-binary", "-w", witness.name,
                     cnf.name, proof.name], work, DEEP_SOLVE_TIMEOUT_S)
        rec: dict = {
            "k": k, "instance": INSTANCE.name, "instance_sha256": inst_sha,
            "nodes": n, "edges": len(edges), "cnf_vars": enc["vars"],
            "cnf_clauses": enc["clauses"], "cnf_sha256": sha256(cnf),
            "encoding_fidelity": fidelity,
            "solve": solve, "solve_wall_seconds": solve["wall_seconds"],
            "proof_bytes": proof.stat().st_size if proof.exists() else 0,
            "budget": {"solve_timeout_seconds": DEEP_SOLVE_TIMEOUT_S,
                       "check_timeout_seconds": DEEP_CHECK_TIMEOUT_S},
        }
        if solve["timed_out"]:
            rec["verdict"] = "TIMEOUT"
            rec["note"] = f"加长求解预算 {DEEP_SOLVE_TIMEOUT_S}s 仍超时；不推断 UNSAT/SAT。"
        elif solve["returncode"] == RC_UNSAT:
            # 检查预算独立于 sweep 主曲线，用 deep 自己的常量
            check = run([DRAT_TRIM, cnf.name, proof.name], work, DEEP_CHECK_TIMEOUT_S)
            if check["timed_out"]:
                core: list[str] = []
                verified = False
            else:
                core = [ln.strip() for ln in check["stdout_tail"].splitlines()
                        if "in core" in ln or "verification time" in ln]
                verified = (check["returncode"] == 0
                            and "s VERIFIED" in check["stdout_tail"])
            check["core_summary"] = core
            check["verified"] = verified
            rec["independent_check"] = check
            rec["check_wall_seconds"] = check["wall_seconds"]
            if check["timed_out"]:
                rec["verdict"] = "CHECK_TIMEOUT"
                # 评审修订：不做「瓶颈在检查」定性——本例求解也用掉了 600s 预算中的
                # 约 408s，检查真实所需时长未知；只如实陈述两侧耗时与未知。
                rec["note"] = (f"加长预算下求解完成（{solve['wall_seconds']}s / "
                               f"{DEEP_SOLVE_TIMEOUT_S}s）但 drat-trim 检查超过 "
                               f"{DEEP_CHECK_TIMEOUT_S}s；证明大小 {rec['proof_bytes']}B。"
                               "不得声称已证明。求解耗时已接近求解预算，检查真实所需时长"
                               "未知，不据此归因瓶颈。")
            else:
                bad = work / "bare_empty.drat"
                bad.write_text("0\n", encoding="utf-8")
                g = run([DRAT_TRIM, cnf.name, bad.name], work, DEEP_CHECK_TIMEOUT_S)
                guard_rejected = (not g["timed_out"] and (
                    g["returncode"] != 0 or "s NOT VERIFIED" in g["stdout_tail"]))
                rec["tamper_guard"] = {"mutation": "裸空子句 0 替换整份证明",
                                       "rejected": guard_rejected,
                                       "returncode": g["returncode"],
                                       "timed_out": g["timed_out"]}
                rec["verdict"] = ("UNSAT_CERTIFIED_TAMPER_OK"
                                  if verified and guard_rejected else "UNSAT_UNVERIFIED")
        elif solve["returncode"] == RC_SAT:
            rec["verdict"] = "SAT"
            rec["witness_bytes"] = witness.stat().st_size if witness.exists() else 0
            rec["note"] = "加长预算下求解返回 SAT；不据此推断色数。"
        else:
            rec["verdict"] = f"UNEXPECTED_RC_{solve['returncode']}"
        return rec


def merge_deep_probe(fresh: dict, prior: dict | None) -> dict:
    """评审修订：无 --deep 重跑时保留已有 deep_probe，避免普通扫描抹掉最难一段证据。

    沿用条件（全部满足才沿用，否则诚实丢弃）：
      - prior 确实有 deep_probe；
      - 本次与 prior 的 instance_sha256 / tools sha 一致（同一实例、同一工具）；
      - first_timeout_k 一致（探测的是同一个超时点）；
      - prior deep_probe 的 k 与 first_timeout_k 一致。
    沿用时不改 deep_probe 任何字段，只在结果里标注 ``deep_probe_reused_from_prior=True``
    与来源时间戳，绝不谎称是本次重新求解得到。
    """
    fresh["deep_probe_reused_from_prior"] = False
    if "deep_probe" in fresh:
        return fresh
    if not isinstance(prior, dict):
        return fresh
    old = prior.get("deep_probe")
    if not isinstance(old, dict):
        return fresh
    if (prior.get("instance_sha256") != fresh.get("instance_sha256")
            or prior.get("tools") != fresh.get("tools")
            or old.get("k") != fresh.get("first_timeout_k")
            or fresh.get("first_timeout_k") is None):
        return fresh
    fresh["deep_probe"] = old
    fresh["deep_probe_reused_from_prior"] = True
    fresh["deep_probe_prior_generated_at_utc"] = prior.get("generated_at_utc")
    return fresh


def annotate_cross_ref(result: dict) -> dict:
    """第 54 轮：把 k=10 加长检查的证据交叉引用写进扫描结果。

    评审：扫描结果里 10 色是主预算超时、加长检查里是已证明，两份证据不互引，
    只看扫描结果的人会停在旧结论。本函数读加长检查结果文件，在扫描结果里如实
    拷贝其 k/结论/检查耗时（读取时复制，不猜测）；文件缺失时记 NOT_AVAILABLE，
    不虚构。不修改本文件的任何曲线/耗时/结论字段。

    第 55 轮（评审问题 3）：拷贝结论前先核对哈希——实例哈希必须一致，工具哈希
    双方都有时必须一致；任一不一致记 STALE_MISMATCH 且**不拷贝结论**（旧结论
    不能带到换实例/换求解器的新结果上）。旧版加长检查记录没登记工具哈希时，
    如实记 UNAVAILABLE 并限定结论效力，不假装核对过。
    """
    ref: dict = {"longcheck_result": LONGCHECK_OUT.name}
    if not LONGCHECK_OUT.is_file():
        ref.update({"status": "NOT_AVAILABLE",
                    "note": "加长检查结果文件不存在；本文件的超时结论不代表该 k 已被证明或证伪"})
        result["cross_reference"] = ref
        return result
    lc = json.loads(LONGCHECK_OUT.read_text(encoding="utf-8"))
    chk = lc.get("check") or {}
    # ---- 哈希核对（拷贝结论的前置条件）----
    compared: list[str] = []
    stale_reasons: list[str] = []
    if chk.get("instance_sha256") is not None:
        compared.append("instance_sha256")
        if chk["instance_sha256"] != result.get("instance_sha256"):
            stale_reasons.append("instance_sha256 不一致")
    else:
        # 第 56 轮（评审问题 3）：加长检查记录连实例哈希都没登记时，无法确认
        # 它与扫描结果是同一实例。此前这条分支既不比对也不标注就落到 AVAILABLE
        # 照抄结论。现如实标 UNAVAILABLE 并限定效力——与工具哈希缺失同口径，
        # 但不假装核对过；实例哈希缺失比工具哈希缺失更根本，故额外写明不得
        # 据此断言换实例后仍成立。
        ref["instance_hash_comparison"] = (
            "UNAVAILABLE_IN_LONGCHECK_RECORD：加长检查记录未登记实例哈希，"
            "无法确认与扫描结果是同一实例；结论仅按加长检查原文件转录，"
            "效力以该原文件自述为限，不得据此断言换实例后仍成立")
    lc_tools = chk.get("tools") or lc.get("solve", {}).get("tools")
    if lc_tools:
        compared.append("tools")
        if lc_tools != result.get("tools"):
            stale_reasons.append("tools 哈希不一致")
    else:
        ref["tools_comparison"] = ("UNAVAILABLE_IN_LONGCHECK_RECORD：旧版加长检查"
                                   "记录未登记工具哈希；本字段核对不完整，结论效力以"
                                   "实例哈希一致为限（新版脚本已在 solve 阶段登记）")
    if stale_reasons:
        ref.update({"status": "STALE_MISMATCH",
                    "compared_fields": compared,
                    "stale_reasons": stale_reasons,
                    "note": "实例或工具已更换，加长检查结论不拷贝；按第 55 轮评审口径过期即弃"})
        result["cross_reference"] = ref
        return result
    note = ("本文件曲线记录主预算（见 budget 字段）下的逐 k 结论；加长预算对同一"
            "实例同一 k 的结论以上述字段为准，二者口径不同、互不覆盖")
    if "instance_hash_comparison" in ref:
        note += ("；但加长检查记录缺实例哈希，未能核对是否同一实例，"
                 "结论效力以上述 UNAVAILABLE 说明为限")
    ref.update({
        "status": "AVAILABLE",
        "compared_fields": compared,
        "k": chk.get("k"),
        "longcheck_verdict": chk.get("verdict"),
        "longcheck_check_wall_seconds": chk.get("check_wall_seconds"),
        "longcheck_check_timeout_seconds": chk.get("check_timeout_seconds"),
        "longcheck_generated_at_utc": chk.get("generated_at_utc"),
        "note": note,
    })
    result["cross_reference"] = ref
    return result


def main() -> None:
    import sys
    if "--annotate-only" in sys.argv:
        # 只给既有结果文件补交叉引用，不重跑扫描（不改动已记录的耗时/结论）。
        if not OUT.is_file():
            raise SystemExit(f"{OUT} 不存在；--annotate-only 需要已有扫描结果")
        result = json.loads(OUT.read_text(encoding="utf-8"))
        annotate_cross_ref(result)
        OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                       encoding="utf-8")
        print(json.dumps({"annotated": True,
                          "cross_reference": result["cross_reference"]},
                         ensure_ascii=False, indent=2))
        return
    run_deep = "--deep" in sys.argv
    prior: dict | None = None
    if OUT.is_file():
        try:
            prior = json.loads(OUT.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            prior = None
    result = sweep()
    # 加长探测：对首个超时点用 DEEP 预算再跑一次，量化求解/检查各自耗时。
    # --deep 时真实重跑并写入；否则 merge_deep_probe 保留 prior 中的既有证据。
    if run_deep and result["first_timeout_k"] is not None:
        n, edges = parse_dimacs_col(INSTANCE)
        result["deep_probe"] = deep_probe(result["first_timeout_k"], n, edges,
                                          result["instance_sha256"])
        result["deep_probe_reused_from_prior"] = False
    result = merge_deep_probe(result, prior)
    result = annotate_cross_ref(result)
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                   encoding="utf-8")
    print(json.dumps({
        "stop_reason": result["stop_reason"],
        "last_certified_k": result["last_certified_k"],
        "first_timeout_k": result["first_timeout_k"],
        "higher_k_tested": result["higher_k_tested"],
        "deep_probe": ({"k": result["deep_probe"]["k"],
                        "verdict": result["deep_probe"]["verdict"],
                        "solve_s": result["deep_probe"]["solve_wall_seconds"],
                        "proof_bytes": result["deep_probe"]["proof_bytes"],
                        "check_s": result["deep_probe"].get("check_wall_seconds")}
                       if "deep_probe" in result else None),
        "curve": [{"k": r["k"], "verdict": r["verdict"],
                   "solve_s": r["solve_wall_seconds"],
                   "proof_bytes": r["proof_bytes"],
                   "encoding_fidelity": r["encoding_fidelity"]["verdict"],
                   "check_s": r.get("check_wall_seconds")} for r in result["curve"]],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
