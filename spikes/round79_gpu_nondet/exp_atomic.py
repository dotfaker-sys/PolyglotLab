"""第 79 轮：强非确定源探针——原子散射加（浮点求和顺序不定）。

目的：证明"位级复现"只对确定性算子成立。这里用大量重复索引做 scatter-add，
浮点加法顺序由原子操作竞争决定 → 多进程跑的结果很可能逐位不同。
如实记录：如果本机竟逐位一致，也照写（不预设结论）。

输出 metrics.json：result_sha256 / fro_norm / streams 模式。
"""
from __future__ import annotations

import argparse
import hashlib
import json


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=200000)
    ap.add_argument("--dup", type=int, default=8, help="每个索引重复次数")
    ap.add_argument("--streams", type=int, default=0, help="0=默认流；>1=多流并发")
    ap.add_argument("--seed", type=int, default=20261207)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    import cupy as cp
    import numpy as np

    dev = cp.cuda.runtime.getDeviceProperties(0)
    name = dev["name"].decode() if isinstance(dev["name"], bytes) else str(dev["name"])

    rs = np.random.RandomState(args.seed)
    idx_np = np.tile(rs.permutation(args.n), args.dup).astype(np.int64)  # 每个索引 dup 次
    rs.shuffle(idx_np)
    vals_np = rs.standard_normal(len(idx_np)).astype(np.float32)

    idx = cp.asarray(idx_np)
    vals = cp.asarray(vals_np)
    out = cp.zeros(args.n, dtype=cp.float32)

    if args.streams <= 1:
        cp.add.at(out, idx, vals)
    else:
        # 多流并发：vals 切成 streams 段，各自在独立流里做原子散射加
        streams = [cp.cuda.Stream(non_blocking=True) for _ in range(args.streams)]
        chunks_i = np.array_split(idx_np, args.streams)
        chunks_v = np.array_split(vals_np, args.streams)
        outs = []
        for s, ci, cv in zip(streams, chunks_i, chunks_v):
            with s:
                part = cp.zeros(args.n, dtype=cp.float32)
                cp.add.at(part, cp.asarray(ci), cp.asarray(cv))
                outs.append(part)
        cp.cuda.Device().synchronize()
        for part in outs:
            out += part

    cp.cuda.Device().synchronize()
    host = cp.asnumpy(out)
    metrics = {
        "experiment": "gpu-atomic-scatter-add",
        "device": name,
        "n": args.n, "dup": args.dup, "streams": args.streams, "seed": args.seed,
        "result_sha256": hashlib.sha256(host.tobytes()).hexdigest(),
        "fro_norm": float(np.linalg.norm(host)),
    }
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(metrics["result_sha256"][:16], metrics["fro_norm"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
