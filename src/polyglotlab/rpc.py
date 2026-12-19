"""JSON Lines over stdio 计算核心服务（白皮书 7.3 图 3 / 40.1）。

边界：OpenTUI / Bun 只负责交互呈现；本模块负责问题编译、后端执行、
独立验证、差分与实验管理。**stdout 是协议流，stderr 才是日志**，
不得把 print 调试信息混进 stdout（7.3 工程约束）。

协议封套：{"schema", "request_id", "event_type", "payload"}；
event_type ∈ request / progress / diagnostic / result / error / cancel。
支持 cancel：后台读线程持续收包，执行中的 request_id 被取消时发
result(cancelled=true) 并跳过剩余阶段，不伪装成 TIMEOUT/UNSAT。
"""
from __future__ import annotations

import sys as _sys

for _s in (_sys.stdout, _sys.stderr):
    _rc = getattr(_s, "reconfigure", None)
    if callable(_rc):
        try:
            _rc(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            continue  # 第 84 轮：无法重配时保持原状，不阻断导入

import json
import queue
import sys
import threading
import uuid
from typing import Any, TextIO

from . import capability
from .adapters import FAMILY_BACKENDS, get_adapter
from .adapters.base import RunConfig
from .diff import compare_all
from .env import environment_fingerprint
from .experiment import verify_bundle
from .frontend import load_problem
from .ir import build_ir
from .verifier import verify_result

SCHEMA = "polyglotlab-jsonl-rpc/1.0"
PROTOCOL_VERSION = "1.0"
EVENT_TYPES = ("request", "progress", "diagnostic", "result", "error", "cancel")
DEFAULT_PROBLEM = "examples/map-coloring-001.json"


def envelope(request_id: str, event_type: str, payload: dict) -> dict:
    return {"schema": SCHEMA, "protocol_version": PROTOCOL_VERSION,
            "request_id": request_id, "event_type": event_type, "payload": payload}


def _log(message: str, stream: TextIO) -> None:
    """日志只走 stderr；stdout 永远只承载 JSONL 协议封套。"""
    stream.write(f"[compute-core] {message}\n")
    stream.flush()


def _corroboration_runner(backend: str, *, timeout_ms: int | None = None):
    """第 53 轮：把第 51 轮「UNSAT 默认机检佐证」接到 RPC 两条入口（run/compare）。

    - cadical 后端自带 V4 机检证书（写进 result.metrics.verification），由
      verify_result 的「结果自带证书优先」路径独立验证；若再注入现场 runner 会退化
      成 cadical 给自己佐证（自证循环），故此处返回 None、不注入。
    - 其余后端返回 UNSAT 时注入现场 CaDiCaL + drat-trim 机检佐证（穷举退为后备），
      与 CLI execute 的默认佐证行为一致。
    - 第 54 轮：`timeout_ms` 把请求的求解预算传给佐证器（闭包捕获），佐证子进程
      因此被请求预算硬约束，不再固定用佐证器自己的默认预算；调用方须在佐证启动前
      用 diagnostic 写明预算（见 method_run / method_compare）。
    - 局部导入 cli 的 runner，避开 cli 顶层 `from .rpc import serve` 造成的循环导入。
    """
    if backend == "cadical":
        return None

    def _runner(ir):
        from .cli import cadical_certificate_runner  # 局部导入破循环
        return cadical_certificate_runner(ir, timeout_ms=timeout_ms)

    return _runner


class ComputeCore:
    """同步执行 + 后台读线程的 JSONL RPC 服务。"""

    def __init__(self, *, root: str = ".", stdout: TextIO | None = None,
                 stderr: TextIO | None = None) -> None:
        self.root = root
        self.out = stdout or sys.stdout
        self.err = stderr or sys.stderr
        self._cancelled: set[str] = set()
        self._lock = threading.Lock()

    def emit(self, request_id: str, event_type: str, payload: dict) -> None:
        # 第 84 轮：协议流固定 ASCII 转义输出，与 Windows 控制台代码页解耦
        # （中文消息以 \uXXXX 形式传输；JSON 语义不变，任何终端/管道都可安全写）
        self.out.write(json.dumps(envelope(request_id, event_type, payload),
                                  ensure_ascii=True, sort_keys=True) + "\n")
        self.out.flush()

    def progress(self, request_id: str, stage: str, message: str,
                 percent: int) -> None:
        self.emit(request_id, "progress",
                  {"stage": stage, "message": message, "percent": percent})

    def diagnostic(self, request_id: str, severity: str, message: str) -> None:
        self.emit(request_id, "diagnostic",
                  {"severity": severity, "message": message})

    def _is_cancelled(self, request_id: str) -> bool:
        with self._lock:
            return request_id in self._cancelled

    def _cancel(self, request_id: str) -> None:
        with self._lock:
            self._cancelled.add(request_id)

    def _stage(self, request_id: str, stage: str, message: str,
               percent: int) -> bool:
        """返回 True 表示继续执行；False 表示已被 cancel。"""
        if self._is_cancelled(request_id):
            self.emit(request_id, "result",
                      {"cancelled": True, "stage": stage,
                       "note": "协作式取消：不把 CANCELLED 折叠成 TIMEOUT 或 UNSAT（13.4）"})
            return False
        self.progress(request_id, stage, message, percent)
        return True

    # ---------- 方法实现 ----------
    def method_ping(self, params: dict) -> dict:
        return {"pong": True, "compute_core": "python",
                "protocol": SCHEMA, "root": self.root}

    def method_doctor(self, params: dict) -> dict:
        health = {}
        for backend in sorted(capability.REGISTRY):
            ok, reason = get_adapter(backend).health_check()
            health[backend] = {"ok": ok, "reason": reason}
        return {"environment": environment_fingerprint(),
                "backends": health,
                "family_backends": {k: list(v) for k, v in FAMILY_BACKENDS.items()},
                "registry": {k: capability.manifest(k)
                             for k in sorted(capability.REGISTRY)}}

    def method_compile(self, params: dict) -> dict:
        path = params.get("problem", DEFAULT_PROBLEM)
        prob = load_problem(path)
        return {"problem": prob.to_dict(), "ir": build_ir(prob).to_dict()}

    def method_backends(self, params: dict) -> dict:
        return {"backends": {k: capability.manifest(k)
                            for k in sorted(capability.REGISTRY)},
                "families": {k: list(v) for k, v in FAMILY_BACKENDS.items()}}

    def method_evidence(self, params: dict) -> dict:
        from pathlib import Path
        root = Path(self.root) / "backend-references"
        cards = sorted(p.name for p in root.glob("*.yaml")) if root.is_dir() else []
        return {"cards": cards, "count": len(cards),
                "note": "Evidence Card 内容由 CLI refs 提供；此处只列已核验文件名"}

    def method_bundle(self, params: dict) -> dict:
        path = params.get("path", "")
        if not path:
            return {"status": "FAIL", "reason": "MISSING_BUNDLE_PATH"}
        return verify_bundle(path)

    def method_run(self, params: dict, request_id: str) -> dict | None:
        """单后端执行，逐阶段 progress；cancel 命中则返回 None（已单独发 result）。"""
        path = params.get("problem", DEFAULT_PROBLEM)
        backend = params.get("backend", "native-dfs")
        cfg = RunConfig(seed=int(params.get("seed", 20261207)),
                        timeout_ms=int(params.get("timeout_ms", 15000)))
        if not self._stage(request_id, "parse", f"load {path}", 10):
            return None
        prob = load_problem(path)
        if not self._stage(request_id, "ir_build", "build Graph IR", 25):
            return None
        ir = build_ir(prob)
        if not self._stage(request_id, "capability_check", f"check {backend}", 40):
            return None
        ok, reason = capability.check(backend, ir)
        if not ok:
            self.diagnostic(request_id, "ERROR", reason)
            return {"status": "UNSUPPORTED", "reason": reason}
        adapter = get_adapter(backend)
        health_ok, health_reason = adapter.health_check()
        if not health_ok:
            self.diagnostic(request_id, "ERROR", health_reason)
            return {"status": "ERROR", "reason": health_reason}
        if not self._stage(request_id, "lower", "lower to solver model", 55):
            return None
        model = adapter.lower(ir, cfg)
        if not self._stage(request_id, "solve", "execute backend", 70):
            return None
        result = adapter.run(model, cfg)
        if not self._stage(request_id, "verify", "independent verification", 88):
            return None
        # 第 54 轮：佐证启动前写明预算（评审：佐证器同步运行、期间 cancel 不生效，
        # 界面会停在验证阶段——预算消息让用户知道会停多久）；并把请求的求解预算
        # 传给佐证器，佐证子进程因此被请求预算硬约束。
        runner = _corroboration_runner(backend, timeout_ms=cfg.timeout_ms)
        if runner is not None and result.status.value == "UNSAT":
            self.diagnostic(request_id, "INFO",
                            f"UNSAT 机检佐证启动：CaDiCaL+drat-trim 同步运行，"
                            f"预算 timeout_ms={cfg.timeout_ms}；期间 cancel 在佐证结束后生效")
        verification = verify_result(ir, result, certificate_runner=runner)
        self.diagnostic(request_id, "INFO",
                        f"{backend} → {result.status.value}; "
                        f"evidence={verification.evidence_level.value}")
        return {"status": result.status.value, "run_id": result.run_id,
                "backend": result.backend, "solution": result.solution,
                "metrics": result.metrics,
                "verification": verification.to_dict(),
                "problem_hash": ir.problem_hash}

    def method_compare(self, params: dict, request_id: str) -> dict | None:
        path = params.get("problem", DEFAULT_PROBLEM)
        backends = list(params.get("backends") or FAMILY_BACKENDS["graph-coloring"])
        cfg = RunConfig(seed=int(params.get("seed", 20261207)),
                        timeout_ms=int(params.get("timeout_ms", 15000)))
        if not self._stage(request_id, "parse", f"load {path}", 10):
            return None
        prob = load_problem(path)
        ir = build_ir(prob)
        # 第 48 轮修复：method_run 有 capability_check + health_check 双门禁，
        # method_compare 此前直接 get_adapter().run()——同一后端在 run 与 compare
        # 两条入口下的门禁不一致。照 method_run 补齐（每个 backend 各查一次）。
        adapters = []
        for backend in backends:
            ok, reason = capability.check(backend, ir)
            if not ok:
                self.diagnostic(request_id, "ERROR", reason)
                return {"status": "UNSUPPORTED", "backend": backend, "reason": reason}
            adapter = get_adapter(backend)
            health_ok, health_reason = adapter.health_check()
            if not health_ok:
                self.diagnostic(request_id, "ERROR", health_reason)
                return {"status": "ERROR", "backend": backend, "reason": health_reason}
            adapters.append((backend, adapter))
        results = []
        for idx, (backend, adapter) in enumerate(adapters):
            pct = 20 + int(60 * (idx + 1) / max(1, len(adapters)))
            if not self._stage(request_id, "solve", f"{backend} executing", pct):
                return None
            results.append(adapter.run(adapter.lower(ir, cfg), cfg))
            self.diagnostic(request_id, "INFO",
                            f"{backend} → {results[-1].status.value}")
        if not self._stage(request_id, "verify", "independent verification", 90):
            return None
        # 第 53 轮：每个后端按自身身份决定是否注入佐证器；cadical 不给自己佐证。
        # 第 54 轮：逐后端写明佐证预算并传请求预算（同 method_run）。
        verifications = []
        for b, r in zip(backends, results, strict=True):
            runner = _corroboration_runner(b, timeout_ms=cfg.timeout_ms)
            if runner is not None and r.status.value == "UNSAT":
                self.diagnostic(request_id, "INFO",
                                f"UNSAT 机检佐证启动（{b}）：CaDiCaL+drat-trim 同步运行，"
                                f"预算 timeout_ms={cfg.timeout_ms}；期间 cancel 在佐证结束后生效")
            verifications.append(
                verify_result(ir, r, certificate_runner=runner).to_dict())
        diff = compare_all(ir, results)
        return {"backends": backends,
                "statuses": [r.status.value for r in results],
                "verifications": verifications, "differential": diff}

    def dispatch(self, request_id: str, method: str, params: dict) -> None:
        # 第 36 轮：method_run / method_compare 被 cancel 时返回 None，
        # 显式标注联合类型，避免 mypy 把 data 窄化成 dict 后报 assignment。
        data: dict[str, Any] | None
        table = {
            "ping": lambda: self.method_ping(params),
            "doctor": lambda: self.method_doctor(params),
            "compile": lambda: self.method_compile(params),
            "backends": lambda: self.method_backends(params),
            "evidence": lambda: self.method_evidence(params),
            "bundle": lambda: self.method_bundle(params),
        }
        try:
            if method in table:
                data = table[method]()
            elif method == "run":
                data = self.method_run(params, request_id)
            elif method == "compare":
                data = self.method_compare(params, request_id)
            else:
                self.emit(request_id, "error",
                          {"code": "UNKNOWN_METHOD", "method": method,
                           "available": sorted([*table, "run", "compare"])})
                return
            if data is None:   # 已被 cancel，结果已发出
                return
            self.emit(request_id, "result", {"method": method, "data": data})
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
            self.emit(request_id, "error",
                      {"code": "COMPUTE_ERROR", "method": method,
                       "message": repr(exc)})
            _log(f"request {request_id} failed: {exc!r}", self.err)

    def handle(self, msg: dict) -> None:
        """处理单个封套；非法封套发 error 而不是崩溃或静默丢弃。"""
        request_id = str(msg.get("request_id") or f"auto-{uuid.uuid4().hex[:8]}")
        event = msg.get("event_type")
        payload = msg.get("payload") or {}
        if event not in EVENT_TYPES:
            self.emit(request_id, "error",
                      {"code": "UNKNOWN_EVENT_TYPE", "event_type": event,
                       "allowed": list(EVENT_TYPES)})
            return
        if event == "cancel":
            self._cancel(str(payload.get("target_request_id") or request_id))
            self.emit(request_id, "result",
                      {"cancelled_ack": True,
                       "target_request_id": payload.get("target_request_id")})
            return
        if event != "request":
            self.emit(request_id, "error",
                      {"code": "UNEXPECTED_EVENT", "event_type": event,
                       "note": "服务端只接受 request / cancel"})
            return
        method = str(payload.get("method", ""))
        params = payload.get("params") or {}
        if not isinstance(params, dict):
            self.emit(request_id, "error", {"code": "INVALID_PARAMS"})
            return
        _log(f"{request_id} method={method}", self.err)
        self.dispatch(request_id, method, params)

    def serve(self, stdin: TextIO | None = None, stderr: TextIO | None = None) -> int:
        """启动后台读线程 + 主线程顺序执行；EOF / 非法 JSON 都明确处理。"""
        src = stdin or sys.stdin
        err = stderr or self.err
        inbox: queue.Queue[str | None] = queue.Queue()

        def reader() -> None:
            for line in src:
                inbox.put(line)
            inbox.put(None)

        thread = threading.Thread(target=reader, name="rpc-stdin-reader",
                                  daemon=True)
        thread.start()
        count = 0
        while True:
            line = inbox.get()
            if line is None:
                break
            text = line.strip()
            if not text:
                continue
            try:
                msg = json.loads(text)
            except json.JSONDecodeError as exc:
                self.emit(f"bad-{count}", "error",
                          {"code": "INVALID_JSON", "message": str(exc),
                           "note": "协议不兼容不能静默继续（43.1 I-B）"})
                continue
            if not isinstance(msg, dict):
                self.emit(f"bad-{count}", "error", {"code": "INVALID_ENVELOPE"})
                continue
            self.handle(msg)
            count += 1
        _log(f"EOF; handled {count} envelopes", err)
        return 0


def serve(root: str = ".") -> int:
    return ComputeCore(root=root).serve()
