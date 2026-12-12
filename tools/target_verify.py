"""第二台物理机一键预检（第 41 轮生成，不依赖本仓库之外的包）。"""
from __future__ import annotations

import json
import platform
import sysconfig
from pathlib import Path

CONTRACT = Path(__file__).resolve().parent.parent / "spikes" / \
    "round41_target_contract.json"


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--second-host", action="store_true",
                    help="仅在真实第二台物理机上运行时才加此参数")
    a = ap.parse_args()
    d = json.loads(CONTRACT.read_text(encoding="utf-8"))
    r = d["requirements"]
    checks = {
        "python_version": platform.python_version() == r["python_version"],
        "soabi": sysconfig.get_config_var("SOABI") == r["python_soabi"],
        "machine": platform.machine().lower() in (
            "x86_64", "amd64"),
        "archive_or_runtime": (
            Path(".polyglotlab_env/runtime.tar.zst").is_file()
            or Path("/var/tmp/polyglotlab_runtime/deps").is_dir()),
    }
    out = {"schema": "polyglotlab-target-verify/1.0",
           "checks": checks, "all_pass": all(checks.values()),
           "second_host": a.second_host,
           "self_check_on_build_host": not a.second_host,
           "note": "预检通过后再跑 python3 tools/clean_room_replay.py；"
                   "本机自检不得写成第二台物理机已重放"}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["all_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
