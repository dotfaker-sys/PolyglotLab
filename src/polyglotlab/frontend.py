"""Problem Frontend（3.1 / 9.1）：结构化输入、显式边界校验。

v1.7 裁定：首版使用版本化 JSON（YAML 可选），不提前建设 DSL / Token Ledger。
校验采用 stdlib 显式实现，等价于「Pydantic 或等价边界校验方案」。
"""
from __future__ import annotations

import json
import os
from typing import Any, cast

from .contracts import (
    SCHEMA_VERSION,
    Diagnostic,
    ProblemSpec,
    ProblemValidationError,
    sha256_hex,
)

SUPPORTED_FAMILY = "graph-coloring"
SUPPORTED_MODE = "decision"


def _read_raw(path: str) -> tuple[bytes, dict]:
    if not os.path.isfile(path):
        raise ProblemValidationError([Diagnostic("E001", "frontend", "ERROR", f"问题文件不存在: {path}").to_dict()])
    with open(path, "rb") as f:
        data = f.read()
    try:
        return data, json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        try:
            import yaml  # 可选：仅当 YAML 输入时使用，不进入主依赖锁文件
            return data, yaml.safe_load(data.decode("utf-8"))
        except Exception as exc:
            raise ProblemValidationError([
                Diagnostic("E002", "frontend", "ERROR", f"无法解析为 JSON 或 YAML: {exc}").to_dict()
            ]) from exc


def _diag(code: str, message: str, field: str | None = None) -> dict:
    return Diagnostic(code, "semantic-check", "ERROR", message, field).to_dict()


def validate_problem_dict(raw: Any, source_path: str, raw_bytes: bytes) -> ProblemSpec:
    errs: list[dict] = []
    if not isinstance(raw, dict):
        raise ProblemValidationError([_diag("E010", "问题文件顶层必须是对象")])

    if raw.get("schema_version") != SCHEMA_VERSION:
        errs.append(_diag("E011", f"schema_version 必须为 {SCHEMA_VERSION}", "schema_version"))
    if raw.get("family") != SUPPORTED_FAMILY:
        errs.append(_diag("E012", f"family 必须为 {SUPPORTED_FAMILY}（首版单问题族）", "family"))
    if raw.get("mode") != SUPPORTED_MODE:
        errs.append(_diag("E013", f"mode 必须为 {SUPPORTED_MODE}；min_colors 优化未实现，将按 UNSUPPORTED 处理", "mode"))
    pid = raw.get("problem_id")
    if not isinstance(pid, str) or not pid.strip():
        errs.append(_diag("E014", "problem_id 必须是非空字符串", "problem_id"))
    colors = raw.get("colors")
    if not isinstance(colors, int) or isinstance(colors, bool) or colors < 1:
        errs.append(_diag("E015", "colors 必须是 >=1 的整数", "colors"))
    nodes = raw.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        errs.append(_diag("E016", "nodes 必须是非空数组", "nodes"))
        nodes = []
    else:
        if any(not isinstance(n, str) or not n for n in nodes):
            errs.append(_diag("E017", "节点名必须是非空字符串", "nodes"))
        if len(set(nodes)) != len(nodes):
            errs.append(_diag("E018", "节点名必须唯一", "nodes"))
    edges = raw.get("edges")
    if not isinstance(edges, list):
        errs.append(_diag("E019", "edges 必须是数组", "edges"))
        edges = []
    else:
        for i, e in enumerate(edges):
            if not isinstance(e, (list, tuple)) or len(e) != 2:
                errs.append(_diag("E020", f"edges[{i}] 必须是两个端点的数组", "edges"))
                continue
            u, v = e
            if not isinstance(u, str) or not isinstance(v, str):
                errs.append(_diag("E021", f"edges[{i}] 端点必须是字符串", "edges"))
                continue
            if u not in nodes or v not in nodes:
                errs.append(_diag("E022", f"edges[{i}] 引用了不存在的节点 {u!r}/{v!r}", "edges"))
            if u == v:
                errs.append(_diag("E023", f"edges[{i}] 自环不属于本契约的简单图", "edges"))
    seed = raw.get("seed", 20261207)
    if not isinstance(seed, int) or isinstance(seed, bool):
        errs.append(_diag("E024", "seed 必须是整数", "seed"))
    if errs:
        raise ProblemValidationError(errs)

    return ProblemSpec(
        schema_version=SCHEMA_VERSION,
        problem_id=cast(str, pid),
        family=SUPPORTED_FAMILY,
        mode=SUPPORTED_MODE,
        colors=cast(int, colors),
        nodes=tuple(nodes),
        edges=tuple((e[0], e[1]) for e in edges),
        seed=seed,
        source_path=os.path.abspath(source_path),
        source_hash="sha256:" + sha256_hex(raw_bytes),
        raw=raw,
    )


def load_problem(path: str) -> ProblemSpec:
    raw_bytes, raw = _read_raw(path)
    return validate_problem_dict(raw, path, raw_bytes)


# ── 第二个问题族：关系可达性 ─────────────────────────────────────
def validate_reachability_dict(raw: Any, source_path: str, raw_bytes: bytes):
    from .contracts import ReachabilitySpec

    errs: list[dict] = []
    if not isinstance(raw, dict):
        raise ProblemValidationError([_diag("R010", "问题文件顶层必须是对象")])
    if raw.get("schema_version") != SCHEMA_VERSION:
        errs.append(_diag("R011", f"schema_version 必须为 {SCHEMA_VERSION}", "schema_version"))
    if raw.get("family") != "reachability":
        errs.append(_diag("R012", "family 必须为 reachability", "family"))
    if raw.get("mode") != "decision":
        errs.append(_diag("R013", "mode 必须为 decision；最短路径/全可达对未实现", "mode"))
    pid = raw.get("problem_id")
    if not isinstance(pid, str) or not pid.strip():
        errs.append(_diag("R014", "problem_id 必须是非空字符串", "problem_id"))
    nodes = raw.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        errs.append(_diag("R015", "nodes 必须是非空数组", "nodes"))
        nodes = []
    else:
        if any(not isinstance(n, str) or not n for n in nodes):
            errs.append(_diag("R016", "节点名必须是非空字符串", "nodes"))
        if len(set(nodes)) != len(nodes):
            errs.append(_diag("R017", "节点名必须唯一", "nodes"))
    edges = raw.get("edges")
    if not isinstance(edges, list):
        errs.append(_diag("R018", "edges 必须是数组", "edges"))
        edges = []
    else:
        for i, e in enumerate(edges):
            if not isinstance(e, (list, tuple)) or len(e) != 2:
                errs.append(_diag("R019", f"edges[{i}] 必须是有向边 [u,v]", "edges"))
                continue
            u, v = e
            if not isinstance(u, str) or not isinstance(v, str):
                errs.append(_diag("R020", f"edges[{i}] 端点必须是字符串", "edges"))
                continue
            if u not in nodes or v not in nodes:
                errs.append(_diag("R021", f"edges[{i}] 引用了不存在的节点 {u!r}/{v!r}", "edges"))
    src, tgt = raw.get("source"), raw.get("target")
    if not isinstance(src, str) or src not in nodes:
        errs.append(_diag("R022", "source 必须是 nodes 中的节点", "source"))
    if not isinstance(tgt, str) or tgt not in nodes:
        errs.append(_diag("R023", "target 必须是 nodes 中的节点", "target"))
    seed = raw.get("seed", 20261207)
    if not isinstance(seed, int) or isinstance(seed, bool):
        errs.append(_diag("R024", "seed 必须是整数", "seed"))
    if errs:
        raise ProblemValidationError(errs)
    return ReachabilitySpec(
        schema_version=SCHEMA_VERSION, problem_id=cast(str, pid), family="reachability", mode="decision",
        nodes=tuple(nodes), edges=tuple((e[0], e[1]) for e in edges),
        source=cast(str, src), target=cast(str, tgt), seed=seed,
        source_path=os.path.abspath(source_path),
        source_hash="sha256:" + sha256_hex(raw_bytes), raw=raw,
    )


def load_reachability_problem(path: str):
    raw_bytes, raw = _read_raw(path)
    return validate_reachability_dict(raw, path, raw_bytes)
