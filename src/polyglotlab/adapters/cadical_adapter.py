"""CaDiCaL SAT/DRAT Adapter（第 49–50 轮：G3 spike → G4 平台能力）。

G3 spike（spikes/drat_certificate_spike.py）已实证：DIMACS 图着色 → CNF one-hot
→ CaDiCaL 求解 → SAT witness / UNSAT DRAT 证明 → drat-trim 独立验证。
本适配器把该链路正式接入 BackendAdapter 生命周期。

语义纪律（白皮书 6.3 / 19.1 / 第四十九、五十轮）：
  - UNSAT 不靠求解器自证：CaDiCaL 出 DRAT 证明，drat-trim（与求解器分离的独立
    程序）验证；再对证明做反例守卫（篡改 lemma 必须 NOT VERIFIED）。任一失败
    返回 UNVERIFIED 而非 UNSAT，绝不把「后端声称 UNSAT」写成已证明。
  - SAT 只解析 witness 为 solution；逐边独立验证由 verifier.verify_solution 完成，
    不复用 CNF 编码 lowering（两个独立程序）。
  - 缺二进制 / sha256 不符 / 超时 / 非零退出 → UNSUPPORTED/TIMEOUT/ERROR，
    绝不推断为 UNSAT（BudgetExceeded 纪律）。
  - 不使用 CaDiCaL 内建 --checkproof 自证；不发布性能结论。

版本与来源见 backend-references/cadical.yaml 与 drat_trim.yaml；
二进制 pin 见 third_party/SHA256SUMS.cadical_drat.txt。
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

from .. import capability
from ..contracts import GraphIR, ResultStatus, SolverResult
from .base import BackendAdapter, BudgetExceeded, LoweredModel, RunConfig

PINNED_CADICAL = "1.7.3"          # 二进制自报版本；deb 包 1.7.4-1 差异如实记录
CADICAL_SHA256 = "7b73df0a6d9cf3c751a1948300e5baff8e82c4d39bcd88f0c063b5f5cfb8b33e"
DRAT_TRIM_SHA256 = "a48ebed7b4b6b373d3ddbeb3368dae7622a9e17bab7fe6eb751ab996757f9fbe"

RC_SAT = 10
RC_UNSAT = 20


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent.parent.parent


def _bin_path(name: str) -> Path:
    """优先用本地运行时副本（避 virtiofs 抖动），回退工程 vendored 二进制。"""
    runtime = os.environ.get("POLYGLOTLAB_RUNTIME_ROOT", "")
    if runtime:
        candidate = Path(runtime) / "third_party" / name / "bin" / name
        if candidate.is_file():
            return candidate
    sub = "drat-trim" if name == "drat-trim" else name
    return _repo_root() / "third_party" / sub / "bin" / name


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cnf_encoding(n: int, edges: list[tuple[int, int]], k: int) -> tuple[str, dict]:
    """标准 one-hot 编码：x[v,c] = (v-1)*k + c + 1。

    - 每顶点至少一个颜色：k 元子句
    - 每边每色至多一端取该色：2 元子句
    返回 (DIMACS CNF 文本, 编码元数据)。纯函数，不碰文件系统。
    """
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


def parse_witness(text: str, n: int, k: int) -> dict[str, int]:
    """从 CaDiCaL -w 写出的 competition 格式 witness（多行 `v ... 0`）还原顶点→颜色。"""
    lits: list[int] = []
    for line in text.splitlines():
        parts = line.split()
        if parts and parts[0] == "v":
            lits.extend(int(x) for x in parts[1:] if x != "0")
    true_lits = {x for x in lits if x > 0}
    assign: dict[str, int] = {}
    for v in range(1, n + 1):
        colors = [c for c in range(k) if (v - 1) * k + c + 1 in true_lits]
        assign[f"v{v}"] = colors[0] if colors else -1
    return assign


class CadicalAdapter(BackendAdapter):
    backend_id = "cadical"
    version = "1.0.0"

    def __init__(self):
        self._metrics: dict = {}
        self._workdir: str | None = None

    # ---- 二进制门禁 -------------------------------------------------------
    def _check_bin(self, path: Path, expected_sha: str, label: str) -> tuple[bool, str]:
        if not path.is_file():
            return False, f"BINARY_MISSING: {label} 不在 {path}"
        try:
            actual = _sha256(path)
        except OSError as exc:
            return False, f"BINARY_UNREADABLE: {label}: {exc!r}"
        if actual != expected_sha:
            return False, f"SHA256_MISMATCH: {label} 实得 {actual[:16]}… 期望 {expected_sha[:16]}…"
        return True, "OK"

    def health_check(self) -> tuple[bool, str]:
        cadical = _bin_path("cadical")
        drat = _bin_path("drat-trim")
        ok1, why1 = self._check_bin(cadical, CADICAL_SHA256, "cadical")
        if not ok1:
            return False, why1
        ok2, why2 = self._check_bin(drat, DRAT_TRIM_SHA256, "drat-trim")
        if not ok2:
            return False, why2
        for exe, label in ((cadical, "cadical"), (drat, "drat-trim")):
            try:
                p = subprocess.run([str(exe), "--version"], capture_output=True,
                                   text=True, timeout=10, check=False)
                if p.returncode not in (0, 1):
                    return False, f"BINARY_EXEC_FAIL: {label} rc={p.returncode}"
            except (OSError, subprocess.TimeoutExpired) as exc:
                return False, f"BINARY_EXEC_FAIL: {label}: {type(exc).__name__}"
        return True, f"OK: cadical {PINNED_CADICAL}（deb 1.7.4-1）+ drat-trim v05.22.2023，sha256 均匹配锁定清单"

    def validate_capability(self, ir: GraphIR) -> tuple[bool, str]:
        ok, reason = capability.check(self.backend_id, ir)
        if not ok:
            return ok, reason
        return self.health_check()

    # ---- 生命周期 ---------------------------------------------------------
    def lower(self, ir: GraphIR, config: RunConfig) -> LoweredModel:
        idx = {v: i + 1 for i, v in enumerate(ir.nodes)}  # DIMACS 顶点从 1 起
        edges_idx = [(idx[u], idx[v]) for u, v in ir.edges]
        text, enc = cnf_encoding(len(ir.nodes), edges_idx, ir.num_colors)
        return LoweredModel(
            backend_id=self.backend_id, ir=ir,
            variables=[f"x[v,c]=(v-1)*{ir.num_colors}+c+1"],
            constraints=[f"at-least-one color per vertex ({len(ir.nodes)} clauses)",
                         f"edge-inequality ({len(ir.edges) * ir.num_colors} clauses)"],
            metadata={"cnf_text": text, "encoding": enc, "node_index": idx,
                      "seed": config.seed,
                      "note": "lowering 仅用于后端执行；SAT 逐边验证与 UNSAT 机检均不复用此编码"},
        )

    def _unsupported(self, ir: GraphIR, run_id: str, reason: str) -> SolverResult:
        return SolverResult(
            run_id=run_id, problem_id=ir.problem_id, problem_hash=ir.problem_hash,
            backend={"id": self.backend_id, "version": PINNED_CADICAL},
            status=ResultStatus.UNSUPPORTED, solution=None, objective=None,
            metrics={"enforcement": "evidence-gate"},
            verification={"status": "NOT_APPLICABLE"},
            seed=0, parameters={},
            diagnostics=[{"diagnostic_id": "B001", "stage": "backend", "severity": "ERROR",
                          "message": reason}],
        )

    def run(self, model: LoweredModel, config: RunConfig) -> SolverResult:
        ir: GraphIR = model.ir
        run_id = f"run-{uuid.uuid4().hex[:12]}"
        ok, reason = self.health_check()
        if not ok:
            return self._unsupported(ir, run_id, reason)

        self._workdir = tempfile.mkdtemp(prefix="pl-cadical-")
        work = Path(self._workdir)
        cnf = work / "instance.cnf"
        proof = work / "proof.drat"
        witness = work / "witness.txt"
        cnf.write_text(model.metadata["cnf_text"], encoding="utf-8")

        cadical = _bin_path("cadical")
        drat = _bin_path("drat-trim")
        t0 = time.monotonic()
        try:
            solve = subprocess.run(
                [str(cadical), "--no-binary", "-w", witness.name, cnf.name, proof.name],
                cwd=work, capture_output=True, text=True,
                timeout=max(1, config.timeout_ms // 1000), check=False)
        except subprocess.TimeoutExpired as exc:
            raise BudgetExceeded(f"cadical 超过 {config.timeout_ms} ms 预算") from exc
        elapsed_ms = (time.monotonic() - t0) * 1000.0

        verification: dict[str, Any] = {"status": "PENDING", "method": "independent-checker"}
        solution: dict[str, int] | None = None
        status: ResultStatus

        if solve.returncode == RC_SAT:  # SAT
            status = ResultStatus.SAT
            if witness.is_file() and witness.stat().st_size > 0:
                indexed = parse_witness(witness.read_text(encoding="utf-8"),
                                        len(ir.nodes), ir.num_colors)
                # DIMACS 顶点用 1-based 索引（v1..vn），映射回 IR 的原始节点名
                # （如 A/B/C），否则 verify_solution 会因键不匹配误判 FAIL。
                idx: dict[str, int] = model.metadata.get("node_index", {})
                solution = {name: indexed[f"v{num}"] for name, num in idx.items()
                            if f"v{num}" in indexed}
                verification = {"status": "PENDING", "method": "verify_solution (逐边)",
                                "evidence_level": "V1_PENDING"}
            else:
                status = ResultStatus.ERROR
                verification = {"status": "NOT_APPLICABLE", "method": "no-witness",
                                "reason": "SAT 但 witness 文件缺失/为空，不编造解"}
        elif solve.returncode == RC_UNSAT:  # UNSAT → DRAT 机检
            status, verification = self._verify_unsat(work, cnf, proof, drat)
        else:
            status = ResultStatus.ERROR
            verification = {"status": "NOT_APPLICABLE", "method": "unexpected-exit",
                            "reason": f"cadical rc={solve.returncode}，不推断为 UNSAT"}

        self._metrics = {
            "solver_wall_time_ms": round(elapsed_ms, 3),
            "cadical_version": PINNED_CADICAL,
            "cadical_deb_version": "1.7.4-1",
            "returncode": solve.returncode,
            "proof_bytes": proof.stat().st_size if proof.exists() else 0,
            "enforcement": "subprocess timeout (hard) → TIMEOUT; rc 偏置不推断 UNSAT",
            "timeout_ms": config.timeout_ms,
            "verification": verification,
        }
        return SolverResult(
            run_id=run_id, problem_id=ir.problem_id, problem_hash=ir.problem_hash,
            backend={"id": self.backend_id, "version": PINNED_CADICAL,
                     "core": PINNED_CADICAL, "checker": "drat-trim v05.22.2023"},
            status=status, solution=solution, objective=None,
            metrics=dict(self._metrics), verification=verification,
            seed=config.seed, parameters=config.to_dict(),
        )

    def _verify_unsat(self, work: Path, cnf: Path, proof: Path,
                      drat: Path) -> tuple[ResultStatus, dict[str, Any]]:
        """UNSAT 分支：drat-trim 独立验证 + 反例守卫。任一失败 → UNVERIFIED。"""
        try:
            check = subprocess.run([str(drat), cnf.name, proof.name], cwd=work,
                                   capture_output=True, text=True, timeout=60, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return ResultStatus.UNKNOWN, {
                "status": "UNVERIFIED", "method": "drat-trim (独立检查器)",
                "reason": f"检查器未执行: {type(exc).__name__}",
            }
        out = check.stdout
        verified = check.returncode == 0 and "s VERIFIED" in out
        core_lines = [ln.strip() for ln in out.splitlines()
                      if "in core" in ln or "verification time" in ln]
        if not verified:
            return ResultStatus.UNKNOWN, {
                "status": "UNVERIFIED", "method": "drat-trim (独立检查器)",
                "reason": "drat-trim 未给出 s VERIFIED；不得声称 UNSAT 已证明",
                "returncode": check.returncode, "stdout_tail": out[-300:],
            }

        # 反例守卫：构造一个「必然无效」的证明喂给 drat-trim——只保留原证明的
        # 末行空子句 `0`（等于声称「空子句立刻 RUP」，对 UNSAT CNF 永不成立）。
        # 这比「删前 N 行」稳健：短证明（如三角形 7 行 lemma）冗余度高，删前缀
        # 仍可能被 RUP 通过；而「裸空子句」在 7 行与 217 行证明上实测均被
        # NOT VERIFIED（见第五十轮文档与 G3 spike 反例守卫）。
        bad = work / "tampered.drat"
        bad.write_text("0\n", encoding="utf-8")
        try:
            guard = subprocess.run([str(drat), cnf.name, bad.name], cwd=work,
                                   capture_output=True, text=True, timeout=60, check=False)
        except (OSError, subprocess.TimeoutExpired):
            guard = None
        rejected = guard is not None and (
            guard.returncode != 0 or "s NOT VERIFIED" in guard.stdout)
        if not rejected:
            return ResultStatus.UNKNOWN, {
                "status": "UNVERIFIED", "method": "drat-trim + tamper-guard",
                "reason": "反例守卫失败：裸空子句证明仍被接受，检查器判别力不足",
                "independent_check": {"returncode": check.returncode, "core": core_lines},
            }
        return ResultStatus.UNSAT, {
            "status": "PASS", "method": "drat-trim (独立检查器) + tamper-guard",
            "evidence_level": "V4", "certificate": "DRAT", "proof_bytes": proof.stat().st_size,
            "independent_check": {"returncode": check.returncode, "core": core_lines},
            "tamper_guard": {"rejected": True, "mutation": "以裸空子句 `0` 替换整份证明（声称空子句立刻 RUP）"},
            "limitations": ["证明给定 k 下无解；不等于 min_colors 最优性证明（V3 未实现）"],
        }

    def normalize(self, raw: dict) -> dict:
        return {"status": raw.get("status"), "solution": raw.get("solution"),
                "verification": raw.get("verification")}

    def collect_metrics(self) -> dict:
        return dict(self._metrics)

    def cleanup(self) -> None:
        if self._workdir and Path(self._workdir).is_dir():
            shutil.rmtree(self._workdir, ignore_errors=True)
        self._workdir = None
