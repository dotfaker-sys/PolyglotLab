"""阶段 I · JSONL Worker 协议（worker-protocol/1.0）。

每行一个 JSON 对象；平台与 Worker 只通过 stdin/stdout 交换这些行。
设计纪律：
  - 版本、类型、序号、时间戳是强制信封字段，缺一即报错，不静默补默认值。
  - 坏行、未知类型、乱序 seq、缺 done 终帧都必须显式报错，绝不静默丢弃。
  - payload 中的换行由 json.dumps 转义为 \\n，因此永远保持「一行一消息」。
"""
from __future__ import annotations

import json
from datetime import UTC, datetime

PROTOCOL_VERSION = "worker-protocol/1.0"

MESSAGE_TYPES = frozenset({
    "request",   # 平台 → Worker：一次任务
    "started",   # Worker → 平台：已就绪
    "log",       # Worker → 平台：诊断/进度
    "result",    # Worker → 平台：任务结果（可多次）
    "error",     # Worker → 平台：任务级错误（不替代进程退出码）
    "done",      # Worker → 平台：终帧，必须且只能有一条
})

_ENVELOPE = ("v", "type", "worker_id", "seq", "ts")

# 每种类型的强制 payload 字段
_REQUIRED_PAYLOAD: dict[str, tuple[str, ...]] = {
    "request": ("op",),
    "started": (),
    "log": ("message",),
    "result": ("op", "exit_code", "stdout", "stderr"),
    "error": ("message",),
    "done": ("final_status",),
}


class WorkerProtocolError(ValueError):
    """协议违规：调用方必须显式处理，不得吞掉。"""


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def envelope(worker_id: str, msg_type: str, seq: int, **payload) -> dict:
    """构造一条消息；字段校验与 encode 保持一致。"""
    if msg_type not in MESSAGE_TYPES:
        raise WorkerProtocolError(f"UNKNOWN_MESSAGE_TYPE: {msg_type!r}")
    if not isinstance(worker_id, str) or not worker_id:
        raise WorkerProtocolError("INVALID_WORKER_ID")
    if not isinstance(seq, int) or isinstance(seq, bool) or seq < 0:
        raise WorkerProtocolError(f"INVALID_SEQ: {seq!r}")
    msg = {"v": PROTOCOL_VERSION, "type": msg_type, "worker_id": worker_id,
           "seq": seq, "ts": _utc_now()}
    msg.update(payload)
    validate(msg)
    return msg


def validate(msg: dict) -> None:
    """严格校验一条已解码消息；任何不合规都抛 WorkerProtocolError。"""
    if not isinstance(msg, dict):
        raise WorkerProtocolError("MESSAGE_NOT_OBJECT")
    for key in _ENVELOPE:
        if key not in msg:
            raise WorkerProtocolError(f"MISSING_ENVELOPE_FIELD: {key}")
    if msg["v"] != PROTOCOL_VERSION:
        raise WorkerProtocolError(f"VERSION_MISMATCH: {msg['v']!r} != {PROTOCOL_VERSION}")
    if msg["type"] not in MESSAGE_TYPES:
        raise WorkerProtocolError(f"UNKNOWN_MESSAGE_TYPE: {msg['type']!r}")
    if not isinstance(msg["worker_id"], str) or not msg["worker_id"]:
        raise WorkerProtocolError("INVALID_WORKER_ID")
    if not isinstance(msg["seq"], int) or isinstance(msg["seq"], bool) or msg["seq"] < 0:
        raise WorkerProtocolError(f"INVALID_SEQ: {msg['seq']!r}")
    if not isinstance(msg["ts"], str) or not msg["ts"]:
        raise WorkerProtocolError("INVALID_TS")
    for key in _REQUIRED_PAYLOAD[msg["type"]]:
        if key not in msg:
            raise WorkerProtocolError(f"MISSING_PAYLOAD_FIELD: {msg['type']}.{key}")


def encode(msg: dict) -> str:
    """编码为单行 JSONL（末尾带换行）。"""
    validate(msg)
    return json.dumps(msg, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")) + "\n"


def decode(line: str) -> dict:
    """解码单行；空行、非法 JSON、缺字段都抛错。"""
    if line is None:
        raise WorkerProtocolError("EMPTY_LINE")
    text = line.rstrip("\r\n")
    if not text.strip():
        raise WorkerProtocolError("EMPTY_LINE")
    try:
        obj = json.loads(text)
    except json.JSONDecodeError as exc:
        raise WorkerProtocolError(f"INVALID_JSON: {exc.msg}") from exc
    validate(obj)
    return obj


def parse_stream(text: str) -> tuple[list[dict], list[dict]]:
    """解析一段 stdout 文本为 (消息列表, 错误列表)。

    错误不静默丢弃：每条坏行记录行号与原因。另检查 seq 严格递增、
    worker_id 一致、终帧 done 唯一且位于末尾。
    """
    messages: list[dict] = []
    errors: list[dict] = []
    for lineno, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            messages.append(decode(line))
        except WorkerProtocolError as exc:
            errors.append({"line": lineno, "error": str(exc), "raw": line[:200]})

    if not messages:
        errors.append({"line": 0, "error": "NO_MESSAGES", "raw": ""})
        return messages, errors

    wid = messages[0]["worker_id"]
    prev_seq = -1
    done_positions = []
    for idx, msg in enumerate(messages):
        if msg["worker_id"] != wid:
            errors.append({"line": idx + 1, "error": "WORKER_ID_DRIFT", "raw": ""})
        if msg["seq"] <= prev_seq:
            errors.append({"line": idx + 1,
                           "error": f"SEQ_NOT_INCREASING: {msg['seq']} <= {prev_seq}",
                           "raw": ""})
        prev_seq = msg["seq"]
        if msg["type"] == "done":
            done_positions.append(idx)

    if len(done_positions) != 1:
        errors.append({"line": 0, "error": f"DONE_FRAME_COUNT={len(done_positions)} (must be 1)",
                       "raw": ""})
    elif done_positions[0] != len(messages) - 1:
        errors.append({"line": 0, "error": "DONE_NOT_LAST", "raw": ""})

    return messages, errors


def last_result(messages: list[dict]) -> dict | None:
    """取最后一条 result 帧；没有就返回 None。"""
    for msg in reversed(messages):
        if msg["type"] == "result":
            return msg
    return None
