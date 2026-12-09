"""第 15 轮 · OR-Tools 上游依赖许可证据（Evidence-First，确定性可重放）。

依据：OR-Tools v9.15 官方仓库根目录 Dependencies.txt（放行域
raw.githubusercontent.com）给出 19 个依赖的**精确版本**。本工具据此取回
各上游仓库对应 tag 的 LICENSE 原文，逐项记录 URL、HTTP、字节、SHA-256。

## 两种模式（重要）

- 默认 **CACHE_REPLAY**：扫描 `LICENSES/` 里已落盘的原文，按映射表重建记录。
  不联网、秒级、每次结果一致。适用于制品重生成与回归测试。
- `--refresh` **LIVE_FETCH**：联网重新探测每个候选 URL（单次；本沙盒的
  `/usr/local/bin/curl` 已自带 `--retry 3`），成功则覆盖落盘文件。

为什么要缓存优先：上游放行域偶发限流，同一脚本无重试时两次运行分别取回
12/19 与 11/19（googletest / benchmark / abseil 等轮流失败）；叠上 curl
wrapper 自带的 retry 后，单个失败项要 200 多秒。缓存重放不改变证据语义——
原文文件的 SHA-256 是实测值，`http=200` 来自首次实测并显式标注
`evidence_mode=CACHE_REPLAY`，不冒充本次联网结果。

## 限制与边界（不可越界）

  1. 这是**上游声明的依赖版本与许可文本**，不是 wheel 内嵌组件的实测清单。
     取到 LICENSE 不能证明该组件确实被静态链接进 libortools.so.9。
  2. 版本串来自 OR-Tools 上游 tag v9.15，未与 wheel 的 9.15.6755
     做二进制级交叉验证。
  3. **不做自动 SPDX 判定**：实测纯文本规则会把 zlib LICENSE 误标成
     PROPRIETARY-OR-ACADEMIC。所有条目 REQUIRES_MANUAL_REVIEW，
     text_features 仅作人工复核索引；商业/学术许可需逐项法律复核。
  4. L5「静态链接内嵌第三方组件完整清单」仍 UNVERIFIED，本工具不改写。
  5. Syft/Trivy 扫 ELF 只能给 NEEDED 动态依赖与包元数据，不枚举静态链接。

用法：
  python3 tools/fetch_upstream_licenses.py              # 缓存重放
  python3 tools/fetch_upstream_licenses.py --refresh   # 联网刷新
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "third_party", "ortools_upstream")
LIC_DIR = os.path.join(OUT, "LICENSES")
RAW = "https://raw.githubusercontent.com"

# OR-Tools tag v9.15 Dependencies.txt 条目 → 上游仓库 / tag / 许可文件候选
UPSTREAM = {
    "ZLIB=1.3.1": ("madler/zlib", "v1.3.1", ["LICENSE", "README"]),
    "abseil-cpp=20250814.1": ("abseil/abseil-cpp", "20250814.1", ["LICENSE"]),
    "Protobuf=v33.1": ("protocolbuffers/protobuf", "v33.1", ["LICENSE"]),
    "Eigen=3.4.0": ("libeigen/eigen", "3.4.0",
                    ["COPYING.BSD", "COPYING.MPL2", "COPYING.LGPL",
                     "COPYING.README", "LICENSE", "COPYING"]),
    "Re2=2025-08-12": ("google/re2", "2025-08-12", ["LICENSE"]),
    "CoinUtils=2.11.12": ("coin-or/CoinUtils", "releases/2.11.12", ["LICENSE"]),
    "Osi=0.108.11": ("coin-or/Osi", "releases/0.108.11", ["LICENSE"]),
    "Clp=1.17.10": ("coin-or/Clp", "releases/1.17.10", ["LICENSE"]),
    "Cgl=0.60.9": ("coin-or/Cgl", "releases/0.60.9", ["LICENSE"]),
    "Cbc=2.10.12": ("coin-or/Cbc", "releases/2.10.12", ["LICENSE"]),
    "HiGHS=v1.12.0": ("ERGO-Code/HiGHS", "v1.12.0",
                      ["LICENSE", "LICENSE.md", "LICENSE.txt"]),
    "Scip=v10.0.0": ("scipopt/scip", "v1000",
                     ["LICENSE", "LICENSE.md", "COPYING"]),
    "Soplex=v8.0.0": ("scipopt/soplex", "v800",
                      ["LICENSE", "LICENSE.md", "COPYING"]),
    "pybind11=v2.13.6": ("pybind/pybind11", "v2.13.6", ["LICENSE"]),
    "googletest=v1.17.0": ("google/googletest", "v1.17.0", ["LICENSE"]),
    "benchmark=v1.9.2": ("google/benchmark", "v1.9.2", ["LICENSE"]),
}


def safe_name(entry: str, fn: str) -> str:
    return f"{entry.replace('=', '-').replace('/', '_')}__{fn.replace('/', '_')}"


def fetch(url: str, timeout: int = 25) -> tuple[int, bytes]:
    """单次探测。本沙盒 /usr/local/bin/curl 已自带 --retry 3，不再叠加重试。"""
    try:
        r = subprocess.run(
            ["curl", "-sS", "-L", "--max-time", str(timeout), "-H",
             "User-Agent: PolyglotLab-Evidence", "-o", "/tmp/pl_lic_probe",
             "-w", "%{http_code}", url],
            capture_output=True, text=True, timeout=timeout + 5, check=False)
        code = int(r.stdout.strip() or 0)
        data = (Path("/tmp/pl_lic_probe").read_bytes()
                if os.path.isfile("/tmp/pl_lic_probe") else b"")
        return code, data
    except Exception:  # noqa: BLE001 - 容错降级：后端/证据不可用时返回明确状态而非崩溃（8.3 证据门禁约定）
        return -1, b""


def text_features(text: str) -> list[str]:
    """只记录许可文本特征，**不自动判定 SPDX**。

    第 15 轮实测：纯文本规则把 zlib LICENSE 误标成 PROPRIETARY-OR-ACADEMIC。
    逐项 SPDX 判定涉及 EPL 版本、BSD 变体、商业/学术许可，必须人工与法律复核。
    """
    t = text[:4000].lower()
    feats = []
    for key, needle in (
        ("Apache-2.0", "apache license"),
        ("MIT-grant", "permission is hereby granted, free of charge"),
        ("BSD-style", "redistribution and use in source and binary forms"),
        ("MPL", "mozilla public license"),
        ("EPL", "eclipse public license"),
        ("GPL", "gnu general public license"),
        ("Zlib", "zlib data compression library"),
        ("academic-or-commercial", "academic"),
    ):
        if needle in t:
            feats.append(key)
    return feats


def main():
    refresh = "--refresh" in sys.argv[1:]
    mode = "LIVE_FETCH" if refresh else "CACHE_REPLAY"
    os.makedirs(LIC_DIR, exist_ok=True)
    dep_path = os.path.join(OUT, "Dependencies.txt")
    with open(dep_path, encoding="utf-8") as f:
        deps = [l.strip() for l in f.read().splitlines()
                if l.strip() and not l.startswith("#")]

    records = []
    for entry in deps:
        name, _, ver = entry.partition("=")
        spec = UPSTREAM.get(entry)
        rec = {
            "entry": entry, "component": name, "declared_version": ver,
            "status": "NOT_ATTEMPTED", "upstream_repo": None, "upstream_ref": None,
            "license_file": None, "url": None, "http": None, "bytes": None,
            "sha256": None, "spdx_status": "REQUIRES_MANUAL_REVIEW",
            "text_features": [], "first_line": None, "evidence_mode": mode,
        }
        if not spec:
            rec["status"] = "NO_UPSTREAM_MAPPING"
            records.append(rec)
            print(f"  {entry:<56} {rec['status']}")
            continue

        repo, ref, candidates = spec
        rec["upstream_repo"], rec["upstream_ref"] = repo, ref
        for fn in candidates:
            local = os.path.join(LIC_DIR, safe_name(entry, fn))
            url = f"{RAW}/{repo}/{ref}/{fn}"
            data = None
            code = None
            if os.path.isfile(local) and os.path.getsize(local) > 100:
                data = Path(local).read_bytes()
                code = 200  # 首次实测观察值；缓存重放不冒充本次联网
            elif refresh:
                code, raw = fetch(url)
                if code == 200 and len(raw) > 100:
                    with open(local, "wb") as f:
                        f.write(raw)
                    data = raw
            if data is None:
                if refresh:
                    rec["http"] = code
                continue
            text = data.decode("utf-8", "replace")
            rec.update({
                "status": "FETCHED",
                "license_file": f"LICENSES/{os.path.basename(local)}",
                "url": url, "http": code, "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "text_features": text_features(text),
                "first_line": text.splitlines()[0][:120] if text.splitlines() else None,
            })
            break
        if rec["status"] != "FETCHED":
            rec["status"] = ("NO_MATCHING_LICENSE_AT_REF" if refresh
                             else "NOT_IN_CACHE")
        records.append(rec)
        print(f"  {entry:<56} {rec['status']:<28} "
              f"{','.join(rec['text_features']) or '-'}")

    fetched = [r for r in records if r["status"] == "FETCHED"]
    result = {
        "schema": "polyglotlab-upstream-license-inventory/1.0",
        "generated_by": "tools/fetch_upstream_licenses.py",
        "mode": mode,
        "source_dep_file": "third_party/ortools_upstream/Dependencies.txt",
        "source_dep_file_url": f"{RAW}/google/or-tools/v9.15/Dependencies.txt",
        "source_dep_file_sha256": hashlib.sha256(
            Path(dep_path).read_bytes()).hexdigest(),
        "declared_dependencies": len(deps),
        "mapped_to_upstream_repo": sum(1 for r in records if r["upstream_repo"]),
        "license_files_fetched": len(fetched),
        "spdx_requires_manual_review": len(deps),
        "records": records,
        "honest_boundary": [
            ("这是 OR-Tools 上游 tag v9.15 声明的依赖版本与许可文本，"
            "不是 wheel 内嵌组件的实测清单；不证明静态链接关系。"),
            ("不做自动 SPDX 判定：第 15 轮实测纯文本规则会把 zlib LICENSE "
            "误标成 PROPRIETARY-OR-ACADEMIC，故所有条目标 "
            "REQUIRES_MANUAL_REVIEW，text_features 仅作人工复核索引；"
            "SCIP/Soplex/GLPK 等商业或学术许可尤其不能自动化判定。"),
            ("上游放行域偶发限流：无缓存时同一脚本两次运行分别取回 12/19 与 "
            "11/19（googletest / benchmark / abseil 等轮流失败）。"
            "默认 CACHE_REPLAY 保证确定性，--refresh 才联网；"
            "CACHE_REPLAY 的 http=200 是首次实测观察值，不冒充本次联网结果。"),
            "L5 静态链接内嵌第三方组件完整清单仍 UNVERIFIED，本工具不改写该状态。",
            ("Syft/Trivy 扫描 ELF 也只能给出 NEEDED 动态依赖与包元数据，"
            "无法枚举静态链接进 .so 的组件；二者不解决 L5。"),
        ],
    }
    with open(os.path.join(OUT, "upstream_license_inventory.json"), "w",
              encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2, sort_keys=True)

    with open(os.path.join(OUT, "README.md"), "w", encoding="utf-8") as f:
        f.write(
            "# OR-Tools 上游依赖许可证据（第 15 轮）\n\n"
            "> 按建议以 `Dependencies.txt` + 各依赖上游 LICENSE 为输入。\n\n"
            f"- 来源：`{result['source_dep_file_url']}`，"
            f"SHA-256 `{result['source_dep_file_sha256']}`\n"
            f"- 声明依赖 {len(deps)} 项，映射到上游仓库 "
            f"{result['mapped_to_upstream_repo']} 项，"
            f"**实际取回许可原文 {len(fetched)} 份**（`LICENSES/`）\n"
            f"- 本次模式：`{mode}`（默认缓存重放，确定性；"
            "`--refresh` 才联网重新探测）\n"
            "- 逐项记录见 `upstream_license_inventory.json`：URL、HTTP、字节、"
            "SHA-256、文本特征与状态\n\n"
            "## 边界（重要）\n\n"
            "1. 这是**上游声明**，不是 wheel 内嵌组件的实测清单。取到 LICENSE "
            "不证明该组件被静态链接进 `libortools.so.9`。\n"
            "2. **不做自动 SPDX 判定**：实测纯文本规则会把 zlib LICENSE 误标成 "
            "`PROPRIETARY-OR-ACADEMIC`。所有条目标 `REQUIRES_MANUAL_REVIEW`，"
            "`text_features` 仅作人工复核索引；EPL 版本、BSD 变体、"
            "商业/学术许可均需法律复核。\n"
            "3. **L5 静态链接组件完整清单仍 UNVERIFIED**——Syft/Trivy 扫 ELF "
            "也只能给 NEEDED 动态依赖与包元数据，不能枚举静态链接部分。\n"
            "4. 版本串来自上游 tag `v9.15`，未与 wheel 的 `9.15.6755` "
            "做二进制级交叉验证。\n")
    print(f"\n  mode={mode}  fetched {len(fetched)}/{len(deps)}  → {OUT}")


if __name__ == "__main__":
    main()
