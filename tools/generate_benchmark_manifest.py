"""基础 Benchmark Manifest（17.2 / 26 章 P1）：不可变基准清单。

命令：python tools/generate_benchmark_manifest.py
- 内置样例：真实文件字节 SHA-256
- 随机回归集：固定 seed 的规范化内容哈希（不落 100 个文件，避免输入与输出互相污染）
公开基准与 holdout 用途分离；调参过程不得反复查看 holdout 后仍宣称独立测试集。
"""
from __future__ import annotations

import glob
import json
import os
import random
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
import sys

sys.path.insert(0, os.path.join(ROOT, "src"))

from polyglotlab.contracts import content_hash, file_hash

EXAMPLES = os.path.join(ROOT, "examples")
OUT = os.path.join(ROOT, "benchmarks")
SEED = 20261207
GENERATOR_VERSION = "1.0.0"
SCHEMA_VERSION = "1.0.0"


def _features(raw: dict) -> dict:
    n = len(raw["nodes"])
    m = len(raw["edges"])
    k = raw["colors"]
    return {"num_nodes": n, "num_edges": m, "num_colors": k,
            "density": round(2 * m / (n * (n - 1)), 4) if n > 1 else 0.0,
            "hard_case": k < 3 and m > 0}


def _reach_features(raw: dict) -> dict:
    n = len(raw["nodes"])
    m = len(raw["edges"])
    return {"num_nodes": n, "num_directed_edges": m,
            "density": round(m / (n * n), 4) if n else 0.0,
            "query": f"{raw['source']}->{raw['target']}",
            "self_query": raw["source"] == raw["target"]}


def build() -> dict:
    entries = []
    # smoke：仓库内的固定样例
    for p in sorted(glob.glob(os.path.join(EXAMPLES, "*.json"))):
        raw = json.loads(Path(p).read_text(encoding="utf-8"))
        fam = raw.get("family", "graph-coloring")
        is_reach = fam == "reachability"
        entries.append({
            "benchmark_id": f"smoke-{raw['problem_id']}",
            "family": fam,
            "instance_id": raw["problem_id"],
            "generator_id": "repository-example",
            "generator_version": GENERATOR_VERSION,
            "seed": raw.get("seed", SEED),
            "input_hash": file_hash(p),
            "schema_version": SCHEMA_VERSION,
            "license": "PROJECT-INTERNAL",
            "source": os.path.relpath(p, ROOT),
            "difficulty_features": _reach_features(raw) if is_reach else _features(raw),
            "expected_validator": ("independent-path-witness-checker + Floyd-Warshall-closure"
                                   if is_reach else
                                   "independent-witness-checker + exhaustive-enumeration"),
            "backend_coverage": ("single-path (native-bfs); souffle G3 UNVERIFIED"
                                 if is_reach else "three-path (native-dfs/z3/ortools)"),
            "creation_timestamp": "2026-12-08",
            "split": "smoke",
        })
    # regression：固定 seed 的 100 个小规模随机图（与 tests 中生成器完全同构）
    rnd = random.Random(SEED)
    for i in range(100):
        n = rnd.randint(1, 6)
        k = rnd.randint(1, 3)
        nodes = [f"v{j}" for j in range(n)]
        edges = [[f"v{x}", f"v{y}"] for x in range(n) for y in range(x + 1, n)
                 if rnd.random() < 0.5]
        raw = {"schema_version": "1.0.0", "problem_id": f"seed-{i}",
               "family": "graph-coloring", "mode": "decision", "colors": k,
               "nodes": nodes, "edges": edges, "seed": SEED}
        entries.append({
            "benchmark_id": f"regression-seed-{i:03d}",
            "family": "graph-coloring",
            "instance_id": f"seed-{i}",
            "generator_id": "seeded-small-random-graph",
            "generator_version": GENERATOR_VERSION,
            "seed": SEED,
            "input_hash": content_hash(raw),
            "schema_version": SCHEMA_VERSION,
            "license": "PROJECT-INTERNAL",
            "source": f"generator://seeded-small-random-graph/{i}",
            "difficulty_features": _features(raw),
            "expected_validator": "independent-witness-checker + exhaustive-enumeration",
            "creation_timestamp": "2026-12-08",
            "split": "regression",
        })
    return {
        "manifest_version": SCHEMA_VERSION,
        "created_at": "2026-12-08",
        "families": ["graph-coloring", "reachability"],
        "seed": SEED,
        "generator_version": GENERATOR_VERSION,
        "splits": {"smoke": sum(1 for e in entries if e["split"] == "smoke"),
                   "regression": sum(1 for e in entries if e["split"] == "regression"),
                   "scaling": 0, "stress": 0, "holdout": 0},
        "holdout_policy": "当前未建立 holdout；不得用调参过程反复查看回归集后仍宣称独立测试集",
        "benchmarks": entries,
    }


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    m = build()
    with open(os.path.join(OUT, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(m, f, ensure_ascii=False, indent=2)
    with open(os.path.join(OUT, "README.md"), "w", encoding="utf-8") as f:
        f.write("# 基准清单\n\n"
                f"由 `tools/generate_benchmark_manifest.py` 生成，共 {len(m['benchmarks'])} 条。"
                "输入哈希与运行结果分离保存（17 章）；基准实例不可被实验输出反向污染。\n\n"
                f"- smoke: {m['splits']['smoke']} 条（仓库固定样例）\n"
                f"- regression: {m['splits']['regression']} 条（固定 seed 随机图）\n"
                f"- scaling / stress / holdout: 未建立\n\n"
                "清单字段见白皮书 17.2；数据集来源与许可字段见 45.1。\n")
    print(json.dumps({"total": len(m["benchmarks"]), "splits": m["splits"]},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
