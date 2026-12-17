"""片段相似度判定（来源线 v2，第 62 轮）：抓"改过的开源代码"。

整文件精确匹配（provenance.scan）只能抓逐字节拷贝；本模块补上**改过的**那一类：
把目标仓库的源文件与本地开源语料（`--corpus` 指向的源码目录树）逐文件比较
**规范化行序列相似度**（stdlib difflib.SequenceMatcher，确定性、零依赖）：

  规范化：去首尾空白、丢空行、丢整行注释（# / // / --）与 shebang、压缩行内空白
  相似度：SequenceMatcher(None, 目标行序列, 语料行序列).ratio()  —— 即"70%/80%"口径
  判定：相似度 ≥ 阈值（默认 0.8，可配 0.7）且无声明证据 → UNDECLARED_SIMILAR 红旗

纪律：
- 判定是**相似的事实**（台账写死阈值、语料范围、逐条数值），不冒充法律结论；
- 阈值、语料都是可复算输入——换语料/换阈值必须重出台账，旧台账注明来源；
- 噪声抑制：规范化非空行 < min_lines（默认 15）跳过；只与行数 0.5x–2x 的
  语料文件比较；许可/README 等 boilerplate 文件名跳过；语料范围有上限并如实记；
- 与精确匹配互补：精确命中优先（字节级事实），本层兜底"改过"的情形。
"""
from __future__ import annotations

import difflib
import hashlib
import re
from pathlib import Path
from typing import Any

from .provenance import (
    _collect_declared_roots,
    _declared_root_for,
    _looks_binary,
    _walk_files,
)

SCHEMA = "polyglotlab-similarity-ledger/1.0"
DEFAULT_THRESHOLD = 0.8
DEFAULT_MIN_LINES = 15
_MAX_FILE_BYTES = 1024 * 1024
_BOILERPLATE_PREFIXES = ("license", "copying", "notice", "readme", "changelog",
                         "authors", "contributing", ".git")
_WS = re.compile(r"\s+")
_COMMENT_START = ("#", "//", "--")


def normalize_lines(text: str) -> list[str]:
    out: list[str] = []
    for raw in text.splitlines():
        s = raw.strip()
        if not s or s.startswith("#!") or s.startswith(_COMMENT_START):
            continue
        out.append(_WS.sub(" ", s))
    return out


def _boilerplate(name: str) -> bool:
    return name.lower().startswith(_BOILERPLATE_PREFIXES)


def _read_lines(p: Path) -> list[str] | None:
    try:
        if p.stat().st_size > _MAX_FILE_BYTES:
            return None
        data = p.read_bytes()
    except OSError:
        return None
    if _looks_binary(data):
        return None
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return normalize_lines(text)


def load_corpus(corpus_dirs: list[str], *, max_files: int = 5000) -> tuple[list[dict[str, Any]], list[str]]:
    """装载本地语料；返回 (文件列表, 生效目录)。确定性排序 + 去重。"""
    files: list[dict[str, Any]] = []
    seen: set[str] = set()
    effective: list[str] = []
    for d in corpus_dirs:
        root = Path(d).resolve()
        if not root.is_dir():
            continue
        effective.append(str(root))
        for p in _walk_files(root):
            if p.name.lower().startswith(_BOILERPLATE_PREFIXES):
                continue
            rel = p.relative_to(root).as_posix()
            lines = _read_lines(p)
            if lines is None or len(lines) < DEFAULT_MIN_LINES:
                continue
            sha = hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()
            if sha in seen:
                continue
            seen.add(sha)
            files.append({"root": str(root), "rel": rel, "lines": lines, "sha": sha})
            if len(files) >= max_files:
                return files, effective
    return files, effective


def _index_corpus(files: list[dict[str, Any]]) -> dict[int, list[int]]:
    """行哈希倒排索引（内部加速用；哈希仅进程内有效，不写入台账）。"""
    idx: dict[int, list[int]] = {}
    for i, f in enumerate(files):
        for ln in set(f["lines"]):
            idx.setdefault(hash(ln), []).append(i)
    return idx


def _best_match(target_lines: list[str], files: list[dict[str, Any]],
                index: dict[int, list[int]], threshold: float) -> tuple[float, dict[str, Any] | None]:
    hits: dict[int, int] = {}
    for ln in set(target_lines):
        for i in index.get(hash(ln), ()):
            hits[i] = hits.get(i, 0) + 1
    best_ratio = 0.0
    best: dict[str, Any] | None = None
    n = len(target_lines)
    for i, hit in hits.items():
        c = files[i]
        if not (0.5 * len(c["lines"]) <= n <= 2.0 * len(c["lines"]) + 1):
            continue
        if hit / len(set(target_lines)) < max(0.3, threshold - 0.4):
            continue
        ratio = difflib.SequenceMatcher(None, target_lines, c["lines"],
                                        autojunk=False).ratio()
        if ratio > best_ratio:
            best_ratio, best = ratio, c
    return best_ratio, best


def scan_similarity(repo: str | Path, corpus_dirs: list[str], *,
                    threshold: float = DEFAULT_THRESHOLD,
                    min_lines: int = DEFAULT_MIN_LINES,
                    max_files: int = 400) -> dict[str, Any]:
    """对 repo 逐文件做相似度判定；输出确定性台账。"""
    root = Path(repo).resolve()
    if not root.is_dir():
        raise ValueError(f"不是目录: {root}")
    corpus, effective = load_corpus(corpus_dirs)
    index = _index_corpus(corpus)
    declared = _collect_declared_roots(root)

    entries: list[dict[str, Any]] = []
    flags: list[dict[str, Any]] = []
    truncated = False
    scanned = 0
    for p in _walk_files(root):
        rel = p.relative_to(root).as_posix()
        if p.name.lower().startswith(_BOILERPLATE_PREFIXES):
            continue
        lines = _read_lines(p)
        if lines is None or len(lines) < min_lines:
            continue
        scanned += 1
        if scanned > max_files:
            truncated = True
            break
        if not corpus:
            break
        ratio, best = _best_match(lines, corpus, index, threshold)
        if best is None or ratio < 0.5:
            continue
        decl = _declared_root_for(rel, declared)
        if decl and not declared[decl].get("has_evidence"):
            decl = None  # 仅目录名命中、无许可/清单证据：不构成声明（第 71 轮）
        if ratio >= threshold:
            verdict = "DECLARED_UPSTREAM" if decl else "UNDECLARED_SIMILAR"
        else:
            verdict = "BELOW_THRESHOLD"
        e = {"path": rel, "verdict": verdict,
             "similarity": round(ratio, 4),
             "corpus": f'{best["root"]}::{best["rel"]}',
             "declared_root": decl}
        entries.append(e)
        if verdict == "UNDECLARED_SIMILAR":
            flags.append(e)
    counts: dict[str, int] = {}
    for e in entries:
        v = str(e["verdict"])
        counts[v] = counts.get(v, 0) + 1
    if flags:
        verdict = "FLAGS_FOUND"
    elif truncated or not corpus:
        verdict = "INCOMPLETE"
    else:
        verdict = "PASS"
    return {
        "schema": SCHEMA,
        "mode": "similarity-local-corpus",
        "repo": str(root),
        "threshold": threshold,
        "min_lines": min_lines,
        "corpus": {"dirs": effective, "files": len(corpus),
                   "note": "本地语料是显式输入；覆盖率以 corpus.files 为限"},
        "files_compared": scanned,
        "truncated_at": max_files if truncated else None,
        "entries": entries,
        "flags": flags,
        "counts": counts,
        "verdict": verdict,
        "limitations": [
            "判定是规范化行序列相似度（difflib ratio）的事实，不冒充法律结论；阈值可配且写入台账",
            "只与给定本地语料比较：语料没收录的开源项目不可见（覆盖=corpus.files）",
            "规范化会丢弃整行注释与空白差异——这些不算证据；行内改动按序列相似度折算",
            "许可证/README 等 boilerplate 文件名跳过；过小文件（<min_lines）不判",
        ],
    }
