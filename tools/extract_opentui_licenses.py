"""第 15 轮 · 从 @opentui/core-linux-x64@0.9.17 tarball 抽 16 份许可/归属原文。

依据建议：直接抽 LICENSE-* 系列 + FFMPEG-SOURCE.md（LGPL 合规要用）
+ AUTHORS-LIBWEBP / PATENTS-LIBWEBP，逐项与第九轮
spikes/opentui_spike/artifact_integrity.json 的字节数与 SHA-256 核对。

⚠️ spdx_hint 全部为 LOW 可靠度的文本线索，**不是法律结论**；
   逐项 SPDX 判定与 LGPL 合规复核仍需人工完成。
⚠️ TUI 仍是 G3_SPIKE_PASS_NOT_INTEGRATED，未接入平台；本脚本不改变该状态。

用法：python3 tools/extract_opentui_licenses.py [tarball-path]
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tarfile
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "third_party", "opentui_licenses")
INV = os.path.join(ROOT, "spikes", "opentui_spike", "artifact_integrity.json")
DEFAULT_TARBALL = "/tmp/opentui_platform.tgz"
ROUND9_SHA256 = "88e8027cc930693c7188a564fbd3ac9a0b534c4f82ee5c127bc3cee2909a0d84"


def text_features(text: str) -> list[str]:
    """只记录文本里出现的许可特征关键词，**不推断 SPDX**。

    第 15 轮实测：纯文本规则会把 FFMPEG-SOURCE.md 误标成 Zlib、
    把 LICENSE-STB 误标成 SOURCE-OBLIGATION-NOTE。自动推断不可靠，
    故一律输出 REQUIRES_MANUAL_REVIEW，特征仅作为人工复核的索引。
    """
    lo = text[:4000].lower()
    feats = []
    for key, needle in (
        ("MIT-grant", "permission is hereby granted, free of charge"),
        ("Apache-2.0", "apache license"),
        ("LGPL-2.1", "lgpl"),
        ("GPL", "gnu general public license"),
        ("BSD-style", "redistribution and use in source and binary forms"),
        ("Zlib", "altered source versions"),
        ("MPL", "mozilla public license"),
        ("patent-grant", "patent"),
        ("source-obligation", "source code"),
        ("FFmpeg", "ffmpeg"),
        ("libwebp", "webp"),
    ):
        if needle in lo:
            feats.append(key)
    return feats


def main():
    tb = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_TARBALL
    os.makedirs(OUT, exist_ok=True)
    inv = json.loads(Path(INV).read_text(encoding="utf-8"))
    expected = {x["file"]: x for x in inv["embedded_license_inventory"]}
    raw = Path(tb).read_bytes()
    with tarfile.open(tb, "r:gz") as t:
        members = {m.name.split("/", 1)[1]: m for m in t.getmembers()
                   if m.isfile() and "/" in m.name}
        recs = []
        for name, exp in sorted(expected.items()):
            r = {"file": name, "status": "MISSING", "bytes": None, "sha256": None,
                 "expected_bytes": exp["bytes"], "expected_sha256": exp["sha256"],
                 "match": False, "first_line": exp.get("first_line"),
                 "spdx_status": "REQUIRES_MANUAL_REVIEW", "text_features": []}
            m = members.get(name)
            if m:
                data = t.extractfile(m).read()
                h = hashlib.sha256(data).hexdigest()
                with open(os.path.join(OUT, name), "wb") as f:
                    f.write(data)
                txt = data.decode("utf-8", "replace")
                r.update({
                    "status": "EXTRACTED", "bytes": len(data), "sha256": h,
                    "match": len(data) == exp["bytes"] and h == exp["sha256"],
                    "first_line": txt.splitlines()[0][:120] if txt.splitlines() else None,
                    "text_features": text_features(txt),
                })
            recs.append(r)
            print(f"  {name:<24} {r['status']:<10} {r['bytes']!s:>7}  "
                  f"match={r['match']}  features={','.join(r['text_features']) or '-'}")

        d = {
            "schema": "polyglotlab-opentui-embedded-license-texts/1.0",
            "component": "@opentui/core-linux-x64@0.9.17",
            "tarball": ("https://mirrors.cloud.tencent.com/npm/@opentui/core-linux-x64/"
                        "-/core-linux-x64-0.9.17.tgz"),
            "tarball_bytes": len(raw),
            "tarball_sha1": hashlib.sha1(raw).hexdigest(),
            "tarball_sha256": hashlib.sha256(raw).hexdigest(),
            "round9_sha256": ROUND9_SHA256,
            "tarball_hash_match": hashlib.sha256(raw).hexdigest() == ROUND9_SHA256,
            "declared_license": "MIT AND LGPL-2.1-or-later",
            "files_expected": len(expected),
            "files_extracted": sum(1 for r in recs if r["status"] == "EXTRACTED"),
            "all_hashes_match_round9_inventory": all(r["match"] for r in recs),
            "files": recs,
            "spdx_note": ("不做自动 SPDX 推断：第 15 轮实测纯文本规则会把 "
                          "FFMPEG-SOURCE.md 误标成 Zlib、把 LICENSE-STB 误标成说明文本。"
                          "所有条目标 REQUIRES_MANUAL_REVIEW，text_features 仅作为人工复核索引"),
            "honest_boundary": [
                ("TUI 仍是 G3_SPIKE_PASS_NOT_INTEGRATED，未接入平台；G4–G6 未开展。"
                "本轮只补许可原文证据，不改变该状态。"),
                ("bun.lock / packages/rust/Cargo.lock 的依赖闭包与 cargo deny / cargo about "
                "生成未开展（需上游仓库源码，超出本轮范围）。"),
                ("FFMPEG-SOURCE.md 记录 FFmpeg 源码获取方式（LGPL 合规要用），"
                "PATENTS-LIBWEBP 是专利授权文本；二者都不是可自动判定的 SPDX 许可证。"),
                ("TypeScript 包 MIT 不等于整条依赖链 MIT：平台原生包声明 "
                "MIT AND LGPL-2.1-or-later，且内嵌 16 份第三方许可/归属文本。"),
            ],
        }
        with open(os.path.join(OUT, "INVENTORY.json"), "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2, sort_keys=True)
        print(f"\n  extracted {d['files_extracted']}/{len(expected)}  "
              f"all_match={d['all_hashes_match_round9_inventory']}  "
              f"tarball_match={d['tarball_hash_match']}")


if __name__ == "__main__":
    main()
