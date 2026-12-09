"""阶段 I · 独立 Worker 入口：python -m polyglotlab.worker.task

从 stdin 逐行读 request 帧，向 stdout 逐行写 started / log / result / done 帧。
stdout **只允许 JSONL**；后端原始输出（含换行、TSV）一律塞进 result 的
stdout/stderr 字段由 json.dumps 转义，因此不会破坏「一行一消息」。

支持的 op：
  - echo：协议自测，回显 payload
  - souffle：用 request 指定的 exe 执行一段 Datalog 程序（真实子进程）

Worker 不解释求解语义（不判定 SAT/UNSAT）；语义归 adapter 与独立验证器。
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
import uuid

from . import protocol

WORKER_ID = f"pl-worker-{uuid.uuid4().hex[:8]}"
_seq = 0


def _emit(msg_type: str, **payload) -> None:
    global _seq
    line = protocol.encode(protocol.envelope(WORKER_ID, msg_type, _seq, **payload))
    sys.stdout.write(line)
    sys.stdout.flush()
    _seq += 1


def _merged_env(patch: dict | None) -> dict:
    env = dict(os.environ)
    if not patch:
        return env
    for key, value in patch.items():
        if key in ("LD_LIBRARY_PATH", "PATH") and env.get(key):
            env[key] = str(value) + os.pathsep + env[key]
        else:
            env[key] = str(value)
    return env


def _run_souffle(req: dict) -> dict:
    program = req.get("program")
    exe = req.get("exe")
    if not isinstance(program, str) or not program:
        raise ValueError("MISSING_PROGRAM")
    if not isinstance(exe, str) or not os.path.isfile(exe):
        raise ValueError(f"EXE_NOT_FOUND: {exe!r}")
    timeout_ms = int(req.get("timeout_ms", 0) or 0)

    with tempfile.TemporaryDirectory(prefix="pl_worker_souffle_") as d:
        path = os.path.join(d, "program.dl")
        with open(path, "w", encoding="utf-8") as f:
            f.write(program)
        try:
            proc = subprocess.run(
                [exe, "-D-", path], capture_output=True, text=True,
                env=_merged_env(req.get("env_patch")),
                timeout=(max(1, timeout_ms) / 1000.0) if timeout_ms else None,
                check=False,
            )
            return {"op": "souffle", "exit_code": proc.returncode,
                    "stdout": proc.stdout, "stderr": proc.stderr,
                    "internal_timeout": False}
        except subprocess.TimeoutExpired:
            # 进程组由 Runner 负责最终收割；这里只如实标注，不伪造结果
            return {"op": "souffle", "exit_code": None,
                    "stdout": "", "stderr": "INTERNAL_TIMEOUT",
                    "internal_timeout": True}


def _handle(req: dict) -> dict:
    op = req.get("op")
    if op == "echo":
        return {"op": "echo", "exit_code": 0,
                "stdout": str(req.get("payload", "")), "stderr": ""}
    if op == "souffle":
        return _run_souffle(req)
    if op == "sleep":
        # 故障注入用：制造一个必须被 Runner 进程组收割的长任务
        seconds = float(req.get("seconds", 5))
        time.sleep(seconds)
        return {"op": "sleep", "exit_code": 0, "stdout": "awake", "stderr": ""}
    raise ValueError(f"UNSUPPORTED_OP: {op!r}")


def main() -> int:
    _emit("started", runtime="python", pid=os.getpid(),
          note="JSONL worker ready; stdout is protocol-only")
    requests = 0
    results = 0
    errors = 0
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            msg = protocol.decode(line)
        except protocol.WorkerProtocolError as exc:
            _emit("error", message=f"BAD_REQUEST_LINE: {exc}")
            errors += 1
            continue
        if msg["type"] != "request":
            _emit("error", message=f"UNEXPECTED_FRAME: {msg['type']}")
            errors += 1
            continue
        requests += 1
        _emit("log", message=f"dispatch op={msg.get('op')!r}")
        try:
            payload = _handle(msg)
        except Exception as exc:  # noqa: BLE001 - 容错降级：后端/证据不可用时返回明确状态而非崩溃（8.3 证据门禁约定）
            _emit("error", message=f"TASK_FAILED: {exc!r}")
            errors += 1
            continue
        _emit("result", **payload)
        results += 1

    _emit("done", final_status="COMPLETED" if errors == 0 else "COMPLETED_WITH_ERRORS",
          requests=requests, results=results, errors=errors)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
