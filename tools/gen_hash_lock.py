"""生成 `pip install --require-hashes` 可用的全闭包哈希锁（第 58 轮）。

输入（全部为仓内既有事实，不联网、不编造）：
  - requirements.lock.txt        14 个显式根依赖（name==version）
  - supply_chain/wheel_hashes.json  32 个组件的全元数据闭包 wheel 哈希
    （由 tools/g6_release.py 从 PyPI 实际下载记录，status=VERIFIED）

输出：requirements.lock.hashes.txt
  - 覆盖闭包内全部组件（--require-hashes 要求解析链上每一环都有哈希）
  - 任何组件缺哈希 / 哈希非法 / 锁文件的根不在闭包内 → 非零退出，不产出半截文件

限制与边界：哈希对应「本环境（Linux x86_64 / cp312）实际下载的 wheel」，
不是源码哈希；其他平台安装将因哈希不匹配失败——这是设计（宁拒勿猜）。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCK = ROOT / "requirements.lock.txt"
WHEEL_HASHES = ROOT / "supply_chain" / "wheel_hashes.json"
OUT = ROOT / "requirements.lock.hashes.txt"

_HEX64 = re.compile(r"[0-9a-f]{64}\Z")
_ROOT_LINE = re.compile(r"^([A-Za-z0-9_.-]+)==([^\s#]+)")


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def lock_roots() -> list[tuple[str, str]]:
    roots: list[tuple[str, str]] = []
    for raw in LOCK.read_text(encoding="utf-8").splitlines():
        m = _ROOT_LINE.match(raw.strip())
        if m:
            roots.append((m.group(1), m.group(2)))
    return roots


def closure_records() -> dict[str, dict]:
    d = json.loads(WHEEL_HASHES.read_text(encoding="utf-8"))
    recs = d.get("records") if isinstance(d, dict) else d
    out: dict[str, dict] = {}
    for r in recs or []:
        if isinstance(r, dict) and r.get("name"):
            out[_norm(str(r["name"]))] = r
    return out


def build() -> tuple[list[str], list[str]]:
    """返回 (生成行, 问题列表)；问题非空时不写文件。"""
    recs = closure_records()
    problems: list[str] = []
    for name, ver in lock_roots():
        r = recs.get(_norm(name))
        if r is None:
            problems.append(f"锁文件根 {name}=={ver} 不在 wheel_hashes.json 闭包内")
        elif str(r.get("version")) != ver:
            problems.append(f"{name} 版本不一致: 锁 {ver} vs 闭包 {r.get('version')}")
    lines: list[str] = []
    for norm, r in sorted(recs.items()):
        sha = str(r.get("sha256") or "")
        if r.get("status") != "VERIFIED" or not _HEX64.fullmatch(sha):
            problems.append(f"{r.get('name')}=={r.get('version')} 哈希缺失或未验证 "
                            f"(status={r.get('status')})")
            continue
        lines.append(f"{r['name']}=={r['version']} --hash=sha256:{sha}")
    return lines, problems


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="gen_hash_lock")
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args(argv)
    out = Path(args.out)
    lines, problems = build()
    if problems:
        print(json.dumps({"status": "FAIL", "problems": problems},
                         ensure_ascii=False, indent=2))
        return 1
    header = (
        "# 由 tools/gen_hash_lock.py 生成（第 58 轮）；勿手改，改锁请重跑生成器。\n"
        "# 用法：python3 -m pip install --require-hashes -r requirements.lock.hashes.txt\n"
        "# 哈希来源：supply_chain/wheel_hashes.json（PyPI 实下记录，status=VERIFIED）。\n"
        "# 平台：Linux x86_64 / cp312 wheel；其他平台应因哈希不匹配而拒绝安装（宁拒勿猜）。\n"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(header + "\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"status": "PASS", "components": len(lines),
                      "out": str(out)},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
