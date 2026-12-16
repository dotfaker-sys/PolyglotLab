"""第 60 轮 · 代码来源台账扫描（来源线第一版）。

对任意仓库目录逐文件计算 git blob SHA-1，查询 Software Heritage 公开语料，
结合仓库自身声明证据（vendored 目录 + LICENSE/SHA256SUMS）输出四级来源台账：
SELF_WRITTEN / DECLARED_UPSTREAM / UNDECLARED_MATCH（红旗）/ 待复核类。

纪律：查询失败一律记 NOT_QUERIED_NETWORK，verdict 不得为 PASS；语料是移动靶，
台账记录查询窗口，支持 --offline 按台账重放（不联网、可复算）。

命令：
  python3 tools/provenance_scan.py                      # 扫描本仓库（LIVE）
  python3 tools/provenance_scan.py --max-files 60      # 小批量；超限如实标截断
  python3 tools/provenance_scan.py --offline out.json  # 按既有台账离线重放
输出：spikes/round60_provenance_scan.json（默认）
"""
from __future__ import annotations

import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from polyglotlab.layers import provenance


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="provenance_scan")
    p.add_argument("repo", nargs="?", default=ROOT, help="要审计的仓库目录（默认本仓库）")
    p.add_argument("--offline", default=None, metavar="LEDGER",
                   help="按既有台账离线重放（不联网）")
    p.add_argument("--delay", type=float, default=1.0,
                   help="两次查询间隔秒数（匿名限流保护，默认 1.0）")
    p.add_argument("--max-files", type=int, default=provenance.DEFAULT_MAX_FILES)
    p.add_argument("--out", default=os.path.join(ROOT, "spikes", "round60_provenance_scan.json"))
    args = p.parse_args(argv)

    client = None
    if args.offline is None:
        client = provenance.SwhClient(delay_seconds=args.delay)

    ledger = provenance.scan(args.repo, client=client,
                             offline_ledger=args.offline,
                             max_files=args.max_files)
    out = provenance.write_ledger(ledger, args.out)
    print(provenance.summary_text(ledger))
    print(f"台账: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
