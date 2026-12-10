"""六层缓存（14 章）：L1 进程内 → L6 引用证据；执行指纹、失效矩阵、
命中不等于可信、可观测命令。缓存不参与求解语义，只加速可复现输入。"""
from __future__ import annotations

import hashlib
import json
from typing import Any

LAYERS = ("L1_IN_PROCESS", "L2_RESULT_MEMO", "L3_DISK_CONTENT_ADDRESS",
          "L4_BUNDLE_INDEX", "L5_EVIDENCE_CARD", "L6_REFERENCE_REGISTRY")

# 14.6 失效矩阵：键变更时哪些层必须失效
INVALIDATION_MATRIX = {
    "input_hash": LAYERS[:3],
    "backend_version": ("L2_RESULT_MEMO", "L3_DISK_CONTENT_ADDRESS", "L5_EVIDENCE_CARD"),
    "ir_schema_version": LAYERS[:4],
    "config": ("L2_RESULT_MEMO", "L3_DISK_CONTENT_ADDRESS"),
    "environment": ("L3_DISK_CONTENT_ADDRESS",),
    "evidence_card": ("L5_EVIDENCE_CARD", "L6_REFERENCE_REGISTRY"),
}


def execution_fingerprint(*, input_hash: str, backend_id: str, backend_version: str,
                          ir_schema_version: str, config: dict,
                          environment: str) -> str:
    """14.2：执行指纹覆盖输入、后端版本、IR 契约、配置与环境。"""
    payload = {"input_hash": input_hash, "backend_id": backend_id,
               "backend_version": backend_version,
               "ir_schema_version": ir_schema_version,
               "config": config, "environment": environment}
    return hashlib.sha256(json.dumps(payload, sort_keys=True,
                                     ensure_ascii=False).encode("utf-8")).hexdigest()


class SixLayerCache:
    def __init__(self) -> None:
        self._data: dict[str, dict[str, Any]] = {layer: {} for layer in LAYERS}
        self.hits = 0
        self.misses = 0

    def put(self, layer: str, key: str, value: Any, *, trusted: bool = False) -> dict:
        if layer not in LAYERS:
            return {"status": "FAIL", "reason": "UNKNOWN_LAYER", "allowed": list(LAYERS)}
        self._data[layer][key] = {"value": value, "trusted": trusted}
        return {"status": "PASS", "layer": layer, "key": key}

    def get(self, key: str) -> dict:
        """14.3：命中不等于可信；每个命中都带 verified 判定与来源层。"""
        for layer in LAYERS:
            if key in self._data[layer]:
                entry = self._data[layer][key]
                self.hits += 1
                return {"status": "HIT", "layer": layer, "value": entry["value"],
                        "trusted": entry["trusted"],
                        "verified": bool(entry["trusted"]),
                        "cache_hit_is_not_trusted": True,
                        "note": "命中必须重跑独立验证方可作为结论（14.3 / 14.7）"}
        self.misses += 1
        return {"status": "MISS", "verified": False, "cache_hit_is_not_trusted": True}

    def invalidate(self, changed: str) -> dict:
        layers = INVALIDATION_MATRIX.get(changed)
        if layers is None:
            return {"status": "FAIL", "reason": "UNKNOWN_CHANGE_KEY",
                    "allowed": sorted(INVALIDATION_MATRIX)}
        removed = 0
        for layer in layers:
            removed += len(self._data[layer])
            self._data[layer].clear()
        return {"status": "PASS", "changed": changed, "layers_invalidated": list(layers),
                "entries_removed": removed}

    def stats(self) -> dict:
        return {"schema": "polyglotlab-cache-stats/1.0", "layers": list(LAYERS),
                "entries": {k: len(v) for k, v in self._data.items()},
                "hits": self.hits, "misses": self.misses,
                "hit_rate": (self.hits / (self.hits + self.misses)
                             if self.hits + self.misses else 0.0),
                "boundary": "缓存与实验复现不同：复现必须重放原始输入与配置（14.7）"}
