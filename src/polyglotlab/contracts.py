"""数据契约（白皮书 5.2 / 5.3 / 40.1 / 40.2）。

本模块是纯数据类型层：不导入任何具体求解器，不依赖 UI 或数据库（38 章依赖方向）。
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any

PROTOCOL_VERSION = "1.0"
SCHEMA_VERSION = "1.0.0"
IR_SCHEMA_VERSION = "graph-ir/1.0"
RESULT_SCHEMA_VERSION = "result-envelope/1.0"

# 图着色的语义契约（1.1 / 6.1 / 9 第 1 周）：先定数学含义再选后端。
SEMANTIC_CONTRACT = {
    "family": "graph-coloring",
    "mode": "decision",
    "statement": (
        "有限无向简单图 G=(V,E)，颜色域 {0..k-1}。"
        "求赋值 c: V -> {0..k-1}，使得对每条边 (u,v) 属于 E 都有 c(u) != c(v)。"
    ),
    "sat_meaning": "存在至少一个合法着色",
    "unsat_meaning": (
        "不存在合法着色。佐证优先级：DRAT/LRAT 机检证明证书（V4，无规模上限）"
        "> 小规模独立穷举（V4 回退）；见 6.3 / 19.1 / 第四十九、五十轮。"
    ),
    # 第 50 轮：G3 spike 通过把「SAT 证书导出」从 not_in_scope 正式移入。
    # 注意「最优性证明」（min_colors 的 V3）仍不在范围：机检证明的是「给定 k 下
    # 无解/有解」，不等于证明 k 是最小色数。
    "not_in_scope": ["min_colors 优化", "最优性证明"],
    "certificate_evidence": {
        "sat": "求解器 witness → 项目 verify_solution 逐边检查（V1，独立 lowering）",
        "unsat": "求解器输出 DRAT/LRAT 证明 → 独立检查器 drat-trim 验证 + 反例守卫（V4）",
        "schema": "polyglotlab-unsat-certificate/1.0",
        "note": "证书由独立程序验证，解算器自证（如 CaDiCaL --checkproof）不作为证据",
    },
}


class ResultStatus(str, Enum):
    SAT = "SAT"
    UNSAT = "UNSAT"
    OPTIMAL = "OPTIMAL"
    FEASIBLE = "FEASIBLE"
    UNKNOWN = "UNKNOWN"
    TIMEOUT = "TIMEOUT"
    ERROR = "ERROR"
    UNSUPPORTED = "UNSUPPORTED"


class EvidenceLevel(str, Enum):
    V1 = "V1"          # 解见证验证
    V2 = "V2"          # 小规模完备对照
    V3 = "V3"          # 最优性验证（本版不产生）
    V4 = "V4"          # UNSAT corroboration（DRAT/LRAT 机检证明优先，有限域穷举回退）
    UNVERIFIED = "UNVERIFIED"


class PolyglotError(Exception):
    """基础异常。"""


class ProblemValidationError(PolyglotError):
    def __init__(self, diagnostics: list[dict]):
        self.diagnostics = diagnostics
        super().__init__("; ".join(d["message"] for d in diagnostics))


@dataclass(frozen=True)
class Diagnostic:
    diagnostic_id: str
    stage: str
    severity: str
    message: str
    field: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class ProblemSpec:
    schema_version: str
    problem_id: str
    family: str
    mode: str
    colors: int
    nodes: tuple[str, ...]
    edges: tuple[tuple[str, str], ...]
    seed: int
    source_path: str
    source_hash: str
    raw: dict

    def to_dict(self) -> dict:
        d = asdict(self)
        d["nodes"] = list(self.nodes)
        d["edges"] = [list(e) for e in self.edges]
        return d


@dataclass(frozen=True)
class GraphIR:
    domain_name: str
    ir_schema_version: str
    problem_id: str
    problem_hash: str
    semantic_contract_hash: str
    nodes: tuple[str, ...]
    edges: tuple[tuple[str, str], ...]
    num_colors: int
    mode: str
    seed: int
    source_provenance: dict

    def to_dict(self) -> dict:
        d = asdict(self)
        d["nodes"] = list(self.nodes)
        d["edges"] = [list(e) for e in self.edges]
        return d


@dataclass
class SolverResult:
    run_id: str
    problem_id: str
    problem_hash: str
    backend: dict
    status: ResultStatus
    solution: dict | None
    objective: float | None
    metrics: dict
    verification: dict
    seed: int
    parameters: dict
    schema_version: str = RESULT_SCHEMA_VERSION
    logs_path: str | None = None
    raw_result_ref: str | None = None
    diagnostics: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["status"] = self.status.value
        return d


@dataclass
class VerificationReport:
    status: str                 # PASS / FAIL / NOT_APPLICABLE / UNVERIFIED
    method: str
    evidence_level: EvidenceLevel
    details: dict = field(default_factory=dict)
    limitations: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["evidence_level"] = self.evidence_level.value
        return d


def canonical_bytes(obj: Any) -> bytes:
    """规范化序列化：禁止依赖 dict 临时顺序 / 对象地址（14.2）。"""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def content_hash(obj: Any) -> str:
    return "sha256:" + sha256_hex(canonical_bytes(obj))


def file_hash(path: str) -> str:
    with open(path, "rb") as f:
        return "sha256:" + sha256_hex(f.read())


def jsonl_envelope(message_type: str, payload: dict, *, task_id: str | None = None,
                   message_id: str, timestamp: str, schema_version: str = SCHEMA_VERSION) -> dict:
    """40.1 JSONL 消息封套；大对象一律通过 ArtifactRef 引用，不塞进消息。"""
    return {
        "protocol_version": PROTOCOL_VERSION,
        "message_type": message_type,
        "message_id": message_id,
        "task_id": task_id,
        "timestamp": timestamp,
        "schema_version": schema_version,
        "payload": payload,
    }


# ── 第二个问题族：关系可达性（白皮书 9 章「每阶段只设一个主攻问题族」） ──
REACHABILITY_IR_VERSION = "reachability-ir/1.0"

REACHABILITY_SEMANTIC_CONTRACT = {
    "family": "reachability",
    "mode": "decision",
    "statement": (
        "有限有向图 G=(V,E)，给定源点 s 与目标点 t。"
        "问是否存在从 s 到 t 的有向路径（允许长度为 0，即 s=t 时视为可达）。"
    ),
    "sat_meaning": "存在有向路径；后端须返回路径见证 witness={'path': [s, ..., t]}",
    "unsat_meaning": "不存在有向路径（需独立传递闭包佐证，见 6.3 / 19.1）",
    "not_in_scope": ["最短路径长度优化", "全可达对导出", "增量维护", "证明证书导出", "带权图"],
    "status_mapping": "SAT=可达 / UNSAT=不可达；复用 ResultStatus 但语义由本契约定义",
}


@dataclass(frozen=True)
class ReachabilitySpec:
    schema_version: str
    problem_id: str
    family: str
    mode: str
    nodes: tuple[str, ...]
    edges: tuple[tuple[str, str], ...]
    source: str
    target: str
    seed: int
    source_path: str
    source_hash: str
    raw: dict

    def to_dict(self) -> dict:
        d = asdict(self)
        d["nodes"] = list(self.nodes)
        d["edges"] = [list(e) for e in self.edges]
        return d


@dataclass(frozen=True)
class ReachabilityIR:
    domain_name: str
    ir_schema_version: str
    problem_id: str
    problem_hash: str
    semantic_contract_hash: str
    nodes: tuple[str, ...]
    edges: tuple[tuple[str, str], ...]   # 有向，保留 (u,v) 方向
    source: str
    target: str
    mode: str
    seed: int
    source_provenance: dict

    def to_dict(self) -> dict:
        d = asdict(self)
        d["nodes"] = list(self.nodes)
        d["edges"] = [list(e) for e in self.edges]
        return d
