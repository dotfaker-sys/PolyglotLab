"""代码来源台账（第 60 轮）：每个文件要么自己写、要么声明来源，否则是红旗。

与被测对象无关的确定性审计：给定任意仓库目录，逐文件计算 git blob SHA-1，
向 Software Heritage 公共档案库查询「该内容是否已知于公开语料」，再据仓库
自身的声明证据（third_party/ 等 vendored 目录 + LICENSE/NOTICE/SHA256SUMS）
判定四级来源状态。

口径（以 2026-12-16 实测的 SWH Web API 为准）：
  - 公开端点 GET /api/1/content/sha1_git:{hash}/：200 = 档案库已知该内容
    （返回 swhid/length/checksums/license_url），404 = 未知。
    「内容→origin 仓库列表」与 provenance/whereis 需要认证，本版不依赖；
    origin URL 只作为已知匹配时的追加字段（未来接入 token 后启用）。
  - 匿名限流 120 次/小时（认证 1200）；X-RateLimit-* 头如实记入台账，
    配额耗尽后一律记 NOT_QUERIED，绝不当成「无匹配」。

纪律（沿用平台既有口径）：
  - 判定只来自确定性事实：字节哈希与档案库应答。不做相似度猜测、不调 LLM。
  - 查询失败不等于安全：网络不可用/限流一律记 NOT_QUERIED_*，verdict 只能
    是 INCOMPLETE，绝不把「没查成」写成 PASS。
  - DECLARED_UPSTREAM 只表示「该文件所在 vendored 目录带有许可/清单证据」，
    不构成 L5 逐项 SPDX 或法律意见。
  - 工作区字节口径：按磁盘原始字节计算 blob SHA-1；行尾/编码差异可能漏配
    （例如 Windows CRLF 检出），如实记录在 limitations。
  - 语料是移动靶：查询窗口（时间/端点/限流）写进台账，离线重放按台账里的
    git_blob_sha1 键回放，不重新联网。

客户端可注入（与 verifier 的 certificate_runner 同款模式）：测试用假客户端，
默认 SwhClient 走 urllib 标准库，零第三方依赖。
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCHEMA = "polyglotlab-provenance-ledger/1.0"
ENGINE = "provenance-scan/0.1.0"

SWH_BASE_URL = "https://archive.softwareheritage.org/api/1"
SWH_TOKEN_ENV = "POLYGLOTLAB_SWH_TOKEN"

# 文件级状态（判定粒度 = 整个文件；v1 不做片段级匹配）
ST_SELF_WRITTEN = "SELF_WRITTEN"
ST_DECLARED_UPSTREAM = "DECLARED_UPSTREAM"
ST_UNDECLARED_MATCH = "UNDECLARED_MATCH"
ST_VENDORED_UNMATCHED = "VENDORED_MODIFIED_OR_UNMATCHED"
ST_EXCLUDED = "EXCLUDED_BOILERPLATE"
ST_SKIPPED_BINARY = "SKIPPED_BINARY"
ST_SKIPPED_SMALL = "SKIPPED_SMALL"
ST_SKIPPED_LARGE = "SKIPPED_LARGE"
ST_NOT_QUERIED = "NOT_QUERIED_NETWORK"
ST_REPLAY_MISS = "REPLAY_MISS"

ALL_STATUSES = (
    ST_SELF_WRITTEN, ST_DECLARED_UPSTREAM, ST_UNDECLARED_MATCH,
    ST_VENDORED_UNMATCHED, ST_EXCLUDED, ST_SKIPPED_BINARY, ST_SKIPPED_SMALL,
    ST_SKIPPED_LARGE, ST_NOT_QUERIED, ST_REPLAY_MISS,
)

VERDICT_PASS = "PASS"
VERDICT_FLAGS = "FLAGS_FOUND"
VERDICT_INCOMPLETE = "INCOMPLETE"

PRUNE_DIRS = frozenset({
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", "runs_workspace", "dist", "build",
    ".hypothesis", "site-packages",
})

VENDOR_DIR_NAMES = frozenset({"third_party", "third-party", "vendor", "vendors",
                              "vendored", "_vendor", "_vendored", "external",
                              "thirdparty"})

# 许可证/清单类文件天然与公开仓库逐字相同，不构成来源红旗，整文件排除。
EXCLUDE_BASENAMES = frozenset({".gitignore", ".gitattributes", ".editorconfig", ".mailmap"})
EXCLUDE_PREFIXES = ("license", "licence", "copying", "notice", "copyright", "authors",
                    "sha256sums", "sha512sums", "checksums")
EXCLUDE_SUFFIXES = ("-lock.json", ".lock", ".sha256", ".sha256sums", ".sums")

DECLARATION_FILE_PREFIXES = ("license", "licence", "copying", "notice", "readme", "sha256sums")

MIN_FILE_BYTES = 32          # 更小的文件全是通用样板，查了也只有噪音
MAX_FILE_BYTES = 2 * 1024 * 1024
DEFAULT_MAX_FILES = 1500
MAX_CONSECUTIVE_NETWORK_ERRORS = 3


class ProvenanceQueryError(RuntimeError):
    """查询失败（网络/限流/协议）：必须记 NOT_QUERIED，不得当成「无匹配」。"""


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def git_blob_sha1(data: bytes) -> str:
    """git 对象哈希：sha1("blob " + 十进制长度 + "\x00" + 内容)。"""
    header = b"blob " + str(len(data)).encode("ascii") + b"\x00"
    return hashlib.sha1(header + data).hexdigest()


def normalized_sha256(data: bytes) -> str | None:
    """归一化指纹：去掉全部空白后的 SHA-256；非 UTF-8 返回 None。

    v1 只记录、不用于判定（近匹配语料接入后再启用）；行尾/缩进差异不影响它。
    """
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return hashlib.sha256("".join(text.split()).encode("utf-8")).hexdigest()


class SwhClient:
    """Software Heritage 内容已知性查询（urllib，零第三方依赖）。

    对一个 git blob SHA-1 返回内容元数据 dict（档案库已知）或 None（未知=404）；
    429/401/5xx/网络超时一律抛 ProvenanceQueryError，绝不返回 None 冒充「无匹配」。
    认证 token 从环境变量读取（可选），随匿名 120 次/小时限流一并记入台账。
    """

    def __init__(self, base_url: str = SWH_BASE_URL, *, timeout_seconds: float = 20.0,
                 delay_seconds: float = 1.0, token: str | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.delay_seconds = delay_seconds
        self.token = token if token is not None else os.environ.get(SWH_TOKEN_ENV) or None
        self._last_request = 0.0
        self.requests_made = 0
        self.rate_limit_remaining: int | None = None
        self.rate_limit_limit: int | None = None

    def lookup(self, blob_sha1: str) -> dict[str, Any] | None:
        if self.rate_limit_remaining is not None and self.rate_limit_remaining <= 0:
            raise ProvenanceQueryError("RATE_LIMIT_EXHAUSTED: X-RateLimit-Remaining<=0")
        self._throttle()
        url = f"{self.base_url}/content/sha1_git:{blob_sha1}/"
        req = urllib.request.Request(url, headers=self._headers())
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
                self._record_rate_limit(resp.headers)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None  # 档案库未知该内容——这是有效应答，不是查询失败
            self._record_rate_limit(getattr(exc, "headers", None))
            raise ProvenanceQueryError(f"HTTP_{exc.code}: {url}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ProvenanceQueryError(f"NETWORK: {type(exc).__name__}: {url}") from exc
        except json.JSONDecodeError as exc:
            raise ProvenanceQueryError(f"INVALID_JSON: {url}") from exc
        finally:
            self.requests_made += 1
        if not isinstance(payload, dict):
            raise ProvenanceQueryError(f"UNEXPECTED_PAYLOAD: {type(payload).__name__}")
        return {
            "swhid": payload.get("swhid"),
            "length": payload.get("length"),
            "checksums": payload.get("checksums") or {},
            "license_url": payload.get("license_url"),
        }

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json", "User-Agent": f"polyglotlab-{ENGINE}"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _record_rate_limit(self, headers: Any) -> None:
        if headers is None:
            return
        try:
            remaining = headers.get("X-RateLimit-Remaining")
            limit = headers.get("X-RateLimit-Limit")
        except AttributeError:
            return
        if remaining is not None:
            self.rate_limit_remaining = int(remaining)
        if limit is not None:
            self.rate_limit_limit = int(limit)

    def _throttle(self) -> None:
        if self.delay_seconds > 0 and self._last_request:
            wait = self.delay_seconds - (time.monotonic() - self._last_request)
            if wait > 0:
                time.sleep(wait)
        self._last_request = time.monotonic()


def _is_excluded_name(name: str) -> str | None:
    lower = name.lower()
    if lower in EXCLUDE_BASENAMES:
        return "COMMON_CONFIG"
    if lower.startswith(EXCLUDE_PREFIXES):
        return "LICENSE_OR_MANIFEST_TEXT"
    if lower.endswith(EXCLUDE_SUFFIXES):
        return "DECLARATION_OR_MANIFEST_FILE"
    return None


def _looks_binary(data: bytes) -> bool:
    return b"\x00" in data[:8192]


def _walk_files(root: Path) -> list[Path]:
    """确定性顺序遍历（剪枝目录 + 排序），保证台账可重放。"""
    files: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in PRUNE_DIRS)
        for name in sorted(filenames):
            files.append(Path(dirpath) / name)
    return files


def _license_evidence_in_subtree(root: Path, max_depth: int = 4,
                                 max_entries: int = 500) -> list[str]:
    """在 vendored 根的子树叶子里找许可证据（第 73 轮）。

    真实世界三种布局都要认：
      pip:        _vendor/<pkg>/LICENSE
      setuptools: _vendor/<pkg>-<ver>.dist-info/LICENSE（与包目录平级）
      pex:        _vendored/<pkg>/<pkg>-<ver>.dist-info/licenses/LICENSE（嵌套）
    只认许可/清单类文件名；**光有 dist-info 元数据不算**（ansicolors 案例教训）。
    """
    hits: list[str] = []
    base_depth = len(root.parts)
    seen = 0
    for dirpath, dirnames, filenames in os.walk(root):
        rel_depth = len(Path(dirpath).parts) - base_depth
        if rel_depth >= max_depth:
            dirnames[:] = []
        for n in sorted(filenames):
            seen += 1
            low = n.lower()
            if low.startswith(("license", "licence", "copying", "notice")):
                hits.append(os.path.relpath(os.path.join(dirpath, n), root))
                if len(hits) >= 3:
                    return hits
        if seen > max_entries:
            break
    return hits


def _collect_declared_roots(root: Path) -> dict[str, dict[str, Any]]:
    """识别 vendored 声明根：路径分段命中第三方目录名，且目录内有许可/清单证据。"""
    declared: dict[str, dict[str, Any]] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in PRUNE_DIRS)
        rel = Path(dirpath).relative_to(root)
        parts = set(rel.parts)
        if not parts & VENDOR_DIR_NAMES:
            continue
        evidence = sorted(
            n for n in filenames
            if n.lower().startswith(DECLARATION_FILE_PREFIXES)
            or n.lower().endswith((".sha256", ".sha256sums", ".sums"))
        )
        if not evidence:
            evidence = _license_evidence_in_subtree(Path(dirpath))
        key = rel.as_posix() if rel.parts else "."
        declared[key] = {"evidence_files": evidence,
                         "has_evidence": bool(evidence)}
    return declared


def _declared_root_for(rel_path: str, declared: dict[str, dict[str, Any]]) -> str | None:
    """返回路径分段命中的最深 vendored 目录（**不**过滤证据）。

    provenance.scan 依赖此语义来区分"声明目录但缺证据"（专门提示）；
    需要"有证据才算声明"的调用方（相似度/SCANOSS）用 _declared_root_with_evidence。
    """
    parts = Path(rel_path).parts
    best: str | None = None
    for idx in range(1, len(parts)):
        candidate = Path(*parts[:idx]).as_posix()
        if candidate in declared:
            best = candidate
    return best


def _declared_root_with_evidence(rel_path: str,
                                 declared: dict[str, dict[str, Any]]) -> str | None:
    """返回**有许可/清单证据**的最深声明根（第 72 轮）。

    常见布局 third_party/LICENSE + third_party/pkg/（子目录无自有许可）时，
    只在有证据的候选里取最深，避免子目录把父级声明遮掉。
    """
    parts = Path(rel_path).parts
    best: str | None = None
    for idx in range(1, len(parts)):
        candidate = Path(*parts[:idx]).as_posix()
        if candidate in declared and declared[candidate].get("has_evidence"):
            best = candidate
    return best


def scan(
    root: str | Path,
    *,
    client: Any | None = None,
    offline_ledger: str | Path | None = None,
    max_files: int = DEFAULT_MAX_FILES,
) -> dict[str, Any]:
    """审计一个仓库目录，返回来源台账（纯数据，可直接 json.dump）。

    - offline_ledger：回放到期台账，不联网；本地文件按 git_blob_sha1 键查表。
    - client：注入查询客户端；None 且未给 offline_ledger 时使用 SwhClient 默认实例。
    """
    root_path = Path(root).resolve()
    if not root_path.is_dir():
        raise ValueError(f"不是目录: {root_path}")

    replay: dict[str, dict[str, Any]] | None = None
    if offline_ledger is not None:
        replay = _load_replay_index(Path(offline_ledger))
        client = None
    elif client is None:
        client = SwhClient()

    declared = _collect_declared_roots(root_path)
    files = _walk_files(root_path)

    entries: list[dict[str, Any]] = []
    consecutive_errors = 0
    truncated = len(files) > max_files
    aborted = False
    limit = min(len(files), max_files)
    for index in range(limit):
        entry = _scan_one(files[index], root_path, declared, client, replay)
        entries.append(entry)
        if entry["status"] == ST_NOT_QUERIED:
            consecutive_errors += 1
            if consecutive_errors >= MAX_CONSECUTIVE_NETWORK_ERRORS and index + 1 < limit:
                # 网络连续性失败：剩余文件如实记未查询，绝不「静默略过」
                for rest in files[index + 1:limit]:
                    entries.append(_unevaluated(rest, root_path,
                                                "SCAN_ABORTED_AFTER_NETWORK_ERRORS"))
                aborted = True
                break
        else:
            consecutive_errors = 0

    summary = {status: 0 for status in ALL_STATUSES}
    for entry in entries:
        summary[entry["status"]] = summary.get(entry["status"], 0) + 1

    flags = [e["path"] for e in entries if e["status"] == ST_UNDECLARED_MATCH]
    not_queried = summary.get(ST_NOT_QUERIED, 0)
    replay_miss = summary.get(ST_REPLAY_MISS, 0)

    compared = (summary[ST_SELF_WRITTEN] + summary[ST_DECLARED_UPSTREAM]
                + summary[ST_UNDECLARED_MATCH] + summary[ST_VENDORED_UNMATCHED]
                + summary[ST_REPLAY_MISS])
    if flags:
        verdict = VERDICT_FLAGS
    elif compared == 0:
        # 没有任何文件真正进入比对（空目录、全排除、全跳过）：不能写成 PASS。
        # total_files 只能说明「看见了几个文件」，不等于「审计过几个文件」。
        verdict = VERDICT_INCOMPLETE
    elif replay is not None:
        verdict = VERDICT_PASS if replay_miss == 0 else VERDICT_INCOMPLETE
    elif not_queried > 0 or truncated:
        verdict = VERDICT_INCOMPLETE
    else:
        verdict = VERDICT_PASS

    if replay is None:
        corpus: dict[str, Any] = {
            "engine": "software-heritage-content-api-v1",
            "endpoint": f"{SWH_BASE_URL}/content/sha1_git:{{hash}}/",
            "queried_at": _utc_now(),
            "rate_limit_limit": getattr(client, "rate_limit_limit", None),
            "rate_limit_remaining": getattr(client, "rate_limit_remaining", None),
            "auth": "bearer" if getattr(client, "token", None) else "anonymous",
        }
    else:
        corpus = {"engine": "software-heritage-content-api-v1",
                  "replayed_from": str(Path(str(offline_ledger)).resolve())}

    ledger = {
        "schema": SCHEMA,
        "engine": ENGINE,
        "scanned_at": _utc_now(),
        "root": str(root_path),
        "mode": "OFFLINE_REPLAY" if replay is not None else "LIVE",
        "corpus": corpus,
        "verdict": verdict,
        "declared_roots": declared,
        "summary": {**summary,
                    "total_files": len(entries),
                    "truncated_by_max_files": truncated,
                    "aborted_after_network_errors": aborted,
                    "max_files": max_files},
        "flags": flags,
        "limitations": [
            ("v1 只做整文件级精确匹配（git blob SHA-1 → SWH 内容已知性），"
             "不做片段级/近匹配；改写、混编、缩进重构检测不在本版范围"),
            ("200=档案库已知该内容（存在某公开仓库含相同字节），但不列出 origin 仓库"
             "（该能力需认证接口）；404 只代表未收录于档案库，不等于网络不存在"),
            "工作区字节口径：行尾/编码差异可能与仓库原始 blob 不同而漏配",
            ("DECLARED_UPSTREAM 只表示 vendored 目录带许可/清单证据，"
             "不构成法律意见或逐项 SPDX 结论"),
            ("许可名需跟随 license_url 逐条请求，档案库对多数内容无许可判定"
             "（实测 AGPL 全文亦 404），且翻倍消耗限流配额；本版只存指针不跟随"),
            ("匿名限流 120 次/小时（认证 1200）；配额耗尽后续文件如实记 NOT_QUERIED，"
             "ledger 可能 INCOMPLETE"),
            "语料是移动靶：结论绑定查询窗口（corpus.queried_at / replayed_from）",
        ],
        "entries": entries,
    }
    return ledger


def _unevaluated(path: Path, root: Path, reason: str) -> dict[str, Any]:
    rel = path.relative_to(root).as_posix()
    return {"path": rel, "size_bytes": path.stat().st_size, "status": ST_NOT_QUERIED,
            "sha256": None, "git_blob_sha1": None, "normalized_sha256": None,
            "evidence": None, "note": reason}


def _scan_one(path: Path, root: Path, declared: dict[str, dict[str, Any]],
              client: Any | None, replay: dict[str, dict[str, Any]] | None) -> dict[str, Any]:
    rel = path.relative_to(root).as_posix()
    try:
        size = path.stat().st_size
    except OSError as exc:
        return {"path": rel, "size_bytes": None, "status": ST_NOT_QUERIED,
                "sha256": None, "git_blob_sha1": None, "normalized_sha256": None,
                "evidence": None, "note": f"STAT_FAILED: {type(exc).__name__}"}

    base: dict[str, Any] = {"path": rel, "size_bytes": size, "sha256": None,
                            "git_blob_sha1": None, "normalized_sha256": None,
                            "evidence": None, "note": ""}

    excluded = _is_excluded_name(path.name)
    if excluded:
        base["status"] = ST_EXCLUDED
        base["note"] = excluded
        return base
    if size < MIN_FILE_BYTES:
        base["status"] = ST_SKIPPED_SMALL
        base["note"] = f"size {size} < {MIN_FILE_BYTES}"
        return base
    if size > MAX_FILE_BYTES:
        base["status"] = ST_SKIPPED_LARGE
        base["note"] = f"size {size} > {MAX_FILE_BYTES}"
        return base
    try:
        data = path.read_bytes()
    except OSError as exc:
        base["status"] = ST_NOT_QUERIED
        base["note"] = f"READ_FAILED: {type(exc).__name__}"
        return base
    if _looks_binary(data):
        base["status"] = ST_SKIPPED_BINARY
        base["note"] = "contains NUL byte in first 8KiB"
        return base

    blob = git_blob_sha1(data)
    base["sha256"] = hashlib.sha256(data).hexdigest()
    base["git_blob_sha1"] = blob
    base["normalized_sha256"] = normalized_sha256(data)

    vendor_root = _declared_root_for(rel, declared)
    vendor_info = declared.get(vendor_root or "") or None

    if replay is not None:
        prior = replay.get(blob)
        if prior is None:
            base["status"] = ST_REPLAY_MISS
            base["note"] = "blob SHA-1 不在重放台账中（对端仓库或文件已变化）"
            return base
        base["status"] = prior["status"]
        base["evidence"] = prior.get("evidence")
        base["note"] = "OFFLINE_REPLAY"
        return base

    if client is None:
        # 不是断言：python -O 会剥离 assert，把「无客户端」变成静默误判
        raise RuntimeError("scan 内部错误：既无离线台账也无查询客户端")
    try:
        info = client.lookup(blob)
    except ProvenanceQueryError as exc:
        base["status"] = ST_NOT_QUERIED
        base["note"] = str(exc)
        return base

    if info is None:
        base["status"] = ST_VENDORED_UNMATCHED if vendor_root else ST_SELF_WRITTEN
        if vendor_root:
            base["note"] = "vendored 目录内但档案库未知该内容（可能被本地修改）"
        return base

    base["evidence"] = {"swhid": info.get("swhid"),
                        "length": info.get("length"),
                        "license_url": info.get("license_url")}
    if vendor_root and vendor_info and vendor_info["has_evidence"]:
        base["status"] = ST_DECLARED_UPSTREAM
        base["evidence"]["declared_root"] = vendor_root
        base["evidence"]["declared_evidence"] = vendor_info["evidence_files"]
        base["note"] = "档案库已知该内容 + vendored 目录带声明证据"
    else:
        base["status"] = ST_UNDECLARED_MATCH
        base["note"] = ("档案库已知该内容，但不在带证据的 vendored 目录内"
                        if vendor_root is None else
                        "vendored 目录存在但缺少许可/清单声明证据")
    return base


def _load_replay_index(path: Path) -> dict[str, dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    entries = data.get("entries")
    if not isinstance(entries, list):
        raise TypeError("重放台账缺少 entries 列表")
    index: dict[str, dict[str, Any]] = {}
    for entry in entries:
        blob = entry.get("git_blob_sha1")
        if isinstance(blob, str) and blob:
            index[blob] = entry
    return index


def write_ledger(ledger: dict[str, Any], path: str | Path) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(ledger, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                   encoding="utf-8")
    return out


def summary_text(ledger: dict[str, Any]) -> str:
    """人话摘要（CLI/MCP 共用）：不隐藏未查询与截断。"""
    s = ledger["summary"]
    parts = [f"verdict={ledger['verdict']}",
             f"mode={ledger['mode']}",
             f"files={s.get('total_files', 0)}",
             f"self={s.get(ST_SELF_WRITTEN, 0)}",
             f"declared={s.get(ST_DECLARED_UPSTREAM, 0)}",
             f"flags={s.get(ST_UNDECLARED_MATCH, 0)}"]
    if s.get(ST_NOT_QUERIED, 0):
        parts.append(f"not_queried={s[ST_NOT_QUERIED]}")
    if s.get(ST_REPLAY_MISS, 0):
        parts.append(f"replay_miss={s[ST_REPLAY_MISS]}")
    if s.get("truncated_by_max_files"):
        parts.append("TRUNCATED")
    text = " ".join(parts)
    if ledger["flags"]:
        text += "\n红旗文件:\n" + "\n".join(f"  - {p}" for p in ledger["flags"][:20])
    return text
