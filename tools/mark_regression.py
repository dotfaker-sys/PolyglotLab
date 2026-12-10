"""第 43 轮：把「本轮全绿回归」绑定到当前源码树指纹。

此前 REGRESSION_LOG 是仓外持久层的固定路径：本轮回归失败时不覆盖它，
claim_gate --build 仍会读到**上一轮的旧绿日志**，声明照写旧 passed 数且
门禁 PASS。实证：第 43 轮 S4 回归 355 passed / 1 failed，S5 声明却写 399。

本脚本在全量回归绿了之后运行，写 supply_chain/regression_marker.json：
  source_tree_sha256 + regression_log_sha256 + passed/failed
claim_gate.recompute() 强制校验这两项与当前一致，否则 build/gate 一律 FAIL。
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import claim_gate as cg

OUT = ROOT / "supply_chain" / "regression_marker.json"


def main() -> int:
    tree, n = cg.source_tree_sha256()
    reg = cg.parse_regression_log()
    if reg["status"] != "PASS":
        print(json.dumps({"status": "FAIL", "reason": reg["reason"]},
                         ensure_ascii=False))
        return 1
    log = Path(os.path.normpath(cg.REGRESSION_LOG))
    d = {
        "schema": "polyglotlab-regression-marker/1.0",
        "generated_by": "tools/mark_regression.py",
        "policy": "全量回归绿了之后才写；claim_gate 强制校验 tree 与日志哈希，"
                  "防止声明读到上一轮旧绿日志",
        "source_tree_sha256": tree,
        "source_tree_py_files": n,
        "regression_passed": reg["passed"],
        "regression_failed": reg["failed"],
        "regression_errors": reg["errors"],
        "regression_log": os.path.basename(cg.REGRESSION_LOG),
        "regression_log_sha256": hashlib.sha256(log.read_bytes()).hexdigest(),
    }
    OUT.write_text(json.dumps(d, ensure_ascii=False, indent=2,
                              sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"status": "MARKED", "tree": tree[:16],
                      "passed": reg["passed"], "out": str(
                          OUT.relative_to(ROOT))}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
