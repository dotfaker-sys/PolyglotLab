"""环境还原度评估（复现线一号部件）。

对任意仓库目录回答一个问题：**它的依赖环境有多接近"可整体还原"**。
只做分析与如实标注，不执行目标仓库代码（执行在沙箱部件中）。

支持（v1，Python 生态，零第三方依赖：tomllib 标准库）：
  requirements*.txt（含 --hash 时记哈希核验面）
  poetry.lock（[[package]] name/version/files[].hash）
  uv.lock（[[package]] name/version/wheels[].hash）
  Pipfile.lock（json default/develop: version/hashes）
  pyproject.toml（project.dependencies，范围声明 → UNPINNED）
  setup.py（仅探测存在，无解析 → UNPINNED）
  environment.yml / conda-lock.yml（探测 → UNSUPPORTED_FORMAT，如实拒绝冒充）

pin_status 枚举：
  FULLY_PINNED_HASHED 全部精确版本且带哈希（最强还原依据）
  PINNED_NO_HASH      全部精确版本但缺哈希
  PARTIALLY_UNPINNED  部分精确、部分范围
  UNPINNED            无精确版本
  NO_DECLARATION      未发现依赖声明
  UNSUPPORTED_FORMAT  发现了非常规格式（conda 等），如实标不支持
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

try:
    import tomllib
except ImportError:  # pragma: no cover - 3.12 环境必有
    tomllib = None  # type: ignore[assignment]

SCHEMA = "polyglotlab-repro-env/1.0"
_HASH = re.compile(r"--hash=sha256:([0-9a-f]{64})")


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()
_REQ = re.compile(
    r"^([A-Za-z0-9][A-Za-z0-9._-]*)(\[[^\]]*\])?\s*(==|>=|<=|~=|!=|>|<)\s*([^\s;]+)")
# 依赖目录不入扫描
_EXCLUDE_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", "dist",
                 "build", ".repro", "runs_workspace", ".mypy_cache", ".pytest_cache",
                 ".ruff_cache", ".hypothesis"}


def _sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _dep(name: str, version: str | None, exact: bool,
         hashes: list[str] | None = None, source: str = "") -> dict[str, Any]:
    return {"name": name, "version": version, "exact": exact,
            "hashes": sorted(hashes or []), "source": source}


def _parse_requirements(path: Path) -> list[dict[str, Any]]:
    deps: list[dict[str, Any]] = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.split(" #", 1)[0].strip()
        if not line or line.startswith(("-", "#")):
            continue
        hashes = _HASH.findall(line)
        m = _REQ.match(line)
        if not m:
            deps.append(_dep(line[:80], None, False, source=path.name))
            continue
        name, _extras, op, ver = m.groups()
        deps.append(_dep(name, ver if op == "==" else None, op == "==",
                         hashes, source=path.name))
    return deps


def _parse_poetry_lock(path: Path) -> list[dict[str, Any]]:
    d = tomllib.loads(path.read_text(encoding="utf-8"))
    deps: list[dict[str, Any]] = []
    for pkg in d.get("package", []):
        hashes = [str(f.get("hash", "")).split(":")[-1]
                  for f in pkg.get("files", []) if isinstance(f, dict) and f.get("hash")]
        deps.append(_dep(str(pkg.get("name")), str(pkg.get("version")), True,
                         [h for h in hashes if len(h) == 64], source=path.name))
    return deps


def _parse_uv_lock(path: Path) -> list[dict[str, Any]]:
    d = tomllib.loads(path.read_text(encoding="utf-8"))
    deps: list[dict[str, Any]] = []
    for pkg in d.get("package", []):
        src = pkg.get("source")
        # editable/virtual 是本项目自身（无 wheel），不参与"哈希核验面"统计
        if isinstance(src, dict) and ("editable" in src or "virtual" in src):
            continue
        hashes = []
        for w in pkg.get("wheels", []) or []:
            h = str(w.get("hash", ""))
            if h.startswith("sha256:"):
                hashes.append(h.split(":", 1)[1])
        ver = pkg.get("version")
        if ver:
            deps.append(_dep(str(pkg.get("name")), str(ver), True, hashes,
                             source=path.name))
    return deps


def _parse_pipfile_lock(path: Path) -> list[dict[str, Any]]:
    d = json.loads(path.read_text(encoding="utf-8"))
    deps: list[dict[str, Any]] = []
    for sec in ("default", "develop"):
        for name, meta in (d.get(sec) or {}).items():
            if not isinstance(meta, dict):
                continue
            ver = str(meta.get("version", "")).lstrip("=") or None
            hashes = [str(h).split(":")[-1] for h in meta.get("hashes", [])
                      if str(h).startswith("sha256:")]
            deps.append(_dep(name, ver, ver is not None, hashes, source=path.name))
    return deps


def _parse_pyproject(path: Path) -> list[dict[str, Any]]:
    d = tomllib.loads(path.read_text(encoding="utf-8"))
    deps: list[dict[str, Any]] = []
    for spec in ((d.get("project") or {}).get("dependencies") or []):
        m = _REQ.match(str(spec).strip())
        if m:
            name, _e, op, ver = m.groups()
            deps.append(_dep(name, ver if op == "==" else None, op == "==",
                             source=path.name))
        else:
            deps.append(_dep(str(spec)[:80], None, False, source=path.name))
    return deps


def _pick_lock(repo: Path) -> tuple[str, Path, str] | None:
    """返回 (format, path, parser_name)；优先级：带哈希的锁优先。"""
    cands: list[tuple[str, Path, str]] = []
    for pat, fmt in (("uv.lock", "uv.lock"), ("poetry.lock", "poetry.lock"),
                     ("Pipfile.lock", "Pipfile.lock")):
        p = repo / pat
        if p.is_file():
            cands.append((fmt, p, "_parse_uv_lock" if fmt == "uv.lock" else
                          ("_parse_poetry_lock" if fmt == "poetry.lock" else
                           "_parse_pipfile_lock")))
    reqs = sorted(repo.glob("requirements*.txt"))
    hashed = [p for p in reqs if _HASH.search(p.read_text(encoding="utf-8", errors="replace"))]
    for p in hashed + [p for p in reqs if p not in hashed]:
        cands.append(("requirements" + ("-hashes" if p in hashed else ""),
                      p, "_parse_requirements"))
    pyproj = repo / "pyproject.toml"
    if pyproj.is_file():
        cands.append(("pyproject", pyproj, "_parse_pyproject"))
    if (repo / "setup.py").is_file():
        cands.append(("setup.py", repo / "setup.py", ""))
    for pat in ("environment.yml", "environment.yaml", "conda-lock.yml"):
        if (repo / pat).is_file():
            cands.append(("conda", repo / pat, ""))
    return cands[0] if cands else None


def _parse_codemeta(repo: Path) -> dict[str, Any] | None:
    p = repo / "codemeta.json"
    if not p.is_file():
        return None
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"status": "UNPARSED", "reason": repr(exc)}
    out = {"status": "PARSED"}
    for key in ("name", "version", "license", "codeRepository"):
        if isinstance(d.get(key), str):
            out[key] = d[key]
    return out


def _parse_citation_cff(repo: Path) -> dict[str, Any] | None:
    p = repo / "CITATION.cff"
    if not p.is_file():
        return None
    try:
        import yaml  # 锁内组件（PyYAML）；缺失则如实降级
        d = yaml.safe_load(p.read_text(encoding="utf-8"))
    except ImportError:
        return {"status": "UNPARSED_NO_PYYAML"}
    except (OSError, ValueError) as exc:
        return {"status": "UNPARSED", "reason": repr(exc)}
    if not isinstance(d, dict):
        return {"status": "UNPARSED"}
    out = {"status": "PARSED"}
    for key in ("title", "version", "doi", "date-released"):
        v = d.get(key)
        if isinstance(v, (str, int, float)):
            out[key] = str(v)
    return out


def _declared_names(repo: Path) -> list[str]:
    p = repo / "pyproject.toml"
    if not p.is_file():
        return []
    try:
        d = tomllib.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    names: list[str] = []
    for spec in ((d.get("project") or {}).get("dependencies") or []):
        m = _REQ.match(str(spec).strip())
        if m:
            names.append(_norm(m.group(1)))
    return names


def _lock_coverage(repo: Path, deps: list[dict[str, Any]]) -> dict[str, Any] | None:
    """pyproject 声明的依赖是否都被锁文件覆盖（名称级；版本一致性另判）。"""
    declared = _declared_names(repo)
    if not declared or not deps:
        return None
    locked = {_norm(str(d["name"])) for d in deps}
    missing = [n for n in declared if n not in locked]
    return {"declared": len(declared), "covered": len(declared) - len(missing),
            "missing": missing,
            "status": "PASS" if not missing else "INCOMPLETE_LOCK"}


def analyze(repo: str | Path) -> dict[str, Any]:
    """评估仓库的环境还原度；输出确定性 manifest。"""
    root = Path(repo).resolve()
    if not root.is_dir():
        raise ValueError(f"不是目录: {root}")
    picked = _pick_lock(root)
    limitations = [
        "v1 只分析 Python 生态依赖声明，不自动安装、不执行目标仓库代码（执行在沙箱部件）",
        "范围声明（>=、~= 等）按 UNPINNED 计——它不提供可还原的确定版本",
        "哈希核验面只反映锁定文件中声明的 --hash；下载来源的真实性另行核验",
    ]
    if picked is None:
        return {"schema": SCHEMA, "repo": str(root), "lock": None, "deps": None,
                "pin_status": "NO_DECLARATION", "limitations": limitations}
    fmt, path, parser = picked
    if fmt == "conda":
        return {"schema": SCHEMA, "repo": str(root),
                "lock": {"format": "conda", "file": path.name,
                         "sha256": _sha256_file(path)},
                "deps": None, "pin_status": "UNSUPPORTED_FORMAT",
                "limitations": limitations + ["conda 生态不在 v1 支持面内，如实标不支持"]}
    deps = globals()[parser](path) if parser else []
    metadata = {"codemeta": _parse_codemeta(root),
                "citation_cff": _parse_citation_cff(root)}
    coverage = _lock_coverage(root, deps)
    exact = [d for d in deps if d["exact"]]
    hashed = [d for d in deps if d["exact"] and d["hashes"]]
    if not deps:
        status = "UNPINNED"
    elif len(exact) == len(deps) and len(hashed) == len(deps):
        status = "FULLY_PINNED_HASHED"
    elif len(exact) == len(deps):
        status = "PINNED_NO_HASH"
    elif exact:
        status = "PARTIALLY_UNPINNED"
    else:
        status = "UNPINNED"
    return {
        "schema": SCHEMA, "repo": str(root),
        "lock": {"format": fmt, "file": path.name, "sha256": _sha256_file(path)},
        "deps": {"total": len(deps), "pinned_exact": len(exact),
                 "hashed": len(hashed), "unpinned": len(deps) - len(exact),
                 "packages": sorted(deps, key=lambda d: d["name"].lower())},
        "pin_status": status,
        "metadata": metadata,
        "lock_declared_coverage": coverage,
        "limitations": limitations,
    }
