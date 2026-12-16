"""第 57 轮：自然语言入口（polyglot ask）——全离线测试，不依赖真实 LLM 或网络。

纪律覆盖：
- LLM 输出必须通过契约校验才算数；不过校验带着诊断重试，仍失败则明确报错；
- 未配置 LLM 环境变量时明确返回 LLM_NOT_CONFIGURED（exit 3），绝不伪造；
- 生成的 provenance 只记录 endpoint host 与哈希，API key 绝不落盘/落日志；
- 问题文件保持契约纯净，可被 load_problem 原样载入。
"""
import json

import pytest

from polyglotlab import cli, nl
from polyglotlab.adapters import get_adapter
from polyglotlab.frontend import load_problem, load_reachability_problem

GRAPH_JSON = {
    "schema_version": "1.0.0", "problem_id": "triangle-k3", "family": "graph-coloring",
    "mode": "decision", "colors": 3,
    "nodes": ["A", "B", "C"],
    "edges": [["A", "B"], ["B", "C"], ["C", "A"]],
    "seed": 20261207,
}

REACH_JSON = {
    "schema_version": "1.0.0", "problem_id": "chain-001", "family": "reachability",
    "mode": "decision", "nodes": ["s", "a", "t"],
    "edges": [["s", "a"], ["a", "t"]],
    "source": "s", "target": "t", "seed": 20261207,
}

SECRET = "sk-test-secret-value"
BACKENDS_OK = all(get_adapter(b).health_check()[0]
                  for b in ("native-dfs", "z3", "ortools"))


def _set_llm_env(monkeypatch):
    monkeypatch.setenv(nl.ENV_BASE_URL, "https://fake-llm.example/v1")
    monkeypatch.setenv(nl.ENV_API_KEY, SECRET)
    monkeypatch.setenv(nl.ENV_MODEL, "fake-model")


def _cfg():
    return nl.LLMConfig(base_url="https://fake-llm.example/v1", api_key=SECRET,
                        model="fake-model", timeout_s=5.0)


def _chat_sequence(monkeypatch, responses):
    calls = {"n": 0, "messages": []}

    def _fake(cfg, messages):
        calls["messages"].append(json.loads(json.dumps(messages)))
        resp = responses[min(calls["n"], len(responses) - 1)]
        calls["n"] += 1
        return resp

    monkeypatch.setattr(nl, "chat", _fake)
    return calls


# ---------- 基础函数 ----------
def test_extract_json_tolerates_fences_and_prose():
    assert nl.extract_json_object('```json\n{"a": 1}\n```') == {"a": 1}
    assert nl.extract_json_object('好的，结果如下：{"a": {"b": 2}} 希望有用') == {"a": {"b": 2}}
    with pytest.raises(nl.NLClientError):
        nl.extract_json_object("没有任何 JSON 的纯文本")


def test_config_from_env_requires_all_three(monkeypatch):
    for k in (nl.ENV_BASE_URL, nl.ENV_API_KEY, nl.ENV_MODEL):
        monkeypatch.delenv(k, raising=False)
    assert nl.config_from_env() is None
    monkeypatch.setenv(nl.ENV_BASE_URL, "https://x.example/v1")
    monkeypatch.setenv(nl.ENV_API_KEY, "k")
    assert nl.config_from_env() is None
    monkeypatch.setenv(nl.ENV_MODEL, "m")
    cfg = nl.config_from_env()
    assert cfg is not None and cfg.model == "m"
    assert nl.endpoint_host(cfg.base_url) == "x.example"


def test_parse_nl_graph_coloring_success(monkeypatch):
    _chat_sequence(monkeypatch, [json.dumps(GRAPH_JSON)])
    r = nl.parse_nl_problem("三角形图，三种颜色", _cfg())
    assert r.family == "graph-coloring" and r.attempts == 1
    assert len(r.prompt_sha256) == 64 and len(r.response_sha256) == 64
    raw_bytes = json.dumps(r.raw, ensure_ascii=False).encode("utf-8")
    from polyglotlab.frontend import validate_problem_dict
    validate_problem_dict(r.raw, "<t>", raw_bytes)  # 不抛异常即通过契约


def test_parse_nl_reachability_success(monkeypatch):
    _chat_sequence(monkeypatch, [json.dumps(REACH_JSON)])
    r = nl.parse_nl_problem("s 能不能到达 t", _cfg())
    assert r.family == "reachability"
    from polyglotlab.frontend import validate_reachability_dict
    validate_reachability_dict(r.raw, "<t>", json.dumps(r.raw).encode("utf-8"))


def test_parse_nl_retries_with_diagnostics_then_succeeds(monkeypatch):
    bad = json.dumps({**GRAPH_JSON, "colors": 0})  # 违反 colors>=1
    calls = _chat_sequence(monkeypatch, [bad, json.dumps(GRAPH_JSON)])
    r = nl.parse_nl_problem("三角形图", _cfg(), max_attempts=2)
    assert r.attempts == 2
    assert calls["n"] == 2
    # 第二次请求里必须带着上一轮的错误反馈
    followup = calls["messages"][1][-1]["content"]
    assert "colors" in followup


def test_parse_nl_gives_up_with_error(monkeypatch):
    _chat_sequence(monkeypatch, ["不是 JSON", "还不是 JSON"])
    with pytest.raises(nl.NLClientError):
        nl.parse_nl_problem("x", _cfg(), max_attempts=2)


# ---------- CLI ask ----------
def test_ask_without_llm_config_is_explicit(monkeypatch, capsys):
    for k in (nl.ENV_BASE_URL, nl.ENV_API_KEY, nl.ENV_MODEL):
        monkeypatch.delenv(k, raising=False)
    # 不允许任何网络/LLM 调用发生
    monkeypatch.setattr(nl, "chat", lambda *a, **k: pytest.fail("不应调用 LLM"))

    def _boom(*a, **k):
        pytest.fail("不应发起网络请求")

    monkeypatch.setattr(nl, "_http_post_json", _boom)
    rc = cli.main(["ask", "随便描述", "--dry-run"])
    assert rc == 3
    err = json.loads(capsys.readouterr().err)
    assert err["status"] == "LLM_NOT_CONFIGURED"
    assert set(err["required_env"]) == {nl.ENV_BASE_URL, nl.ENV_API_KEY, nl.ENV_MODEL}


def test_ask_dry_run_writes_pure_problem_and_provenance(monkeypatch, tmp_path, capsys):
    _set_llm_env(monkeypatch)
    _chat_sequence(monkeypatch, [json.dumps(GRAPH_JSON)])
    rc = cli.main(["ask", "三角形图三色", "--dry-run", "--out", str(tmp_path)])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "DRY_RUN" and out["family"] == "graph-coloring"
    ask_dir = tmp_path / "ask" / out["ask_id"]
    prob_path = ask_dir / "problem.generated.json"
    assert json.loads(prob_path.read_text(encoding="utf-8")) == GRAPH_JSON
    spec = load_problem(str(prob_path))  # 契约纯净：原样可载入
    assert spec.problem_id == "triangle-k3"
    prov = json.loads((ask_dir / "nl_provenance.json").read_text(encoding="utf-8"))
    assert prov["endpoint_host"] == "fake-llm.example"
    assert len(prov["prompt_sha256"]) == 64 and len(prov["response_sha256"]) == 64
    # 密钥绝不落盘：任何产物里都不允许出现 key
    for p in ask_dir.iterdir():
        assert SECRET not in p.read_text(encoding="utf-8")


@pytest.mark.skipif(not BACKENDS_OK, reason="三路径后端未安装")
def test_ask_end_to_end_real_backends(monkeypatch, tmp_path, capsys):
    _set_llm_env(monkeypatch)
    small = {**GRAPH_JSON, "problem_id": "nl-edge-2", "colors": 2,
             "nodes": ["A", "B"], "edges": [["A", "B"]]}
    _chat_sequence(monkeypatch, [json.dumps(small)])
    rc = cli.main(["ask", "两个点一条边，两色可解吗", "--json", "--out", str(tmp_path)])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "OK"
    res = out["result"]
    assert len(res["statuses"]) == 3
    assert res["comparison"]["comparable"] is True
    assert res["comparison"]["agreement"] is True
    for s in res["statuses"]:
        assert s["status"] == "SAT" and s["evidence_level"] in ("V1", "V2", "V4")


def test_ask_reachability_routes_to_reach_pipeline(monkeypatch, tmp_path, capsys):
    _set_llm_env(monkeypatch)
    _chat_sequence(monkeypatch, [json.dumps(REACH_JSON)])
    rc = cli.main(["ask", "s 能到 t 吗", "--json", "--out", str(tmp_path)])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["family"] == "reachability"
    load_reachability_problem(out["problem_file"])  # 生成文件契约可载入
    assert out["result"]["comparison"]["comparable"] in (True, False)


# ---------- --text 人类摘要 ----------
def test_text_summaries_render_key_facts():
    out = {
        "statuses": [{"backend": "native-dfs", "status": "SAT", "evidence_level": "V1"},
                     {"backend": "z3", "status": "SAT", "evidence_level": "V1"}],
        "comparison": {"comparable": True, "agreement": True, "reason": "两两一致"},
        "bundles": ["runs_workspace/b1", "runs_workspace/b2"],
    }
    text = cli._compare_text_summary("examples/x.json", out)
    assert "comparable=True" in text and "agreement=True" in text
    assert "native-dfs" in text and "z3" in text and "bundle:" in text

    class _V:
        status = "PASS"
        evidence_level = type("E", (), {"value": "V1"})()

        def to_dict(self):
            return {"status": self.status, "evidence_level": "V1"}

    run_out = {"result": type("R", (), {"run_id": "r-1", "status": type("S", (), {"value": "SAT"})()})(),
               "verification": _V(), "bundle_path": "runs_workspace/r-1"}
    text2 = cli._run_text_summary(run_out)
    assert "r-1" in text2 and "SAT" in text2 and "evidence=V1" in text2
