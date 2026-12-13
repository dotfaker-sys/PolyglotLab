"""第 51 轮扩展验证：DSJC125.5 k=4/5 机检实测 + 小图编码独立核对。

命令：PYTHONPATH=src python3 spikes/drat_extended_validation.py
输出：spikes/drat_extended_validation_result.json（真实运行结果，不编造）

纪律：
- 求解/检查都设硬超时；超时一律写 TIMEOUT，绝不推断为 UNSAT/SAT。
- 证明大小、求解耗时、检查耗时全部来自真实子进程，逐项记录。
- 编码核对：小图上「穷举（verifier 独立实现）」与「证书路径（CaDiCaL+drat-trim）」
  各自独立得出结论，比较是否一致；两者不共享 lowering 逻辑。
- 不发布性能结论：耗时仅记录供复现核对，不做后端排名。
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CADICAL = ROOT / "third_party/cadical/bin/cadical"
DRAT_TRIM = ROOT / "third_party/drat-trim/bin/drat-trim"
INSTANCES = ROOT / "benchmarks/instances"
EXAMPLES = ROOT / "examples"
OUT = ROOT / "spikes/drat_extended_validation_result.json"

SOLVE_TIMEOUT_S = 240          # DSJC125.5 k=4/5 可能较慢；超时如实记 TIMEOUT
CHECK_TIMEOUT_S = 120
SMALL_TIMEOUT_S = 30

RC_SAT = 10
RC_UNSAT = 20


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_dimacs_col(path: Path) -> tuple[int, list[tuple[int, int]]]:
    n = 0
    edges: list[tuple[int, int]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("c"):
            continue
        parts = line.split()
        if parts[0] == "p":
            n = int(parts[2])
        elif parts[0] == "e":
            edges.append((int(parts[1]), int(parts[2])))
    return n, edges


def encode_cnf(n: int, edges: list[tuple[int, int]], k: int) -> tuple[str, dict]:
    """与 cadical_adapter.cnf_encoding 同构的 one-hot 编码（独立复核用）。"""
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


def run(cmd: list[str], cwd: Path, timeout: int) -> dict:
    t0 = time.monotonic()
    try:
        p = subprocess.run([str(x) for x in cmd], cwd=cwd, capture_output=True,
                           text=True, timeout=timeout, check=False)
        return {"argv": [str(x) for x in cmd], "returncode": p.returncode,
                "stdout_tail": p.stdout[-2000:], "stderr_tail": p.stderr[-1000:],
                "wall_seconds": round(time.monotonic() - t0, 3),
                "timed_out": False}
    except subprocess.TimeoutExpired as exc:
        return {"argv": [str(x) for x in cmd], "returncode": "TIMEOUT",
                "stdout_tail": str(exc.stdout or "")[-1000:],
                "stderr_tail": str(exc.stderr or "")[-500:],
                "wall_seconds": round(time.monotonic() - t0, 3),
                "timed_out": True,
                "timeout_limit_seconds": timeout}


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
    """反例守卫：裸空子句 `0` 必须被 drat-trim 拒绝。"""
    bad = work / "bare_empty.drat"
    bad.write_text("0\n", encoding="utf-8")
    g = run([DRAT_TRIM, cnf.name, bad.name], work, CHECK_TIMEOUT_S)
    rejected = (not g["timed_out"] and (
        g["returncode"] != 0 or "s NOT VERIFIED" in g["stdout_tail"]))
    return {"mutation": "以裸空子句 0 替换整份证明", "rejected": rejected,
            "returncode": g["returncode"], "timed_out": g["timed_out"]}


# ---------- 任务 1：DSJC125.5 k=4/5 ----------
def run_scaling() -> list[dict]:
    n, edges = parse_dimacs_col(INSTANCES / "DSJC125.5.col")
    records: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="pl-scaling-") as td:
        work = Path(td)
        for k in (4, 5):
            text, enc = encode_cnf(n, edges, k)
            cnf = work / f"DSJC125.5_k{k}.cnf"
            proof = work / f"DSJC125.5_k{k}.drat"
            witness = work / f"DSJC125.5_k{k}.witness"
            cnf.write_text(text, encoding="utf-8")
            solve = run([CADICAL, "--no-binary", "-w", witness.name,
                         cnf.name, proof.name], work, SOLVE_TIMEOUT_S)
            rec: dict = {
                "instance": "DSJC125.5.col", "instance_sha256": sha256(INSTANCES / "DSJC125.5.col"),
                "nodes": n, "edges": len(edges), "k": k, "encoding": enc,
                "cnf_sha256": sha256(cnf), "solve": solve,
                "proof_bytes": proof.stat().st_size if proof.exists() else 0,
                "solve_wall_seconds": solve["wall_seconds"],
            }
            if solve["timed_out"]:
                rec["verdict"] = "TIMEOUT"
                rec["note"] = "求解超过硬超时；不推断 UNSAT/SAT，证明大小/检查耗时不适用"
            elif solve["returncode"] == RC_UNSAT:
                check = verify_drat(cnf, proof, work)
                guard = tamper_guard(cnf, work)
                rec["independent_check"] = check
                rec["check_wall_seconds"] = check["wall_seconds"]
                rec["tamper_guard"] = guard
                rec["verdict"] = ("UNSAT_CERTIFIED_TAMPER_OK"
                                  if check["verified"] and guard["rejected"]
                                  else "UNSAT_UNVERIFIED")
            elif solve["returncode"] == RC_SAT:
                rec["verdict"] = "SAT"
                rec["note"] = "k 增大后出现 SAT；witness 大小记录，逐边验证由 verifier 负责"
                rec["witness_bytes"] = witness.stat().st_size if witness.exists() else 0
            else:
                rec["verdict"] = f"UNEXPECTED_RC_{solve['returncode']}"
            records.append(rec)
    return records


# ---------- 任务 2：小图编码独立核对 ----------
def load_small_graph(name: str) -> tuple[tuple[str, ...], tuple[tuple[str, str], ...]]:
    data = json.loads((EXAMPLES / name).read_text(encoding="utf-8"))
    nodes = tuple(data["nodes"])
    edges_in = data.get("edges", [])
    edges: list[tuple[str, str]] = []
    for e in edges_in:
        if isinstance(e, dict):
            edges.append((e["u"], e["v"]))
        else:
            edges.append((e[0], e[1]))
    return nodes, tuple(edges)


def run_crosscheck() -> list[dict]:
    from polyglotlab.contracts import GraphIR
    from polyglotlab.verifier import enumerate_all_solutions, verify_solution

    # (算例, k, 说明) —— 仅为可穷举小图；穷举与证书路径各自独立
    cases: list[tuple[str, int, str]] = [
        ("triangle-k2-unsat.json", 2, "三角形 2 色：穷举应 UNSAT，证书路径应 UNSAT+DRAT"),
        ("map-coloring-001.json", 3, "三角形 3 色：穷举应 SAT，证书路径应 SAT+witness"),
        ("path4.json", 2, "4 点路径 2 色：穷举与证书路径均 SAT"),
        ("isolated.json", 2, "孤立少边图：穷举与证书路径均 SAT"),
    ]
    records: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="pl-crosscheck-") as td:
        work = Path(td)
        for name, k, note in cases:
            nodes, edges = load_small_graph(name)
            ir = GraphIR(
                domain_name="graph-coloring", ir_schema_version="1",
                problem_id=f"crosscheck-{Path(name).stem}-k{k}",
                problem_hash=sha256(EXAMPLES / name), semantic_contract_hash="round51",
                nodes=nodes, edges=edges, num_colors=k, mode="decision", seed=0,
                source_provenance={"file": name},
            )
            # 路径 A：verifier 独立穷举（ground truth）
            sols, complete = enumerate_all_solutions(ir)
            exhaustive = ("SAT" if sols else "UNSAT") if complete else "UNVERIFIED"
            # 路径 B：CaDiCaL + drat-trim 证书路径
            idx = {v: i + 1 for i, v in enumerate(nodes)}
            edges_idx = [(idx[u], idx[v]) for u, v in edges]
            text, _ = encode_cnf(len(nodes), edges_idx, k)
            cnf = work / f"{Path(name).stem}_k{k}.cnf"
            proof = work / f"{Path(name).stem}_k{k}.drat"
            witness = work / f"{Path(name).stem}_k{k}.witness"
            cnf.write_text(text, encoding="utf-8")
            solve = run([CADICAL, "--no-binary", "-w", witness.name,
                         cnf.name, proof.name], work, SMALL_TIMEOUT_S)
            cert_path = "UNKNOWN"
            cert_detail: dict = {}
            if solve["timed_out"]:
                cert_path = "TIMEOUT"
            elif solve["returncode"] == RC_SAT:
                v_ok = verify_solution(ir, _parse_small_witness(witness, nodes, k))
                cert_path = "SAT" if v_ok.status == "PASS" else "SAT_VERIFY_FAIL"
                cert_detail = {"witness_check": v_ok.status}
            elif solve["returncode"] == RC_UNSAT:
                check = verify_drat(cnf, proof, work)
                guard = tamper_guard(cnf, work)
                cert_path = ("UNSAT" if check["verified"] and guard["rejected"]
                             else "UNSAT_UNVERIFIED")
                cert_detail = {"drat_verified": check["verified"],
                               "tamper_rejected": guard["rejected"],
                               "check_wall_seconds": check["wall_seconds"]}
            else:
                cert_path = f"UNEXPECTED_RC_{solve['returncode']}"
            agreement = (exhaustive == cert_path)
            records.append({
                "instance": name, "k": k, "note": note,
                "nodes": len(nodes), "edges": len(edges),
                "search_space_k_pow_v": k ** len(nodes),
                "exhaustion_complete": complete,
                "exhaustive_verdict": exhaustive,
                "exhaustive_num_solutions": len(sols) if complete else None,
                "certificate_path_verdict": cert_path,
                "certificate_detail": cert_detail,
                "solve_wall_seconds": solve["wall_seconds"],
                "proof_bytes": proof.stat().st_size if proof.exists() else 0,
                "agreement": agreement,
            })
    return records


def _parse_small_witness(witness: Path, nodes: tuple[str, ...], k: int) -> dict[str, int]:
    lits: list[int] = []
    if witness.is_file():
        for line in witness.read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if parts and parts[0] == "v":
                lits.extend(int(x) for x in parts[1:] if x != "0")
    true_lits = {x for x in lits if x > 0}
    out: dict[str, int] = {}
    for i, name in enumerate(nodes, start=1):
        colors = [c for c in range(k) if (i - 1) * k + c + 1 in true_lits]
        out[name] = colors[0] if colors else -1
    return out


def main() -> None:
    scaling = run_scaling()
    crosscheck = run_crosscheck()
    result = {
        "schema": "polyglotlab-drat-extended-validation/1.0",
        "round": 51,
        "tools": {
            "cadical_sha256": sha256(CADICAL), "drat_trim_sha256": sha256(DRAT_TRIM),
        },
        "discipline": {
            "timeout": "硬超时；超时写 TIMEOUT，不推断 UNSAT/SAT",
            "crosscheck": "穷举用 verifier.enumerate_all_solutions，证书路径用 CaDiCaL+drat-trim；两者不共享 lowering",
            "performance": "耗时仅记录供复现核对，不排名、不发布性能结论",
        },
        "scaling_dsjc125_5": scaling,
        "encoding_crosscheck_small": crosscheck,
        "all_crosscheck_agree": all(c["agreement"] for c in crosscheck),
    }
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                   encoding="utf-8")
    print(json.dumps({
        "scaling": [{"k": s["k"], "verdict": s["verdict"],
                     "solve_s": s["solve_wall_seconds"],
                     "proof_bytes": s["proof_bytes"],
                     "check_s": s.get("check_wall_seconds")} for s in scaling],
        "crosscheck": [{"instance": c["instance"], "k": c["k"],
                        "exhaustive": c["exhaustive_verdict"],
                        "cert": c["certificate_path_verdict"],
                        "agreement": c["agreement"]} for c in crosscheck],
        "all_crosscheck_agree": result["all_crosscheck_agree"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
