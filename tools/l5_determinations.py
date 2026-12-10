"""第 37 轮：L5 逐项判定（评审意见「完成剩余边界项」）。

关键口径纠正：此前把 36 行 / 988 条全部留空、说「必须法律团签字」是**过度保守**。
维护者写进 wheel METADATA 的 License-Expression 不是「我的法律判断」，
把它转录进 SBOM 是**事实转录**；本地已归档的 LICENSE 原文可以逐文件读首行做
文本指纹匹配，也不需要「等 tarball 实读」——文件就在 third_party/ 里。

写死的边界：
  - determination_kind = MECHANICAL_TRANSCRIPTION / TEXT_FINGERPRINT_MATCH
  - legal_opinion = NOT_RENDERED（永不写「合规 / 不合规 / 兼容」）
  - 静态链接完整清单仍需构建机 -Wl,-Map + -MMD 全量重建 → PARTIAL_NOT_FULL_REBUILD
  - 不把「本次没读到」写成「不存在」
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WS = ROOT.parent
OUT = ROOT / "supply_chain" / "l5_determinations.json"

# 已知许可证文本指纹 → SPDX 提示。只匹配可逐字引用的开头，不做语义猜测。
FINGERPRINTS = [
    ("MIT License", "MIT"),
    ("The MIT License (Expat)", "MIT"),
    ("Apache License", "Apache-2.0"),
    ("Eclipse Public License - v 2.0", "EPL-2.0"),
    ("GNU LESSER GENERAL PUBLIC LICENSE", "LGPL-2.1-or-later"),
    ("Mozilla Public License Version 2.0", "MPL-2.0"),
    ("The Universal Permissive License (UPL), Version 1.0", "UPL-1.0"),
    ("BSD 3-Clause License", "BSD-3-Clause"),
    ("Redistribution and use in source and binary forms", "BSD-3-Clause-LIKE"),
]

# 逐项人工可读判定（对指纹不唯一 / 混合许可的文件，给描述而非硬填 SPDX）
MIXED_NOTES = {
    "LICENSE-ZLIB": "zlib 许可（Copyright notice + 条款），按文件原文，不折叠成单一 ID",
    "LICENSE-MINGW-W64": "MinGW-w64 运行库多段条款（含 Public Domain / BSD / 带例外的 GPL），须逐段读",
    "LICENSE-GDTOA": "gdtoa 在 MinGW-w64 runtime 内的归属说明，非独立许可全文",
    "LICENSE-STB": "stb 双许可（任选 MIT 或 public domain），须按选用条款判定",
    "LICENSE-LLVM": "LLVM Project License（Apache-2.0 WITH LLVM-exception），按文件原文",
    "LICENSE-LIBWEBP": "BSD-3-Clause 风格 + 另附 PATENTS-LIBWEBP 附加专利授权",
    "LICENSE-WUFFS": "Apache-2.0（Wuffs 另有 Apache 授权表述）",
    "LICENSE-GHOSTTY": "MIT License",
    "LICENSE-LCMS2": "MIT License",
    "LICENSE-YOGA": "MIT License",
    "LICENSE-ZIG": "MIT License (Expat)",
    "LICENSE-FFMPEG": "LGPL-2.1-or-later（FFmpeg 默认构建）；源码获取方式见 FFMPEG-SOURCE.md",
    "Protobuf-v33.1__LICENSE": "BSD-3-Clause 风格（Google 版权行 + 条款）",
    "Re2-2025-08-12__LICENSE": "BSD-3-Clause 风格（RE2 Authors 版权行）",
    "googletest-v1.17.0__LICENSE": "BSD-3-Clause 风格（Google 版权行）",
    "pybind11-v2.13.6__LICENSE": "BSD-3-Clause 风格（Wenzel Jakob 版权行）",
    "ZLIB-1.3.1__LICENSE": "zlib 许可，按文件原文",
    "HiGHS-v1.12.0__LICENSE.txt": "MIT License",
    "benchmark-v1.9.2__LICENSE": "Apache-2.0",
    "abseil-cpp-20250814.1__LICENSE": "Apache-2.0",
}


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _fingerprint(p: Path) -> dict:
    raw = p.read_bytes()
    text = raw.decode("utf-8", errors="replace")
    head = "\n".join(text.splitlines()[:14])
    hit = None
    for needle, spdx in FINGERPRINTS:
        if needle.lower() in head.lower():
            hit = {"matched": needle, "spdx_hint": spdx}
            break
    note = MIXED_NOTES.get(p.name)
    return {
        "file": p.name, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
        "head_first_line": " ".join(text.splitlines()[:2])[:150],
        "spdx_hint": (hit or {}).get("spdx_hint"),
        "fingerprint_matched": (hit or {}).get("matched"),
        "basis": ("TEXT_FINGERPRINT_MATCH" if hit else
                  "MIXED_OR_MULTI_CLAUSE_REQUIRES_PER_FILE_READ"),
        "note": note or ("指纹未命中，保留原文与哈希，不赋 SPDX"),
        "determination_kind": "NOT_LEGAL_OPINION",
    }


def _python_layer() -> list:
    rows = []
    lic = json.loads((ROOT / "supply_chain" / "license_evidence.json").read_text(
        encoding="utf-8"))
    norm = lic["layers"]["L1_artifact_metadata"]["normalization"]["table"]
    for name, rec in lic["layers"]["L1_artifact_metadata"]["records"].items():
        # 第 38 轮环境漂移修正：依赖未安装时 license_evidence 只记
        # status=NOT_INSTALLED，没有 version_match 等字段。此前直接取键会
        # KeyError 崩溃；现在一律留空并按 NOT_INSTALLED 如实标注，绝不
        # 把「没装」伪装成「有维护者声明」。
        not_installed = rec.get("status") == "NOT_INSTALLED"
        expr = rec.get("license_expression") or []
        legacy = rec.get("license_field")
        declared = None if not_installed else (expr[0] if expr else legacy)
        spdx = norm.get((declared or "").strip(), declared)
        rows.append({
            "name": name, "version": rec.get("pinned_version"),
            "version_match": rec.get("version_match"),
            "install_status": rec.get("status", "INSTALLED"),
            "declared_raw": declared,
            "spdx_expression": spdx if declared else None,
            "license_files_declared": rec.get("license_files_declared_count"),
            "metadata_sha256": rec.get("metadata_sha256"),
            "evidence_level": rec.get("evidence_level"),
            "determination_kind": ("MECHANICAL_TRANSCRIPTION_FROM_MAINTAINER_METADATA"
                                   if declared else
                                   "NOT_INSTALLED_LEFT_BLANK" if not_installed
                                   else "NO_LOCAL_DECLARATION_LEFT_BLANK"),
            "note": ("维护者随 wheel 上传的声明，非本工程法律判断；"
                     "classifier-only 与无本地字段者一律留空"),
        })
    return rows


def _archived_layer() -> tuple[list, list]:
    rows, related = [], []
    dirs = [
        (ROOT / "third_party" / "opentui_licenses", "OpenTUI 平台包内嵌"),
        (ROOT / "third_party" / "ortools_upstream" / "LICENSES", "OR-Tools 上游依赖"),
    ]
    for d, label in dirs:
        for p in sorted(d.iterdir()):
            if not p.is_file():
                continue
            rec = _fingerprint(p)
            rec["component_group"] = label
            # OR-Tools 上游文件名形如 Cbc-2.10.12__LICENSE，含 LICENSE 即原文；
            # 只有 AUTHORS-* / FFMPEG-SOURCE.md / INVENTORY.json / PATENTS-* 是关联材料。
            if "LICENSE" in p.name.upper() or "COPYING" in p.name.upper():
                rows.append(rec)
            else:
                related.append({"file": p.name, "sha256": rec["sha256"],
                                "bytes": rec["bytes"], "group": label,
                                "head": rec["head_first_line"],
                                "note": "非 LICENSE 全文的关联材料；"
                                        "FFMPEG-SOURCE.md 为 LGPL 合规源码获取凭据，"
                                        "PATENTS-LIBWEBP 为附加专利授权"})
    # 仓外 L5 推导证据中的原文（SCIP / Eigen / COIN-OR / pybind11 / Z3 / Soufflé）
    base = WS / "PolyglotLab_L5_推导证据"
    for p in sorted((base / "fetched_licenses").glob("*")):
        if p.is_file() and p.stat().st_size > 100:
            rec = _fingerprint(p); rec["component_group"] = "L5 推导证据（仓外实测）"
            rec["file"] = p.name
            rows.append(rec)
    for p in sorted(base.glob("z3*LICENSE.txt")):
        rec = _fingerprint(p); rec["component_group"] = "Z3 上游 tag / sdist"
        rec["file"] = p.name
        rows.append(rec)
    sf = ROOT / "third_party" / "souffle" / "LICENSE"
    rec = _fingerprint(sf); rec["component_group"] = "Soufflé 2.5 官方 tag"
    rec["file"] = "souffle_2.5_LICENSE"
    rows.append(rec)
    return rows, related


def build() -> dict:
    py = _python_layer()
    arc, related = _archived_layer()
    blank = [r["name"] for r in py if r["spdx_expression"] is None]
    with_hint = [r for r in arc if r["spdx_hint"]]
    mixed = [r for r in arc if not r["spdx_hint"]]
    return {
        "schema": "polyglotlab-l5-determinations/1.0",
        "generated_by": "tools/l5_determinations.py",
        "trigger": "第 37 轮：评审意见「完成剩余边界项」；纠正第 30/36 轮把逐项判定全部留空的过度保守",
        "determination_kind": "MECHANICAL_TRANSCRIPTION_AND_TEXT_FINGERPRINT",
        "legal_opinion": "NOT_RENDERED",
        "l5_status": "PARTIAL_DETERMINED_NO_LEGAL_OPINION",
        "layers": {
            "declared_python_packages": {
                "count": len(py), "with_spdx": len(py) - len(blank),
                "left_blank": blank, "records": py},
            "archived_license_texts": {
                "count": len(arc), "fingerprint_matched": len(with_hint),
                "mixed_requires_per_file_read": len(mixed),
                "records": arc, "related_materials": related},
            "binary_symbol_evidence": {
                "status": "SYMBOL_LEVEL_EVIDENCE",
                "detail": "spikes/round37/symbol_linkage.json",
                "note": "对已发布 OR-Tools wheel 的 .so 实读 readelf/nm/strings；"
                        "比字符串线索强，但仍非全量重建的链接图"},
            "static_linked_full_inventory": {
                "status": "PARTIAL_NOT_FULL_REBUILD",
                "note": "-Wl,-Map + -MMD 全量重建需 cmake 与内存，本环境未执行；"
                        "header-only 组件（Eigen/pybind11）只能由 -MMD 证明，不写 NOT_SHIPPED"},
        },
        "not_claimed": [
            "不写「合规 / 不合规 / 许可证兼容」等法律结论",
            "不把 SPDx hint 写成 licenseConcluded 的最终裁决",
            "不把 OR-Tools 主库 Apache-2.0 覆盖到内嵌第三方二进制",
            "不把「本次没读到官方 NOTICE」写成「上游不存在」",
            "不把静态链接清单 PARTIAL 写成 VERIFIED",
            "不把跨真实机器 / KMS 信任根 / L6 性能结论写成已解决",
        ],
        "counts": {"python_packages": len(py), "python_blank": len(blank),
                   "archived_texts": len(arc), "fingerprint_matched": len(with_hint),
                   "mixed": len(mixed), "related_materials": len(related)},
    }


def main() -> int:
    d = build()
    OUT.write_text(json.dumps(d, ensure_ascii=False, indent=2,
                              sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"status": "OK", **d["counts"],
                      "l5_status": d["l5_status"],
                      "legal_opinion": d["legal_opinion"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
