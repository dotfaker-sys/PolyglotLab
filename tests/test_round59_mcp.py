"""第 59 轮：MCP server（polyglot mcp / python -m polyglotlab.mcp_server）。

协议级测试：spawn 真实子进程，走 MCP stdio（newline-delimited JSON-RPC 2.0），
覆盖 initialize/ping/tools.list/tools.call 与错误分支；stdout 必须只含协议消息。
不依赖任何第三方 MCP SDK（服务端零新增依赖）。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from polyglotlab.adapters import get_adapter

ROOT = Path(__file__).resolve().parent.parent
BACKENDS_OK = get_adapter("z3").health_check()[0] and get_adapter("ortools").health_check()[0]


def _spawn():
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src") + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    p = subprocess.Popen(
        [sys.executable, "-m", "polyglotlab.mcp_server"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", cwd=ROOT, env=env)
    assert p.stdin and p.stdout
    return p


def _rpc(p, obj) -> dict:
    assert p.stdin and p.stdout
    p.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
    p.stdin.flush()
    line = p.stdout.readline()
    assert line, "服务器没有响应（进程可能已退出）"
    msg = json.loads(line)  # stdout 只允许协议 JSON
    assert msg.get("jsonrpc") == "2.0"
    return msg


def _call(p, name, arguments) -> dict:
    return _rpc(p, {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                    "params": {"name": name, "arguments": arguments}})


def _text(msg) -> dict:
    return json.loads(msg["result"]["content"][0]["text"])


@pytest.fixture()
def proc():
    p = _spawn()
    yield p
    p.stdin.close() if p.stdin else None
    try:
        p.wait(timeout=10)
    except subprocess.TimeoutExpired:
        p.kill()


def _init(p):
    r = _rpc(p, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                 "params": {"protocolVersion": "2024-11-05",
                            "capabilities": {}, "clientInfo": {"name": "test"}}})
    assert r["result"]["serverInfo"]["name"] == "polyglotlab"
    assert r["result"]["protocolVersion"] in ("2024-11-05", "2025-03-26", "2025-06-18")
    # initialized 通知：不得有响应（发完后直接用下一个请求验证流仍健康）
    p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
    p.stdin.flush()


def test_tools_list_and_ping(proc):
    _init(proc)
    r = _rpc(proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    names = {t["name"] for t in r["result"]["tools"]}
    assert {"doctor", "validate_problem", "compare", "verify_bundle", "refs"} <= names
    for t in r["result"]["tools"]:
        assert t["description"] and isinstance(t["inputSchema"], dict)
    assert _rpc(proc, {"jsonrpc": "2.0", "id": 3, "method": "ping"})["result"] == {}


def test_unknown_argument_rejected_not_silently_ignored(proc):
    """参数名打错必须报错：root 不是 provenance_scan 的参数，静默回退会扫错对象。"""
    _init(proc)
    msg = _call(proc, "provenance_scan", {"root": "/tmp", "delay_seconds": 0})
    assert msg["result"]["isError"] is True
    d = _text(msg)
    assert d["status"] == "INVALID_INPUT"
    assert "root" in d["reason"]
    assert "path" in d["allowed"]


def test_doctor_via_mcp(proc):
    _init(proc)
    d = _text(_call(proc, "doctor", {}))
    assert "backend_health" in d and "environment" in d
    assert "z3" in d["backend_health"]


def test_validate_problem_pass_and_fail(proc):
    _init(proc)
    ok = {"schema_version": "1.0.0", "problem_id": "tri", "family": "graph-coloring",
          "mode": "decision", "colors": 3, "nodes": ["A", "B", "C"],
          "edges": [["A", "B"], ["B", "C"], ["C", "A"]], "seed": 20261207}
    d = _text(_call(proc, "validate_problem", {"problem": ok}))
    assert d["status"] == "PASS"

    bad = dict(ok, colors=0)
    msg = _call(proc, "validate_problem", {"problem": bad})
    assert msg["result"]["isError"] is True
    d2 = _text(msg)
    assert d2["status"] == "INVALID_INPUT" and d2["diagnostics"]


def test_refs_returns_evidence_card(proc):
    _init(proc)
    d = _text(_call(proc, "refs", {"backend": "z3"}))
    assert d["status"] == "OK" and "backend_id: z3" in d["card"]
    bad = _call(proc, "refs", {"backend": "../etc/passwd"})
    assert bad["result"]["isError"] is True


@pytest.mark.skipif(not BACKENDS_OK, reason="z3/ortools 未安装")
def test_compare_via_mcp_end_to_end(proc):
    _init(proc)
    small = {"schema_version": "1.0.0", "problem_id": "mcp-edge2",
             "family": "graph-coloring", "mode": "decision", "colors": 2,
             "nodes": ["A", "B"], "edges": [["A", "B"]], "seed": 20261207}
    d = _text(_call(proc, "compare", {"problem": small, "timeout_ms": 10000}))
    assert d["status"] == "OK"
    assert len(d["statuses"]) == 3
    assert d["comparison"]["comparable"] is True
    assert d["comparison"]["agreement"] is True
    for s in d["statuses"]:
        assert s["status"] == "SAT" and s["evidence_level"] in ("V1", "V2", "V4")
    bundle = d["bundles"][0]
    v = _text(_call(proc, "verify_bundle", {"bundle_dir": str(ROOT / bundle)}))
    assert v["status"] == "PASS"


def test_unknown_method_and_bad_json(proc):
    _init(proc)
    r = _rpc(proc, {"jsonrpc": "2.0", "id": 9, "method": "no/such"})
    assert r["error"]["code"] == -32601
    proc.stdin.write("这不是 JSON\n")
    proc.stdin.flush()
    r2 = json.loads(proc.stdout.readline())
    assert r2["error"]["code"] == -32700
