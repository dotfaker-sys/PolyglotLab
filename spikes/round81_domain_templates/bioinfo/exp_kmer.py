"""跨域模板 · 生信：DNA 序列的 k-mer 计数 + GC 含量（确定性基线）。

判据：两次独立运行指标位级一致；GC 含量与独立公式计算一致（0 误差）。
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json

SEQ = ("ATGCGTTAGCTAGGCTAACGTTACGATCGATCGGATCGATCGTAGCTAGCTAGCATCGATCGTAG"
       "CGATCGATCGTAGCTAGCTAGCTGACTGACTGACTGACCGATCGATCGATCGTAGCTAGCTAGC"
       "GCCGCCGCTTATATATACGATCGATCGATCGATCGATCGTTACGATCGATCGATCGATCGATCG")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--k", type=int, default=4)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    k = args.k
    seq = SEQ * 4  # 重复四次，长度固定
    kmers = collections.Counter(seq[i:i + k] for i in range(len(seq) - k + 1))
    gc = (seq.count("G") + seq.count("C")) / len(seq)
    expected_gc = (SEQ.count("G") + SEQ.count("C")) / len(SEQ)  # 重复不改变 GC
    metrics = {
        "experiment": "kmer-count",
        "k": k, "seq_len": len(seq),
        "kmers_distinct": len(kmers),
        "kmers_total": sum(kmers.values()),
        "top_kmer": kmers.most_common(1)[0],
        "gc": gc, "gc_formula_check": expected_gc,
        "gc_abs_error": abs(gc - expected_gc),
        "counts_sha256": hashlib.sha256(
            "\n".join(f"{a}\t{b}" for a, b in sorted(kmers.items())).encode()
        ).hexdigest(),
    }
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(metrics, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    print(f"gc={gc:.6f} distinct={len(kmers)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
