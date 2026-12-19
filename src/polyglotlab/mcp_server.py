"""MCP server（第 59 轮）：把证据链求解台暴露给 AI 助手直接调用。

设计立场：MCP 场景下**外层 agent 本身就是那个"AI 翻译层"**——它把用户的自然语言
组织成结构化 arguments，本服务只提供确定性的执行与证据工具：

  doctor           环境指纹 + 7 后端健康检查
  validate_problem 问题 JSON 契约校验（两族 schema/图规则）
  compare          全后端求解 + 多路径差分 + 独立验证（SAT 逐边 V1 / UNSAT DRAT V4）
  verify_bundle    重放校验 Experiment Bundle（输入/输出/哈希）
  refs             读取组件 Evidence Card（G2 证据卡原文）
  provenance_scan  代码来源台账（第 60 轮）：逐文件比对公开语料，未声明开源代码 = 红旗

限制与边界：工具输出来自本机真实执行；未安装的后端如实报 UNAVAILABLE；
差分不做速度排名；本服务不接入任何 LLM，也不产生任何"AI 生成的结论"。

协议：MCP over stdio，newline-delimited JSON-RPC 2.0（零第三方依赖，纯标准库）。
stdout 只写协议消息；诊断一律走 stderr。
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import IO, Any

from . import capability
from .adapters import get_adapter
from .contracts import ProblemValidationError, sha256_hex
from .env import environment_fingerprint, runtime_capabilities
from .experiment import verify_bundle
from .frontend import validate_problem_dict, validate_reachability_dict

SERVER_NAME = "polyglotlab"
SERVER_VERSION = "0.1.0"
SUPPORTED_PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL = "2024-11-05"
ROOT = Path(__file__).resolve().parent.parent.parent
_MCP_OUT = "runs_workspace/mcp"
_BACKEND_NAME = re.compile(r"[a-z0-9_-]+\Z")

_TOOLS: list[dict[str, Any]] = [
    {
        "name": "doctor",
        "description": "环境指纹 + 全部求解后端的健康检查（版本/可用性）。排查问题先调它。",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "validate_problem",
        "description": (
            "校验一个 PolyglotLab 问题 JSON 是否符合契约。family 为 graph-coloring 时"
            "需要 colors/nodes/edges；为 reachability 时需要 nodes/edges/source/target。"
            "通过返回 PASS，否则返回逐条 diagnostics。"),
        "inputSchema": {
            "type": "object",
            "properties": {
                "problem": {"type": "object", "description": "问题 JSON 对象"},
            },
            "required": ["problem"],
        },
    },
    {
        "name": "compare",
        "description": (
            "核心工具：把问题交给该问题族的全部可用后端真实执行，做多路径语义差分与"
            "独立验证，返回每个后端的 status 与证据等级（V1 解见证 / V4 UNSAT 机检 / "
            "UNVERIFIED 未验证）以及 Experiment Bundle 路径。不排名、不发布性能结论。"),
        "inputSchema": {
            "type": "object",
            "properties": {
                "problem": {"type": "object", "description": "问题 JSON 对象（合法契约）"},
                "seed": {"type": "integer", "description": "随机种子，默认 20261207"},
                "timeout_ms": {"type": "integer",
                               "description": "每个后端的预算（毫秒），默认 15000；超时如实记 TIMEOUT"},
            },
            "required": ["problem"],
        },
    },
    {
        "name": "verify_bundle",
        "description": "重放校验一个 Experiment Bundle 目录：输入/输出/哈希是否与记录一致。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "bundle_dir": {"type": "string", "description": "bundle 目录路径"},
            },
            "required": ["bundle_dir"],
        },
    },
    {
        "name": "refs",
        "description": "读取某个后端的 G2 证据卡原文（backend-references/<backend>.yaml）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "backend": {"type": "string", "description": "如 z3 / ortools / souffle / cadical"},
            },
            "required": ["backend"],
        },
    },
    {
        "name": "provenance_scan",
        "description": (
            "代码来源台账（来源线）：逐文件计算 git blob SHA-1 并查询 Software Heritage "
            "公开语料，结合仓库 vendored 目录的许可/清单证据判定四级来源状态"
            "（SELF_WRITTEN / DECLARED_UPSTREAM / UNDECLARED_MATCH 红旗 / 待复核）。"
            "查询失败记 NOT_QUERIED，verdict 不会因此为 PASS。不做 AI 相似度猜测。"),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string",
                         "description": "本机仓库目录（默认 PolyglotLab 根）"},
                "offline_ledger": {"type": "string",
                                   "description": "既有台账 JSON 路径：离线重放，不联网"},
                "delay_seconds": {"type": "number",
                                  "description": "两次查询间隔秒数，默认 1.0（匿名限流保护）"},
                "max_files": {"type": "integer",
                              "description": "最多扫描文件数，默认 300（避免长时间阻塞）"},
                "corpus": {"type": "array", "items": {"type": "string"},
                           "description": "本地开源源码语料目录列表；给出则启用相似度判定"
                                          "（抓改过的代码：规范化行序列相似度 ≥ 阈值且无声明 = 红旗）"},
                "similarity_threshold": {"type": "number",
                                         "description": "相似度阈值，默认 0.8（0.7 更严）"},
                "engine": {"type": "string", "enum": ["swh", "scanoss"],
                           "description": "精确匹配引擎：swh（默认，SWH 字节匹配）或 scanoss"
                                          "（调用 SCANOSS 官方扫描器做片段级匹配；需 pip install scanoss，"
                                          "联网、匿名限流；无 key/限流时如实 NOT_QUERIED）"},
                "scanoss_timeout": {"type": "integer", "description": "scanoss 扫描超时秒数，默认 180"},
            },
            "required": [],
        },
    },
    {
        "name": "repro_audit",
        "description": (
            "复现一个论文仓库：环境还原度评估 → 声明抽取 → bubblewrap 沙箱执行对照"
            "（默认无网络）→ 三级结论（REPRODUCED / NOT_REPRODUCIBLE_UNDER_PINNED_ENV"
            "（环境全量锁定仍不符=实验不可复现的机器证据）/ INCONCLUSIVE_*）→ 可核验报告。"
            "可选附带来源台账扫描（联网、匿名限流）。"),
        "inputSchema": {
            "type": "object",
            "properties": {
                "target": {"type": "string", "description": "本地仓库路径或 git URL"},
                "provenance": {"type": "boolean",
                               "description": "是否附带来源台账扫描（联网，默认 false）"},
                "provenance_max_files": {"type": "integer",
                                         "description": "来源扫描文件上限，默认 60"},
                "timeout_ms": {"type": "integer",
                               "description": "单条声明执行上限，默认 180000"},
            },
            "required": ["target"],
        },
    },
    {
        "name": "repro_env",
        "description": "评估一个仓库的环境还原度（锁格式/精确版本/哈希核验/UNPINNED 如实标注），不执行任何代码。",
        "inputSchema": {
            "type": "object",
            "properties": {"repo": {"type": "string", "description": "仓库目录"}},
            "required": ["repo"],
        },
    },
]


def _json_text(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2, default=str)


def _tool_doctor(_args: dict[str, Any]) -> Any:
    return {"environment": environment_fingerprint(),
            "runtime": runtime_capabilities(),
            "backend_health": {b: get_adapter(b).health_check()
                               for b in capability.REGISTRY}}


def _tool_validate_problem(args: dict[str, Any]) -> Any:
    raw = args.get("problem")
    if not isinstance(raw, dict):
        return {"status": "INVALID_INPUT", "reason": "problem 必须是 JSON 对象"}
    raw_bytes = json.dumps(raw, ensure_ascii=False, sort_keys=True,
                           separators=(",", ":")).encode("utf-8")
    family = raw.get("family")
    try:
        if family == "reachability":
            spec = validate_reachability_dict(raw, "<mcp>", raw_bytes)
        elif family == "graph-coloring":
            spec = validate_problem_dict(raw, "<mcp>", raw_bytes)
        else:
            return {"status": "INVALID_INPUT",
                    "reason": f'family 必须为 "graph-coloring" 或 "reachability"，实际 {family!r}'}
    except ProblemValidationError as exc:
        return {"status": "INVALID_INPUT", "diagnostics": exc.diagnostics}
    return {"status": "PASS", "family": family,
            "problem": spec.to_dict() if hasattr(spec, "to_dict") else {"family": family}}


def _tool_compare(args: dict[str, Any]) -> Any:
    from .adapters.base import DEFAULT_TIMEOUT_MS, RunConfig
    from .cli import cmd_compare, cmd_compare_reach

    raw = args.get("problem")
    if not isinstance(raw, dict):
        return {"status": "INVALID_INPUT", "reason": "problem 必须是 JSON 对象"}
    seed = int(args.get("seed") or 20261207)
    timeout_ms = int(args.get("timeout_ms") or DEFAULT_TIMEOUT_MS)

    run_id = f"mcp-{uuid.uuid4().hex[:12]}"
    out_root = os.path.join(_MCP_OUT, run_id)
    os.makedirs(out_root, exist_ok=True)
    problem_path = os.path.join(out_root, "problem.json")
    payload = json.loads(json.dumps(raw, ensure_ascii=False))
    with open(problem_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    cfg = RunConfig(seed=seed, timeout_ms=timeout_ms)
    family = raw.get("family")
    if family == "reachability":
        out = cmd_compare_reach(problem_path, cfg, out_root)
    else:
        out = cmd_compare(problem_path, cfg, out_root)
    cmp_ = out.get("comparison") or {}
    return {
        "status": "OK",
        "family": family,
        "problem_file": problem_path,
        "problem_sha256": sha256_hex(Path(problem_path).read_bytes()),
        "statuses": out.get("statuses"),
        "comparison": {"comparable": cmp_.get("comparable"),
                       "agreement": cmp_.get("agreement"),
                       "reason": cmp_.get("reason")},
        "bundles": out.get("bundles"),
        "note": "证据等级：V1 解见证逐边验证；V4 UNSAT 机检（DRAT + 反例守卫）；"
                "UNVERIFIED 表示未算出来。差分是语义一致性核对，不是性能排名。",
    }


def _tool_verify_bundle(args: dict[str, Any]) -> Any:
    path = str(args.get("bundle_dir") or "")
    if not path or not os.path.isdir(path):
        return {"status": "INVALID_INPUT", "reason": f"bundle 目录不存在: {path!r}"}
    return verify_bundle(path)


def _tool_refs(args: dict[str, Any]) -> Any:
    name = str(args.get("backend") or "")
    if not _BACKEND_NAME.fullmatch(name):
        return {"status": "INVALID_INPUT", "reason": "backend 名称非法"}
    card = ROOT / "backend-references" / f"{name}.yaml"
    if not card.is_file():
        return {"status": "NOT_FOUND", "reason": f"证据卡不存在: {card.name}"}
    return {"status": "OK", "backend": name,
            "card": card.read_text(encoding="utf-8")}


def _tool_provenance_scan(args: dict[str, Any]) -> Any:
    path_check = str(args.get("path") or str(ROOT))
    if not os.path.isdir(path_check):
        return {"status": "INVALID_INPUT", "reason": f"目录不存在: {path_check!r}"}
    if str(args.get("engine") or "swh") == "scanoss":
        from .layers import scanoss_engine
        return scanoss_engine.scan(path_check,
                                   timeout_s=int(args.get("scanoss_timeout") or 180))
    from .layers import provenance

    path = str(args.get("path") or str(ROOT))
    if not os.path.isdir(path):
        return {"status": "INVALID_INPUT", "reason": f"目录不存在: {path!r}"}
    offline = args.get("offline_ledger") or None
    delay_raw = args.get("delay_seconds")
    delay = float(delay_raw) if delay_raw is not None else 1.0
    client = None if offline else provenance.SwhClient(delay_seconds=delay)
    ledger = provenance.scan(path, client=client, offline_ledger=offline,
                             max_files=int(args.get("max_files") or 300))
    out: dict[str, Any] = {
        "status": "OK",
        "verdict": ledger["verdict"],
        "mode": ledger["mode"],
        "summary": ledger["summary"],
        "flags": ledger["flags"],
        "declared_roots": ledger["declared_roots"],
        "corpus": ledger["corpus"],
        "limitations": ledger["limitations"],
        "note": "全量逐文件台账请用 CLI：polyglot provenance <repo> --out ledger.json",
    }
    corpus = args.get("corpus") or None
    if corpus:
        from .layers import similarity
        dirs = [str(x) for x in corpus] if isinstance(corpus, list) else [str(corpus)]
        thr_raw = args.get("similarity_threshold")
        sim = similarity.scan_similarity(
            path, dirs, threshold=float(thr_raw) if thr_raw is not None else 0.8)
        out["similarity"] = {
            "verdict": sim["verdict"], "threshold": sim["threshold"],
            "files_compared": sim["files_compared"],
            "corpus_files": sim["corpus"]["files"],
            "counts": sim["counts"],
            "flags": [{"path": f["path"], "similarity": f["similarity"],
                       "corpus": f["corpus"]} for f in sim["flags"][:50]],
            "limitations": sim["limitations"],
        }
        if out["verdict"] == "PASS" and sim["verdict"] == "FLAGS_FOUND":
            out["verdict"] = "FLAGS_FOUND"
    return out


def _tool_repro_audit(args: dict[str, Any]) -> Any:
    from .repro import reproduce as _reproduce

    target = str(args.get("target") or "").strip()
    if not target:
        return {"status": "INVALID_INPUT", "reason": "target 必填（路径或 git URL）"}
    rep = _reproduce(target,
                     do_provenance=bool(args.get("provenance")),
                     provenance_max_files=int(args.get("provenance_max_files") or 60),
                     default_timeout_ms=int(args.get("timeout_ms") or 180000))
    keep = ("status", "conclusion", "target", "fetch", "tree_sha256", "env",
            "claims", "provenance", "sandbox_backend", "out_dir", "report_json_sha256")
    return {k: rep.get(k) for k in keep}


def _tool_repro_env(args: dict[str, Any]) -> Any:
    from .repro import envbuild

    repo = str(args.get("repo") or "").strip()
    if not repo:
        return {"status": "INVALID_INPUT", "reason": "repo 必填"}
    return envbuild.analyze(repo)


_PARAM_KEYS: dict[str, frozenset[str]] = {
    str(t["name"]): frozenset((t.get("inputSchema") or {}).get("properties") or {})
    for t in _TOOLS
}

_HANDLERS: dict[str, Callable[[dict[str, Any]], Any]] = {
    "doctor": _tool_doctor,
    "validate_problem": _tool_validate_problem,
    "compare": _tool_compare,
    "verify_bundle": _tool_verify_bundle,
    "refs": _tool_refs,
    "provenance_scan": _tool_provenance_scan,
    "repro_audit": _tool_repro_audit,
    "repro_env": _tool_repro_env,
}


def _handle(msg: dict[str, Any]) -> dict[str, Any] | None:
    """处理一条 JSON-RPC 消息；通知（无 id）返回 None。"""
    mid = msg.get("id")
    method = msg.get("method")
    params = msg.get("params") or {}
    if mid is None:
        return None  # notifications/initialized 等，无需响应
    if method == "initialize":
        req_ver = str(params.get("protocolVersion") or "")
        ver = req_ver if req_ver in SUPPORTED_PROTOCOLS else DEFAULT_PROTOCOL
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": ver,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        }}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": _TOOLS}}
    if method == "tools/call":
        name = str(params.get("name") or "")
        arguments = params.get("arguments") or {}
        handler = _HANDLERS.get(name)
        if handler is None:
            return {"jsonrpc": "2.0", "id": mid, "error": {
                "code": -32602, "message": f"未知工具: {name}"}}
        try:
            if not isinstance(arguments, dict):
                raise TypeError("arguments 必须是对象")
            # 参数名打错不能静默回退到默认值（例如把 path 写成 root 会去扫
            # 项目根目录），否则调用方拿到的是「另一个对象」的报告。
            unknown = sorted(set(arguments) - _PARAM_KEYS.get(name, frozenset()))
            if unknown:
                result: Any = {
                    "status": "INVALID_INPUT",
                    "reason": f"未知参数: {', '.join(unknown)}",
                    "allowed": sorted(_PARAM_KEYS.get(name, frozenset())),
                }
            else:
                result = handler(arguments)
            is_error = isinstance(result, dict) and \
                result.get("status") in ("INVALID_INPUT", "NOT_FOUND")
            return {"jsonrpc": "2.0", "id": mid, "result": {
                "content": [{"type": "text", "text": _json_text(result)}],
                "isError": bool(is_error)}}
        except Exception as exc:  # noqa: BLE001 - MCP 边界：工具执行失败必须以结构化错误返回而非让服务器退出
            return {"jsonrpc": "2.0", "id": mid, "result": {
                "content": [{"type": "text",
                             "text": _json_text({"status": "TOOL_ERROR",
                                                 "message": repr(exc)})}],
                "isError": True}}
    return {"jsonrpc": "2.0", "id": mid, "error": {
        "code": -32601, "message": f"不支持的方法: {method}"}}


def serve(stdin: IO[str] | None = None, stdout: IO[str] | None = None) -> int:
    """MCP over stdio 主循环：stdout 只允许协议消息。"""
    fin = stdin or sys.stdin
    fout = stdout or sys.stdout
    # 第 84 轮：Windows 默认代码页无法编码中文 JSON → stdout 统一 UTF-8
    _rc = getattr(fout, "reconfigure", None)
    if callable(_rc):
        try:
            _rc(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            _rc = None  # 保持原状
    sys.stderr.write(f"[mcplab] {SERVER_NAME} {SERVER_VERSION} ready "
                     f"({time.strftime('%H:%M:%S')})\n")
    sys.stderr.flush()
    for line in fin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            fout.write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {
                "code": -32700, "message": "JSON 解析失败"}}) + "\n")
            fout.flush()
            continue
        if not isinstance(msg, dict):
            continue
        try:
            resp = _handle(msg)
        except Exception as exc:  # noqa: BLE001 - 协议边界：单条消息异常不得终止服务器
            resp = {"jsonrpc": "2.0", "id": msg.get("id"), "error": {
                "code": -32603, "message": repr(exc)}}
        if resp is not None:
            fout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            fout.flush()
    return 0


def main() -> int:
    return serve()


if __name__ == "__main__":
    raise SystemExit(main())
