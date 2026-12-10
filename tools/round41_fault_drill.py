"""第 41 轮 · 真实内核/进程级故障演练落盘。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
OUT = ROOT / "spikes" / "round41_fault_drill.json"

from polyglotlab.layers.faults import run_all_faults


def main() -> int:
    d = run_all_faults()
    OUT.write_text(json.dumps(d, ensure_ascii=False, indent=2,
                              sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"status": d["status"],
                      "checks": {k: v.get("status")
                                 for k, v in d["checks"].items()},
                      "fake_injections": d["fake_injection_count"]},
                     ensure_ascii=False))
    return 0 if d["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
