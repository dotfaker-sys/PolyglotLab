"""第 19 轮 · L5 输入台账（INPUT_INVENTORY_ONLY，不是 SBOM，不做 SPDX 判定）。

按第 15 轮外部建议，把当时只「取回」而未解析的四类输入结构化：
  1. OR-Tools v9.15 `Dependencies.txt`（19 项版本声明）
  2. 已取回的 13 份上游 LICENSE 原文与 16 个 upstream repo 映射
  3. OpenTUI `bun.lock`（TypeScript 侧，JSONC 需去尾逗号）
  4. OpenTUI `packages/rust/Cargo.lock`（Rust 侧，tomllib）

限制与边界：
  - Cargo.lock **不含 license 字段**，本脚本不得凭空填 SPDX；`cargo deny/about`
    需要联网拉 crate 元数据，本环境未跑（TUI 仍 G3_SPIKE_PASS_NOT_INTEGRATED）。
  - `Dependencies.txt` 是上游版本声明，不证明 wheel 内嵌 / 静态链接关系。
  - 自动 SPDX 判定第 15 轮实测不可靠，所有条目一律 REQUIRES_MANUAL_REVIEW。
  - L5 静态链接组件完整清单仍 UNVERIFIED，本脚本不改写该状态。

输出 `supply_chain/l5_input_inventory.json`：无时间戳、无绝对路径、sort_keys，
保证确定性（两次生成字节一致）。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tomllib
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "supply_chain", "l5_input_inventory.json")

DEP_FILE = "third_party/ortools_upstream/Dependencies.txt"
UPSTREAM_INV = "third_party/ortools_upstream/upstream_license_inventory.json"
BUN_LOCK = "third_party/opentui_licenses/locks/bun.lock"
CARGO_LOCK = "third_party/opentui_licenses/locks/packages__rust__Cargo.lock"
LOCKS_META = "third_party/opentui_licenses/locks/LOCKS.json"
OT_INVENTORY = "third_party/opentui_licenses/INVENTORY.json"
OT_LICENSE_DIR = "third_party/opentui_licenses"

REVIEW = "REQUIRES_MANUAL_REVIEW"


def _sha256(rel: str) -> str:
    return hashlib.sha256(Path(ROOT, rel).read_bytes()).hexdigest()


def _load_jsonc(rel: str) -> dict:
    """bun.lock 是 JSONC：尾逗号 + 可能行注释；只做最小清洗，不改写语义。"""
    text = Path(ROOT, rel).read_text(encoding="utf-8")
    text = re.sub(r",\s*([}\]])", r"\1", text)          # 尾逗号
    text = re.sub(r"^\s*//.*$", "", text, flags=re.MULTILINE)  # 整行注释
    return json.loads(text)


def _dep_records() -> tuple[list[dict], dict]:
    lines = Path(ROOT, DEP_FILE).read_text(encoding="utf-8").splitlines()
    entries = [x.strip() for x in lines if x.strip() and not x.strip().startswith("#")]
    inv = json.loads(Path(ROOT, UPSTREAM_INV).read_text(encoding="utf-8"))
    by_component = {r["component"]: r for r in inv["records"]}
    out = []
    for entry in entries:
        name, _, version = entry.partition("=")
        r = by_component.get(name, {})
        out.append({
            "component": name,
            "declared_version": version,
            "entry": entry,
            "upstream_repo": r.get("upstream_repo"),
            "license_file": r.get("license_file"),
            "license_sha256": r.get("sha256"),
            "evidence_status": r.get("status", "NO_UPSTREAM_MAPPING"),
            "spdx_status": REVIEW,
        })
    return sorted(out, key=lambda x: x["component"].lower()), inv


def _bun_records() -> tuple[list[dict], dict]:
    d = _load_jsonc(BUN_LOCK)
    out = []
    for key, value in d.get("packages", {}).items():
        # value[0] 形如 "name@version"；workspace:* 依赖在 value[2] 里
        ident = value[0] if isinstance(value, list) and value else key
        name, _, version = str(ident).rpartition("@")
        meta = value[2] if isinstance(value, list) and len(value) > 2 and isinstance(value[2], dict) else {}
        integrity = next((v for v in value if isinstance(v, str) and v.startswith("sha512-")), None) \
            if isinstance(value, list) else None
        out.append({
            "name": name or key,
            "version": version,
            "integrity_present": integrity is not None,
            "workspace_dependency": any(
                isinstance(x, str) and x.startswith("workspace:")
                for x in (meta.get("dependencies", {}) or {}).values()),
            "spdx_status": REVIEW,
        })
    out.sort(key=lambda x: (x["name"], x["version"]))
    return out, d


def _cargo_records() -> tuple[list[dict], dict, bool]:
    d = tomllib.loads(Path(ROOT, CARGO_LOCK).read_text(encoding="utf-8"))
    pkgs = d.get("package", [])
    # Cargo.lock 不携带 license 字段；这是不能自动判 SPDX 的硬事实
    license_field_present = any("license" in p for p in pkgs)
    out = []
    for p in pkgs:
        out.append({
            "name": p["name"],
            "version": p["version"],
            "source": p.get("source"),
            "checksum_present": "checksum" in p,
            "spdx_status": REVIEW,
        })
    out.sort(key=lambda x: (x["name"], x["version"]))
    return out, d, license_field_present


def _ot_license_files() -> list[dict]:
    inv = json.loads(Path(ROOT, OT_INVENTORY).read_text(encoding="utf-8"))
    files = inv.get("files", [])
    out = []
    for f in sorted(files, key=lambda x: x["file"] if isinstance(x, dict) else str(x)):
        name = f["file"] if isinstance(f, dict) else str(f)
        rel = f"{OT_LICENSE_DIR}/{name}"
        p = os.path.join(ROOT, rel)
        out.append({
            "file": name,
            "bytes": os.path.getsize(p) if os.path.isfile(p) else None,
            "sha256": _sha256(rel) if os.path.isfile(p) else None,
            "spdx_status": REVIEW,
        })
    return out


def build() -> dict:
    deps, upstream_inv = _dep_records()
    bun, bun_raw = _bun_records()
    cargo, cargo_raw, cargo_license_field = _cargo_records()
    ot_files = _ot_license_files()
    locks = json.loads(Path(ROOT, LOCKS_META).read_text(encoding="utf-8"))

    sources = {
        "ortools_dependencies": {
            "file": DEP_FILE, "sha256": _sha256(DEP_FILE),
            "declared": len(deps),
            "license_texts_fetched": upstream_inv["license_files_fetched"],
            "mapped_to_upstream_repo": upstream_inv["mapped_to_upstream_repo"],
            "inventory": UPSTREAM_INV,
        },
        "bun_lock": {
            "file": BUN_LOCK, "sha256": _sha256(BUN_LOCK),
            "lockfile_version": bun_raw.get("lockfileVersion"),
            "workspaces": len(bun_raw.get("workspaces", {})),
            "packages": len(bun),
        },
        "cargo_lock": {
            "file": CARGO_LOCK, "sha256": _sha256(CARGO_LOCK),
            "lock_version": cargo_raw.get("version"),
            "packages": len(cargo),
            "license_field_present": cargo_license_field,
            "license_field_note": "Cargo.lock 不含 license 字段；cargo deny/about 需联网拉 crate 元数据，本环境未跑",
        },
        "opentui_embedded_licenses": {
            "inventory": OT_INVENTORY,
            "directory": OT_LICENSE_DIR,
            "files": len(ot_files),
            "declared_license": json.loads(Path(ROOT, OT_INVENTORY).read_text(encoding="utf-8")).get("declared_license"),
        },
        "locks_meta": {"file": LOCKS_META, "sha256": _sha256(LOCKS_META),
                       "recorded_hashes": locks["files"]},
    }

    return {
        "schema": "polyglotlab-l5-input-inventory/1.0",
        "generated_by": "tools/build_l5_inputs.py",
        "status": "INPUT_INVENTORY_ONLY",
        "l5_status": "UNVERIFIED",
        "purpose": ("把第 15 轮取回的 L5 输入结构化为逐项可复核的台账；"
                    "供人工法律/审计复核使用，不是 SBOM、不是 SPDX 判定、不证明静态链接关系"),
        "sources": sources,
        "totals": {
            "ortools_declared": len(deps),
            "ortools_license_texts": upstream_inv["license_files_fetched"],
            "bun_packages": len(bun),
            "cargo_packages": len(cargo),
            "opentui_license_files": len(ot_files),
            "review_entries": len(deps) + len(bun) + len(cargo) + len(ot_files),
        },
        "ortools_declared": deps,
        "bun_packages": bun,
        "cargo_packages": cargo,
        "opentui_license_files": ot_files,
        "honest_boundary": [
            "所有条目 spdx_status 一律 REQUIRES_MANUAL_REVIEW；本脚本不做任何许可证自动判定（第 15 轮实测纯文本规则会把 zlib LICENSE 误标为 PROPRIETARY-OR-ACADEMIC）",
            "Cargo.lock 不含 license 字段，cargo deny / cargo about 未运行；Rust 侧 204 个 crate 的许可证需联网取元数据后人工复核",
            "bun.lock 只给出包名/版本/integrity，不含许可证；TypeScript 侧 749 个包的许可证同样需人工复核",
            "Dependencies.txt 是 OR-Tools 上游 tag v9.15 的版本声明，不是 wheel 内嵌组件实测清单，不证明静态链接关系",
            "L5 静态链接内嵌第三方组件完整清单仍 UNVERIFIED；Syft/Trivy 扫描 ELF 只给 NEEDED 动态依赖，不解决 L5",
            "TUI 仍 G3_SPIKE_PASS_NOT_INTEGRATED，G4–G6 未做；本台账是输入整理，不是接入",
            "输出无时间戳、无本机绝对路径、sort_keys=True，保证两次生成字节一致",
        ],
        "not_done": [
            "逐项 SPDX 判定与法律复核（需人工）",
            "cargo deny / cargo about 生成 Rust 侧许可清单（需 cargo 工具链与联网元数据）",
            "静态链接进 .so/.a 的组件枚举（Syft/Trivy 不解决）",
            "L5 状态转正（本脚本明确不改写）",
        ],
    }


def main() -> None:
    d = build()
    Path(OUT).write_text(json.dumps(d, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                         encoding="utf-8")
    print(json.dumps({"output": os.path.relpath(OUT, ROOT),
                      "bytes": os.path.getsize(OUT), "totals": d["totals"],
                      "l5_status": d["l5_status"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
