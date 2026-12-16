"""VCS 绑定戳（第 58 轮）：把账本/制品的「现场」绑定到 git 提交。

问题：此前的树指纹只回答「文件内容是什么」，答不出「来自哪个提交」；
未提交改动可以静默进入证据绑定。本工具在每次账本重建时落一枚戳：

  supply_chain/vcs_binding.json
    - commit        git rev-parse HEAD（干净克隆即此处代码的精确身份）
    - commit_tree   HEAD 的 tree 对象 id
    - dirty         git status --porcelain 是否非空（未提交改动如实标 True）
    - dirty_paths   未提交路径数（不记录路径本身，避免泄露本机布局）
    - source_tree_sha256 / source_tree_files  与账本同源的内容指纹（claim_gate 口径）
    - generated_at  UTC 时间

限制与边界：git 不可用（如解包分发树）时如实返回 STATUS=NO_GIT 并不写文件，
不伪造 commit；dirty=True 时戳仍写入，但读者必须知道它所绑定的内容含未提交改动。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path

import claim_gate as cg

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "supply_chain" / "vcs_binding.json"


def _git(*args: str) -> str | None:
    try:
        p = subprocess.run(["git", *args], cwd=ROOT, capture_output=True,
                           text=True, timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return p.stdout.strip() if p.returncode == 0 else None


def stamp() -> dict:
    commit = _git("rev-parse", "HEAD")
    if not commit:
        return {"status": "NO_GIT",
                "note": "git 不可用或非仓库；不伪造提交身份"}
    tree = _git("rev-parse", "HEAD^{tree}") or ""
    status_out = _git("status", "--porcelain", "-uall") or ""
    dirty_paths = [ln for ln in status_out.splitlines() if ln.strip()]
    content_sha, files = cg.source_tree_sha256()
    return {
        "schema": "polyglotlab-vcs-binding/1.0",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "generated_by": "tools/vcs_binding.py",
        "commit": commit,
        "commit_tree": tree,
        "dirty": bool(dirty_paths),
        "dirty_paths_count": len(dirty_paths),
        "source_tree_sha256": content_sha,
        "source_tree_files": files,
        "note": ("内容指纹由 claim_gate 口径重算；dirty=True 表示绑定内容含未提交改动，"
                 "对外引用此戳时必须连同 dirty 标志一起引用"),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="vcs_binding")
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args(argv)
    d = stamp()
    if d.get("status") == "NO_GIT":
        print(json.dumps(d, ensure_ascii=False, indent=2))
        return 1
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(d, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                   encoding="utf-8")
    print(json.dumps({"status": "STAMPED", "out": str(out),
                      "commit": d["commit"], "dirty": d["dirty"]},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
