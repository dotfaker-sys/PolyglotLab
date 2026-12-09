"""阶段 IV 工作包（43.4）：Benchmark Registry、Evaluation Protocol、
Ranking Engine。原始 run 不可追溯则不发布排名。"""
from __future__ import annotations

import hashlib
import json
from typing import cast

from .dataset import dataset_manifest


class BenchmarkRegistry:
    """IV-A：来源 / 许可 / 哈希不完整不进入正式榜单。"""

    def __init__(self) -> None:
        self._items: dict[str, dict] = {}

    def register(self, name: str, *, instances: list[dict], source_url: str,
                 license_expression: str, content_hash: str,
                 version: str = "1.0.0", split: dict | None = None) -> dict:
        if not instances or not source_url or not license_expression or not content_hash:
            return {"status": "FAIL", "reason": "INCOMPLETE_PROVENANCE",
                    "note": "来源/许可/哈希不完整不进入正式榜单（43.4 IV-A）"}
        if license_expression == "UNKNOWN":
            return {"status": "FAIL", "reason": "LICENSE_UNKNOWN"}
        mf = dataset_manifest(
            dataset_id=name, version=version, source_url=source_url,
            source_name=name, license_expression=license_expression,
            downloaded_at="2026-12-09", snapshot_date="2026-12-09",
            content_hash=content_hash, preprocessing_version="generated-seeded/1.0",
            split_manifest=split or {"train": 0, "dev": 0, "test": 0, "hidden": 0,
                                     "seed": 0})
        if mf["status"] != "PASS":
            return mf
        self._items[name] = {"name": name, "version": version,
                             "instance_count": len(instances),
                             "content_hash": content_hash,
                             "license": license_expression,
                             "split": mf["fields"]["split_manifest"],
                             "dataset_manifest": mf}
        return {"status": "PASS", "entry": dict(self._items[name])}

    def manifest(self) -> dict:
        return {"schema": "polyglotlab-benchmark-registry/1.0",
                "entries": [dict(v) for v in sorted(self._items.values(),
                                                    key=lambda x: x["name"])]}


def evaluation_protocol(*, timeout_ms: int = 15000, threads: int = 1,
                        seed: int = 0, memory_mb: int = 1024,
                        repeats: int = 1) -> dict:
    """IV-B / 44.1：固定资源配置、随机种子、超时与重复次数。"""
    return {"schema": "polyglotlab-evaluation-protocol/1.0",
            "timeout_ms": timeout_ms, "threads": threads, "seed": seed,
            "memory_mb": memory_mb, "repeats": repeats,
            "warmup": "fixed", "environment_locked": True,
            "note": "不同运行条件不具备可比性时分榜（43.4 IV-B）",
            "protocol_hash": hashlib.sha256(json.dumps(
                {"t": timeout_ms, "th": threads, "s": seed, "m": memory_mb,
                 "r": repeats}, sort_keys=True).encode("utf-8")).hexdigest()[:16]}


def rank(runs: list[dict]) -> dict:
    """IV-D：排行榜必须由可审计的原始 run 重算；缺原始记录即拒绝。"""
    if not runs:
        return {"status": "FAIL", "reason": "NO_RUNS"}
    bad = [r.get("run_id", "?") for r in runs
           if not r.get("raw_run_ref") or not r.get("verified")]
    if bad:
        return {"status": "FAIL", "reason": "RAW_RUN_NOT_TRACEABLE_OR_UNVERIFIED",
                "run_ids": bad,
                "note": "原始 run 不可追溯则不发布排名（43.4 IV-D）"}
    totals: dict[str, list[float]] = {}
    for r in runs:
        totals.setdefault(str(r["backend"]), []).append(float(r["total_ms"]))
    table = [{"backend": k, "n": len(v), "median_ms": sorted(v)[len(v) // 2],
              "mean_ms": round(sum(v) / len(v), 3)}
             for k, v in sorted(totals.items())]
    table.sort(key=lambda x: float(cast("float", x["median_ms"])))
    return {"status": "PASS", "schema": "polyglotlab-ranking/1.0",
            "table": table, "run_count": len(runs),
            "recomputed_from": sorted(str(r["raw_run_ref"]) for r in runs),
            "honest_boundary": [
                "这是从原始 run 重算的中位耗时表，不构成求解器优劣结论",
                "无独立验证器的解不计可信解质量（43.4 IV-C）"]}
