"""阶段 I 工作包：JSONL Worker 协议 / 进程生命周期 / 资源观测 / Artifact 管理。

对应《PolyglotLab 白皮书 v1.7》施工流程第 8 节第 3 项。
本包只提供平台侧基础设施，不替代任何后端 Adapter 的求解语义与独立验证器。
"""
from .artifacts import ArtifactStore, sha256_bytes
from .protocol import (
    PROTOCOL_VERSION,
    WorkerProtocolError,
    decode,
    encode,
    envelope,
    last_result,
    parse_stream,
    validate,
)
from .runner import (
    COMPLETED,
    KILLED,
    PROTOCOL_ERROR,
    SPAWN_ERROR,
    TIMEOUT,
    ResourceObservation,
    WorkerOutcome,
    WorkerRunner,
    default_task_cmd,
)

__all__ = [
    "COMPLETED",
    "KILLED",
    "PROTOCOL_ERROR",
    "PROTOCOL_VERSION",
    "SPAWN_ERROR",
    "TIMEOUT",
    "ArtifactStore",
    "ResourceObservation",
    "WorkerOutcome",
    "WorkerProtocolError",
    "WorkerRunner",
    "decode",
    "default_task_cmd",
    "encode",
    "envelope",
    "last_result",
    "parse_stream",
    "sha256_bytes",
    "validate",
]
