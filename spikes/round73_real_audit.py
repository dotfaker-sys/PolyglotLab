"""第 73 轮：真实仓库声明审计——vendor 目录逐包核对许可证据（官方快照）。

对象（全部 pin 到 commit）：pip / setuptools / pex 的 vendored 第三方包。
规则（与 provenance 证据模型同源，第 73 轮扩展）：
  许可类文件计为证据（LICENSE/NOTICE/COPYING，含 *.dist-info/licenses/ 嵌套布局）；
  **只有 dist-info 元数据（License 字段）不算**——这正是声明审计要抓的"说了但没附"。
输出：spikes/round73_real_audit_result.json
"""
from __future__ import annotations

import io
import json
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = Path("/home/administrator/projects/.pv_cache")
OUT = ROOT / "spikes" / "round73_real_audit_result.json"

REPOS = {
    "pip": ("pypa", "pip", "4a58567566995695d5b3ca5c7699316cc92a30c0"),
    "setuptools": ("pypa", "setuptools", "049ae8e3083514378aedb352a2017fbc306bd126"),
    "pex": ("pex-tool", "pex", "4fad5b4cc1e904d12fddd8d182ab21820caab600"),
}
VENDOR_NAMES = {"vendor", "vendors", "vendored", "_vendor", "_vendored",
                "third_party", "third-party", "thirdparty", "external"}


def fetch(owner: str, repo: str, commit: str) -> Path:
    dest = CACHE / f"{owner}__{repo}__{commit[:12]}"
    if dest.is_dir():
        roots = [p for p in dest.iterdir() if p.is_dir()]
        if len(roots) == 1:
            return roots[0]
        return dest
    url = f"https://codeload.github.com/{owner}/{repo}/tar.gz/{commit}"
    with urllib.request.urlopen(url, timeout=180) as r:
        data = r.read()
    dest.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        tf.extractall(dest, filter="data")
    roots = [p for p in dest.iterdir() if p.is_dir()]
    assert len(roots) == 1
    return roots[0]


def _licenses_under(path: Path, max_depth: int) -> list[str]:
    hits: list[str] = []
    base = len(path.parts)
    for dirpath, dirnames, filenames in Path(path).walk():
        if len(dirpath.parts) - base >= max_depth:
            dirnames[:] = []
        for n in sorted(filenames):
            if n.lower().startswith(("license", "licence", "copying", "notice")):
                hits.append(str(dirpath.relative_to(path) / n))
                if len(hits) >= 3:
                    return hits
    return hits


def package_evidence(pkg_dir: Path, parent: Path) -> str | None:
    """返回证据相对路径；兼容三种真实布局。"""
    hits = _licenses_under(pkg_dir, max_depth=4)
    if hits:
        return str(pkg_dir.relative_to(parent) / hits[0])
    for sib in sorted(parent.glob(f"{pkg_dir.name}*.dist-info")):
        hits = _licenses_under(sib, max_depth=3)
        if hits:
            return str(sib.relative_to(parent) / hits[0])
    return None


def find_vendor_roots(root: Path) -> list[Path]:
    out = []
    for dirpath, dirnames, _ in root.walk():
        dirnames[:] = [d for d in sorted(dirnames)
                       if d not in {".git", "__pycache__", ".venv"}]
        if dirpath.name in VENDOR_NAMES:
            out.append(dirpath)
    return out


def audit(owner: str, repo: str, commit: str) -> dict:
    root = fetch(owner, repo, commit)
    packages = []
    for vr in find_vendor_roots(root):
        for child in sorted(vr.iterdir()):
            if not child.is_dir():
                continue
            if child.name.endswith((".dist-info", ".egg-info", ".pex-info")) \
                    or child.name.startswith("__"):
                continue
            ev = package_evidence(child, vr)
            rel = f"{vr.relative_to(root).as_posix()}/{child.name}"
            n_vr = sum(1 for seg in vr.relative_to(root).parts if seg in VENDOR_NAMES)
            # 自身 vendor 根已叠了 ≥3 个 vendor 段（如 pex/vendor/_vendored/pip/pip/_vendor）
            # = 嵌套 vendored（继承自被再分发的旧版 pip/setuptools）
            nested = n_vr >= 3
            packages.append({"package": rel, "evidence": ev, "nested": nested})
    missing = [p for p in packages if p["evidence"] is None]
    return {
        "repo": f"{owner}/{repo}",
        "url": f"https://github.com/{owner}/{repo}",
        "snapshot_commit": commit,
        "vendor_roots": [vr.relative_to(root).as_posix()
                         for vr in find_vendor_roots(root)],
        "packages_checked": len(packages),
        "packages_without_license_text": missing,
        "detail": packages,
    }


def main() -> int:
    CACHE.mkdir(parents=True, exist_ok=True)
    audits = [audit(*spec) for _name, spec in REPOS.items()]
    total = sum(a["packages_checked"] for a in audits)
    findings = [(a["repo"], m) for a in audits
                for m in a["packages_without_license_text"]]
    top_missing = [f for f in findings if not f[1].get("nested")]
    nested_missing = [f for f in findings if f[1].get("nested")]
    result = {
        "schema": "polyglotlab-real-audit/1.0",
        "generated_at": "2026-12-17",
        "rule": "许可文本（LICENSE/NOTICE/COPYING，含 dist-info/licenses 嵌套）才算声明证据；"
                "dist-info 元数据字段不算",
        "audits": audits,
        "totals": {"repos": len(audits), "packages_checked": total,
                   "missing_license_text": len(findings),
                   "missing_top_level": len(top_missing),
                   "missing_nested_inherited": len(nested_missing)},
        "findings": [{"repo": r, "package": m["package"], "nested": m["nested"]}
                     for r, m in findings],
        "classification_note": "top-level = 该仓库直接 vendored 的包（其分发责任在仓库本身）；"
                               "nested = 仓库又打包了旧版 pip/setuptools，其中的 vendored 包缺许可证文本"
                               "（沿袭上游旧版本布局，属继承性缺口）",
        "framing": "事实测量（缺许可文本文件），是否构成合规问题以许可证条款与法务判断为准；"
                   "ISC/MIT 类许可证要求随分发附带许可声明",
        "how_to_reproduce": "python spikes/round73_real_audit.py（按各 repo 的 snapshot_commit 拉取）",
    }
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    print(json.dumps({"totals": result["totals"],
                      "findings": result["findings"]}, ensure_ascii=False))
    return 0  # 审计执行成功即 0；发现数量见 totals


if __name__ == "__main__":
    raise SystemExit(main())
