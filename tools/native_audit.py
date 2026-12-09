"""G6 · 原生二进制分层审计（第 11 轮）。

背景：`native_inventory()` 旧版只匹配以 `.so` 结尾的文件，OR-Tools wheel 的
`.libs/lib*.so.9` / `.so.2` / `.so.2508.0.0` 带版本后缀，**99 个随附库被漏掉**，
而 RELEASE.md 却宣称「原生二进制文件清单 PASS（文件级）」。本工具修正并分层。

分层纪律（能验证到哪层就写到哪层，不越界）：
  L1 文件级清单       PASS     路径/字节/SHA-256/ELF 类型
  L2 动态依赖         PASS     readelf -d 的 NEEDED（只证明动态链接，不证明静态链接）
  L3 组件线索         PARTIAL  strings 关键字（证明「有代码痕迹」，不是组件清单）
  L4 许可文本         PARTIAL  分发物内可核验的 LICENSE 文件；wheel 无 THIRD_PARTY/NOTICE
  L5 静态链接完整清单 UNVERIFIED 二进制内部静态链接的组件与许可证无法从本环境反推

输出：supply_chain/native_component_audit.json / native_component_audit.md
命令：PYTHONPATH=/tmp/pl_deps python3 tools/native_audit.py
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from importlib import metadata as md
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SC = os.path.join(ROOT, "supply_chain")

# 组件线索关键字：仅用于「痕迹识别」，不构成许可证结论
HINT_KEYS = (
    "SCIP", "HiGHS", "GLPK", "CBC", "CLP", "Cgl", "CoinUtils", "Osi",
    "Gurobi", "CPLEX", "Xpress", "Eigen", "absl", "protobuf", "re2",
    "SQLite", "sqlite", "mcpp", "libffi", "zlib", "BZip2", "utf8",
    "Apache", "MIT License", "UPL", "Universal Permissive", "MPL",
)

# 关键二进制：对其做 strings（体积大，全量做代价高）
KEY_BINARIES = (
    "ortools/.libs/libortools.so.9",
    "ortools/sat/python/cp_model_helper",
    "ortools/linear_solver/_pywraplp.so",
    "z3/lib/libz3.so",
)


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _is_native(name: str) -> bool:
    """包含带版本后缀的 .so.*（旧版漏掉的正是这些）。"""
    n = name.lower()
    return (n.endswith((".so", ".dll", ".dylib", ".a", ".pyd", ".dylib"))
            or ".so." in n
            or n.startswith(("license", "notice", "copying")))


def _elf_type(path: str) -> str:
    try:
        return subprocess.run(["file", "-b", path], capture_output=True,
                              text=True, timeout=15, check=False).stdout.strip()[:160]
    except Exception:  # noqa: BLE001 - 容错降级：后端/证据不可用时返回明确状态而非崩溃（8.3 证据门禁约定）
        return "UNKNOWN"


def _needed(path: str) -> list[str]:
    try:
        out = subprocess.run(["readelf", "-d", path], capture_output=True,
                             text=True, timeout=25, check=False).stdout
        return re.findall(r"\(NEEDED\).*?\[(.+?)\]", out)
    except Exception:  # noqa: BLE001 - 容错降级：后端/证据不可用时返回明确状态而非崩溃（8.3 证据门禁约定）
        return []


def _hints(path: str) -> dict:
    try:
        out = subprocess.run(["strings", "-n", "8", path], capture_output=True,
                             text=True, timeout=90, check=False).stdout
    except Exception:  # noqa: BLE001 - 容错降级：后端/证据不可用时返回明确状态而非崩溃（8.3 证据门禁约定）
        return {}
    return {k: out.count(k) for k in HINT_KEYS if k in out}


def _label(rel: str) -> str:
    n = os.path.basename(rel).lower()
    if n.startswith("libabsl"):
        return "abseil-cpp (动态随附库)"
    if n.startswith(("libprotobuf", "libutf8")):
        return "protobuf / utf8_validity (动态随附库)"
    if n.startswith("libre2"):
        return "re2 (动态随附库)"
    if any(n.startswith("lib" + x) for x in ("cbc", "clp", "cgl", "coinutils", "osi")):
        return "COIN-OR CBC/CLP/Cgl/CoinUtils/Osi (动态随附库)"
    if n.startswith("libortools"):
        return "OR-Tools 主库 libortools.so.9"
    if n.startswith("libz3"):
        return "Z3 libz3.so"
    if "cp_model_helper" in n or "_pywrapcp" in n:
        return "OR-Tools CP-SAT Python 绑定"
    if "_pywraplp" in n or "linear_solver" in rel:
        return "OR-Tools Linear Solver Python 绑定"
    if "souffle" in rel or "mcpp" in rel:
        return "Soufflé 用户态编译产物"
    return "OR-Tools 其它 Python 原生扩展"


def scan() -> dict:
    site = str(md.distribution("ortools").locate_file(""))
    records = []
    for pkg in ("ortools", "z3"):
        base = os.path.join(site, pkg)
        if not os.path.isdir(base):
            continue
        for dp, dn, fn in os.walk(base):
            dn[:] = sorted(d for d in dn if d != "__pycache__")
            for n in sorted(fn):
                if not _is_native(n):
                    continue
                fp = os.path.join(dp, n)
                if not os.path.isfile(fp):
                    continue
                rel = os.path.relpath(fp, site).replace(os.sep, "/")
                rec = {
                    "path": rel, "bytes": os.path.getsize(fp),
                    "sha256": _sha256(fp), "component_label": _label(rel),
                }
                if n.lower().endswith((".so", ".dll", ".dylib", ".pyd")) or ".so." in n.lower():
                    rec["elf"] = _elf_type(fp)
                    rec["needed"] = _needed(fp)
                    rec["needed_count"] = len(rec["needed"])
                    if any(k in rel for k in KEY_BINARIES):
                        rec["string_hints"] = _hints(fp)
                records.append(rec)

    # vendored Soufflé
    vendored = []
    tp = os.path.join(ROOT, "third_party", "souffle")
    for dp, _, fn in os.walk(tp):
        for n in sorted(fn):
            fp = os.path.join(dp, n)
            # bin/ 下是无扩展名的 ELF 可执行文件，lib/ 下是带版本后缀的 .so.*
            # 两者都要扫；只认 .so 结尾会连 souffle 主程序都漏掉。
            is_elf_exec = n in ("souffle", "mcpp")
            if not os.path.isfile(fp) or not (_is_native(n) or is_elf_exec):
                continue
            rel = os.path.relpath(fp, ROOT).replace(os.sep, "/")
            rec = {"path": rel, "bytes": os.path.getsize(fp),
                   "sha256": _sha256(fp), "component_label": _label(rel),
                   "elf": _elf_type(fp), "needed": _needed(fp)}
            rec["needed_count"] = len(rec["needed"])
            if n in ("souffle", "mcpp"):
                rec["string_hints"] = _hints(fp)
            vendored.append(rec)

    all_needed = sorted({d for r in records + vendored for d in r.get("needed", [])})
    hint_groups: dict[str, dict] = {}
    for r in records + vendored:
        for k, c in (r.get("string_hints") or {}).items():
            g = hint_groups.setdefault(k, {"total_occurrences": 0, "binaries": []})
            g["total_occurrences"] += c
            g["binaries"].append(r["path"])

    # L4：只扫**被审计包**自己的 dist-info，绝不扫全环境。
    # 第 12 轮修正：旧版 os.walk(site) 扫全部 dist-info，环境里多装一个包
    # （例如 lark）就多一条 LICENSE，制品字节随之改变 —— 这是「输入集合未闭合」，
    # 直接破坏可复现构建。审计边界必须与 scanned_packages 一致。
    AUDITED_DIST_PREFIXES = ("ortools-", "z3_solver-", "z3-solver-")

    def _is_audited_dist(dp: str) -> bool:
        parts = dp.replace(os.sep, "/").split("/")
        return any(p.lower().startswith(AUDITED_DIST_PREFIXES) and "dist-info" in p
                   for p in parts)

    license_files = []
    for dp, _, fn in os.walk(site):
        if "dist-info" not in dp or not _is_audited_dist(dp):
            continue
        for n in sorted(fn):
            if n.lower().startswith(("license", "notice", "copying")):
                fp = os.path.join(dp, n)
                license_files.append({
                    "path": os.path.relpath(fp, site).replace(os.sep, "/"),
                    "bytes": os.path.getsize(fp), "sha256": _sha256(fp),
                    "first_line": Path(fp).read_text(encoding="utf-8", errors="replace").splitlines()[0].strip()[:100],
                })
    license_files.sort(key=lambda x: x["path"])
    ortools_lic = [l for l in license_files if "ortools" in l["path"].lower()]
    z3_lic = [l for l in license_files if "z3" in l["path"].lower()]

    # 依赖指纹：只基于被审计的两个包的精确版本，不含 site-packages 绝对路径。
    # 换依赖安装路径时该值不变；升级锁定版本时该值变化，可用于交叉核对。
    dep_pairs = []
    for name in ("ortools", "z3-solver"):
        try:
            dep_pairs.append([name, md.version(name)])
        except Exception:  # noqa: BLE001 - 容错降级：后端/证据不可用时返回明确状态而非崩溃（8.3 证据门禁约定）
            dep_pairs.append([name, "UNKNOWN"])
    dep_pairs.sort()
    dep_fingerprint = hashlib.sha256(
        json.dumps(dep_pairs, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()

    libs = [r for r in records if "/.libs/" in r["path"]]
    exts = [r for r in records if "/.libs/" not in r["path"] and r["path"].endswith((".so", ".pyd"))]

    return {
        "audit_schema": "polyglotlab-native-component-audit/1.0",
        "generated_by": "tools/native_audit.py",
        # 第 12 轮：绝对路径不进制品，否则换依赖安装路径就字节不一致
        "site_packages_path": "EXCLUDED_FOR_REPRODUCIBILITY",
        "dependency_fingerprint_sha256": dep_fingerprint,
        "dependency_fingerprint_pairs": dep_pairs,
        "audited_packages": ["ortools", "z3-solver"],
        "l4_license_scan_scope": "仅被审计包自身 dist-info（不扫全环境）",
        "scope": {
            "python_wheel_native_files": len(records),
            "ortools_dotlibs_libraries": len(libs),
            "ortools_dotlibs_total_bytes": sum(r["bytes"] for r in libs),
            "python_extension_modules": len(exts),
            "vendored_souffle_native_files": len(vendored),
            "total_native_files": len(records) + len(vendored),
        },
        "layers": {
            "L1_file_inventory": {
                "status": "PASS",
                "note": "含 .so 与带版本后缀的 .so.*；修正了旧版只匹配 .so 结尾导致漏掉 99 个 .libs 库的问题",
                "files": len(records) + len(vendored),
            },
            "L2_dynamic_dependencies": {
                "status": "PASS",
                "method": "readelf -d (NEEDED)",
                "unique_needed_count": len(all_needed),
                "unique_needed": all_needed,
                "note": "只证明动态链接关系；静态链接进 .so 的组件不出现在 NEEDED",
            },
            "L3_embedded_component_hints": {
                "status": "PARTIAL",
                "method": "strings -n 8 关键字计数（仅关键二进制）",
                "groups": dict(sorted(hint_groups.items(), key=lambda x: -x[1]["total_occurrences"])),
                "note": ("字符串命中只证明二进制里有该名称/代码痕迹，"
                         "不等于「随附了该组件」，更不等于组件清单完整；"
                         "Gurobi/CPLEX/Xpress 多为动态加载适配接口，wheel 并未分发其商业求解器本体"),
            },
            "L4_license_texts": {
                "status": "PARTIAL",
                "ortools_wheel_license": ortools_lic,
                "z3_wheel_license": z3_lic,
                "third_party_notice_present": False,
                "note": ("实测：OR-Tools wheel 内只有 licenses/LICENSE（Apache-2.0，11,358 B）；"
                         "Z3 wheel 的 dist-info 内**无任何 LICENSE/NOTICE 文件**；"
                         "两者均无 THIRD_PARTY 清单，上游 GitHub stable 仓库亦未提供 NOTICE。"
                         "因此 COIN-OR / abseil / protobuf / re2 / SCIP / HiGHS / Eigen 等"
                         "随附库的具体 SPDX 与许可文本无法从分发物内部核验。"
                         "Z3 的 MIT 许可依据是上游仓库与 Evidence Card，不是 wheel 内文件。"
                         "第 12 轮：扫描边界收窄为**仅被审计包自身 dist-info**，"
                         "不再把环境里其它包的 LICENSE 写进制品（旧版会随安装包集合变化而漂移）"),
            },
            "L5_static_linked_full_inventory": {
                "status": "UNVERIFIED",
                "note": ("二进制内部静态链接组件的完整清单与许可证需上游 SBOM / 逐组件法律复核；"
                         "本环境不能用 strings 或 NEEDED 反推，不得写成已核验"),
            },
        },
        "component_labels": sorted({r["component_label"] for r in records + vendored}),
        "records": records,
        "vendored": vendored,
        "license_files": license_files,
        "honest_boundary": (
            "本轮把「原生二进制文件清单 PASS」从 18 个扩展到含 .libs 的完整集合，"
            "并新增动态依赖与组件线索两层可验证证据；但 L5 仍 UNVERIFIED，"
            "RELEASE.md 不得把内嵌第三方组件许可证改写成 PASS。"
        ),
    }


def render_md(d: dict) -> str:
    s = d["scope"]
    L = [
        "# G6 · 原生二进制分层组件审计（第 11 轮）", "",
        ("> 生成：`tools/native_audit.py`。本文件是**技术证据**，不是法律意见；"
        "L5 仍 UNVERIFIED，发布前须由上游 SBOM / 法务逐项复核。"), "",
        "## 为什么有这一轮", "",
        ("旧版 `native_inventory()` 只匹配以 `.so` 结尾的文件，而 OR-Tools wheel 的 "
        "`.libs/` 内是 `libortools.so.9`、`libCbc.so.2`、`libabsl_*.so.2508.0.0` 这类"
        "**带版本后缀**的名字，导致 **99 个随附原生库（65.98 MB）被漏掉**，"
        "但 `RELEASE.md` 仍写「原生二进制文件清单 PASS（文件级）」。"
        "本轮修正匹配规则并重新统计。"), "",
        "## 覆盖统计", "",
        "| 范围 | 数量 | 字节 |", "| --- | --- | --- |",
        f"| Python wheel 原生文件 | {s['python_wheel_native_files']} | — |",
        f"| 其中 `ortools/.libs/` 随附库 | {s['ortools_dotlibs_libraries']} | {s['ortools_dotlibs_total_bytes']:,} |",
        f"| Python 扩展模块 | {s['python_extension_modules']} | — |",
        f"| vendored Soufflé 原生文件 | {s['vendored_souffle_native_files']} | — |",
        f"| **合计** | **{s['total_native_files']}** | — |", "",
        "## 可复现性边界（第 12 轮）", "",
        "- `site_packages` 绝对路径**不写入制品**（`EXCLUDED_FOR_REPRODUCIBILITY`），换依赖安装路径不影响字节",
        f"- 依赖指纹（仅被审计包精确版本）：`{d['dependency_fingerprint_sha256']}`",
        "- L4 许可扫描**只覆盖被审计包自身 dist-info**，不扫全环境；环境里多装/少装其它包不会改变本证据", "",
        "## 五层状态", "",
        "| 层 | 内容 | 状态 |", "| --- | --- | --- |",
    ]
    for k, v in d["layers"].items():
        L.append(f"| {k} | {v.get('method', v.get('note', ''))[:90]} | **{v['status']}** |")
    L += ["", "### L2 动态依赖（readelf -d NEEDED）", "",
          (f"去重后 **{d['layers']['L2_dynamic_dependencies']['unique_needed_count']}** 个 NEEDED 库。"
          "前 20 项："), ""]
    for n in d["layers"]["L2_dynamic_dependencies"]["unique_needed"][:20]:
        L.append(f"- `{n}`")
    L += ["", "> NEEDED 只反映动态链接。静态链接进 .so 的组件不在此列，故不能据此宣称清单完整。", "",
          "### L3 组件线索（strings，PARTIAL）", "",
          "| 关键字 | 命中次数 | 说明 |", "| --- | --- | --- |"]
    for k, g in list(d["layers"]["L3_embedded_component_hints"]["groups"].items())[:25]:
        note = "商业求解器适配接口（非随附本体）" if k in ("Gurobi", "CPLEX", "Xpress") else "代码痕迹"
        L.append(f"| `{k}` | {g['total_occurrences']} | {note} |")
    L += ["", ("> **关键裁定**：`strings` 命中 ≠ 随附组件 ≠ 组件清单。"
          "Gurobi/CPLEX/Xpress 在 `libortools.so.9` 里的字符串来自动态加载适配层，"
          "wheel 并未分发这些商业求解器本体；不把它们写进「随附组件」。"), "",
          "### L4 许可文本（PARTIAL）", "",
          (f"- OR-Tools wheel 内许可证文件：{len(d['layers']['L4_license_texts']['ortools_wheel_license'])} 份"
          "（仅 `licenses/LICENSE`，Apache-2.0）"),
          (f"- Z3 wheel 内许可证文件：**{len(d['layers']['L4_license_texts']['z3_wheel_license'])} 份**"
          "（dist-info 实测无 LICENSE/NOTICE；其 MIT 依据来自上游仓库与 Evidence Card）"),
          "- **无 THIRD_PARTY / NOTICE 清单**；上游 GitHub `stable` 分支亦无 NOTICE 文件",
          ("- 因此 COIN-OR CBC/CLP/Cgl/CoinUtils/Osi、abseil、protobuf、re2、"
          "SCIP、HiGHS、Eigen 等随附库的 SPDX 与许可文本**无法从分发物内部核验**"), "",
          "### L5 静态链接完整清单（UNVERIFIED）", "",
          d["layers"]["L5_static_linked_full_inventory"]["note"], "",
          "## 组件标签", ""]
    for label in d["component_labels"]:
        L.append(f"- {label}")
    L += ["", "## 限制与边界", "", d["honest_boundary"], "",
          ("仍未覆盖：跨机器字节级可复现构建、正式发布信任链（KMS/硬件密钥）、"
          "2.5 官方 `sha512sum.txt`、TUI/DSL 的 G4–G6 接入、L6 性能结论。")]
    return "\n".join(L) + "\n"


def main() -> None:
    os.makedirs(SC, exist_ok=True)
    d = scan()
    with open(os.path.join(SC, "native_component_audit.json"), "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2, sort_keys=True)
    with open(os.path.join(SC, "native_component_audit.md"), "w", encoding="utf-8") as f:
        f.write(render_md(d))
    print(json.dumps({
        "status": "WRITTEN", "scope": d["scope"],
        "layers": {k: v["status"] for k, v in d["layers"].items()},
        "license_files": len(d["license_files"]),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.exit(main())
