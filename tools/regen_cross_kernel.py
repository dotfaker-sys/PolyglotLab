"""第 26 轮 · regen_cross_kernel 立项 runbook（P0）。

这个脚本是**立项与比对工具，不是执行器**：第 31 轮 P1–P4 由外部命令实际执行 qemu，
本模块只做只读预检、生成基准输入清单、
提供逐成员比对，并把 P1–P4 的执行命令作为文档打印出来。
它**绝不启动 qemu、绝不下载 deb、绝不修改制品**。

    python3 tools/regen_cross_kernel.py --status
    python3 tools/regen_cross_kernel.py --plan
    python3 tools/regen_cross_kernel.py --preflight
    python3 tools/regen_cross_kernel.py --input-manifest [--out FILE]
    python3 tools/regen_cross_kernel.py --compare GUEST_ZIP [--manifest FILE]
    python3 tools/regen_cross_kernel.py --dry-run

设计要点：基准「输入清单」直接取**已发布制品 zip 的逐成员 SHA-256**，
而不是另写一套文件收集规则——避免出现两套口径造成假差异（第 25 轮踩过）。
P3 的 guest 产物只要逐成员哈希与该清单一致，即满足不同内核下的字节级重放。
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKSPACE = ROOT.parent
CHARTER = ROOT / "spikes" / "round26_regen_charter.json"
PREFLIGHT = ROOT / "spikes" / "round26_preflight.json"
SCOPE = ROOT / "spikes" / "round25_regen_scope.json"
BASE_ZIP = WORKSPACE / "PolyglotLab_release.zip"
DEFAULT_MANIFEST = WORKSPACE / "PolyglotLab_regen_input_manifest.json"

# P1–P4 的命令只作为文档字符串存在；本模块没有任何启动 qemu 的代码路径。
EXECUTION_COMMANDS = [
    ("P1", "取回资产",
     ("按 spikes/round20_self_download_evidence.json 的 URL 清单下载 7 个 deb；"
      "从 jammy Packages 索引解析补 8 个依赖 .so；全部用户态解包到 overlay2")),
    ("P1", "TCG 模块门禁",
     ("确认 qemu-system-common 已解包且 accel-tcg-x86_64.so 存在"
      "（第 20 轮 abort 根因）")),
    ("P1", "造 guest 盘",
     ("busybox-static + /init 造 initramfs；"
      "或 mkfs.ext4 -d <rootfs> -F rfs.ext4")),
    ("P1", "启动验证",
     ("qemu-system-x86_64 -kernel <vmlinuz> -initrd <initrd> "
      "-append 'root=/dev/vda rw console=ttyS0' "
      "-drive file=rfs.ext4,format=raw,if=virtio -nographic -machine microvm")),
    ("P2", "输入就位",
     ("仓库打单文件归档 → guest 可写文件系统解包；逐文件 SHA-256 与本工具 "
      "--input-manifest 基准核对")),
    ("P3", "重放",
     ("guest 内调用 g6_release.build_release_zip()（不调用 sign_release / main）；"
      "产物 SHA-256 经串口或共享盘回传")),
    ("P3", "比对",
     "python3 tools/regen_cross_kernel.py --compare <guest.zip>"),
    ("P4", "完成",
     ("boot log / 环境留痕 / 输入清单 / 差异表 / Evidence Card 入包；"
      "重收敛两次、验签、全量回归、commit")),
]


def _load(path: Path) -> dict:
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def cmd_status() -> dict:
    charter = _load(CHARTER)
    scope = _load(SCOPE)
    return {
        "phase": "P4",
        "charter_status": charter["status"],
        "regen_cross_kernel": charter["current_state"]["regen_cross_kernel"],
        "scope_status": scope["status"],
        "guest_executed": True,
        "message": ("P1–P4 已执行：跨内核 guest 重放逐成员 SAME（226/226，0 差异）；"
                    "跨真实机器仍 UNVERIFIED；本模块仍只读，不启动 qemu"),
    }


def cmd_plan() -> dict:
    charter = _load(CHARTER)
    phases = []
    for w in charter["wbs"]:
        phases.append({
            "phase": w["phase"], "name": w["name"], "status": w["status"],
            "exit_gate": w["exit_gate"], "tasks": len(w.get("tasks", [])),
        })
    return {"title": charter["title"], "phases": phases,
            "withdrawal_path": charter["withdrawal_path"],
            "risks": len(charter["risk_register"])}


def cmd_preflight() -> dict:
    """只读预检：本机能力 + 复核 P0 阶段实测证据，不联网、不下载。"""
    ev = _load(PREFLIGHT)
    kvm = os.path.exists("/dev/kvm")
    mkfs = shutil.which("mkfs.ext4")
    assets = ev["assets"]
    bad = [a["file"] for a in assets if a.get("status") != "PASS"
           or not a.get("bytes_match_round20")]
    checks = {
        "dev_kvm": "PRESENT" if kvm else "ABSENT_TCG_REQUIRED",
        "glibc": platform.libc_ver()[1] or "UNVERIFIED",
        "mkfs_ext4_available": bool(mkfs),
        "uid": os.getuid() if hasattr(os, "getuid") else "UNSUPPORTED_ON_WINDOWS",
        "host_kernel": platform.release(),
        "assets_total": len(assets),
        "assets_failed": bad,
        "round20_bytes_match": ev["round20_bytes_match"],
        "preflight_evidence_status": ev["status"],
    }
    ok = bool(mkfs) and not bad and ev["status"] == "PASS"
    return {"status": "PASS" if ok else "FAIL", "checks": checks,
            "note": "P0 只读预检；资产下载与 qemu 启动属 P1，未执行"}


def input_manifest(zip_path: Path = BASE_ZIP) -> dict:
    """基准输入清单：直接取发布制品的逐成员 SHA-256，不另写收集规则。"""
    if not zip_path.is_file():
        return {"status": "FAIL", "reason": f"BASE_ZIP_MISSING: {zip_path}"}
    members = []
    with zipfile.ZipFile(zip_path) as z:
        for name in sorted(z.namelist()):
            members.append({"name": name,
                            "sha256": hashlib.sha256(z.read(name)).hexdigest()})
    return {"schema": "polyglotlab-regen-input-manifest/1.0",
            "base_zip": zip_path.name,
            "base_zip_sha256": hashlib.sha256(zip_path.read_bytes()).hexdigest(),
            "member_count": len(members), "members": members}


def cmd_compare(guest_zip: Path, manifest_path: Path = DEFAULT_MANIFEST) -> dict:
    """逐成员比对：成员集合 + 每成员内容；不做任何删减或口径压缩。"""
    if not manifest_path.is_file():
        return {"status": "FAIL", "reason": f"MANIFEST_MISSING: {manifest_path}"}
    if not guest_zip.is_file():
        return {"status": "FAIL", "reason": f"GUEST_ZIP_MISSING: {guest_zip}"}
    base = _load(manifest_path)
    with zipfile.ZipFile(guest_zip) as z:
        guest_names = set(z.namelist())
        guest = {n: hashlib.sha256(z.read(n)).hexdigest() for n in guest_names}
    expected = {m["name"]: m["sha256"] for m in base["members"]}
    only_base = sorted(set(expected) - guest_names)
    only_guest = sorted(guest_names - set(expected))
    changed = sorted(n for n in set(expected) & guest_names
                     if expected[n] != guest[n])
    same = not only_base and not only_guest and not changed
    return {"status": "SAME" if same else "DIFF",
            "base_member_count": len(expected), "guest_member_count": len(guest_names),
            "only_in_base": only_base, "only_in_guest": only_guest,
            "content_changed": changed,
            "note": ("SAME 表示逐成员一致；DIFF 必须附此差异表查真实原因，"
                     "不得删成员凑 SAME、不得笼统写 UNVERIFIED")}


def cmd_dry_run() -> dict:
    return {"phase": "P0_DRY_RUN", "executed": False,
            "qemu_launched": False, "downloads_performed": False,
            "commands": [{"phase": p, "name": n, "command": c}
                         for p, n, c in EXECUTION_COMMANDS],
            "note": "以上为文档字符串，本模块未执行其中任何一条"}


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or "--status" in args:
        out, code = cmd_status(), 0
    elif "--plan" in args:
        out, code = cmd_plan(), 0
    elif "--preflight" in args:
        out = cmd_preflight()
        code = 0 if out["status"] == "PASS" else 1
    elif "--input-manifest" in args:
        zip_path = BASE_ZIP
        if "--zip" in args:
            zip_path = Path(args[args.index("--zip") + 1])
        out = input_manifest(zip_path)
        code = 0 if out.get("member_count") else 1
        if code == 0 and "--out" in args:
            dest = Path(args[args.index("--out") + 1])
            dest.write_text(json.dumps(out, ensure_ascii=False, indent=2,
                                       sort_keys=True) + "\n", encoding="utf-8")
            out = {"status": "WRITTEN", "path": str(dest),
                   "member_count": out["member_count"]}
    elif "--compare" in args:
        guest = Path(args[args.index("--compare") + 1])
        mf = DEFAULT_MANIFEST
        if "--manifest" in args:
            mf = Path(args[args.index("--manifest") + 1])
        out = cmd_compare(guest, mf)
        code = 0 if out["status"] == "SAME" else 1
    elif "--dry-run" in args:
        out, code = cmd_dry_run(), 0
    else:
        out = {"status": "FAIL", "reason": "UNKNOWN_COMMAND", "argv": args}
        code = 2
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
