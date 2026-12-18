"""Experiment Store（7.4 / 14.7 / 40.2）：不可变实验包 + 校验 + SQLite 索引。

Cache 是可删除的性能层；Experiment Bundle 是正式证据，永不原地覆盖。
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from .checksums import ChecksumLineError, parse_checksum_line
from .contracts import (
    PROTOCOL_VERSION,
    SCHEMA_VERSION,
    GraphIR,
    ProblemSpec,
    SolverResult,
    VerificationReport,
    content_hash,
    sha256_hex,
)

# IR 文件名按问题族变化，verify_bundle 动态检查 ir/*_ir.json
REQUIRED_FILES = [
    "manifest.json", "environment.json", "input/problem.json",
    "lowering.json", "result.json", "verification.json", "logs/stdout.log",
    "logs/stderr.log", "report.md",
]


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _git_commit() -> str:
    """第 77 轮修复：旧写法把 `UNVERIFIED (construction sandbox has no git
    repository)` 硬编码进 manifest——而项目本身就在 git 仓库里，这句自述现场即为假。
    现读真实 HEAD；读不到时如实写明原因，仍然不臆造哈希。
    工作区有未提交改动时追加 `-dirty`，避免把脏树说成干净版本。"""
    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    try:
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo,
                              capture_output=True, text=True, timeout=10,
                              check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        return f"UNVERIFIED (git unavailable: {type(exc).__name__})"
    sha = head.stdout.strip()
    if head.returncode != 0 or not sha:
        return "UNVERIFIED (not a git worktree, or git rev-parse failed)"
    try:
        dirty = subprocess.run(["git", "status", "--porcelain"], cwd=repo,
                               capture_output=True, text=True, timeout=10,
                               check=False)
        if dirty.returncode == 0 and dirty.stdout.strip():
            return f"{sha}-dirty"
    except (OSError, subprocess.SubprocessError):
        return f"{sha}-dirty-state-unknown"
    return sha


def _write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _json(path: str, obj: dict) -> None:
    _write(path, json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def create_bundle(
    out_root: str, *, problem: ProblemSpec, ir: GraphIR, result: SolverResult,
    verification: VerificationReport, config: dict, stage_timings: dict,
    environment: dict, lowering: dict, stdout_log: str, stderr_log: str,
    report_md: str, comparison: dict | None = None,
    ir_relpath: str = "ir/graph_ir.json",
) -> tuple[str, dict]:
    os.makedirs(os.path.join(out_root, "runs"), exist_ok=True)
    final = os.path.join(out_root, "runs", result.run_id)
    if os.path.exists(final):
        raise FileExistsError(f"bundle 已存在，禁止原地覆盖: {final}")

    manifest = {
        "experiment_id": result.run_id,
        "parent_bundle_id": None,
        "bundle_version": "1.0.0",
        "protocol_version": PROTOCOL_VERSION,
        "schema_version": SCHEMA_VERSION,
        "created_at": _utc_now(),
        "dataset_ref": problem.source_path,
        "dataset_hash": problem.source_hash,
        "problem_id": problem.problem_id,
        "problem_hash": ir.problem_hash,
        "domain_ir_hash": content_hash(ir.to_dict()),
        "domain_ir_type": ir.domain_name,
        "domain_ir_schema": ir.ir_schema_version,
        "domain_ir_path": ir_relpath,
        "parameters": config,
        "seed": result.seed,
        "backend_matrix": [result.backend],
        "resource_profile": {"timeout_ms": config.get("timeout_ms"),
                             "max_nodes_explored": config.get("max_nodes_explored"),
                             "enforcement": result.metrics.get("enforcement")},
        "validation_policy": {"verifier": "independent-checker",
                              "evidence_level": verification.evidence_level.value},
        "code_version": "polyglotlab 0.1.0",
        "git_commit": _git_commit(),
        "status_semantics": "SAT/UNSAT/OPTIMAL/FEASIBLE/UNKNOWN/TIMEOUT/ERROR/UNSUPPORTED 不折叠",
    }

    tmp = tempfile.mkdtemp(prefix=f".tmp-{result.run_id}-", dir=os.path.join(out_root, "runs"))
    _json(os.path.join(tmp, "manifest.json"), manifest)
    _json(os.path.join(tmp, "environment.json"), environment)
    _json(os.path.join(tmp, "input/problem.json"), problem.raw)
    _json(os.path.join(tmp, ir_relpath), ir.to_dict())
    _json(os.path.join(tmp, "lowering.json"), lowering)
    _json(os.path.join(tmp, "result.json"), result.to_dict())
    _json(os.path.join(tmp, "verification.json"), verification.to_dict())
    _json(os.path.join(tmp, "stage_timings.json"), stage_timings)
    if comparison is not None:
        _json(os.path.join(tmp, "comparison.json"), comparison)
    _write(os.path.join(tmp, "logs/stdout.log"), stdout_log)
    _write(os.path.join(tmp, "logs/stderr.log"), stderr_log)
    _write(os.path.join(tmp, "report.md"), report_md)

    # 先写临时文件、校验后原子 rename（13.4 / 23.2）
    files = []
    for root, _, names in os.walk(tmp):
        for n in names:
            rel = os.path.relpath(os.path.join(root, n), tmp).replace(os.sep, "/")
            files.append(rel)
    lines = []
    for rel in sorted(files):
        with open(os.path.join(tmp, rel), "rb") as f:
            lines.append(f"{sha256_hex(f.read())}  {rel}\n")
    _write(os.path.join(tmp, "checksums.sha256"), "".join(lines))
    os.replace(tmp, final)
    return final, manifest


def verify_bundle(path: str) -> dict:
    """重放前校验：必需文件 + 内容哈希 + schema 版本。"""
    missing = [f for f in REQUIRED_FILES if not os.path.isfile(os.path.join(path, f))]
    ir_dir = os.path.join(path, "ir")
    ir_files = sorted(f for f in os.listdir(ir_dir) if f.endswith("_ir.json")) \
        if os.path.isdir(ir_dir) else []
    if not ir_files:
        missing.append("ir/*_ir.json")
    cs = os.path.join(path, "checksums.sha256")
    if not os.path.isfile(cs):
        missing.append("checksums.sha256")
    if missing:
        return {"status": "FAIL", "missing": missing}
    bad = []
    malformed = []
    with open(cs, encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.rstrip("\n")
            if not line:
                continue
            try:
                expected, rel = parse_checksum_line(line)
            except ChecksumLineError as exc:
                malformed.append({"reason": exc.reason, "line": exc.line})
                continue
            fp = os.path.join(path, rel)
            if not os.path.isfile(fp):
                bad.append(rel)
                continue
            with open(fp, "rb") as g:
                if sha256_hex(g.read()) != expected:
                    bad.append(rel)
    # 第 48 轮修复：manifest 是非法 JSON / 不可读时旧写法直接抛异常，
    # 使 verify_bundle 崩溃而非返回明确 FAIL。损坏 bundle 应得到
    # {"status": "FAIL", "reason": "MANIFEST_UNREADABLE"}。
    manifest: dict = {}
    manifest_reason = None
    try:
        manifest = json.loads(
            Path(os.path.join(path, "manifest.json")).read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, ValueError) as exc:
        manifest_reason = f"MANIFEST_UNREADABLE: {exc!r}"
    version_ok = manifest.get("schema_version") == SCHEMA_VERSION and \
                 manifest.get("protocol_version") == PROTOCOL_VERSION
    if manifest_reason:
        return {"status": "FAIL", "reason": manifest_reason,
                "corrupted": bad, "malformed": malformed,
                "schema_version": None, "protocol_version": None,
                "checked_files": len(Path(cs).read_text(encoding="utf-8").splitlines())}
    return {"status": "PASS" if not bad and not malformed and version_ok else "FAIL",
            "corrupted": bad, "malformed": malformed,
            "schema_version": manifest.get("schema_version"),
            "protocol_version": manifest.get("protocol_version"),
            "checked_files": len(Path(cs).read_text(encoding="utf-8").splitlines())}


class SQLiteStore:
    """单机实验元数据索引（8.2 数据层）；不判定结果是否科学正确。

    若文件系统不支持 SQLite 写事务（本施工沙盒 /data/workspace 即如此），
    按 13.1「诚实报告」降级为 JSONL 索引并显式记录原因；
    不把降级伪装成 SQLite 已生效。在支持的文件系统上自动走 SQLite。
    """

    def __init__(self, path: str):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.path = path
        self.jsonl_path = path + ".jsonl"
        self.mode = "SQLITE"
        self.fallback_reason = None
        self.conn: sqlite3.Connection | None = None
        try:
            self.conn = sqlite3.connect(path)
            self.conn.execute("""CREATE TABLE IF NOT EXISTS runs (
                run_id TEXT PRIMARY KEY, problem_hash TEXT, backend_id TEXT, status TEXT,
                verification_status TEXT, evidence_level TEXT, bundle_path TEXT, created_at TEXT)""")
            self.conn.commit()
        except sqlite3.OperationalError as exc:
            self.mode = "JSONL_FALLBACK"
            self.fallback_reason = f"sqlite3.OperationalError: {exc}；当前文件系统不支持 SQLite 写事务"
            self.conn = None
            for f in (path, path + "-journal"):
                try:
                    if os.path.isfile(f) and os.path.getsize(f) == 0:
                        os.remove(f)
                except OSError:
                    pass

    def insert(self, result: SolverResult, verification: VerificationReport, bundle_path: str) -> None:
        row = {"run_id": result.run_id, "problem_hash": result.problem_hash,
               "backend_id": result.backend.get("id"), "status": result.status.value,
               "verification_status": verification.status,
               "evidence_level": verification.evidence_level.value,
               "bundle_path": bundle_path, "created_at": _utc_now(),
               "storage_mode": self.mode, "fallback_reason": self.fallback_reason}
        if self.mode == "SQLITE":
            assert self.conn is not None
            self.conn.execute(
                "INSERT OR REPLACE INTO runs VALUES (?,?,?,?,?,?,?,?)",
                (row["run_id"], row["problem_hash"], row["backend_id"], row["status"],
                 row["verification_status"], row["evidence_level"], row["bundle_path"],
                 row["created_at"]),
            )
            self.conn.commit()
        else:
            with open(self.jsonl_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")

    def count(self) -> int:
        if self.mode == "SQLITE":
            assert self.conn is not None
            return self.conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
        if not os.path.isfile(self.jsonl_path):
            return 0
        with open(self.jsonl_path, encoding="utf-8") as f:
            return sum(1 for _ in f)

    def close(self) -> None:
        if self.conn is not None:
            self.conn.close()
