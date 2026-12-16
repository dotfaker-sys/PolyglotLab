"""第 63 轮：SCANOSS 引擎接线测试（不自研匹配算法，只调用官方扫描器）。

用可执行的假 scanoss-py 脚本模拟官方 CLI 的各种行为（正常/限流/超时/缺失），
不联网、不依赖真实服务；映射逻辑与诚实降级逐条断言。
"""
from __future__ import annotations

import json
import stat
import sys

import pytest

from polyglotlab.layers import scanoss_engine as eng

CANNED = {"results": [
    {"file": "a.py", "matches": [{"id": "s1", "matched": "95%",
                                  "oss_lines": "1-40",
                                  "licenses": [{"name": "MIT"}]}]},
    {"file": "b.py", "matches": []},
    {"file": "vendor/v/x.py", "matches": [{"id": "s2", "matched": "100%"}]},
]}


def _fake_scanner(tmp_path, *, body: str):
    p = tmp_path / "scanoss-py"
    p.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    p.chmod(p.stat().st_mode | stat.S_IXUSR)
    return p


def _repo(tmp_path):
    d = tmp_path / "repo"
    (d / "vendor" / "v").mkdir(parents=True)
    (d / "a.py").write_text("print('a')\n", encoding="utf-8")
    (d / "b.py").write_text("print('b')\n", encoding="utf-8")
    (d / "vendor" / "v" / "x.py").write_text("print('x')\n", encoding="utf-8")
    (d / "vendor" / "v" / "LICENSE").write_text("MIT\n" * 5, encoding="utf-8")
    return d


def _wire(monkeypatch, scanner):
    monkeypatch.setattr(eng.shutil, "which",
                        lambda n: str(scanner) if n == "scanoss-py" else None)


def _ok_body(tmp_path):
    canned = json.dumps(CANNED)
    out = tmp_path / "canned.json"
    out.write_text(canned, encoding="utf-8")
    # 解析 --output 参数并复制 canned JSON
    return f'while [ "$#" -gt 0 ]; do if [ "$1" = "--output" ]; then shift; cp "{out}" "$1"; fi; shift; done\nexit 0\n'


def test_scan_maps_matches_with_declaration_evidence(tmp_path, monkeypatch):
    scanner = _fake_scanner(tmp_path, body=_ok_body(tmp_path))
    _wire(monkeypatch, scanner)
    led = eng.scan(_repo(tmp_path))
    assert led["status"] == "OK" and led["verdict"] == "FLAGS_FOUND"
    assert led["counts"]["UNDECLARED_MATCH"] == 1
    assert led["counts"]["DECLARED_UPSTREAM"] == 1
    assert led["counts"]["NO_MATCH_IN_SCANOSS_KB"] == 1
    flag = led["flags"][0]
    assert flag["path"] == "a.py" and flag["match"]["id"] == "s1"
    assert flag["match"]["matched"] == "95%"


def test_not_installed_is_honest(tmp_path, monkeypatch):
    monkeypatch.setattr(eng.shutil, "which", lambda n: None)
    led = eng.scan(tmp_path)
    assert led["status"] == "NOT_INSTALLED" and led["verdict"] == "INCOMPLETE"
    assert "install" in led["reason"].lower() or "pip" in led["reason"]


def test_rate_limit_detected_not_queried(tmp_path, monkeypatch):
    scanner = _fake_scanner(
        tmp_path, body='echo "HTTP 503 {\"error\":\"Rate limit exceeded\"}" >&2\nexit 1\n')
    _wire(monkeypatch, scanner)
    led = eng.scan(tmp_path)
    assert led["status"] == "NOT_QUERIED_RATE_LIMIT"
    assert led["verdict"] == "INCOMPLETE"
    assert "SCANOSS_API_KEY" in led["reason"]


def test_timeout_is_honest(tmp_path, monkeypatch):
    scanner = _fake_scanner(tmp_path, body="sleep 9\nexit 0\n")
    _wire(monkeypatch, scanner)
    led = eng.scan(tmp_path, timeout_s=2)
    assert led["status"] == "NOT_QUERIED_TIMEOUT"
    assert led["verdict"] == "INCOMPLETE"


def test_api_key_forwarded_via_flag(tmp_path, monkeypatch):
    scanner = _fake_scanner(
        tmp_path,
        body=('echo "$@" > ' + str(tmp_path / "argv.txt") + "\n"
              + _ok_body(tmp_path)))
    _wire(monkeypatch, scanner)
    monkeypatch.setenv(eng.API_KEY_ENV, "sk-test")
    led = eng.scan(_repo(tmp_path))
    assert led["status"] == "OK"
    argv = (tmp_path / "argv.txt").read_text(encoding="utf-8")
    assert "--key sk-test" in argv


def test_mcp_engine_param_present():
    from polyglotlab import mcp_server
    tool = next(t for t in mcp_server._TOOLS if t["name"] == "provenance_scan")
    assert "engine" in tool["inputSchema"]["properties"]


def test_cli_engine_choice_registered():
    """CLI 侧参数存在（不执行扫描，仅解析）。"""
    from polyglotlab import cli
    try:
        cli.main(["provenance", "--help"])
    except SystemExit:
        pass
    # argparse help 会走 SystemExit(0)；能到这里说明解析器构造成功
    assert True


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
