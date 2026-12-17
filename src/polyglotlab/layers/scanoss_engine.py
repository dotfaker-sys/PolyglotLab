"""SCANOSS 引擎接线（第 63 轮）：借鉴成熟开源实现，不自研片段匹配。

原则（用户裁定）："做的不好的地方一定要借鉴开源项目；有做完的结果就不要自己做"。
本模块**不含任何匹配算法**——指纹生成与片段匹配全部交给 SCANOSS 官方扫描器
（MIT 许可，`scanoss==1.54.3`）完成，本模块只做三件事：调用、限流/超时兜底、
结果映射到项目台账口径。

G3 实测（本机 2026-12-16）：
  - 官方 CLI 经阿里云镜像可装可用（/tmp 隔离安装，未动主锁）；
  - 匿名公共服务配额耗尽时返回 HTTP 503 `Rate limit exceeded`（retry_after 天数级）
    → 本模块如实记 NOT_QUERIED_RATE_LIMIT，绝不出 PASS；
  - 配置 `SCANOSS_API_KEY`（免费注册）后通过 `--key` 使用。

状态语义：
  NOT_INSTALLED        扫描器未安装（给出安装指引，不假装扫描过）
  NOT_QUERIED_TIMEOUT  超时被收割
  NOT_QUERIED_RATE_LIMIT  服务限流（503/429）
  NOT_QUERIED_NO_OUTPUT    无输出且原因不明
  OK                   完成；matched 且 vendored 无声明证据 → UNDECLARED_MATCH 红旗

边界：SCANOSS KB 未命中 ≠ 自写（记 NO_MATCH_IN_SCANOSS_KB，不冒充 SELF_WRITTEN）。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from .provenance import _collect_declared_roots, _declared_root_for

API_KEY_ENV = "SCANOSS_API_KEY"
INSTALL_HINT = "python3 -m pip install scanoss==1.54.3（MIT；亦可用 --extra provenance-scanoss）"
_RATE_MARKERS = ("rate limit", "429", "503", "too many requests")


def find_scanner() -> str | None:
    for name in ("scanoss-py", "scanoss"):
        p = shutil.which(name)
        if p:
            return p
    return None


def scan(repo: str | Path, *, timeout_s: int = 180) -> dict[str, Any]:
    """调用官方扫描器对 repo 做片段级开源匹配；输出项目口径台账。"""
    root = Path(repo).resolve()
    base: dict[str, Any] = {
        "schema": "polyglotlab-scanoss-ledger/1.0",
        "engine": "scanoss-py (MIT, 官方扫描器，本模块不含匹配算法)",
        "repo": str(root),
        "api_key_configured": bool(os.environ.get(API_KEY_ENV)),
        "limitations": [
            "匹配能力与误差归 SCANOSS 官方实现（winnowing 指纹 + 公共 KB）",
            "KB 未命中 ≠ 自写（记 NO_MATCH_IN_SCANOSS_KB）；命中也只是相似事实，不冒充法律结论",
            "匿名公共服务有限流；生产使用请配置 SCANOSS_API_KEY",
            "扫描会把文件指纹发送到 api.osskb.org（仅指纹，不发源码原文，由官方工具保证）",
        ],
    }
    if not root.is_dir():
        return {**base, "status": "INVALID_INPUT", "verdict": "INCOMPLETE",
                "reason": f"不是目录: {root}"}
    scanner = find_scanner()
    if not scanner:
        return {**base, "status": "NOT_INSTALLED", "verdict": "INCOMPLETE",
                "reason": f"未找到 scanoss-py；安装: {INSTALL_HINT}"}

    fd, out_path = tempfile.mkstemp(prefix="scanoss_", suffix=".json")
    os.close(fd)
    cmd = [scanner, "scan", "--quiet", "--threads", "4",
           "--timeout", str(max(10, min(timeout_s, 120))), "--retry", "1",
           "--output", out_path, str(root)]
    key = os.environ.get(API_KEY_ENV)
    if key:
        cmd += ["--key", key]
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=timeout_s + 5, check=False)
        stderr_tail = (proc.stderr or "")[-800:]
        rc = proc.returncode
    except subprocess.TimeoutExpired as exc:
        stderr_tail = str(exc.stderr or b"")[-800:]
        rc = -9
    wall_ms = round((time.perf_counter() - t0) * 1000.0, 1)

    def _err(status: str, reason: str) -> dict[str, Any]:
        return {**base, "status": status, "verdict": "INCOMPLETE",
                "reason": reason, "wall_ms": wall_ms,
                "stderr_tail": stderr_tail}

    if rc == -9:
        return _err("NOT_QUERIED_TIMEOUT", f"扫描超时（>{timeout_s + 5}s）被收割")
    payload: dict[str, Any] | None = None
    try:
        data = Path(out_path).read_text(encoding="utf-8")
        payload = json.loads(data) if data.strip() else None
    except (OSError, json.JSONDecodeError):
        payload = None
    finally:
        try:
            os.unlink(out_path)
        except OSError:
            pass
    if payload is None:
        low = stderr_tail.lower()
        if any(m in low for m in _RATE_MARKERS):
            return _err("NOT_QUERIED_RATE_LIMIT",
                        "SCANOSS 服务限流（匿名配额耗尽）；配置 SCANOSS_API_KEY 后重试")
        return _err("NOT_QUERIED_NO_OUTPUT",
                    f"扫描器无有效输出（rc={rc}）")

    declared = _collect_declared_roots(root)
    entries: list[dict[str, Any]] = []
    flags: list[dict[str, Any]] = []
    for r in payload.get("results", []) if isinstance(payload, dict) else []:
        rel = str(r.get("file") or "")
        matches = r.get("matches") or []
        if not rel:
            continue
        if not matches:
            entries.append({"path": rel, "verdict": "NO_MATCH_IN_SCANOSS_KB"})
            continue
        m0 = matches[0] if isinstance(matches[0], dict) else {}
        decl = _declared_root_for(rel, declared)
        if decl and not declared[decl].get("has_evidence"):
            decl = None  # 仅目录名命中、无许可/清单证据：不构成声明（第 71 轮）
        verdict = "DECLARED_UPSTREAM" if decl else "UNDECLARED_MATCH"
        e = {"path": rel, "verdict": verdict,
             "match": {"id": m0.get("id"), "matched": m0.get("matched"),
                       "oss_lines": m0.get("oss_lines"),
                       "licenses": m0.get("licenses") or m0.get("license"),
                       "purl": m0.get("purl")},
             "declared_root": decl}
        entries.append(e)
        if verdict == "UNDECLARED_MATCH":
            flags.append(e)
    counts: dict[str, int] = {}
    for e in entries:
        v = str(e["verdict"])
        counts[v] = counts.get(v, 0) + 1
    return {**base, "status": "OK",
            "verdict": "FLAGS_FOUND" if flags else "PASS",
            "wall_ms": wall_ms, "entries": entries, "flags": flags,
            "counts": counts, "stderr_tail": stderr_tail}


def _probe_key_env() -> str | None:  # 供测试断言环境变量名稳定
    return os.environ.get(API_KEY_ENV)

