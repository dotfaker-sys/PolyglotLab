"""阶段 I · Worker 进程生命周期 + 资源观测。

职责边界：
  - 只管「怎么起、怎么等、怎么收、怎么量」，不解释求解结果语义。
  - 超时走 SIGTERM → 宽限期 → SIGKILL 整个进程组（start_new_session），
    绝不把 TIMEOUT 推断成 UNSAT；KILLED 也不伪装成正常完成。
  - 资源观测用 psutil 采样子进程（含线程数、峰值 RSS、CPU 时间）；
    psutil 不可用时降级为 wall_time + samples=0，并显式标 DEGRADED，不伪造数值。
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field

from . import protocol

try:
    import psutil
except ImportError:  # 显式降级，不假装观测过
    psutil = None

COMPLETED = "COMPLETED"
TIMEOUT = "TIMEOUT"
KILLED = "KILLED"
SPAWN_ERROR = "SPAWN_ERROR"
PROTOCOL_ERROR = "PROTOCOL_ERROR"

TERMINAL_STATUSES = frozenset({COMPLETED, TIMEOUT, KILLED, SPAWN_ERROR, PROTOCOL_ERROR})


def _src_path() -> str:
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def default_task_cmd() -> list[str]:
    """默认 Worker 入口：独立 Python 进程跑 polyglotlab.worker.task。"""
    return [sys.executable, "-u", "-m", "polyglotlab.worker.task"]


@dataclass
class ResourceObservation:
    wall_time_ms: float
    sample_count: int = 0
    peak_rss_bytes: int | None = None
    cpu_user_s: float | None = None
    cpu_system_s: float | None = None
    max_threads: int | None = None
    observation_mode: str = "PSUTIL_SAMPLED"

    def to_dict(self) -> dict:
        return {
            "wall_time_ms": round(self.wall_time_ms, 3),
            "sample_count": self.sample_count,
            "peak_rss_bytes": self.peak_rss_bytes,
            "cpu_user_s": (round(self.cpu_user_s, 6) if self.cpu_user_s is not None else None),
            "cpu_system_s": (round(self.cpu_system_s, 6) if self.cpu_system_s is not None else None),
            "max_threads": self.max_threads,
            "observation_mode": self.observation_mode,
        }


@dataclass
class WorkerOutcome:
    worker_id: str
    status: str
    exit_code: int | None = None
    stdout: str = ""
    stderr: str = ""
    wall_time_ms: float = 0.0
    signal_used: str | None = None
    resources: ResourceObservation = field(default_factory=lambda: ResourceObservation(0.0))
    events: list[dict] = field(default_factory=list)
    protocol_errors: list[dict] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict:
        return {
            "worker_id": self.worker_id,
            "status": self.status,
            "exit_code": self.exit_code,
            "stdout_bytes": len(self.stdout.encode("utf-8")),
            "stderr_bytes": len(self.stderr.encode("utf-8")),
            "wall_time_ms": round(self.wall_time_ms, 3),
            "signal_used": self.signal_used,
            "resources": self.resources.to_dict(),
            "event_count": len(self.events),
            "event_types": [e["type"] for e in self.events],
            "protocol_errors": self.protocol_errors,
            "error": self.error,
            "protocol_version": protocol.PROTOCOL_VERSION,
        }


class _Sampler(threading.Thread):
    """后台采样；进程退出即停，不阻塞主流程。"""

    def __init__(self, pid: int, interval_s: float = 0.02):
        super().__init__(daemon=True)
        self.pid = pid
        self.interval_s = interval_s
        self.stop = threading.Event()
        self.samples = 0
        self.peak_rss = 0
        self.cpu_user = 0.0
        self.cpu_system = 0.0
        self.max_threads = 0
        self.ok = False

    def run(self) -> None:
        if psutil is None:
            return
        try:
            proc = psutil.Process(self.pid)
        except Exception:  # noqa: BLE001 - 容错降级：后端/证据不可用时返回明确状态而非崩溃（8.3 证据门禁约定）
            return
        self.ok = True
        while not self.stop.is_set():
            try:
                with proc.oneshot():
                    rss = proc.memory_info().rss
                    ct = proc.cpu_times()
                    th = proc.num_threads()
                self.samples += 1
                self.peak_rss = max(self.peak_rss, rss)
                self.cpu_user = max(self.cpu_user, ct.user)
                self.cpu_system = max(self.cpu_system, ct.system)
                self.max_threads = max(self.max_threads, th)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                break
            except Exception:  # noqa: BLE001 - 容错降级：后端/证据不可用时返回明确状态而非崩溃（8.3 证据门禁约定）
                break
            self.stop.wait(self.interval_s)


class WorkerRunner:
    """起一个独立 Worker 进程，通过 stdin/stdout 交换 JSONL 消息。"""

    def __init__(
        self,
        worker_id: str,
        *,
        cmd: list[str] | None = None,
        requests: list[dict] | None = None,
        env: dict | None = None,
        cwd: str | None = None,
        # 与 RunConfig 默认一致（第 23 轮）；实际调用均由 adapter 显式传入
        timeout_ms: int = 15000,
        kill_grace_ms: int = 300,
    ):
        self.worker_id = worker_id
        self.cmd = list(cmd) if cmd else default_task_cmd()
        self.requests = list(requests or [])
        self.timeout_ms = timeout_ms
        self.kill_grace_ms = kill_grace_ms
        self.cwd = cwd

        merged = dict(os.environ)
        # 保证子进程能 import polyglotlab（不依赖调用方 shell 的 PYTHONPATH）
        src = _src_path()
        old = merged.get("PYTHONPATH", "")
        merged["PYTHONPATH"] = src + (os.pathsep + old if old else "")
        if env:
            merged.update({k: str(v) for k, v in env.items()})
        self.env = merged

    def _payload(self) -> str:
        lines = []
        for seq, req in enumerate(self.requests):
            msg = dict(req)
            msg.setdefault("op", "echo")
            lines.append(protocol.encode(protocol.envelope(
                self.worker_id, "request", seq, **{
                    k: v for k, v in msg.items()
                    if k not in ("v", "type", "worker_id", "seq", "ts")
                })))
        return "".join(lines)

    def _kill_group(self, proc: subprocess.Popen) -> str:
        """先 TERM 整组，宽限期后 KILL 整组；返回实际用过的信号名。

        第 84 轮：Windows 无 getpgid/killpg → 退化为单进程终止并如实返回其名字。
        """
        if not hasattr(os, "getpgid") or not hasattr(os, "killpg"):
            # Windows：进程组语义不同；直接杀进程，信号名如实标注。
            try:
                proc.terminate()
                proc.wait(timeout=max(0.01, self.kill_grace_ms / 1000.0))
                return "TERMINATE"
            except subprocess.TimeoutExpired:
                proc.kill()
                return "KILL"
        used = []
        try:
            pgid = os.getpgid(proc.pid)
        except ProcessLookupError:
            return "NONE"
        grace_s = max(0.01, self.kill_grace_ms / 1000.0)
        for sig, name in ((signal.SIGTERM, "SIGTERM"), (signal.SIGKILL, "SIGKILL")):
            try:
                os.killpg(pgid, sig)
                used.append(name)
            except ProcessLookupError:
                break
            try:
                proc.wait(timeout=grace_s)
                break
            except subprocess.TimeoutExpired:
                continue
        return "+".join(used) if used else "NONE"

    def run(self) -> WorkerOutcome:
        t0 = time.monotonic()
        try:
            proc = subprocess.Popen(
                self.cmd,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, env=self.env, cwd=self.cwd,
                start_new_session=True,
            )
        except Exception as exc:  # noqa: BLE001 - 容错降级：后端/证据不可用时返回明确状态而非崩溃（8.3 证据门禁约定）
            return WorkerOutcome(
                worker_id=self.worker_id, status=SPAWN_ERROR,
                wall_time_ms=(time.monotonic() - t0) * 1000.0,
                error=f"SPAWN_FAILED: {exc!r}")

        sampler = _Sampler(proc.pid)
        sampler.start()

        payload = self._payload()
        stdout = stderr = ""
        timed_out = False
        signal_used = None
        try:
            stdout, stderr = proc.communicate(input=payload,
                                              timeout=max(0.001, self.timeout_ms / 1000.0))
        except subprocess.TimeoutExpired:
            timed_out = True
            signal_used = self._kill_group(proc)
            try:
                stdout, stderr = proc.communicate(timeout=2.0)
            except subprocess.TimeoutExpired:
                stdout = stderr = ""
        finally:
            sampler.stop.set()
            sampler.join(timeout=1.0)

        wall_ms = (time.monotonic() - t0) * 1000.0
        if sampler.ok and sampler.samples > 0:
            res = ResourceObservation(
                wall_time_ms=wall_ms, sample_count=sampler.samples,
                peak_rss_bytes=sampler.peak_rss,
                cpu_user_s=sampler.cpu_user, cpu_system_s=sampler.cpu_system,
                max_threads=sampler.max_threads,
                observation_mode="PSUTIL_SAMPLED")
        else:
            res = ResourceObservation(
                wall_time_ms=wall_ms, sample_count=0,
                observation_mode="DEGRADED_WALLTIME_ONLY" if psutil is None
                else "DEGRADED_NO_SAMPLES")

        events, perrors = protocol.parse_stream(stdout)
        status = COMPLETED
        error = None
        if timed_out:
            status = TIMEOUT
            error = f"Worker 超出 {self.timeout_ms}ms 预算；进程组已收，绝不推断为 UNSAT"
        elif proc.returncode is not None and proc.returncode < 0:
            status = KILLED
            error = f"Worker 被信号终止 returncode={proc.returncode}"
        elif perrors:
            status = PROTOCOL_ERROR
            error = f"JSONL 协议违规 {len(perrors)} 处；不静默丢弃"
        elif proc.returncode != 0:
            status = PROTOCOL_ERROR
            error = f"Worker 非零退出 exit={proc.returncode} 但无协议违规；按协议错误处理"

        return WorkerOutcome(
            worker_id=self.worker_id, status=status,
            exit_code=proc.returncode, stdout=stdout, stderr=stderr,
            wall_time_ms=wall_ms, signal_used=signal_used,
            resources=res, events=events, protocol_errors=perrors, error=error)
