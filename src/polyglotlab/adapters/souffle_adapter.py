"""Soufflé Adapter（G4：真实执行 Datalog 程序）。

二进制来源：third_party/souffle/BUILD.md（官方 2.5 tag 源码用户态编译）。
G3 spike：spikes/souffle_install_spike.py → PASS。

语义纪律：
  - Soufflé 输出的是**可达关系集合**，不是路径见证；平台侧用确定性 BFS 重建
    `path` 仅为统一契约格式，明确标注 witness_source，不伪装成后端求解结果。
  - 独立验证器使用 Floyd–Warshall + 逐边检查，与后端 lowering、与见证重建均不同源。
  - 超时 → TIMEOUT，非零退出 → ERROR，绝不推断为 UNSAT。
"""
from __future__ import annotations

import json
import os
import subprocess
import time
import uuid
from collections import deque
from pathlib import Path
from typing import cast

from .. import capability
from ..contracts import ReachabilityIR, ResultStatus, SolverResult
from ..worker import (
    KILLED,
    PROTOCOL_ERROR,
    SPAWN_ERROR,
    TIMEOUT,
    WorkerRunner,
    last_result,
)
from .base import BackendAdapter, LoweredModel, RunConfig

PINNED_TAG = "2.5"


def _fallback_root() -> str:
    """工程内默认位置（virtiofs）。仅在没有本地运行时副本时兜底。"""
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))


def _runtime_asset(*parts: str) -> str | None:
    """第 23 轮：求解热路径不碰 virtiofs。

    bootstrap 把 third_party/souffle 与 G3 证据同步到 overlay2 本地盘并导出
    POLYGLOTLAB_RUNTIME_ROOT；这里优先用本地副本，缺失才回退工程目录。
    实测 virtiofs 小文件抖动达 325 ms/个，而每次 solve 会做 2–3 次
    health_check（读证据 JSON + fork `souffle --version`），连跑 200 次时
    偶发 EVIDENCE_UNREADABLE → UNSUPPORTED，不是求解错误而是探针抖动。
    """
    root = os.environ.get("POLYGLOTLAB_RUNTIME_ROOT", "")
    if root:
        p = os.path.join(root, *parts)
        if os.path.exists(p):
            return p
    return None


TP = _runtime_asset("third_party", "souffle") or os.path.join(
    _fallback_root(), "third_party", "souffle")
SPIKE_RESULT = _runtime_asset("spikes", "souffle_install_result.json") or os.path.join(
    _fallback_root(), "spikes", "souffle_install_result.json")

# 健康检查结果进程内缓存：只缓存成功，且绑定两个探针文件的签名。
# 失败不缓存，下一次调用会重新做完整门禁，避免把瞬时抖动固化成永久 UNSUPPORTED。
_HEALTH_CACHE: dict[tuple, tuple[bool, str]] = {}


def _file_sig(path: str) -> tuple[int, int] | None:
    try:
        st = os.stat(path)
        return (st.st_size, st.st_mtime_ns)
    except OSError:
        return None


def _q(s: str) -> str:
    """Datalog symbol 字面量转义。节点名中的引号/制表符由能力检查提前拒绝。"""
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _env() -> dict:
    env = dict(os.environ)
    lib = os.path.join(TP, "lib")
    bin_dir = os.path.join(TP, "bin")
    env["LD_LIBRARY_PATH"] = lib + os.pathsep + env.get("LD_LIBRARY_PATH", "")
    env["PATH"] = bin_dir + os.pathsep + env.get("PATH", "")
    return env


def _exe() -> str:
    return os.path.join(TP, "bin", "souffle")


def parse_pairs(stdout: str) -> list[tuple[str, str]]:
    """解析 souffle -D- 的 TSV 输出，取 reachable 表的数据行。"""
    pairs, in_table = [], False
    for line in stdout.splitlines():
        if line.strip() == "===============":
            in_table = not in_table
            continue
        if in_table and "\t" in line:
            a, b = line.split("\t", 1)
            pairs.append((a.strip(), b.strip()))
    return pairs


def _reconstruct_path(ir, source: str, target: str) -> list[str] | None:
    """平台侧确定性 BFS，仅用于把「可达对」补成契约要求的 path 见证。

    不是后端求解结果；solution 中显式标注 witness_source。
    """
    adj: dict[str, list[str]] = {v: [] for v in ir.nodes}
    for u, v in ir.edges:
        adj[u].append(v)
    prev: dict[str, str | None] = {source: None}
    q = deque([source])
    while q:
        cur = q.popleft()
        if cur == target:
            path: list[str] = []
            node: str | None = cur
            while node is not None:
                path.append(node)
                node = prev[node]
            return list(reversed(path))
        for nxt in sorted(adj[cur]):
            if nxt not in prev:
                prev[nxt] = cur
                q.append(nxt)
    return None


class SouffleAdapter(BackendAdapter):
    backend_id = "souffle"
    version = "1.0.0"

    def __init__(self):
        self._metrics: dict = {}

    def health_check(self) -> tuple[bool, str]:
        exe = _exe()
        if not os.path.isfile(exe) or not os.access(exe, os.X_OK):
            return False, f"BACKEND_NOT_INSTALLED: {exe} 不存在或不可执行"

        # 成功结果可复用：签名变了（文件被换/被删）就重做完整门禁
        sig = (_file_sig(exe), _file_sig(SPIKE_RESULT))
        hit = _HEALTH_CACHE.get(sig)
        if hit is not None and hit[0]:
            return hit

        if os.path.isfile(SPIKE_RESULT):
            try:
                d = json.loads(Path(SPIKE_RESULT).read_text(encoding="utf-8"))
                if d.get("status") != "PASS":
                    return False, f"EVIDENCE_GATE: G3 spike 状态={d.get('status')}"
            except Exception as exc:  # noqa: BLE001 - 容错降级：后端/证据不可用时返回明确状态而非崩溃（8.3 证据门禁约定）
                return False, f"EVIDENCE_UNREADABLE: {exc!r}"
        else:
            return False, "EVIDENCE_GATE: 缺少 spikes/souffle_install_result.json"
        try:
            p = subprocess.run([exe, "--version"], capture_output=True, text=True,
                               timeout=20, env=_env(), check=False)
            if p.returncode != 0:
                return False, f"VERSION_PROBE_FAILED: exit={p.returncode}"
        except Exception as exc:  # noqa: BLE001 - 容错降级：后端/证据不可用时返回明确状态而非崩溃（8.3 证据门禁约定）
            return False, f"VERSION_PROBE_FAILED: {exc!r}"
        ok = (True, f"OK: souffle tag {PINNED_TAG} (userland build), G3 spike PASS")
        _HEALTH_CACHE[sig] = ok
        return ok

    def validate_capability(self, ir) -> tuple[bool, str]:
        ok, reason = capability.check(self.backend_id, ir)
        if not ok:
            return False, reason
        # Datalog symbol 字面量能力边界：显式拒绝，不静默转义后产生歧义
        for v in ir.nodes:
            if any(c in v for c in ('"', "\\", "\t", "\n", "\r")):
                return False, (f"SYMBOL_UNSUPPORTED: 节点名 {v!r} 含 Datalog symbol 不支持的字符；"
                               "Soufflé 适配器返回 UNSUPPORTED")
        return self.health_check()

    def lower(self, ir, config: RunConfig) -> LoweredModel:
        lines = [
            "// PolyglotLab lowering · 关系可达性 · generated by adapters/souffle_adapter.py",
            f"// problem_id: {ir.problem_id}  query: {ir.source} -> {ir.target}",
            ".type Node <: symbol",
            "",
            ".decl node(x: Node)",
            ".decl edge(x: Node, y: Node)",
            ".decl reachable(x: Node, y: Node)",
            ".output reachable()",
            "",
        ]
        lines += [f"node({_q(v)})." for v in ir.nodes]
        lines += [f"edge({_q(u)}, {_q(v)})." for u, v in ir.edges]
        lines += [
            "",
            "// 长度 0 路径：契约规定 s=t 恒可达",
            "reachable(x, x) :- node(x).",
            "reachable(x, y) :- edge(x, y).",
            "reachable(x, y) :- edge(x, z), reachable(z, y).",
        ]
        program = "\n".join(lines) + "\n"
        return LoweredModel(
            backend_id=self.backend_id, ir=ir,
            variables=[f"reachable({ir.source},{ir.target})"],
            constraints=[f"edge({u},{v})" for u, v in ir.edges] + [
                "reachable(x,x) :- node(x).", "reachable(x,y) :- edge(x,y).",
                "reachable(x,y) :- edge(x,z), reachable(z,y).",
            ],
            metadata={
                "datalog_program": program,
                "execution_status": "EXECUTED_BY_SOUFFLE_ADAPTER",
                "syntax_evidence": "souffle 2.5 官方 tarball tests/evaluation/eqrel_reachable/eqrel_reachable.dl",
                "syntax_verified_by_souffle": True,
                "output_relation": "reachable",
            },
        )

    def _unsupported_or_error(self, ir, config, status, reason, diag_id, severity="ERROR"):
        return SolverResult(
            run_id=f"run-{uuid.uuid4().hex[:12]}",
            problem_id=ir.problem_id, problem_hash=ir.problem_hash,
            backend={"id": self.backend_id, "version": self.version, "tag": PINNED_TAG},
            status=status, solution=None, objective=None,
            metrics={"enforcement": "subprocess-timeout / subprocess-exit", "reason": reason},
            verification={"status": "NOT_APPLICABLE"},
            seed=config.seed, parameters=config.to_dict(),
            diagnostics=[{"diagnostic_id": diag_id, "stage": "backend",
                          "severity": severity, "message": reason}],
        )

    def run(self, model: LoweredModel, config: RunConfig) -> SolverResult:
        ir = cast(ReachabilityIR, model.ir)
        ok, reason = self.health_check()
        if not ok:
            return self._unsupported_or_error(ir, config, ResultStatus.UNSUPPORTED,
                                              reason, "S010")
        cap_ok, cap_reason = self.validate_capability(ir)
        if not cap_ok:
            return self._unsupported_or_error(ir, config, ResultStatus.UNSUPPORTED,
                                              cap_reason, "S012")

        program = model.metadata["datalog_program"]
        t0 = time.monotonic()

        # 阶段 I：执行统一走 JSONL Worker 层。进程生命周期（SIGTERM→SIGKILL 整组）、
        # 资源观测、协议校验由平台侧负责；Adapter 只保留求解语义与诊断映射。
        request = {
            "op": "souffle",
            "program": program,
            "exe": _exe(),
            "env_patch": {
                "LD_LIBRARY_PATH": os.path.join(TP, "lib"),
                "PATH": os.path.join(TP, "bin"),
            },
        }
        runner = WorkerRunner(
            worker_id=f"souffle-{ir.problem_id[:16]}",
            requests=[request],
            timeout_ms=config.timeout_ms,
        )
        outcome = runner.run()
        self._worker_outcome = outcome

        if outcome.status == TIMEOUT:
            elapsed = (time.monotonic() - t0) * 1000.0
            self._metrics = {
                "solver_wall_time_ms": round(elapsed, 3),
                "enforcement": "worker-runner process-group SIGTERM->SIGKILL",
                "timeout_ms": config.timeout_ms,
                "worker_signal_used": outcome.signal_used,
                "worker": outcome.to_dict(),
            }
            return self._unsupported_or_error(
                ir, config, ResultStatus.TIMEOUT,
                f"Soufflé/Worker 超出 {config.timeout_ms}ms 预算；绝不推断为 UNSAT",
                "S013", "WARNING")

        result_frame = last_result(outcome.events)
        if outcome.status in (SPAWN_ERROR, KILLED, PROTOCOL_ERROR) or result_frame is None:
            return self._unsupported_or_error(
                ir, config, ResultStatus.ERROR,
                f"Worker 执行失败 status={outcome.status}: "
                f"{outcome.error or 'NO_RESULT_FRAME'}", "S014")

        stdout = result_frame["stdout"]
        stderr = result_frame["stderr"]
        exit_code = result_frame["exit_code"]
        if exit_code is None or result_frame.get("internal_timeout"):
            return self._unsupported_or_error(
                ir, config, ResultStatus.TIMEOUT,
                "Worker 内部求解超时；绝不推断为 UNSAT", "S013", "WARNING")

        elapsed_ms = (time.monotonic() - t0) * 1000.0
        self._worker_meta = outcome.to_dict()

        if exit_code != 0:
            return self._unsupported_or_error(
                ir, config, ResultStatus.ERROR,
                f"Soufflé 非零退出 exit={exit_code}: {stderr.strip()[:300]}", "S015")

        pairs = parse_pairs(stdout)
        hit = (ir.source, ir.target) in pairs
        status = ResultStatus.SAT if hit else ResultStatus.UNSAT
        diagnostics: list[dict] = []
        solution = None
        if hit:
            path = _reconstruct_path(ir, ir.source, ir.target)
            if path is None:
                # 后端说可达但平台侧重建不出路径 → 不一致，报 ERROR 而不是伪造 SAT
                return self._unsupported_or_error(
                    ir, config, ResultStatus.ERROR,
                    "后端输出含查询可达对，但平台侧无法重建路径见证；按不一致处理", "S016")
            solution = {
                "path": path,
                "reachable_pairs": [list(p) for p in pairs],
                "witness_source": "platform-side-BFS-reconstruction",
                "backend_output": "reachable-relation-set (not a path witness)",
            }
            diagnostics.append({
                "diagnostic_id": "S017", "stage": "normalize", "severity": "INFO",
                "message": ("Soufflé 输出可达关系集合；path 由平台侧确定性 BFS 重建以统一契约格式，"
                            "不伪装成后端求解结果；独立验证器仍用 Floyd–Warshall + 逐边检查"),
            })
        else:
            diagnostics.append({
                "diagnostic_id": "S018", "stage": "normalize", "severity": "INFO",
                "message": "查询可达对不在输出关系中 → UNSAT，须经独立传递闭包佐证才标注 V4",
            })

        self._metrics = {
            "solver_wall_time_ms": round(elapsed_ms, 3),
            "souffle_exit_code": exit_code,
            "reachable_pairs_count": len(pairs),
            "query_pair_present": hit,
            "stderr_bytes": len(stderr.encode("utf-8")),
            "enforcement": "worker-runner process-group + nonzero-exit check",
            "raw_stdout_sha256": __import__("hashlib").sha256(stdout.encode("utf-8")).hexdigest(),
            "witness_source": "platform-side-BFS-reconstruction" if hit else None,
            "worker": self._worker_meta,
        }
        return SolverResult(
            run_id=f"run-{uuid.uuid4().hex[:12]}",
            problem_id=ir.problem_id, problem_hash=ir.problem_hash,
            backend={"id": self.backend_id, "version": self.version, "tag": PINNED_TAG,
                     "engine": "Datalog / interpreter"},
            status=status, solution=solution, objective=None, metrics=dict(self._metrics),
            verification={"status": "PENDING", "method": "independent-transitive-closure"},
            seed=config.seed, parameters=config.to_dict(), diagnostics=diagnostics,
        )

    def normalize(self, raw: dict) -> dict:
        return {"status": raw.get("status"),
                "reachable_pairs": raw.get("reachable_pairs"),
                "witness": raw.get("path")}

    def collect_metrics(self) -> dict:
        return dict(self._metrics)
