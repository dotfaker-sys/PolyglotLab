"""阶段 I · Artifact 管理：原子提交 + 内容哈希 + 篡改检测。

与 experiment.py 的 Bundle 是两层：Bundle 是正式实验证据（不可变）；
ArtifactStore 是 Worker 运行期产物（事件流、观测、原始输出）的可重放快照。
两者都用「临时目录写全 → 校验 → os.replace 原子提交」，但互不覆盖。

纪律：已存在的 run_id 一律拒绝提交（FileExistsError），绝不原地改写。
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import UTC, datetime

from ..checksums import ChecksumLineError, parse_checksum_line
from . import protocol

CHECKSUM_NAME = "checksums.sha256"
MANIFEST_NAME = "manifest.json"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _as_bytes(value) -> bytes:
    if isinstance(value, bytes):
        return value
    if isinstance(value, str):
        return value.encode("utf-8")
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      indent=2).encode("utf-8") + b"\n"


class ArtifactStore:
    """root/<run_id>/ 是一个不可变快照目录。"""

    def __init__(self, root: str):
        self.root = os.path.abspath(root)
        os.makedirs(self.root, exist_ok=True)

    def path(self, run_id: str) -> str:
        return os.path.join(self.root, run_id)

    def commit(self, run_id: str, files: dict[str, object],
               metadata: dict | None = None) -> dict:
        final = self.path(run_id)
        if os.path.exists(final):
            raise FileExistsError(f"artifact 快照已存在，禁止原地覆盖: {final}")

        tmp = tempfile.mkdtemp(prefix=f".tmp-{run_id}-", dir=self.root)
        written: list[str] = []
        for raw_rel, value in files.items():
            rel = raw_rel.replace("\\", "/").lstrip("/")
            if not rel or ".." in rel.split("/"):
                raise ValueError(f"UNSAFE_ARTIFACT_PATH: {rel!r}")
            target = os.path.join(tmp, rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "wb") as f:
                f.write(_as_bytes(value))
            written.append(rel)

        manifest = {
            "artifact_schema": "polyglotlab-worker-artifact/1.0",
            "worker_protocol": protocol.PROTOCOL_VERSION,
            "run_id": run_id,
            "created_at": datetime.now(UTC).isoformat(),
            "file_count": len(written),
            "files": sorted(written),
            "metadata": metadata or {},
            "immutable": True,
        }
        with open(os.path.join(tmp, MANIFEST_NAME), "wb") as f:
            f.write(_as_bytes(manifest))
        written.append(MANIFEST_NAME)

        lines = []
        for rel in sorted(written):
            with open(os.path.join(tmp, rel), "rb") as f:
                lines.append(f"{sha256_bytes(f.read())}  {rel}\n")
        with open(os.path.join(tmp, CHECKSUM_NAME), "w", encoding="utf-8") as f:
            f.writelines(lines)

        os.replace(tmp, final)
        return {"status": "COMMITTED", "path": final,
                "file_count": len(written) + 1, "manifest": manifest}

    def verify(self, run_id: str) -> dict:
        """重放校验：清单存在、文件齐全、哈希逐项一致、无多余未登记文件。"""
        base = self.path(run_id)
        cs = os.path.join(base, CHECKSUM_NAME)
        if not os.path.isfile(cs):
            return {"status": "FAIL", "reason": "MISSING_CHECKSUM_FILE"}
        expected: dict[str, str] = {}
        with open(cs, encoding="utf-8") as f:
            for raw_line in f:
                line = raw_line.rstrip("\n")
                if not line:
                    continue
                try:
                    h, rel = parse_checksum_line(line)
                except ChecksumLineError as exc:
                    return {"status": "FAIL", "reason": exc.reason,
                            "line": exc.line}
                expected[rel] = h

        actual = set()
        for root, _, names in os.walk(base):
            for n in names:
                rel = os.path.relpath(os.path.join(root, n), base).replace(os.sep, "/")
                if rel != CHECKSUM_NAME:
                    actual.add(rel)

        missing = sorted(set(expected) - actual)
        extra = sorted(actual - set(expected))
        mismatched = []
        for rel in sorted(set(expected) & actual):
            with open(os.path.join(base, rel), "rb") as f:
                if sha256_bytes(f.read()) != expected[rel]:
                    mismatched.append(rel)

        ok = not missing and not extra and not mismatched
        return {
            "status": "PASS" if ok else "FAIL",
            "checked_files": len(expected),
            "missing": missing, "unregistered": extra, "hash_mismatches": mismatched,
        }

    def read_manifest(self, run_id: str) -> dict:
        with open(os.path.join(self.path(run_id), MANIFEST_NAME), encoding="utf-8") as f:
            return json.load(f)
