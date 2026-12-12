"""G3 最小 spike：DIMACS 图着色 → CNF(one-hot) → CaDiCaL → 独立验证证书。

命令：PYTHONPATH=src python3 spikes/drat_certificate_spike.py
输出：spikes/drat_certificate_spike_result.json（真实运行结果，不编造 PASS）

纪律：
- SAT 分支：用项目现有 verifier.verify_solution 逐边验证 CaDiCaL 的赋值，
  不复用 CNF 编码的 lowering 逻辑做验证（两个独立程序）。
- UNSAT 分支：CaDiCaL 输出 DRAT 证明，用 drat-trim（独立检查器，非 CaDiCaL
  自带的 --checkproof）验证；检查通过 = UNSAT 被机检证明，无规模上限。
- 反例守卫：篡改 DRAT 证明必须让 drat-trim NOT VERIFIED，证明检查器有判别力。
- 不用 CaDiCaL 内建检查器自证；不发布性能结论（耗时仅记录，不排名）。
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CADICAL = ROOT / "third_party/cadical/bin/cadical"
DRAT_TRIM = ROOT / "third_party/drat-trim/bin/drat-trim"
INSTANCES = ROOT / "benchmarks/instances"
WORK = ROOT / "spikes/drat_spike_work"
OUT = ROOT / "spikes/drat_certificate_spike_result.json"

# (实例, k, 预期状态) —— 预期来自公开色数上界/下界常识，最终以机检结论为准
CASES = [
    {"instance": "DSJC125.5.col", "k": 3, "expect": "UNSAT",
     "note": "125 节点/3891 边；3 远低于已知色数下界，UNSAT 证书可在秒级机检"},
    {"instance": "DSJC125.1.col", "k": 12, "expect": "SAT",
     "note": "125 节点/736 边；12 色高于已知色数上界，应可着色"},
]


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


def encode_cnf(n: int, edges: list[tuple[int, int]], k: int, path: Path) -> dict:
    """标准 one-hot：x[v,c] = (v-1)*k + c + 1。
    - 每顶点至少一个颜色：k 元子句
    - 每边每色至多一端取该色：2 元子句
    """
    def var(v: int, c: int) -> int:
        return (v - 1) * k + c + 1

    clauses: list[list[int]] = []
    for v in range(1, n + 1):
        clauses.append([var(v, c) for c in range(k)])
    for u, v in edges:
        for c in range(k):
            clauses.append([-var(u, c), -var(v, c)])
    path.write_text(
        f"p cnf {n * k} {len(clauses)}\n"
        + "".join(" ".join(map(str, cl)) + " 0\n" for cl in clauses),
        encoding="utf-8",
    )
    return {"vars": n * k, "clauses": len(clauses), "encoding": "one-hot x[v,c]=(v-1)*k+c+1"}


def parse_model(witness_path: Path, n: int, k: int) -> dict[str, int]:
    """从 CaDiCaL -w 写出的 competition 格式 witness（多行 `v ... 0`）还原顶点→颜色。"""
    lits: list[int] = []
    for line in witness_path.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if parts and parts[0] == "v":
            lits.extend(int(x) for x in parts[1:] if x != "0")
    true_lits = {x for x in lits if x > 0}
    assign: dict[str, int] = {}
    for v in range(1, n + 1):
        colors = [c for c in range(k) if (v - 1) * k + c + 1 in true_lits]
        assign[f"v{v}"] = colors[0] if colors else -1
    return assign


def tamper_check(cnf: Path, good_proof: Path) -> dict:
    """反例守卫：破坏 DRAT 证明的消解链，drat-trim 必须 NOT VERIFIED。
    证明独立检查器有判别力，不是「永远 PASS」的橡皮图章。
    （只删前 5 行 lemma：这些行在真实证明 core 内；翻转首行等冗余行改动
     会被 DRAT 语义合法容忍，不能作为反例。）
    """
    bad = WORK / "tampered.drat"
    lines = good_proof.read_text(encoding="utf-8").splitlines()
    bad.write_text("\n".join(lines[5:]) + "\n", encoding="utf-8")
    r = run([str(DRAT_TRIM), cnf.name, bad.name])
    rejected = (r["returncode"] != 0 or "s NOT VERIFIED" in r["stdout"])
    return {"mutated": "删除前 5 行 lemma（破坏消解链）",
            "returncode": r["returncode"],
            "rejected": rejected,
            "stdout_tail": r["stdout"][-200:]}


def run(cmd: list[str], timeout: int = 120) -> dict:
    t0 = time.monotonic()
    try:
        p = subprocess.run(cmd, cwd=WORK, capture_output=True, text=True,
                           timeout=timeout, check=False)
        return {"argv": cmd, "returncode": p.returncode,
                "stdout": p.stdout[-3000:], "stderr": p.stderr[-2000:],
                "wall_seconds": round(time.monotonic() - t0, 3)}
    except subprocess.TimeoutExpired as e:
        return {"argv": cmd, "returncode": "TIMEOUT",
                "stdout": str(e.stdout or "")[-2000:], "stderr": str(e.stderr or "")[-1000:],
                "wall_seconds": round(time.monotonic() - t0, 3)}


def main() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    from polyglotlab.contracts import GraphIR
    from polyglotlab.verifier import verify_solution

    result = {
        "schema": "polyglotlab-drat-spike/1.0",
        "spike": "dimacs-coloring-drat-independent-check",
        "tools": {
            "cadical": {"path": str(CADICAL.relative_to(ROOT)),
                        "sha256": sha256(CADICAL),
                        "version_line": (CADICAL.parent.parent / "doc" / "VERSION.txt").read_text(encoding="utf-8").strip()
                        if (CADICAL.parent.parent / "doc" / "VERSION.txt").exists() else "UNVERIFIED (see Evidence Card)"},
            "drat_trim": {"path": str(DRAT_TRIM.relative_to(ROOT)),
                          "sha256": sha256(DRAT_TRIM)},
        },
        "discipline": {
            "sat": "项目 verify_solution 逐边验证（不复用 CNF 编码逻辑）",
            "unsat": "drat-trim 独立检查器验证 CaDiCaL 输出的 DRAT 证明",
            "not_used": "未用 CaDiCaL --checkproof / --checkprooflrat 自证",
            "performance": "耗时仅记录，不排名、不发布性能结论",
        },
        "cases": [],
    }

    for case in CASES:
        inst = INSTANCES / case["instance"]
        n, edges = parse_dimacs_col(inst)
        k = case["k"]
        stem = f"{inst.stem}_k{k}"
        cnf = WORK / f"{stem}.cnf"
        proof = WORK / f"{stem}.drat"
        enc = encode_cnf(n, edges, k, cnf)

        witness = WORK / f"{stem}.witness"
        solve = run([str(CADICAL), "--no-binary", "-w", witness.name, cnf.name, proof.name])
        rc = solve["returncode"]
        rec = {
            "instance": case["instance"],
            "instance_sha256": sha256(inst),
            "nodes": n, "edges": len(edges), "k": k,
            "expect": case["expect"], "note": case["note"],
            "encoding": enc,
            "cnf_sha256": sha256(cnf),
            "solve": solve,
            "proof_bytes": proof.stat().st_size if proof.exists() else 0,
        }

        if rc == 10:  # SAT
            if not witness.is_file() or witness.stat().st_size == 0:
                rec["verdict"] = "FAIL_NO_MODEL"
            else:
                assign = parse_model(witness, n, k)
                rec["witness_bytes"] = witness.stat().st_size
                ir = GraphIR(
                    domain_name="graph-coloring", ir_schema_version="1",
                    problem_id=stem, problem_hash=sha256(inst), semantic_contract_hash="spike",
                    nodes=tuple(f"v{i}" for i in range(1, n + 1)),
                    edges=tuple((f"v{u}", f"v{v}") for u, v in edges),
                    num_colors=k, mode="decision", seed=0,
                    source_provenance={"file": case["instance"]},
                )
                vr = verify_solution(ir, assign)
                rec["verdict"] = "SAT_VERIFIED" if vr.status == "PASS" else "SAT_VERIFY_FAIL"
                rec["verification"] = {"status": vr.status, "method": vr.method,
                                       "level": vr.evidence_level.value,
                                       "errors": vr.details.get("errors", [])[:5]}
                rec["assignment_sample"] = dict(list(assign.items())[:5])
        elif rc == 20:  # UNSAT
            check = run([str(DRAT_TRIM), cnf.name, proof.name])
            core_lines = [ln for ln in check["stdout"].splitlines() if "in core" in ln or "verification time" in ln]
            rec["independent_check"] = check
            rec["verdict"] = ("UNSAT_CERTIFIED" if check["returncode"] == 0
                              and "s VERIFIED" in check["stdout"] else "UNSAT_CHECK_FAIL")
            rec["check_summary"] = core_lines
            rec["tamper_guard"] = tamper_check(cnf, proof)
            rec["verdict"] += ("_TAMPER_GUARD_OK" if rec["tamper_guard"]["rejected"]
                               else "_TAMPER_GUARD_FAIL")
        else:
            rec["verdict"] = f"UNEXPECTED_RC_{rc}"

        rec["expect_met"] = (
            (case["expect"] == "SAT" and rec["verdict"] == "SAT_VERIFIED") or
            (case["expect"] == "UNSAT"
             and rec["verdict"] == "UNSAT_CERTIFIED_TAMPER_GUARD_OK")
        )
        result["cases"].append(rec)

    result["all_expect_met"] = all(c["expect_met"] for c in result["cases"])
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                   encoding="utf-8")
    print(json.dumps({"all_expect_met": result["all_expect_met"],
                      "cases": [{"instance": c["instance"], "k": c["k"],
                                 "verdict": c["verdict"], "expect_met": c["expect_met"]}
                                for c in result["cases"]]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
