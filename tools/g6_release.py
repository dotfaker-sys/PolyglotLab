"""G6 发布门禁（45.2）：补齐上一轮遗留的供应链缺口。

前置命令（第 11 轮起，分层审计是独立步骤）：
  python tools/sbom.py
  python tools/native_audit.py
  python tools/g6_release.py
产物（全部写入 supply_chain/ 与 <workspace>/）：
  - cyclonedx.json            CycloneDX 1.6 标准格式 SBOM
  - wheel_hashes.json         元数据闭包内每个组件对应 wheel 的真实 SHA-256
  - native_inventory.json     原生二进制文件清单（含 .so.*；内嵌第三方许可证仍标 UNVERIFIED）
  - native_component_audit.json/.md  五层审计（L1/L2 PASS、L3/L4 PARTIAL、L5 UNVERIFIED）
  - PolyglotLab_release.zip   确定性工程制品（固定时间戳/权限/排序）
  - SHA256SUMS / .sig / signing_public_key.pem / VERIFY.md / RELEASE.md

限制与边界：main() 强制校验 native_component_audit.json 存在且 L5 必须为 UNVERIFIED，
否则制品生成失败。本工具不解决「可信密钥分发」与「二进制内嵌组件许可证」，
签名是本地演示用 Ed25519 自签名密钥；正式发布须用 KMS/硬件密钥并做第三方审计。
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from importlib import metadata as md
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SC = os.path.join(ROOT, "supply_chain")
WORKSPACE = os.path.dirname(ROOT)
ZIP_NAME = "PolyglotLab_release.zip"
ZIP_PATH = os.path.join(WORKSPACE, ZIP_NAME)
PRIVATE_KEY = os.path.join(SC, "demo_signing_key.pem")
PUBLIC_KEY = os.path.join(SC, "signing_public_key.pem")

# zip 内排除：缓存、临时运行结果、以及所有发布产物（否则签名会让制品内容循环变化）
EXCLUDE_DIRS = { ".mypy_cache", ".ruff_cache", "__pycache__", ".pytest_cache", ".hypothesis", "runs_workspace", ".git",
    # 第 34 轮：Bun 运行期依赖树不进制品；tui/ 的源码与 bun.lock 仍入库、仍进制品
    "node_modules"}
# 临时运行结果目录按前缀排除（第 21 轮：demo_runs_4 曾把 38 个含本机绝对路径的
# 运行结果扫进制品；只列固定名字挡不住 demo_runs_5，故用前缀）
EXCLUDE_DIR_PREFIXES = ("demo_runs",)


def _dir_excluded(name: str) -> bool:
    return name in EXCLUDE_DIRS or name.startswith(EXCLUDE_DIR_PREFIXES)
EXCLUDE_FILES = {
    "SHA256SUMS", "SHA256SUMS.sig", "signing_public_key.pem", "demo_signing_key.pem",
    "RELEASE.md", "VERIFY.md", "release_manifest.json",
    # 第 35 轮干净树重放暴露：以下三份也是 g6_release 生成的派生物且被
    # .gitignore 排除（不在 git 里）。此前漏出 EXCLUDE_FILES，导致制品夹带
    # 3 个「只能靠本机残留重建」的文件，干净 checkout 重放无法字节一致。
    "SBOM.md", "NOTICE.md", "native_component_audit.md",
    # 第 37 轮：跨机器清单记录「当前制品的逐成员哈希与 zip SHA-256」，
    # 若它自己进制品就构成自指循环（清单变→制品变→清单过期）。排除后
    # 变成单向依赖；仓外 PolyglotLab_跨机器一键重放包/ 才是交付物。
    "cross_machine_manifest.json",
    # 第 21 轮：仓库元数据不进发布制品（EXCLUDE_DIRS 已排除 .git，这里补隐藏文件）
    ".gitignore", ".gitattributes", ".gitmodules",
}
EXCLUDE_SUFFIX = (".pyc", ".pyo", ".sig")


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _dump(path: str, obj) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")


def _purl(name: str, version: str) -> str:
    return f"pkg:pypi/{name.lower().replace('_', '-')}@{version}"


# ── 1. CycloneDX 1.6 ────────────────────────────────────────────
def _primary_spdx() -> str:
    """主项目 SPDX 表达式从独立声明文件读，不硬编码在构建器里。"""
    d = json.loads(Path(os.path.join(SC, "primary_license.json")).read_text(
        encoding="utf-8"))
    spdx = d["spdx_expression"]
    if d.get("legal_opinion") != "NOT_RENDERED":
        raise ValueError("主项目声明不得写成法律意见")
    return spdx


def build_cyclonedx(sbom: dict) -> dict:
    # 确定性 serialNumber：由 SBOM 内容派生，不用随机 uuid
    raw = json.dumps(sbom, sort_keys=True, ensure_ascii=False).encode("utf-8")
    h = hashlib.sha256(raw).hexdigest()
    serial = f"urn:uuid:{h[0:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:32]}"
    comps = []
    for c in sbom["components"]:
        if c.get("status") != "INSTALLED":
            comp = {"type": "library", "name": c["name"], "bom-ref": f"pkg:pypi/{c['name']}",
                    "properties": [{"name": "polyglotlab:status", "value": c["status"]}]}
        else:
            lic = {"license": {"id": c["spdx"]}} if c["spdx"] != "UNVERIFIED" else {}
            comp = {
                "type": "library",
                "bom-ref": _purl(c["name"], c["version"]),
                "name": c["name"], "version": c["version"],
                "purl": _purl(c["name"], c["version"]),
                "properties": [
                    {"name": "polyglotlab:spdx_status", "value": c.get("spdx_status", "UNVERIFIED")},
                    {"name": "polyglotlab:spdx_source", "value": c.get("spdx_source", "none")},
                    {"name": "polyglotlab:evidence", "value": "importlib.metadata (offline)"},
                ],
            }
            if lic:
                comp["licenses"] = [lic]
        comps.append(comp)
    vend = vendored_inventory()
    comps.append({
        "type": "library", "bom-ref": "pkg:generic/souffle@2.5", "name": "souffle",
        "version": "2.5", "purl": "pkg:generic/souffle@2.5",
        "licenses": [{"license": {"id": "UPL-1.0"}}],
        "properties": [
            {"name": "polyglotlab:distribution", "value": "vendored-userland-build"},
            {"name": "polyglotlab:source", "value": vend["source"]},
            {"name": "polyglotlab:official_release_sha512", "value": vend["official_release_sha512"]},
        ],
    })
    art = [{"type": "file", "name": a["file"],
            "hashes": [{"alg": "SHA-256", "content": a["sha256"]}]}
           for a in sbom["artifacts"]]
    return {
        "bomFormat": "CycloneDX", "specVersion": "1.6", "serialNumber": serial, "version": 1,
        "metadata": {
            "timestamp": "2026-12-08T00:00:00Z",
            "tools": [{"vendor": "PolyglotLab", "name": "tools/g6_release.py", "version": "1.0.0"}],
            "component": {"type": "application", "name": "PolyglotLab", "version": "0.1.0",
                          "bom-ref": "pkg:generic/polyglotlab@0.1.0",
                          "licenses": [{"license": {"id": _primary_spdx()}}]},
            "properties": [{"name": "polyglotlab:sbom_coverage",
                            "value": "python-distribution-metadata + pinned-root-wheels"}],
        },
        "components": comps,
        "externalReferences": [{"type": "distribution", "url": "https://pypi.org/",
                                "comment": "根依赖发行源"}],
        "annotations": [{"text": "SPDX 标 INFERRED 的组件须发布前人工复核；"
                                 "原生二进制分层审计见 native_component_audit.json："
                                 "L1 文件清单/L2 动态依赖 PASS，L3 字符串线索 PARTIAL，"
                                 "L5 静态链接内嵌组件许可证仍 UNVERIFIED"}],
        "formulation": art,
    }


# ── 2. 全闭包 wheel 哈希 ─────────────────────────────────────────
def collect_wheel_hashes(sbom: dict) -> dict:
    comps = [c for c in sbom["components"] if c.get("status") == "INSTALLED"]
    specs = [f"{c['name']}=={c['version']}" for c in comps]
    dl = tempfile.mkdtemp(prefix="pl_g6_wheels_")
    try:
        batch = subprocess.run(
            [sys.executable, "-m", "pip", "download", "--no-deps", "--only-binary=:all:",
             "--disable-pip-version-check", "--no-input", "-d", dl, *specs],
            capture_output=True, text=True, timeout=420, check=False)
        batch_ok = batch.returncode == 0
    except Exception as exc:  # noqa: BLE001 - 容错降级：后端/证据不可用时返回明确状态而非崩溃（8.3 证据门禁约定）
        batch_ok = False
        batch = type("R", (), {"stderr": repr(exc), "returncode": -1})()

    # 批量失败时逐个重试，真实记录哪个拿不到
    individual_errors: dict[str, str] = {}
    if not batch_ok:
        for c in comps:
            d = os.path.join(dl, c["name"].lower())
            os.makedirs(d, exist_ok=True)
            try:
                p = subprocess.run(
                    [sys.executable, "-m", "pip", "download", "--no-deps", "--only-binary=:all:",
                     "--disable-pip-version-check", "--no-input", "-d", d,
                     f"{c['name']}=={c['version']}"],
                    capture_output=True, text=True, timeout=90, check=False)
                if p.returncode != 0:
                    individual_errors[c["name"]] = (p.stderr or "")[-300:]
            except Exception as exc:  # noqa: BLE001 - 容错降级：后端/证据不可用时返回明确状态而非崩溃（8.3 证据门禁约定）
                individual_errors[c["name"]] = repr(exc)

    found = []
    for dp, _, names in os.walk(dl):
        for n in names:
            fp = os.path.join(dp, n)
            if n.endswith((".whl", ".tar.gz", ".zip")):
                found.append({"file": n, "sha256": _sha256(fp), "bytes": os.path.getsize(fp)})
    found.sort(key=lambda a: a["file"])

    def norm(s: str) -> str:
        return s.lower().replace("_", "-").replace(".", "-")

    records = []
    for c in comps:
        key = norm(c["name"])
        hit = next((a for a in found if key in norm(a["file"])), None)
        records.append({
            "name": c["name"], "version": c["version"],
            "status": "VERIFIED" if hit else "UNVERIFIED",
            "wheel": hit["file"] if hit else None,
            "sha256": hit["sha256"] if hit else None,
            "bytes": hit["bytes"] if hit else None,
            "reason": None if hit else individual_errors.get(c["name"], "PyPI 无对应 wheel / 下载失败"),
        })
    verified = sum(1 for r in records if r["status"] == "VERIFIED")
    return {
        "generated_by": "tools/g6_release.py · pip download --no-deps --only-binary=:all:",
        "source": "PyPI（真实下载文件）",
        "batch_download_exit": getattr(batch, "returncode", None),
        "note": ("哈希来自本次从 PyPI 下载的对应版本发行包；"
                 "不保证与本机 site-packages 中已安装文件的字节完全一致（平台 wheel 可能不同）"),
        "coverage": {"components": len(comps), "verified": verified,
                     "full_transitive_wheel_hashes": verified == len(comps)},
        "individual_errors": individual_errors,
        "records": records,
    }


# ── 3. 原生二进制清单 ────────────────────────────────────────────
def vendored_inventory() -> dict:
    """工程内自带二进制（Soufflé 2.5 用户态编译产物）的文件级证据。"""
    base = os.path.join(ROOT, "third_party", "souffle")
    files = []
    for dp, _, names in os.walk(base):
        for n in sorted(names):
            fp = os.path.join(dp, n)
            if os.path.isfile(fp):
                files.append({"path": os.path.relpath(fp, ROOT).replace(os.sep, "/"),
                              "bytes": os.path.getsize(fp), "sha256": _sha256(fp)})
    files.sort(key=lambda x: x["path"])
    return {
        "component": "souffle 2.5 (vendored userland build)",
        "source": "official tag tarball 5d009ad6c74ccec10207d865c059716afac625759bff7c8070e529bd80385067",
        "license": "UPL-1.0",
        "build_recipe": "third_party/souffle/BUILD.md",
        "official_release_sha512": (
            "VERIFIED（第 14 轮人工取得）：third_party/souffle_official_release/"
            "sha512sum.txt 经 sha512sum -c 6/6 OK；7 资产字节与双源清单一致。"
            "沙盒自身访问 release-assets 域仍 403，见该目录 README.md"),
        "official_release_evidence": "third_party/souffle_official_release/VERIFICATION.json",
        "official_binary_differential": "third_party/souffle_official_release/official_binary_differential.json",
        "files": files,
        "embedded_third_party_components_inventory": False,
    }


def _is_native_name(name: str) -> bool:
    """匹配原生二进制，含带版本后缀的 .so.*（第 11 轮修正）。

    旧版只认 `.so` 结尾，导致 OR-Tools wheel `.libs/` 内的
    `libortools.so.9` / `libCbc.so.2` / `libabsl_*.so.2508.0.0` 共 99 个
    随附库被漏掉，而清单却标 PASS。这是必须显式修掉的覆盖缺口。
    """
    n = name.lower()
    return (n.endswith((".so", ".dll", ".dylib", ".a", ".pyd"))
            or ".so." in n
            or n.startswith(("license", "notice", "copying")))


def native_inventory() -> dict:
    site = str(md.distribution("ortools").locate_file(""))
    items = []
    for pkg in ("ortools", "z3"):
        base = os.path.join(site, pkg)
        if not os.path.isdir(base):
            continue
        for dp, dn, fn in os.walk(base):
            dn[:] = [d for d in dn if d != "__pycache__"]
            for n in sorted(fn):
                if not _is_native_name(n):
                    continue
                fp = os.path.join(dp, n)
                items.append({"path": os.path.relpath(fp, site).replace(os.sep, "/"),
                              "bytes": os.path.getsize(fp), "sha256": _sha256(fp)})
    items.sort(key=lambda x: x["path"])
    dotlibs = [i for i in items if "/.libs/" in i["path"]]
    # 第 12 轮：绝对路径不进制品，否则换依赖安装路径就字节不一致。
    dep_pairs = sorted([["ortools", md.version("ortools")],
                        ["z3-solver", md.version("z3-solver")]])
    dep_fp = hashlib.sha256(json.dumps(dep_pairs, sort_keys=True,
                                       separators=(",", ":")).encode()).hexdigest()
    return {
        "site_packages_path": "EXCLUDED_FOR_REPRODUCIBILITY",
        "dependency_fingerprint_sha256": dep_fp,
        "dependency_fingerprint_pairs": dep_pairs,
        "scanned_packages": ["ortools", "z3"],
        "vendored": vendored_inventory(),
        "files": items,
        "native_file_count": len(items),
        "ortools_dotlibs_count": len(dotlibs),
        "ortools_dotlibs_bytes": sum(i["bytes"] for i in dotlibs),
        "third_party_license_status": "UNVERIFIED",
        "layered_audit": "supply_chain/native_component_audit.json",
        "coverage": {
            "file_level_sha256": True,
            "dotlibs_versioned_so_included": True,
            "embedded_third_party_components_inventory": False,
            "binary_reproducibility_attestation": False,
        },
        "note": ("第 11 轮修正：包含带版本后缀的 .so.*，补回 OR-Tools .libs 随附库。"
                 "文件级清单 PASS，但二进制内部静态链接的第三方组件与许可证无法从文件清单推断，"
                 "仍标 UNVERIFIED；分层证据见 native_component_audit.json，分发前须由上游 SBOM/许可证审计确认"),
    }


# ── 4. 确定性制品 ────────────────────────────────────────────────
def _release_dir_excluded(name: str) -> bool:
    return name in EXCLUDE_DIRS or name.startswith("demo_runs")


def _release_file_excluded(rel: str) -> bool:
    parts = rel.split("/")
    if any(_release_dir_excluded(part) for part in parts[:-1]):
        return True
    base = parts[-1]
    if base in EXCLUDE_FILES or base.endswith(EXCLUDE_SUFFIX):
        return True
    return rel in {
        ".git",
        ".public_rewrite.py",
        ".build_public_history.py",
        ".audit_public_text.py",
    }


def _release_members_from_git() -> list[tuple[str, str]] | None:
    try:
        probe = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        return None
    if probe.returncode != 0 or probe.stdout.strip() != "true":
        return None
    raw = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
    files: list[tuple[str, str]] = []
    for item in raw.split(b"\0"):
        if not item:
            continue
        rel = item.decode("utf-8")
        parts = rel.split("/")
        if _release_file_excluded(rel):
            continue
        full = os.path.join(ROOT, *parts)
        if os.path.isfile(full) and not os.path.islink(full):
            files.append((rel, full))
    return sorted(files, key=lambda item: item[0])


def _release_members_from_archive_tree() -> list[tuple[str, str]]:
    """Walk an exported source tree that intentionally has no .git directory."""
    fallback_excluded_dirs = {
        ".venv", "venv", ".tox", ".nox", "build", "dist",
        ".idea", ".vscode", ".cache",
    }
    files: list[tuple[str, str]] = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = sorted(
            name
            for name in dirnames
            if not _release_dir_excluded(name) and name not in fallback_excluded_dirs
        )
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, ROOT).replace(os.sep, "/")
            if os.path.islink(full) or not os.path.isfile(full):
                continue
            if _release_file_excluded(rel):
                continue
            files.append((rel, full))
    return sorted(files, key=lambda item: item[0])


def _tracked_release_members() -> list[tuple[str, str]]:
    """Use indexed files in tests; support clean git-archive source trees."""
    members = _release_members_from_git()
    return members if members is not None else _release_members_from_archive_tree()


def _release_blobs_from_git() -> list[tuple[str, bytes]] | None:
    """Read release content from the committed HEAD tree, never the worktree."""
    import io
    import tarfile

    try:
        probe = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        return None
    if probe.returncode != 0 or probe.stdout.strip() != "true":
        return None
    raw = subprocess.check_output(
        ["git", "archive", "--format=tar", "HEAD"], cwd=ROOT
    )
    blobs: list[tuple[str, bytes]] = []
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive:
        for member in archive.getmembers():
            if not member.isfile() or _release_file_excluded(member.name):
                continue
            handle = archive.extractfile(member)
            if handle is not None:
                blobs.append((member.name, handle.read()))
    return sorted(blobs, key=lambda item: item[0])


def build_release_zip() -> dict:
    blobs = _release_blobs_from_git()
    if blobs is None:
        blobs = [
            (rel, Path(full).read_bytes())
            for rel, full in _release_members_from_archive_tree()
        ]
    tmp = ZIP_PATH + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for rel, payload in blobs:
            zi = zipfile.ZipInfo(
                filename=f"polyglotlab/{rel}", date_time=(1980, 1, 1, 0, 0, 0)
            )
            zi.create_system = 3
            zi.external_attr = 0o644 << 16
            zi.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(zi, payload)
    os.replace(tmp, ZIP_PATH)
    return {
        "path": ZIP_PATH,
        "files": len(blobs),
        "bytes": os.path.getsize(ZIP_PATH),
        "sha256": _sha256(ZIP_PATH),
        "determinism": (
            "固定 mtime=1980-01-01、权限 0644、文件名排序；有 Git 时读取 HEAD "
            "blob 而非工作树，无 Git 的归档树使用严格排除规则；缓存与发布产物始终排除"
        ),
    }

# ── 5. SHA256SUMS 与演示签名 ─────────────────────────────────────
def sign_release(zip_info: dict) -> dict:
    sums_path = os.path.join(SC, "SHA256SUMS")
    l0 = json.loads(Path(SC, "l0_static_check.json").read_text(encoding="utf-8"))
    strict = l0["current"]["strict_mypy_current"]
    rigor = json.loads(Path(ROOT, "spikes/round36_code_rigor.json").read_text(
        encoding="utf-8"))
    mypy = rigor["audits"]["mypy"]
    if mypy["files_checked_reported"] != strict["source_files_checked"]:
        raise ValueError("L0 严格口径文件数与 code_rigor 实际执行不一致")
    mypy_label = mypy["mypy_version"].split(" (", 1)[0].removeprefix("mypy ")
    ruff_version = l0["current"]["ruff"]["version"]
    ruff_rules = l0["current"]["ruff"]["enabled_rules"]
    mypy_files = strict["source_files_checked"]
    # 校验清单覆盖制品与关键证据文件（相对 <workspace> 与仓库根两类路径）
    entries = [("PolyglotLab_release.zip", ZIP_PATH)]
    for rel in ("supply_chain/cyclonedx.json", "supply_chain/wheel_hashes.json",
                "supply_chain/native_inventory.json",
                "supply_chain/native_component_audit.json", "supply_chain/sbom.json",
                "supply_chain/l0_static_check.json",
                "supply_chain/l5_input_inventory.json",
                "spikes/l0/ruff_0.17.6_final.json",
                "spikes/l0/ruff_0.17.6_final_full.json",
                "spikes/l0/mypy_1.18.2_final.txt",
                "spikes/l0/exe002_environment_analysis.json",
                "backend-references/souffle.yaml", "spikes/souffle_install_result.json",
                "spikes/souffle_source_probe.json",
                "third_party/souffle_official_release/VERIFICATION.json",
                "third_party/souffle_official_release/sha512sum.txt",
                "third_party/souffle_official_release/official_binary_differential.json",
                "docs/问题契约_关系可达性.md"):
        fp = os.path.join(ROOT, rel)
        if os.path.isfile(fp):
            entries.append((f"polyglotlab/{rel}", fp))
    lines = "".join(f"{_sha256(fp)}  {name}\n" for name, fp in entries)
    with open(sums_path, "w", encoding="utf-8") as f:
        f.write(lines)
    data = Path(sums_path).read_bytes()

    if not os.path.isfile(PRIVATE_KEY):
        key = Ed25519PrivateKey.generate()
        with open(PRIVATE_KEY, "wb") as f:
            f.write(key.private_bytes(serialization.Encoding.PEM,
                                      serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()))
    else:
        key = serialization.load_pem_private_key(Path(PRIVATE_KEY).read_bytes(), password=None)
    with open(PUBLIC_KEY, "wb") as f:
        f.write(key.public_key().public_bytes(serialization.Encoding.PEM,
                                              serialization.PublicFormat.SubjectPublicKeyInfo))
    sig = key.sign(data)
    with open(os.path.join(SC, "SHA256SUMS.sig"), "w", encoding="utf-8") as f:
        f.write(base64.b64encode(sig).decode("ascii") + "\n")

    with open(os.path.join(SC, "VERIFY.md"), "w", encoding="utf-8") as f:
        f.write("# 制品校验\n\n"
                "```bash\npython tools/verify_release.py\n```\n\n"
                f"- 制品：`{ZIP_NAME}`，SHA-256 `{zip_info['sha256']}`\n"
                "- `SHA256SUMS` 由 `tools/g6_release.py` 生成；`.sig` 为 Ed25519 detached 签名（base64）\n"
                "- ⚠️ 签名密钥是**本地演示用自签名密钥**，私钥不随制品分发；"
                "本签名不构成发布信任链，不能当作发布信任根；"
                "正式发布须改用 KMS/硬件密钥、密钥轮换与可信分发\n\n"
                "> 哈希只证明文件未被篡改，不证明内容正确；许可证状态见 SBOM.md。\n")

    with open(os.path.join(SC, "RELEASE.md"), "w", encoding="utf-8") as f:
        f.write("# G6 发布门禁状态\n\n"
                "| 项 | 状态 | 证据 |\n| --- | --- | --- |\n"
                "| CycloneDX 1.6 SBOM | PASS | `cyclonedx.json` |\n"
                "| 全闭包 wheel 哈希 | 见 `wheel_hashes.json` coverage | 真实 pip download |\n"
                "| 原生二进制文件清单 | PASS（文件级，含 `.so.*`） | `native_inventory.json` |\n"
                "| 原生二进制动态依赖 NEEDED | PASS | `native_component_audit.json` L2 |\n"
                "| 内嵌组件字符串线索 | PARTIAL（痕迹，非清单） | `native_component_audit.json` L3 |\n"
                "| 上游依赖版本与许可原文输入 | **PARTIAL** | 第 15 轮：OR-Tools `Dependencies.txt` 19 项 + 12 份上游 LICENSE；OpenTUI 16 份内嵌许可原文 + 2 份 lock |\n"
                "| 原生二进制内嵌第三方组件许可证 | **UNVERIFIED** | wheel 无 THIRD_PARTY/NOTICE；逐项 SPDX 需人工/法律复核，Syft/Trivy 不枚举静态链接 |\n"
                "| 官方 2.5 release 校验链（全套 7 资产） | **VERIFIED** | `third_party/souffle_official_release/`，`sha512sum -c` 6/6 OK |\n"
                "| 官方 2404 二进制独立 24.04 userland 运行 | **PASS（userland 维度）** | `official_2404_userland.json`，G3 四项 + 三方差分 |\n"
                "| 确定性制品 | PASS | 固定时间戳/权限/排序 |\n"
                "| 本机可复现性（换依赖路径/环境变量/额外安装包） | **PASS（本机分层）** | 第 12 轮 7 组扰动实验 |\n"
                f"| L0 静态检查（Ruff / mypy） | **GATED_ZERO_FINDINGS** | 当前严格口径：ruff {ruff_version}（{ruff_rules} 规则，`--ignore EXE002`）0 项、mypy {mypy_label} 0 错误 / {mypy_files} 文件（`--check-untyped-defs`，证据 `{strict['evidence']}`）；第 18 轮 24 文件弱口径仅作历史快照保留 |\n"
                "| 制品签名 | DEMO | 本地自签名 Ed25519，非发布信任根 |\n\n"
                "第 11 轮修正：旧版只匹配 `.so` 结尾，漏掉 OR-Tools `.libs/` 内 "
                "**99 个带版本后缀的随附库（65.98 MB）**；现清单已纳入，"
                "但 `strings` 命中不等于随附组件，`NEEDED` 也不覆盖静态链接部分。\n\n"
                "第 12 轮修正：环境重置后按锁文件重装，制品哈希曾从 `18320abe…` 漂移到 `b16942e…`。"
                "根因是两处环境相关输入——`native_audit.py` 把全 site-packages 所有 dist-info "
                "的 LICENSE 写进制品（多装一个包就多一条），且 `sbom.py` 的 coverage 读上一轮"
                "下游产物状态。现已收窄审计边界、移除绝对路径、消除跨步骤状态依赖，"
                "并补齐锁文件里 5 个实际在用却未锁定的辅助依赖。"
                "实测 7 组扰动（换依赖路径、多装无关包、umask、PYTHONHASHSEED、TZ/LANG、"
                "SOURCE_DATE_EPOCH、cwd、从零重装到第三路径）制品 SHA-256 全部一致，"
                "连续 3 次生成一次收敛。\n\n"
                "第 14 轮：由人工取得取得 Soufflé 2.5 官方 release **全套 7 资产**"
                "（`third_party/souffle_official_release/`，21 MB 随制品分发）。"
                "`sha512sum.txt` 1022 B / 6 行，`sha512sum -c` **6/6 OK**，"
                "7 资产字节与 `api.github.com` + `expanded_assets` 双源清单逐项一致；"
                "官方 ubuntu-2204 deb 解出的二进制与 vendored 构建 SAT/UNSAT/错误态"
                "逐行一致、G3 四项全 PASS，`--version` 为 `2.5 (2.5)`。"
                "沙盒自身访问 release-assets 域仍 403，此前 30+ 路径与根因判定不推翻。"
                "官方 ubuntu-2404 二进制需 GLIBC_2.38，宿主 glibc 2.35 不兼容，"
                "仅文件级核验、不参与运行期差分。**不替换运行期二进制**（会改变已验证的 "
                "G4/G5 差分基线）。\n\n"
                "第 15 轮：按外部技术建议实测修正一处归因——第 14 轮「解包耗时异常」"
                "**不是 proot 的 ptrace 税**（那次是宿主侧纯 tar），真因是 virtiofs "
                "不支持 hard link；同一条命令换 overlay2 后从 150 s 超时变 **1.2 s**。"
                "「proot 只负责进入执行、批量 I/O 放宿主侧」已固化为 "
                "`docs/环境规范_批量IO与跨内核分工.md`（本沙盒 proot exec 客户程序 "
                "一律 SIGSYS，等价 bwrap 路径实测可用）。据此完成 userland 维度："
                "官方 ubuntu-2404 二进制在独立 Ubuntu 24.04 rootfs 内 G3 四项全 PASS、"
                "三方行为逐行一致。跨内核那半 `mkfs.ext4 -d` 镜像 0.7 s 可做，"
                "但 `/dev/kvm`、宿主 `/boot` 内核、`qemu-system-x86_64` 四项前置全缺，"
                "`regen_cross_kernel=NOT_EXECUTED`。"
                "SBOM 输入补齐：OR-Tools `Dependencies.txt`（19 项）+ 13 份上游 "
                "LICENSE 原文、OpenTUI 16 份内嵌许可原文 + `bun.lock` / `Cargo.lock`。"
                "**自动 SPDX 判定实测不可靠已废弃**，全部标 `REQUIRES_MANUAL_REVIEW`；"
                "Syft/Trivy 只给 NEEDED 动态依赖，不枚举静态链接，L5 不因此转正。\n\n"
                "第 16 轮：把长期未决的 L0「Ruff / mypy 未接入」推进到可复核基线。"
                "ruff 0.17.6（启用 408 条规则）实测 **213 项**、mypy 1.18.2 **27 项 / 10 文件**，"
                "fixed=0，**未接入发布门禁**，状态 `BASELINE_ONLY_NOT_GATED`；"
                "证据 `supply_chain/l0_static_check.json` + `spikes/l0/` 5 份原始输出随制品分发。"
                "mypy 2.4.1 在此文件系统上因 SQLite metastore 写事务崩溃（`disk I/O error`），"
                "与既有 `JSONL_FALLBACK` 同因；`--no-incremental` 无效，把 `--cache-dir` 放本地盘后"
                "跑通 26 项，崩溃不冒充 0 错误、不作基线。L0 工具独立安装，不进运行时锁与 SBOM。\n\n"
                "第 17 轮：按 `by_rule_top` 分四批完成整改并**接入离线证据门禁**。"
                "起点如实取本轮重跑的 216 项（排除环境伪告警 EXE002 后 169），"
                "而非历史记录的 213——差的 3 项来自新增测试文件与文档增行导致的行号位移。"
                "四批：① safe autofix（import 排序/未用导入等）169→135；"
                "② 58 处 `open()` 一次性读取以 AST 精确定位改为 `pathlib` 等价写法 135→78；"
                "③ unsafe autofix（ISC004 等）78→50；"
                "④ PLW1510 显式 `check=False`、BLE001/S110/S112 共 26 行**逐行附理由的文档化抑制**、"
                "PLC0206/RUF034/SIM115/F401 逐项修正 50→**0**。"
                "mypy 27→**0**（23 文件 Success）：契约层 IR 用 Any（白皮书 5.1「不做万能 IR」）、"
                "frontend 显式 cast、solution/path/conn 联合类型与访问前断言、"
                "types-PyYAML stub 装入开发期 target。全部为注解与等价改写，未改求解语义。\n\n"
                "修正一处报告错误：`EXE002` 官方含义是「可执行 .py 缺 shebang」，"
                "第 16 轮误写成 EXE001 的含义。当时 47 个文件权限全为 `0o777`"
                "是 virtiofs 挂载造成的**环境相关伪告警**；以 `--ignore EXE002` 显式排除并留证，"
                "规则集 408 条未变，不靠缩小规则集刷零。"
                "门禁为 `tools/g6_release.py:check_l0_gate()`：校验 current 段 0 findings、"
                "两份最终证据的 SHA-256 与源码树指纹，不现场调用 L0 工具，故不破坏确定性。\n\n"
                "第 17 轮收尾加固：曾出现「先落盘 ruff 证据、后重写 L0 测试（8→15 例）」"
                "导致新测试代码引入 10 项告警而证据仍是 0 的脱节；离线哈希门禁当时无法发现。"
                "已把新增测试代码纳入同一口径重跑（当时 gated 0 / full 47），"
                "并在门禁里增加 `src`/`tools`/`tests`/`spikes` 下所有 `.py` 的聚合指纹校验——"
                "源码树与证据不一致即拒绝生成。完整口径证据字节变化仅因测试文件行数改变"
                "使 ruff 输出的 `noqa_row` 从 9 变 8，当时 47 项 EXE002 集合与顺序未变。\n\n"
                "第 18 轮（代码严谨度）：新增 `src/polyglotlab/checksums.py`，把 Bundle 重放校验、"
                "Worker Artifact 篡改检测、独立发布验签三处的清单行解析统一到同一套规则——"
                "畸形行、绝对路径 / `..` / 反斜杠 / 非法哈希一律返回明确 FAIL，"
                "不抛 ValueError 让校验器崩溃，也不越界读清单范围之外的文件。"
                "同时修正 `verify_release.py` 的损坏公钥 / 非法 base64 异常与 `assert` 守卫"
                "（`python -O` 会剥离断言）、`independent_reachability_status` 的契约守卫、"
                "`experiment.count()` 的文件句柄泄漏。独立验签脚本不 import src，"
                "以内嵌同规则副本保持可重放性，并由回归测试逐输入比对两套实现防止漂移。"
                "固定口径重跑：gated **0 findings**、完整口径 **49 项全为 EXE002**"
                "（新增 `checksums.py` 与 `test_checksum_hardening.py` 两个 .py，上一轮为 47）、"
                "mypy **0 / 24 文件**；两份最终证据、EXE002 分析与源码树指纹一并重新落盘。"
                "新增 `tests/test_checksum_hardening.py` 守住不回归、不崩溃、不越界。\n\n"
                "第 19 轮（L5 输入台账 + 可复现性复验）：新增 `tools/build_l5_inputs.py`，"
                "把第 15 轮只取回未解析的输入结构化为逐项可复核台账——OR-Tools "
                "`Dependencies.txt` 19 项版本声明（13 份 LICENSE 已取回 / 3 项无缓存 / "
                "3 项无上游映射）、OpenTUI `bun.lock` 749 包、`Cargo.lock` 204 crate、"
                "16 份内嵌许可原文，合计 **988 条**，一律 `REQUIRES_MANUAL_REVIEW`。"
                "硬事实留案：`Cargo.lock` **不含 license 字段**，`cargo deny/about` 需联网拉 "
                "crate 元数据、本环境未跑；台账不是 SBOM、不做 SPDX 判定、不证明静态链接，"
                "**L5 仍 UNVERIFIED**。`g6_release.main()` 强制校验台账存在并纳入 "
                "`SHA256SUMS`。另在源码变更后按第 12 轮同口径复验 7 组环境扰动，"
                "结果见 `spikes/round19_repro_matrix.json`；跨机器/跨内核仍 NOT_EXECUTED。\n\n"
                "第 20 轮（自行下载与跨内核启动）：18 个文件 / 122.5 MB 全部自行取得。"
                "Node v26.4.0 路径实测 `RUNTIME_UNSUPPORTED`（engines 满足但原生 FFI 未实现，"
                "负例 exit 2 是假通过、不计 G3 错误态）；qemu 6.2.0 以 TCG 无 KVM 启动 "
                "6.8.0-155-generic guest（宿主 6.6.69），initrd /init 执行并正常关机，"
                "跨内核 guest 启动 PASS。排障根因留案：`qemu-system-common` 未解包会缺 "
                "`accel-tcg-x86_64.so` 导致 accel 初始化断言失败。"
                "**`regen_cross_kernel` 仍 NOT_EXECUTED**：guest 内未重生成制品、未比对字节。\n\n"
                "第 21 轮（纳入 git 管理）：设 `core.filemode=false` 应对 virtiofs 的 `0o777`，"
                "`safe.directory` 应对属主差异；本地自签名私钥由 `.gitignore` 首条排除，"
                "仓库元数据不进制品。全量回归自己发现两处回归并修正：证据段误写本机绝对路径、"
                "`demo_runs_4/` 的 38 个临时运行结果混入制品（改为目录前缀排除）。\n\n"
                "第 22 轮（离线运行时引导）：实测 pip 装到 virtiofs 直接 "
                "`rc=2 [Errno 1] Operation not permitted`（utime / hard link 不支持），"
                "且持久层配额放不下散装依赖；故持久层只放 **单个** `runtime.tar.zst` "
                "（133 MB，含 deps/devtools/mypy），运行时仍在 overlay2 本地盘。"
                "`tools/bootstrap_env.sh` 在环境重置后离线解包恢复，实测 **7.75 s**"
                "（对比按锁文件 pip 重装 22.3 s），归档哈希校验失败则回退按锁文件重装。"
                "真相源仍是 `requirements.lock.txt`，归档只是本机缓存，不入库、不进制品。\n\n"
                "第 23 轮（flaky 闭环与重置实证）：第 22 轮把 Soufflé flaky 挂起的理由"
                "（「放宽默认预算会让故障注入失真」）经核实是错的——实测所有 TIMEOUT "
                "故障注入用例显式传 `timeout_ms=0/400/2000`，契约文档未规定 5000。"
                "真因是 virtiofs 小文件 I/O（20 个写+删实测 6,549 ms）叠加 Worker "
                "单次 2.0–2.2 s、原 5 s 预算仅剩 2.8 s 余量；100-seed 连跑 200 次"
                "偶发越线得假 TIMEOUT。新增 `DEFAULT_TIMEOUT_MS=15000`，RunConfig 与 "
                "CLI 五处 argparse 共用，TIMEOUT 绝不推断为 UNSAT 的规则一字未动；"
                "`tests/test_worker.py` 追加 2 例守住解耦。另实测「运行时装持久层」"
                "不可行：pip 直接装 rc=2、散装解包 5 分钟未完成、可用配额 187 MB < 444 MB；"
                "且重置还清 ~/.gitconfig。改为在**模拟完整重置后**用 bootstrap 一条命令"
                "9.3 s 恢复，再跑全量回归，证明重置已不影响工程。\n\n"
                "第 31 轮（跨内核重放 P1–P4）：项目授权继续施工，重建第 20 轮被重置的 qemu 资产，"
                "在 TCG guest（宿主 6.6.69 → guest 6.8.0-155-generic）内以同一份仓库输入"
                "调用 `build_release_zip()`，产物逐成员与第 26 轮基线 **SAME**（226/226，0 差异），"
                "zip SHA-256 `4437791c…`。boot log 九项 marker 齐、PYTHON_EXIT=0、正常关机。"
                "P2 输入一致性由宿主侧 966/966 逐文件 SHA-256 独立证明；"
                "v3 加固启动 TIMEOUT_420S 按 43.6 保留失败记录，不改写为 PASS。"
                "**`regen_cross_kernel` 转正为 PASS（仅跨内核）**；"
                "上文第 19/20 轮写的 NOT_EXECUTED 是当时快照，按只追加不改写保留。"
                "**跨真实机器 / 跨架构仍 UNVERIFIED**，L5、正式发布信任链、L6 性能结论、"
                "TUI/DSL 的 G4–G6 均不变。"
                "第 30 轮 B 决策锁定的是对外发布定位，不是冻结工程；本轮证据入包后"
                "制品哈希变化来自输入变化，不是环境漂移。\n\n"
                "第 33 轮（第三层补全）：按 v1.7 修订基线 + 37–46 章把中长期路线的"
                "平台自研部分落地——ASP 范式由 clingo 5.8.3 真实接入（第四路径，"
                "不并入默认三路径差分）；等价饱和由平台自研最小 e-graph 工作台提供，"
                "egglog 14.0.0 按 43.6 撤回且未进锁文件；43 章 II–V 工作包、"
                "26.1 v1.4 验收清单、14 章六层缓存、18 章 Semantic Observatory、"
                "23 章 Adapter SDK、45.1 Dataset Manifest、46 章组件状态机、"
                "24 章 DuckDB/Parquet 实验仓库、L6 受控测量框架全部有可运行实现。"
                "**L6 仍不发布性能结论**（44.4 字段不全）；交互式 TUI 仍未接入。"
                "第 38 轮（主项目协议）：项目选型「协议使用AGPL-3.0」。按 SPDX 3.0 起"
                "`AGPL-3.0` 已弃用、GNU 官方要求明确 `-only` / `-or-later` 的规则，"
                "取最小授权 `AGPL-3.0-only`（未选 `AGPL-3.0-or-later`，切换方式写在"
                "`supply_chain/primary_license.json`）。根目录新增 `LICENSE` 全文"
                "（34020 B，SHA-256 `d8a6cc31...`，取自 SPDX license-list-data 官方仓库），"
                "并与 GNU 官方 agpl-3.0.html 的 §13 首段做逐字规范化比对，五项校验全过。"
                "CycloneDX 主组件标注该 SPDX；声明明确只适用于自研源码/文档，"
                "**不改变、不覆盖、不重新许可** 32 个 Python 组件与 vendored 二进制的"
                "既有许可证；`legal_opinion` 与 `compatibility_assessment` 均 "
                "`NOT_RENDERED`，§13 网络交互源码提供义务作事实转录不作合规结论。"
                "公开源码发行定位不变。详见 "
                "`docs/第三十八轮_主项目协议AGPL-3.0.md`。\n\n"
                "第 37 轮（完成剩余边界项）：纠正把六件本机能做的事打包成外部条件的"
                "过度保守。L5 逐项判定落地为「事实转录 + 文本指纹」：32 项 Python "
                "组件 31 项带维护者声明 SPDX、duckdb 留空；40 份归档原文逐文件哈希 "
                "与文本指纹（36 命中、4 混合待逐文件读），`legal_opinion=NOT_RENDERED`，"
                "静态链接完整清单仍 PARTIAL_NOT_FULL_REBUILD。对已发布 OR-Tools wheel "
                "的 .so 做 readelf -d/-r + nm -DC 符号级实读：Gurobi/Xpress 为 dlopen "
                "适配层、GLPK 为 protobuf 参数消息（glp_ 本体符号 0）、Soplex 未构建、"
                "SCIP 随 wheel、Eigen/pybind11 为 header-only 符号证据。"
                "`tools/external_signature.py` 建立外部签名接收链路并用模拟外部密钥对"
                "跑通 9 例（1 正向 + 8 负向），`trust_level` 仍 DEMO_SELF_SIGNED 不冒充"
                "转正。`tools/cross_machine_replay.py` 生成自足一键重放包，把不同物理机"
                "重放降为一条命令，架构拆成源码归档 VERIFIED 无关与 4 ELF+6 官方包 "
                "X86_64_ONLY 两层。`tools/l6_measure.py` 在项目授权下开展 44.4 受限观测，"
                "结论 SANDBOX_ONLY_OBSERVATION_NOT_GENERALIZABLE、排名 NOT_PUBLISHED。"
                "门禁双重校验上述证据，缺任一项即拒绝打包。详见 "
                "`docs/第三十七轮_关键边界完成.md`。\n\n"
                "第 36 轮（严谨审查与开源三层溯源）：实际执行 mypy 严格口径发现旧 L0 "
                "证据停留在 24 文件快照、源码已 41 文件且有 15 个类型错误；全部真修"
                "（不用 type: ignore）后 41 文件 0 错误，证据与补救登记入 L0 汇总。"
                "`tools/code_rigor_audit.py` 固化 mypy / ruff 四口径 / AST 白皮书纪律 / "
                "契约一致性审查，gated 0、未登记豁免 0。`tools/license_evidence.py` 建立"
                "三层证据台账：L1 本地 dist-info 一手元数据 32 项、L2 归档原文 35 份带"
                "SHA-256、L3 联网官方声明与变更节点 7 项；独立 21 轮溯源报告入库。"
                "**`spdx_determination: LEFT_BLANK_BY_DESIGN`**，L5 仍 UNVERIFIED、"
                "信任链仍 DEMO_SELF_SIGNED、不发布性能结论。详见 "
                "`docs/第三十六轮_严谨审查与开源溯源.md`。\n\n"
                "第 35 轮（干净重放与 44.4 字段清单）：用 `git archive HEAD` 干净树重放"
                "暴露并修掉制品夹带 3 份未入库派生 Markdown（SBOM.md / NOTICE.md / "
                "native_component_audit.md）的缺陷，现强制制品成员 ⊆ 入库文件；"
                "`tools/clean_room_replay.py` 验同机 / 同解释器 / 干净源码树的 L0 门禁、"
                "两次构建字节一致与制品比对，**不冒充跨真实机器 / 跨架构可复现**。"
                "`tools/l6_env_manifest.py` 按 44.4 把 15 个性能声明字段标成"
                "AVAILABLE/UNAVAILABLE/NOT_CONDUCTED，读不到的不伪造、未做实验的不填"
                "占位数字。**仍不发布任何 L6 性能结论**；KMS 仍 DEMO_SELF_SIGNED、"
                "L5 逐项 SPDX 与跨机器仍 UNVERIFIED。详见 "
                "`docs/第三十五轮_干净重放与L6字段清单.md`。\n\n"
                "第 34 轮（交互式 TUI）：按 7.3 把 OpenTUI Core 0.9.17 接成唯一 TUI "
                "渲染框架，运行时为 Bun 1.4.0；`polyglot ui` 进终端，`polyglot rpc` 是 "
                "Python 计算核心，双方走 JSON Lines over stdio（request_id / event_type / "
                "progress / diagnostic / cancel）。pty 真 TTY 键盘交互实测：四面板切换、"
                "Enter 触发后端执行与差分、SAT/comparable 回屏、`ESC[?1049l` 与 "
                "`ESC[?25h` 终端恢复、无 Compute Core 孤儿进程。Node v26.4.0 的 "
                "RUNTIME_UNSUPPORTED 负例保留，不外推。`bun.lock` exact + integrity，"
                "16 份内嵌许可原文归档 `third_party/opentui_licenses/`，"
                "`node_modules/` 不入库不进制品。**逐项 SPDX 判定与 L5 静态链接组件"
                "仍 UNVERIFIED；L6 性能结论仍不发布。**详见 "
                "`docs/第三十四轮_真交互式TUI.md` 与 `spikes/tui/`。\n\n"
                "详见 `docs/第三十三轮_第三层补全.md` 与 `spikes/round33_coverage.json`。\n\n"
                "仍未覆盖：**跨真实机器 / 跨内核的字节级可复现构建**（官方 deb 与 "
                "vendored 产物是不同构建、不同字节，不因取得 deb 而变一致）、"
                "密钥托管与轮换、静态链接组件完整清单与逐项 SPDX/法律复核、"
                "OR-Tools 随附求解器许可证逐项法律复核。\n")
    return {"entries": len(entries), "sums_sha256": hashlib.sha256(data).hexdigest(),
            "signature_bytes": len(sig), "public_key": PUBLIC_KEY,
            "trust_level": "DEMO_SELF_SIGNED"}


def check_l0_gate() -> dict:
    """第 17 轮：L0 离线证据门禁。

    不现场调用 ruff/mypy（L0 工具不进运行时锁，也不让制品生成依赖本机工具路径），
    改为校验 supply_chain/l0_static_check.json 的 current 段、两份最终证据的
    SHA-256，以及**生成证据时的源码树指纹**。任一不满足即拒绝生成制品。

    第 17 轮收尾加固：只校验证据哈希无法发现「证据落盘之后又改了源码」——
    本轮就出现过（先落 ruff 证据、后重写 L0 测试，新测试自己引入 10 项告警）。
    故额外对 src/tools/tests/spikes 下所有 .py 内容做聚合指纹，随汇总一起锁定。
    """
    p = os.path.join(SC, "l0_static_check.json")
    if not os.path.isfile(p):
        raise FileNotFoundError("缺少 supply_chain/l0_static_check.json；L0 门禁无证据")
    d = json.loads(Path(p).read_text(encoding="utf-8"))
    if d.get("overall_status") != "GATED_ZERO_FINDINGS":
        raise ValueError(f"L0 门禁状态异常：{d.get('overall_status')}")
    c = d["current"]
    if c["ruff"]["findings"] != 0 or c["ruff"]["exit_code"] != 0:
        raise ValueError("L0 门禁：ruff findings 非 0，拒绝生成制品")
    if c["mypy_1_18_2"]["errors"] != 0 or c["mypy_1_18_2"]["exit_code"] != 0:
        raise ValueError("L0 门禁：mypy errors 非 0，拒绝生成制品")
    for key in ("ruff", "mypy_1_18_2"):
        rel = c[key]["evidence"]
        fp = os.path.join(ROOT, rel)
        if not os.path.isfile(fp):
            raise FileNotFoundError(f"L0 门禁缺证据文件：{rel}")
        actual = _sha256(fp)
        if actual != c[key]["evidence_sha256"]:
            raise ValueError(f"L0 门禁证据哈希不符：{rel}（证据可能被改而未重跑静态检查）")
    h = hashlib.sha256()
    for sub in ("src", "tools", "tests", "spikes"):
        base = os.path.join(ROOT, sub)
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(x for x in dirnames if not _dir_excluded(x))
            for fn in sorted(filenames):
                if not fn.endswith(".py"):
                    continue
                fp = os.path.join(dirpath, fn)
                rel = os.path.relpath(fp, ROOT).replace(os.sep, "/")
                h.update(rel.encode("utf-8") + b"\0")
                h.update(Path(fp).read_bytes() + b"\0")
    tree = h.hexdigest()
    if tree != c.get("source_tree_sha256"):
        raise ValueError(
            "L0 门禁：源码树与证据生成时不一致，请先重跑固定口径静态检查并更新汇总")
    return {"status": "PASS", "ruff_findings": 0, "mypy_errors": 0,
            "evidence_files": [c["ruff"]["evidence"], c["mypy_1_18_2"]["evidence"]],
            "mode": "OFFLINE_EVIDENCE_GATE"}


def _claim_gate_module():
    """按文件路径加载同目录门禁，避免依赖调用方的 sys.path 设置。"""
    import importlib.util
    p = os.path.join(os.path.dirname(__file__), "claim_gate.py")
    spec = importlib.util.spec_from_file_location("polyglotlab_claim_gate", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def main() -> None:
    os.makedirs(SC, exist_ok=True)
    l0_gate = check_l0_gate()
    # 第 38 轮：主项目协议 AGPL-3.0-only 是权利人指定的事实，但必须
    # 「LICENSE 全文 + 独立声明 + §13 官方原文交叉验证 + 不做法律意见」四项齐备，
    # 缺一或任一被改写即拒绝打包。
    pl_path = os.path.join(SC, "primary_license.json")
    lic_path = os.path.join(ROOT, "LICENSE")
    if not os.path.isfile(pl_path) or not os.path.isfile(lic_path):
        raise FileNotFoundError("缺少 LICENSE 或 supply_chain/primary_license.json；"
                                "请先运行 python3 tools/primary_license.py")
    pl = json.loads(Path(pl_path).read_text(encoding="utf-8"))
    lic_bytes = Path(lic_path).read_bytes()
    if hashlib.sha256(lic_bytes).hexdigest() != pl["license_text"]["sha256"]:
        raise ValueError("LICENSE 全文与 primary_license.json 记录的 SHA-256 不符")
    if pl["spdx_expression"] != "AGPL-3.0-only":
        raise ValueError("主项目 SPDX 表达式必须为 AGPL-3.0-only")
    if pl.get("legal_opinion") != "NOT_RENDERED" \
       or pl.get("compatibility_assessment") != "NOT_RENDERED":
        raise ValueError("主项目声明不得写成法律意见或兼容性结论")
    if pl.get("distribution") != "PUBLIC_SOURCE_RELEASE":
        raise ValueError("公开源码发行定位不得被改写")
    if not pl["license_text"]["cross_check_result"]["section_13_matches_gnu_official"]:
        raise ValueError("§13 未与 GNU 官方原文交叉验证通过")
    # 第 25 轮：结论纪律不再依赖人工记忆。声明与原始证据重算不符 → 拒绝打包。
    claim = _claim_gate_module().check_claim_gate()
    if claim["status"] != "PASS":
        raise ValueError(f"验收声明门禁：{claim['mismatches']}")
    # 第 11 轮：分层审计是独立前置步骤（strings/readelf 较重），
    # 制品生成必须校验它存在，绝不静默跳过或伪造。
    audit_path = os.path.join(SC, "native_component_audit.json")
    if not os.path.isfile(audit_path):
        raise FileNotFoundError(
            "缺少 supply_chain/native_component_audit.json；"
            "请先运行 PYTHONPATH=<deps> python3 tools/native_audit.py")
    audit = json.loads(Path(audit_path).read_text(encoding="utf-8"))
    if audit["layers"]["L5_static_linked_full_inventory"]["status"] not in (
            "UNVERIFIED", "PARTIAL_NOT_FULL_REBUILD"):
        raise ValueError("分层审计 L5 静态链接完整清单不得包装成已核验")
    # 第 37 轮：逐项 SPDX 判定是「事实转录 + 文本指纹」，与上面的
    # 「静态链接完整清单」是两个不同层级，必须同时存在且都不越界。
    det_path = os.path.join(SC, "l5_determinations.json")
    if not os.path.isfile(det_path):
        raise FileNotFoundError("缺少 supply_chain/l5_determinations.json；"
                                "请先运行 python3 tools/l5_determinations.py")
    det = json.loads(Path(det_path).read_text(encoding="utf-8"))
    if det.get("legal_opinion") != "NOT_RENDERED":
        raise ValueError("逐项判定不得写成法律意见")
    if det.get("l5_status") != "PARTIAL_DETERMINED_NO_LEGAL_OPINION":
        raise ValueError("L5 逐项判定状态不得被改写")
    if det["layers"]["static_linked_full_inventory"]["status"] != "PARTIAL_NOT_FULL_REBUILD":
        raise ValueError("静态链接完整清单仍须标 PARTIAL_NOT_FULL_REBUILD")
    if det["layers"]["declared_python_packages"]["left_blank"] != ["duckdb"]:
        raise ValueError("duckdb 无本地维护者声明，必须保持留空")
    # 第 37 轮：外部签名接收链路 / L6 受限观测 / 跨机器重放包 / 符号证据
    # 都必须存在，缺任一项即拒绝打包（不写 PASS，只写「证据齐备」）。
    for rel in ("spikes/round37/external_signature_replay.json",
                "spikes/round37/symbol_linkage.json",
                "spikes/round37/cross_machine_manifest.json",
                "supply_chain/l6_observation.json"):
        if not os.path.isfile(os.path.join(ROOT, rel)):
            raise FileNotFoundError(f"第 37 轮证据缺失：{rel}")
    sig = json.loads(Path(os.path.join(ROOT, "spikes/round37",
        "external_signature_replay.json")).read_text(encoding="utf-8"))
    if sig.get("status") != "PASS" or not sig.get("receiver_ready"):
        raise ValueError("外部签名接收链路未实测通过")
    l6 = json.loads(Path(os.path.join(SC, "l6_observation.json")).read_text(
        encoding="utf-8"))
    if l6.get("performance_conclusion") != "SANDBOX_ONLY_OBSERVATION_NOT_GENERALIZABLE" \
       or l6.get("comparative_ranking") != "NOT_PUBLISHED":
        raise ValueError("L6 不得发布外推性能结论或后端排名")
    # 第 19 轮：L5 输入台账是独立前置步骤，制品生成必须校验它存在
    l5_path = os.path.join(SC, "l5_input_inventory.json")
    if not os.path.isfile(l5_path):
        raise FileNotFoundError(
            "缺少 supply_chain/l5_input_inventory.json；"
            "请先运行 python3 tools/build_l5_inputs.py")
    sbom = json.loads(Path(os.path.join(SC, "sbom.json")).read_text(encoding="utf-8"))
    cdx = build_cyclonedx(sbom)
    cdx_lic = cdx["metadata"]["component"].get("licenses")
    if not cdx_lic or cdx_lic[0]["license"]["id"] != pl["spdx_expression"]:
        raise ValueError("CycloneDX 主组件未正确标注主项目 SPDX")
    _dump(os.path.join(SC, "cyclonedx.json"), cdx)
    wh = collect_wheel_hashes(sbom)
    _dump(os.path.join(SC, "wheel_hashes.json"), wh)
    _dump(os.path.join(SC, "native_inventory.json"), native_inventory())
    zip_info = build_release_zip()
    sig = sign_release(zip_info)
    print(json.dumps({
        "cyclonedx_components": len(cdx["components"]),
        "cyclonedx_serial": cdx["serialNumber"],
        "wheel_hashes": wh["coverage"],
        "native_inventory": "written",
        "l0_gate": l0_gate,
        "release_zip": zip_info,
        "signature": sig,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
