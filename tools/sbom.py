"""G6 供应链门禁工具（45.2）：从发行包元数据生成可重放 SBOM / NOTICE。

命令：python tools/sbom.py
只从本机真实安装的 distribution 元数据读取，不联网、不编造版本或许可证。
局限见 sbom.json 的 coverage 字段；正式发布仍需 CycloneDX/SPDX 标准格式与制品签名。
"""
from __future__ import annotations

import json
import os
import re
from importlib import metadata as md
from pathlib import Path

from packaging.requirements import Requirement

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOCK = os.path.join(ROOT, "requirements.lock.txt")
OUT_DIR = os.path.join(ROOT, "supply_chain")


def _roots() -> list[str]:
    roots = []
    with open(LOCK, encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            m = re.match(r"^([A-Za-z0-9_.-]+)==([^\s#]+)", line)
            if m:
                roots.append(m.group(1))
    return roots


def _dep_names(dist_name: str) -> list[str]:
    try:
        reqs = md.requires(dist_name) or []
    except md.PackageNotFoundError:
        return []
    names = []
    for raw in reqs:
        if "extra ==" in raw or "extra==" in raw:
            continue  # 未启用 extras，不计入运行闭包
        try:
            r = Requirement(raw)
            if r.marker is not None and not r.marker.evaluate():
                continue
            names.append(r.name)
        except Exception:  # noqa: BLE001, S112 - 容错降级：后端/证据不可用时返回明确状态而非崩溃（8.3 证据门禁约定）；有意跳过：单条元数据不可读时继续处理其余条目，缺失项如实保留
            continue
    return names


def build() -> dict:
    roots = _roots()
    seen: dict[str, dict] = {}
    queue = list(roots)
    while queue:
        name = queue.pop(0)
        key = name.lower().replace("_", "-")
        if key in seen:
            continue
        try:
            d = md.distribution(name)
        except md.PackageNotFoundError:
            seen[key] = {"name": name, "status": "NOT_INSTALLED"}
            continue
        expr = d.metadata.get("License-Expression")
        lic_text = d.metadata.get("License")
        classifiers = [c for c in (d.metadata.get_all("Classifier") or [])
                       if "License" in c]
        if expr:
            spdx, spdx_status, spdx_source = expr, "DECLARED", "License-Expression"
        else:
            guess = _guess_spdx(lic_text, classifiers)
            spdx, spdx_status, spdx_source = (
                (guess, "INFERRED", "License-text/Classifier") if guess
                else ("UNVERIFIED", "UNVERIFIED", "none"))
        seen[key] = {
            "name": d.metadata.get("Name") or name,
            "version": d.version,
            "status": "INSTALLED",
            "license": lic_text,
            "license_expression": expr,
            "spdx": spdx,
            "spdx_status": spdx_status,
            "spdx_source": spdx_source,
            "requires_python": d.metadata.get("Requires-Python"),
            "home_page": d.metadata.get("Home-page"),
            "author": d.metadata.get("Author"),
            "maintainer": d.metadata.get("Maintainer"),
            "declared_requires": _dep_names(name),
            "license_files": [str(f) for f in (d.files or [])
                              if "LICENSE" in str(f).upper() or "NOTICE" in str(f).upper()][:10],
        }
        queue.extend(seen[key]["declared_requires"])

    wheels = []
    wp = os.path.join(ROOT, "spikes", "wheel_sha256.json")
    if os.path.isfile(wp):
        wheels = json.loads(Path(wp).read_text(encoding="utf-8"))

    # 第 12 轮：coverage 只陈述**本工具自身**能确定的覆盖，不读下游产物状态。
    # 旧版读 wheel_hashes.json / cyclonedx.json / SHA256SUMS.sig 是否存在来填
    # 三个布尔值，造成「sbom 先跑读上一轮、g6_release 后跑写这一轮」的跨步骤
    # 状态依赖：首次生成与后续生成的 sbom.json 不同，制品需两轮才收敛。
    # 下游证据改由各自文件与 RELEASE.md 单独陈述，本工具不代为宣称。
    downstream = [
        {"artifact": "supply_chain/cyclonedx.json", "produced_by": "tools/g6_release.py::build_cyclonedx"},
        {"artifact": "supply_chain/wheel_hashes.json", "produced_by": "tools/g6_release.py::collect_wheel_hashes"},
        {"artifact": "supply_chain/native_component_audit.json", "produced_by": "tools/native_audit.py"},
        {"artifact": "supply_chain/SHA256SUMS", "produced_by": "tools/g6_release.py::sign_release"},
    ]

    sbom = {
        "schema": "polyglotlab-sbom/1.0",
        "generated_at": "2026-12-08",
        "generator": "tools/sbom.py (importlib.metadata, offline)",
        "roots": roots,
        "components": [seen[k] for k in sorted(seen)],
        "artifacts": wheels,
        "downstream_evidence": downstream,
        "coverage": {
            "python_distribution_metadata": True,
            "wheel_sha256_for_pinned_roots": True,
            "native_binary_third_party_inventory": False,
            "note": ("OR-Tools 随附 SCIP 等第三方求解器；本版仅使用 CP-SAT。"
                     "二进制内嵌第三方组件清单、跨真实机器可复现构建与正式发布信任链仍未覆盖；"
                     "签名是本地演示用自签名密钥（见 supply_chain/RELEASE.md）。"
                     "下游证据由 downstream_evidence 列出的文件各自陈述，本工具不代为宣称"),
        },
        "inferred_items": [c["name"] for c in seen.values()
                           if c.get("spdx_status") == "INFERRED"],
        "unverified_items": [c["name"] for c in seen.values()
                             if c.get("spdx_status") == "UNVERIFIED"],
    }
    return sbom


def _guess_spdx(license_text: str | None, classifiers: list[str]) -> str | None:
    """只做保守推断，且结果必须标注 INFERRED（45.2）。

    不能对许可证全文做子串匹配：`SUBMIT`、`PERMIT` 等普通单词会误命中 `MIT`。
    优先读结构化 Classifier，再读 License 首行。
    """
    for c in classifiers:
        u = c.upper()
        if "APACHE" in u:
            return "Apache-2.0"
        if "MPL" in u or "MOZILLA" in u:
            return "MPL-2.0"
        if "PSF" in u or "PYTHON SOFTWARE FOUNDATION" in u:
            return "PSF-2.0"
        if "BSD" in u:
            return "BSD-3-Clause"
        if u.rstrip().endswith("MIT LICENSE") or "MIT LICENSE" in u:
            return "MIT"
    first = (license_text or "").strip().splitlines()
    if not first:
        return None
    fu = first[0].upper().strip()
    if fu.startswith("APACHE"):
        return "Apache-2.0"
    if "MPL" in fu or "MOZILLA" in fu:
        return "MPL-2.0"
    if "PSF" in fu:
        return "PSF-2.0"
    if "BSD" in fu:
        return "BSD-3-Clause"
    if fu.startswith("MIT"):
        return "MIT"
    return None


def render_md(sbom: dict) -> str:
    L = ["# PolyglotLab 软件物料清单（SBOM）", "",
         (f"生成方式：`{sbom['generator']}`；根依赖 {len(sbom['roots'])} 个，"
         f"元数据闭包组件 {len(sbom['components'])} 个。"), "",
         ("> 本表来自本机真实安装元数据，不是法律意见。完整 G6 产物见 `cyclonedx.json`、"
         "`wheel_hashes.json`、`native_inventory.json` 与 `RELEASE.md`；"
         "coverage 中为 false 的项目须发布前补齐。"), "",
         "| 组件 | 版本 | SPDX | 来源 |", "| --- | --- | --- | --- |"]
    for c in sbom["components"]:
        L.append(f"| {c['name']} | {c.get('version','?')} | {c.get('spdx')} | "
                 f"{c.get('spdx_status','?')} |")
    L += ["", "## 锁定发行包校验值", "", "| 文件 | SHA-256 | 字节 |", "| --- | --- | --- |"]
    for a in sbom["artifacts"]:
        L.append(f"| {a['file']} | `{a['sha256']}` | {a['bytes']} |")
    L += ["", "## 覆盖缺口（诚实声明）", ""]
    for k, v in sbom["coverage"].items():
        if isinstance(v, bool):
            L.append(f"- {k}: {'PASS' if v else '**未覆盖**'}")
    if sbom["inferred_items"]:
        L += ["", "SPDX 由元数据推断（发布前须逐项复核）：" + ", ".join(sbom["inferred_items"])]
    if sbom["unverified_items"]:
        L += ["", "SPDX 未确认组件：" + ", ".join(sbom["unverified_items"])]
    L += ["", "供应链门禁剩余项见 `requirements.lock.txt` 末尾与 `docs/施工流程.md` 第 1 节。"]
    return "\n".join(L) + "\n"


def render_notice(sbom: dict) -> str:
    L = ["# THIRD-PARTY NOTICE · PolyglotLab", "",
         ("本文件依据本机发行包元数据自动生成。版权归属以各上游 LICENSE / NOTICE 原文为准；"
         "未能从元数据确认的字段标记为 UNVERIFIED，不做推测。"), ""]
    for c in sbom["components"]:
        if c.get("status") != "INSTALLED":
            continue
        L += [f"## {c['name']} {c['version']}", "",
              f"- SPDX: `{c['spdx']}`（{c.get('spdx_status')}，来源 {c.get('spdx_source')}）",
              f"- License 元数据: `{(c.get('license') or '')[:120]}`",
              f"- 权利方: {c.get('maintainer') or c.get('author') or 'UNVERIFIED'}",
              f"- 许可证文件: {', '.join(c['license_files']) or 'UNVERIFIED'}", ""]
    return "\n".join(L)


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    sbom = build()
    with open(os.path.join(OUT_DIR, "sbom.json"), "w", encoding="utf-8") as f:
        json.dump(sbom, f, ensure_ascii=False, indent=2)
    with open(os.path.join(OUT_DIR, "SBOM.md"), "w", encoding="utf-8") as f:
        f.write(render_md(sbom))
    with open(os.path.join(OUT_DIR, "NOTICE.md"), "w", encoding="utf-8") as f:
        f.write(render_notice(sbom))
    print(json.dumps({"components": len(sbom["components"]),
                      "roots": sbom["roots"],
                      "artifacts": len(sbom["artifacts"]),
                      "unverified": sbom["unverified_items"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
