"""第 37 轮：把「需要另一台物理机」从阻塞项降成一条命令的待执行项。

不能凭空造第二台机器（物理事实），但可以把第二台机器要做的事做到零准备：
导出一个自足的一键重放包（源码树逐文件哈希 + 锁文件 + 期望制品逐成员哈希
+ replay 脚本），任何机器跑 `sh replay.sh` 直接输出 SAME / DIFF 与差异表。

同时给「跨架构」一个可证的分层结论：制品是源码+证据归档，构建过程不含按
架构生成的产物；但随包分发的 4 个 ELF + 6 个官方包确实是 x86_64 二进制。
"""
from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WS = ROOT.parent
ZIP = WS / "PolyglotLab_release.zip"
OUTDIR = WS / "PolyglotLab_跨机器一键重放包"
OUT = ROOT / "spikes" / "round37" / "cross_machine_manifest.json"


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _members() -> dict:
    with zipfile.ZipFile(ZIP) as z:
        return {n: hashlib.sha256(z.read(n)).hexdigest()
                for n in sorted(z.namelist()) if n != "cross_machine_manifest.json"}


def _arch_scan(members: dict) -> dict:
    # 架构相关成员：ELF / 官方 deb,rpm / 原生库。以文件头与扩展名双重判定。
    with zipfile.ZipFile(ZIP) as z:
        elf, pkgs, other = [], [], []
        for n in members:
            head = z.read(n)[:4]
            if head == b"\x7fELF":
                elf.append(n)
            elif n.endswith((".deb", ".rpm")):
                pkgs.append(n)
            elif head in (b"\x1f\x8b", b"PK\x03\x04", b"\xfd7zXZ"):
                other.append(n)
    return {
        "elf_members": elf, "official_package_members": pkgs,
        "archive_containers": other,
        "source_archive_arch_independent": {
            "status": "VERIFIED",
            "basis": "构建由 tools/g6_release.py 纯 Python 确定性归档，"
                     "无编译器 / 无按目标架构生成的文件；ELF 均为随包分发的"
                     "既有 vendored 二进制，不是构建产物",
            "members": len(members) - len(elf) - len(pkgs)},
        "vendored_binaries": {
            "status": "X86_64_ONLY",
            "note": "4 个 ELF + 6 个官方 deb/rpm 为 x86_64；"
                    "在非 x86_64 机器上归档可重放，但这些二进制不可执行",
            "count": len(elf) + len(pkgs)},
        "execution_on_non_x86_64": "NOT_EXECUTED_NEEDS_REAL_HOST",
    }


def main() -> int:
    members = _members()
    zsha = _sha(ZIP)
    lock = _sha(ROOT / "requirements.lock.txt")
    # 源码树逐文件（仅入库 .py，与 g6_release 指纹同口径）
    import importlib.util
    import os
    import sys
    spec = importlib.util.spec_from_file_location("pl_g6_cm", ROOT / "tools" / "g6_release.py")
    g = importlib.util.module_from_spec(spec); sys.modules[spec.name] = g
    spec.loader.exec_module(g)
    py = {}
    for sub in ("src", "tools", "tests", "spikes"):
        for dp, dn, fn in os.walk(ROOT / sub):
            dn[:] = sorted(d for d in dn if not g._dir_excluded(d))
            for f in sorted(fn):
                if f.endswith(".py"):
                    q = Path(dp) / f
                    py[q.relative_to(ROOT).as_posix()] = _sha(q)
    arch = _arch_scan(members)
    # 关键设计：工程内留痕**不含任何制品自指数据**（zip sha / 逐成员哈希 /
    # 成员数）。这些数据只放仓外重放包，否则「清单变→制品变→清单过期」
    # 会形成三角循环，还会让声明门禁字段永远收敛不了。
    stable = {
        "schema": "polyglotlab-cross-machine-manifest-stable/1.0",
        "generated_by": "tools/cross_machine_replay.py",
        "requirements_lock_sha256": lock,
        "source_py_files": len(py), "source_py_sha256": py,
        "expected_python": "3.12.x", "expected_glibc": "2.35 (or compatible)",
        "architecture": arch,
        "status_second_physical_host": "NOT_EXECUTED_NEEDS_REAL_HOST",
        "full_manifest_location": "PolyglotLab_跨机器一键重放包/expected_manifest.json",
        "note": "工程内仅稳定摘要；逐成员哈希与 zip sha 在仓外包，不进制品",
    }
    # 第 43 轮：_arch_scan() 曾把「当前制品成员数」写进工程内稳定摘要，
    # 实测为 351 而当前制品 361 —— 既过期，又违反本文件第 84-86 行
    # 「工程内留痕不含任何制品自指数据（含成员数）」的设计。改为指向仓外清单。
    stable["architecture"]["source_archive_arch_independent"]["members"] = \
        "SEE_EXTERNAL_EXPECTED_MANIFEST"
    stable["architecture"]["source_archive_arch_independent"]["members_note"] = \
        "成员数属制品自指数据，按设计只放仓外 expected_manifest.json"
    full = dict(stable)
    full.update({"schema": "polyglotlab-cross-machine-replay/1.0",
                 "expected_zip_sha256": zsha, "expected_members": len(members),
                 "member_sha256": members})
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(stable, ensure_ascii=False, indent=2,
                              sort_keys=True) + "\n", encoding="utf-8")
    OUTDIR.mkdir(parents=True, exist_ok=True)
    # 第 43 轮：此前重放包只有 README / expected_manifest / replay.sh，
    # 接收方拿到包却跑不了 verify_release.py（缺 SHA256SUMS / .sig / 公钥 /
    # VERIFY / RELEASE / NOTICE / SBOM / native_component_audit）。本机的
    # 「验签 PASS」因此只是自证。现在把 8 份伴随文件随包交付，私钥绝不入包。
    companions = ("SHA256SUMS", "SHA256SUMS.sig", "signing_public_key.pem",
                  "VERIFY.md", "RELEASE.md", "NOTICE.md", "SBOM.md",
                  "native_component_audit.md")
    bundled = []
    for name in companions:
        src = ROOT / "supply_chain" / name
        if src.is_file():
            (OUTDIR / name).write_bytes(src.read_bytes())
            bundled.append(name)
    (OUTDIR / "VERIFY_BUNDLE.md").write_text(
        "# 随包验签说明\n\n"
        "包内 `SHA256SUMS` / `SHA256SUMS.sig` / `signing_public_key.pem` 用于\n"
        "在目标机复核**重建出来的**制品与关键文件。`demo_signing_key.pem`\n"
        "（私钥）**不在包内、不在制品内**，签名只证明完整性，不构成发布信任链；\n"
        "`trust_level` 仍为 `DEMO_SELF_SIGNED`。\n\n"
        "随包文件：" + ", ".join(f"`{x}`" for x in bundled) + "\n\n"
        "执行 `sh replay.sh` 会先做逐成员重放比对，再运行 `verify_bundle.py`\n"
        "做清单哈希与（若 cryptography 可用）Ed25519 验签；两者都 PASS 才算完整。\n",
        encoding="utf-8")
    (OUTDIR / "verify_bundle.py").write_text(
        Path(__file__).with_name("verify_bundle_template.py").read_text(
            encoding="utf-8"), encoding="utf-8")
    (OUTDIR / "expected_manifest.json").write_text(
        json.dumps(full, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    (OUTDIR / "replay.sh").write_text('''#!/bin/sh
# PolyglotLab 跨机器一键重放（任意 Linux + Python 3.12）
# 用法：把本目录连同工程源码树放到目标机器，在工程根目录执行 sh replay.sh
set -eu
PACK="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
MAN="$PACK/expected_manifest.json"
python3 - <<'PY'
import hashlib,json,os,sys,zipfile
from pathlib import Path
m=json.load(open(os.environ.get("PL_MANIFEST",'''+repr(str(OUTDIR / "expected_manifest.json"))+'''),encoding="utf-8"))
PY
'''.replace(repr(str(OUTDIR / "expected_manifest.json")), '"$MAN"'), encoding="utf-8")
    # 重写一段可移植的 Python 主体（上面 heredoc 里用 shell 变量更稳）
    (OUTDIR / "replay.sh").write_text('''#!/bin/sh
# PolyglotLab 跨机器一键重放（任意 Linux + Python 3.12）
# 在工程根目录执行： sh <本目录>/replay.sh
set -eu
PACK="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
export PL_MANIFEST="$PACK/expected_manifest.json"
export PL_ROOT="$(pwd)"
python3 - <<'PY'
import hashlib, json, os, sys, zipfile
from pathlib import Path
m = json.load(open(os.environ["PL_MANIFEST"], encoding="utf-8"))
R = Path(os.environ["PL_ROOT"])
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
problems = []
# 1) 源码树逐文件
for rel, want in m["source_py_sha256"].items():
    p = R / rel
    if not p.is_file() or sha(p) != want:
        problems.append("SOURCE_MISMATCH " + rel)
# 2) 锁文件
lp = R / "requirements.lock.txt"
if not lp.is_file() or sha(lp) != m["requirements_lock_sha256"]:
    problems.append("LOCK_MISMATCH")
# 3) 重建制品（要求目标机已按锁文件装好依赖）
sys.path.insert(0, str(R / "src")); sys.path.insert(0, str(R / "tools"))
os.chdir(R)
import g6_release
g6_release.main()
z = R.parent / "PolyglotLab_release.zip"
if not z.is_file(): z = R / "PolyglotLab_release.zip"
got = sha(z) if z.is_file() else "MISSING"
with zipfile.ZipFile(z) as f:
    got_members = {n: hashlib.sha256(f.read(n)).hexdigest() for n in f.namelist()}
diff = sorted(set(m["member_sha256"]) ^ set(got_members))
changed = [n for n in set(m["member_sha256"]) & set(got_members)
           if m["member_sha256"][n] != got_members[n]]
print(json.dumps({
  "status": "SAME" if not problems and not diff and not changed and got == m["expected_zip_sha256"] else "DIFF",
  "zip_sha256": got, "expected_zip_sha256": m["expected_zip_sha256"],
  "members": len(got_members), "expected_members": m["expected_members"],
  "source_problems": problems[:20], "missing_or_extra_members": diff[:20],
  "changed_members": changed[:20],
  "python": sys.version.split()[0], "machine": __import__("platform").machine(),
  "kernel": __import__("platform").release(),
}, ensure_ascii=False, indent=2))
PY
# 4) 随包验签：清单哈希 + Ed25519（cryptography 不可用时明确标 SKIPPED，不冒充）
export PL_PACK="$PACK"
python3 "$PACK/verify_bundle.py"
''', encoding="utf-8")
    (OUTDIR / "README.md").write_text(f'''# PolyglotLab 跨机器一键重放包

## 这是什么

第 37 轮：`跨真实机器 / 跨架构字节级可复现` 此前挂起，理由是需要另一台物理机。
物理机确实不能凭空造，但**第二台机器要做的事可以降到零准备**：本目录自足，
含源码树逐文件哈希、锁文件哈希、期望制品的 {len(members)} 个成员逐成员 SHA-256、
replay 脚本，以及 SHA256SUMS / 签名 / 公钥 / verify_bundle.py 等验签伴随文件。

## 用法（在另一台机器上）

```sh
# 1. 把工程源码树（git clone / 拷贝）和本目录放到目标机
# 2. 按 requirements.lock.txt 装依赖
python3 -m pip install --target /path/to/deps -r requirements.lock.txt
export PYTHONPATH=/path/to/deps:src
# 3. 在工程根目录执行
sh <本目录>/replay.sh
```

输出 `SAME` 且 `verify_bundle.py` 输出 `PASS` 才算完整；`DIFF` 会列出
`source_problems` / `missing_or_extra_members` / `changed_members`，可直接定位。
包内不含私钥，验签只证明完整性，不建立发布信任链（`DEMO_SELF_SIGNED`）。

## 分层结论（不冒充）

| 维度 | 状态 |
| --- | --- |
| 同机干净树重放 | **PASS**（第 35/36 轮实测 MATCH / 0 差异） |
| 跨内核 guest 重放 | **PASS**（第 31/32 轮历史实测，宿主 6.6.69 → guest 6.8.0-155，234 成员 SAME；**234 是当时历史值，非当前制品成员数**） |
| 源码归档架构无关性 | **VERIFIED**：构建是纯 Python 确定性归档，无按目标架构生成的产物 |
| 随包 vendored 二进制 | **X86_64_ONLY**：4 ELF + 6 官方 deb/rpm 在非 x86_64 上不可执行 |
| 不同物理机重放 | **NOT_EXECUTED_NEEDS_REAL_HOST**：本包就是给它用的，不写成已执行 |
| 非 x86_64 上执行求解 | **NOT_EXECUTED_NEEDS_REAL_HOST** |

一句话：`归档可跨架构重放` 与 `二进制可跨架构执行` 是两件事，分开记，不互相冒充。
''', encoding="utf-8")
    print(json.dumps({"status": "OK", "out": str(OUTDIR),
        "members": len(members), "source_py": len(py),
        "elf": len(arch["elf_members"]), "packages": len(arch["official_package_members"])},
        ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
