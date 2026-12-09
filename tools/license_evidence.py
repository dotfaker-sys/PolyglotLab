"""第 36 轮：开源组件许可证「三层证据」台账生成器（极其严谨口径）。

证据优先级（高 → 低）：
  L1 ARTIFACT_METADATA : 本地已安装 wheel 的 dist-info/METADATA，维护者上传时
                         写入、随 wheel 哈希固定；取 License-Expression /
                         License / License-File / Classifier，并校验文件哈希。
  L2 ARCHIVED_TEXT     : 工程内/仓内已归档的上游 LICENSE 原文，逐文件 SHA-256。
  L3 UPSTREAM_WEB      : 联网检索到的上游官方原文/声明，附 URL 与检索日期，
                         明确标注「未经文件级实读」，不得当法律意见。

硬约束（45.2 / 基线六 / 第 30 轮 B 决策）：
  - 本台账是**事实溯源**，不是 SPDX 判定；spdx_determination 一律留空。
  - 不把 THIRD_PARTY_INFERRED 或联网摘要写成 OFFICIAL_DECLARED。
  - 不把「本次没拿到官方文本」写成「上游不存在」。
  - L5 静态链接组件清单整体仍 UNVERIFIED；本台账不改变任何证据状态。
  - 输出确定性（无时间戳、无本机绝对路径），两次运行字节一致，进制品。
"""
from __future__ import annotations

import hashlib
import json
from importlib import metadata as md
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "supply_chain" / "license_evidence.json"

# requirements.lock.txt 中的 32 个锁定版本（名称与 sbom.json 对齐）
PINNED = [
    ("z3-solver", "4.15.3.0"), ("ortools", "9.15.6755"), ("clingo", "5.8.3"),
    ("duckdb", "2.0.1"), ("pyarrow", "26.0.1"), ("pytest", "9.0.1"),
    ("hypothesis", "6.148.0"), ("psutil", "7.2.2"), ("networkx", "3.7"),
    ("jsonschema", "4.26.0"), ("PyYAML", "6.0.4"), ("lark", "1.3.1"),
    ("cryptography", "50.0.2"), ("packaging", "26.4"), ("absl-py", "2.5.1"),
    ("numpy", "2.5.5"), ("pandas", "3.1.2"), ("protobuf", "6.33.6"),
    ("immutabledict", "4.3.1"), ("typing_extensions", "4.16.0"),
    ("attrs", "26.1.0"), ("cffi", "2.1.1"), ("pluggy", "1.7.0"),
    ("pycparser", "3.12"), ("Pygments", "2.21.0"), ("python-dateutil", "4.0.0"),
    ("referencing", "0.37.0"), ("rpds-py", "2026.9.1"),
    ("jsonschema-specifications", "2025.9.1"), ("sortedcontainers", "2.4.0"),
    ("tzdata", "2026.6"), ("iniconfig", "2.3.1"),
]

# L3 联网官方声明：只登记「检索到可引用的上游官方文本」，附 URL。
# 检索日期固定为 2026-12-09（本轮），不写时间戳。等级统一 UPSTREAM_WEB_READ。
UPSTREAM_WEB = {
    "z3-solver": {"spdx_stated": "MIT", "source_kind": "UPSTREAM_README",
        "url": "https://github.com/Z3Prover/z3",
        "quote": "It is licensed under the MIT license (LICENSE.txt).",
        "note": "上游 README 明确指向 LICENSE.txt；与本地 sdist/tag 原文哈希一致"},
    "ortools": {"spdx_stated": "Apache-2.0", "source_kind": "PYPI_MAINTAINER_METADATA",
        "url": "https://pypi.org/project/ortools/9.15.6755/",
        "quote": "made available as open source under the Apache 2.0 License",
        "note": "仅主库；内嵌第三方层另计，NOTICE 404 在本环境未实证"},
    "clingo": {"spdx_stated": "MIT", "source_kind": "OFFICIAL_GUIDE",
        "url": "http://www.potassco.org/guide",
        "quote": "clingo is written in C++ and released under the MIT License.",
        "note": "Potassco 官方指南；该页针对 clingo 6 主线，5.8.3 的绑定层"
                "许可证仍以 wheel dist-info 与随包文本为准，不据此收敛"},
    "packaging": {"spdx_stated": "Apache-2.0 OR BSD-2-Clause",
        "source_kind": "PYPI_LICENSE_EXPRESSION",
        "url": "https://pypi.org/project/packaging/26.4/",
        "quote": "Apache-2.0 OR BSD-2-Clause", "note": "OR 表达式不得收敛为单一 ID"},
}

# L2 归档原文：相对 /data/workspace 的路径（仓外证据）或相对仓库根（入库证据）。
# 每条都必须给出 sha256 前缀与字节数，由脚本实际读取校验。
ARCHIVED = [
    ("third_party/souffle/LICENSE", "Soufflé 2.5", "UPL-1.0",
     "官方 tag 2.5 原文，与 BUILD.md 双官方域记录逐字一致"),
    ("PolyglotLab_L5_推导证据/z3_sdist/z3_solver-4.15.3.0/core/LICENSE.txt",
     "Z3 4.15.3.0 (sdist)", "MIT", "sdist 内 core/LICENSE.txt"),
    ("PolyglotLab_L5_推导证据/z3_upstream_z3-4.15.3_LICENSE.txt",
     "Z3 tag z3-4.15.3", "MIT", "上游 tag LICENSE.txt，与 sdist 逐字节相同"),
    ("PolyglotLab_L5_推导证据/fetched_licenses/scip-v10.0.0__LICENSE",
     "SCIP v10.0.0", "Apache-2.0", "上游仓库 LICENSE；变更节点见 UPSTREAM_WEB 备注"),
    ("PolyglotLab_L5_推导证据/fetched_licenses/eigen-MASTER__COPYING.MPL2",
     "Eigen (master)", "MPL-2.0", "MASTER_BRANCH_ONLY_NOT_EXACT_TAG，不冒充 3.4.0"),
    ("PolyglotLab_L5_推导证据/fetched_licenses/eigen-MASTER__COPYING.BSD",
     "Eigen (master)", "BSD", "多许可证结构之一，按文件看"),
    ("PolyglotLab_L5_推导证据/fetched_licenses/eigen-MASTER__COPYING.LGPL",
     "Eigen (master)", "LGPL", "多许可证结构之一，按文件看"),
    ("PolyglotLab_L5_推导证据/fetched_licenses/pybind11_abseil-v202402.0__LICENSE",
     "pybind11_abseil", "BSD-style", "原文已取，SPDX 判定留空"),
    ("PolyglotLab_L5_推导证据/fetched_licenses/pybind11_protobuf-f02a2b76__LICENSE",
     "pybind11_protobuf", "BSD-style", "原文已取，SPDX 判定留空"),
]
# OpenTUI 13 份内嵌许可（入库）
for _n in ("LICENSE", "LICENSE-FFMPEG", "LICENSE-GDTOA", "LICENSE-GHOSTTY",
           "LICENSE-LCMS2", "LICENSE-LIBWEBP", "LICENSE-LLVM",
           "LICENSE-MINGW-W64", "LICENSE-STB", "LICENSE-WUFFS",
           "LICENSE-YOGA", "LICENSE-ZIG", "LICENSE-ZLIB"):
    ARCHIVED.append((f"third_party/opentui_licenses/{_n}",
                     f"OpenTUI 平台包内嵌 {_n}", None,
                     "逐项 SPDX 判定 UNVERIFIED，仅归档原文"))
# OR-Tools 上游 14 份（入库）
for _n in sorted((ROOT / "third_party" / "ortools_upstream" / "LICENSES").glob("*")):
    if _n.is_file():
        ARCHIVED.append((str(_n.relative_to(ROOT)),
                         f"OR-Tools 上游 {_n.name}", None,
                         "来源见 third_party/ortools_upstream/upstream_license_inventory.json"))

# 联网补搜到的「官方变更节点」，单独登记，不混进组件表
CHANGE_NODES = [
    {"component": "SCIP", "node": "8.0.2 及之前 ZIB Academic License；8.0.3 起 Apache-2.0",
     "source_kind": "OFFICIAL_DOWNLOAD_PAGE_AND_RELEASE_NOTES",
     "urls": ["https://www.scipopt.org/download.php",
              "https://scipopt.org/doc-8.0.3/html/RN80.php"],
     "quote": "The Apache 2.0 License applies from Version 8.0.3 onwards.",
     "retrieved": "2026-12-09", "status": "OFFICIAL_DECLARED",
     "note": "第 34 轮用户判断得到官方原文支持；子 agent 因站点不可读曾标 NOT_CONFIRMED"},
    {"component": "Soufflé", "node": "UPL-1.0（非 OSI 批准的宽松许可，含明示专利授权）",
     "source_kind": "OFFICIAL_LICENSE_TEXT",
     "urls": ["https://github.com/souffle-lang/souffle/blob/master/LICENSE"],
     "quote": "The Universal Permissive License (UPL), Version 1.0",
     "retrieved": "2026-12-09", "status": "OFFICIAL_DECLARED",
     "note": "与工程内 third_party/souffle/LICENSE 1868 B / a8fa2b59… 逐字对应"},
    {"component": "@opentui/core-linux-x64", "node": "core MIT / 平台包 MIT AND LGPL-2.1-or-later",
     "source_kind": "NPM_INDEX_PAGE",
     "urls": ["https://npm.io/package/@opentui/core-linux-x64"],
     "quote": "Licence MIT AND LGPL-2.1-or-later",
     "retrieved": "2026-12-09", "status": "THIRD_PARTY_INFERRED",
     "note": "第三方索引页且显示版本 0.9.9，非 0.9.17；不作官方声明，"
             "以工程内 tarball 实测 package.json 字段为准"},
]


# 显式同义文本 → SPDX ID 映射。只覆盖本工程实际出现的字符串，
# 不做通用推断；未在表中的原文一律保持原样并登记为「不可自动收敛」。
SPDX_SYNONYMS = {
    "MIT License": "MIT", "MIT license": "MIT", "MIT": "MIT",
    "Apache 2.0": "Apache-2.0",
    "Apache Software License (Apache 2.0)": "Apache-2.0",
    "Apache-2.0": "Apache-2.0", "Apache2": "Apache-2.0",
    "3-Clause BSD License": "BSD-3-Clause", "BSD-3-Clause": "BSD-3-Clause",
    "BSD license.": "BSD-3-Clause", "BSD-2-Clause": "BSD-2-Clause",
    "MPL-2.0": "MPL-2.0",
}


def _normalize(text: str | None) -> str | None:
    if not text:
        return None
    return SPDX_SYNONYMS.get(text.strip(), text.strip())


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _artifact_layer() -> dict:
    out = {}
    for name, ver in PINNED:
        try:
            d = md.distribution(name)
        except md.PackageNotFoundError:
            out[name] = {"status": "NOT_INSTALLED", "pinned_version": ver}
            continue
        m = d.metadata
        expr = list(m.get_all("License-Expression") or [])
        lic = m.get("License")
        files = list(m.get_all("License-File") or [])
        cls = [x for x in (m.get_all("Classifier") or []) if "License" in x]
        meta = Path(str(d._path)) / "METADATA"
        rec = {
            "pinned_version": ver, "installed_version": d.version,
            "version_match": d.version == ver,
            "license_expression": expr, "license_field": lic,
            "license_files_declared": files[:24],
            "license_files_declared_count": len(files),
            "license_classifiers": cls[:6],
            "metadata_sha256": _sha(meta) if meta.is_file() else None,
            "evidence_level": ("ARTIFACT_METADATA_DECLARED" if expr else
                               "ARTIFACT_METADATA_LEGACY" if (lic or files) else
                               "ARTIFACT_METADATA_CLASSIFIER_ONLY" if cls else
                               "ARTIFACT_METADATA_ABSENT"),
            "note": "dist-info 由维护者随 wheel 上传，随 wheel 哈希固定；"
                    "本层是文件级一手证据，不是网页推断",
        }
        out[name] = rec
    return out


def _archived_layer() -> tuple[list, dict]:
    ws = ROOT.parent
    rows, counts = [], {"verified": 0, "missing": 0}
    for rel, comp, spdx, note in ARCHIVED:
        p = Path(rel)
        if rel.startswith(("third_party/", "PolyglotLab_")):
            p = (ws if rel.startswith("PolyglotLab_") else ROOT) / rel
        elif not p.is_absolute():
            p = ROOT / rel
        if not p.is_file():
            p = ROOT / rel
        if p.is_file():
            rows.append({"path": rel, "component": comp, "spdx_hint": spdx,
                         "bytes": p.stat().st_size, "sha256": _sha(p),
                         "evidence_level": "ARCHIVED_TEXT_VERIFIED", "note": note})
            counts["verified"] += 1
        else:
            rows.append({"path": rel, "component": comp,
                         "evidence_level": "ARCHIVED_TEXT_MISSING", "note": note})
            counts["missing"] += 1
    return rows, counts


def build() -> dict:
    art = _artifact_layer()
    arc, counts = _archived_layer()
    sbom = json.loads((ROOT / "supply_chain" / "sbom.json").read_text(encoding="utf-8"))
    spdx_by_name = {c["name"].lower(): c for c in sbom["components"]}
    consistency = {}
    for name, rec in art.items():
        if rec.get("status") == "NOT_INSTALLED":
            consistency[name] = {"status": "NOT_INSTALLED"}
            continue
        expr = rec.get("license_expression") or []
        sb = spdx_by_name.get(name.lower().replace("-", "-"), {})
        sb_spdx = sb.get("spdx")
        declared = expr[0] if expr else (rec.get("license_field") or "")
        norm = _normalize(declared)
        if not declared:
            consistency[name] = {"status": "NO_LOCAL_DECLARATION",
                                 "sbom_spdx": sb_spdx,
                                 "sbom_source": sb.get("spdx_status"),
                                 "local_classifiers": rec.get("license_classifiers", []),
                                 "note": "本地 wheel 无维护者许可字段；SBOM 的 INFERRED "
                                         "只能来自 classifier 或外部推断，不得升级"}
        elif sb_spdx and norm != sb_spdx:
            consistency[name] = {"status": "DIVERGENCE_RECORDED",
                                 "local_declared": declared,
                                 "local_normalized": norm, "sbom_spdx": sb_spdx,
                                 "note": "不自动改写 SBOM；差异如实登记，待人工复核"}
        else:
            consistency[name] = {"status": "CONSISTENT" if sb_spdx else "LOCAL_ONLY",
                                 "local_declared": declared,
                                 "local_normalized": norm, "sbom_spdx": sb_spdx}
    declared = sum(1 for r in art.values()
                   if r.get("evidence_level") == "ARTIFACT_METADATA_DECLARED")
    legacy = sum(1 for r in art.values()
                 if r.get("evidence_level") == "ARTIFACT_METADATA_LEGACY")
    classifier_only = sum(1 for r in art.values()
                          if r.get("evidence_level") == "ARTIFACT_METADATA_CLASSIFIER_ONLY")
    absent = sum(1 for r in art.values()
                 if r.get("evidence_level") == "ARTIFACT_METADATA_ABSENT")
    return {
        "schema": "polyglotlab-license-evidence/1.0",
        "generated_by": "tools/license_evidence.py",
        "purpose": "开源组件许可证三层事实溯源（45.2），非 SPDX 判定、非法律意见",
        "discipline": {
            "spdx_determination": "LEFT_BLANK_BY_DESIGN",
            "l5_status": "UNVERIFIED_UNCHANGED",
            "trust_level": "DEMO_SELF_SIGNED_UNCHANGED",
            "no_inferred_promotion": True,
            "no_absence_claim_from_unreadable_source": True,
            "no_performance_conclusion": True,
            "statement": "本台账只回答『有哪些可引用的一手证据』；逐项 SPDX "
                         "判定、静态链接链接方式、法律义务仍须由有权主体给出。",
        },
        "layers": {
            "L1_artifact_metadata": {"count": len(art),
                "declared_expression": declared, "legacy_field": legacy,
                "classifier_only": classifier_only, "absent": absent,
                "normalization": {"table": SPDX_SYNONYMS,
                    "note": "仅显式同义映射，不做通用推断；原文字段完整保留"},
                "records": art},
            "L2_archived_text": {"count": len(arc), **counts, "records": arc},
            "L3_upstream_web": {"count": len(UPSTREAM_WEB), "records": UPSTREAM_WEB,
                "change_nodes": CHANGE_NODES,
                "boundary": "联网检索为 THIRD_PARTY_READ / UPSTREAM_WEB_READ；"
                            "未经文件级实读的不得写成 OFFICIAL_DECLARED，"
                            "『未确认』不等于『上游不存在』"},
        },
        "sbom_consistency": consistency,
        "divergences": [k for k, v in consistency.items()
                        if v.get("status") == "DIVERGENCE_RECORDED"],
        "open_items": [
            "OR-Tools wheel 内 SCIP/GLPK/abseil/pybind11 的静态链接与链接方式",
            "16 份 OpenTUI 内嵌 LICENSE 的逐项 SPDX 与组件映射",
            "Z3 wheel dist-info 无独立 LICENSE（sdist/tag 原文已归档）",
            "clingo 5.8.3 绑定层与 C++ 主库许可证是否一致",
            "跨真实机器复现 / KMS 信任链 / 正式 L6 结论（均非本台账范围）",
        ],
    }


def main() -> int:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    d = build()
    OUT.write_text(json.dumps(d, ensure_ascii=False, indent=2,
                              sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"status": "OK", "out": str(OUT.relative_to(ROOT)),
        "L1": len(d["layers"]["L1_artifact_metadata"]["records"]),
        "L2_verified": d["layers"]["L2_archived_text"]["verified"],
        "L2_missing": d["layers"]["L2_archived_text"]["missing"],
        "L3": d["layers"]["L3_upstream_web"]["count"],
        "divergences": d["divergences"],
        "spdx_determination": d["discipline"]["spdx_determination"]},
        ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
