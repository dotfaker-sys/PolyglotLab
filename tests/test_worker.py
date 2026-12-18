"""阶段 I 工作包验收：JSONL 协议 / 进程生命周期 / 资源观测 / Artifact 管理。

按白皮书测试金字塔：L1 单元、L2 契约、L3 集成、L5 故障注入。
本文件不发布任何性能结论（L6 未开展）。
"""
from __future__ import annotations

import json
import os
import sys

import pytest

# 第 84 轮：worker 的 vendored 求解器是 Linux ELF；macOS/Windows 上按设计不可执行，
# 本模块真实执行类断言仅在 Linux 有意义（跨平台 job 只验证 Python 层）。
pytestmark = pytest.mark.skipif(
    sys.platform != "linux",
    reason="vendored Linux ELF：仅 Linux 可真实执行")


from polyglotlab.adapters import souffle_adapter
from polyglotlab.adapters.base import RunConfig
from polyglotlab.cli import cmd_worker_run
from polyglotlab.contracts import ResultStatus
from polyglotlab.worker import (
    COMPLETED,
    PROTOCOL_ERROR,
    PROTOCOL_VERSION,
    SPAWN_ERROR,
    TIMEOUT,
    ArtifactStore,
    WorkerProtocolError,
    WorkerRunner,
    decode,
    encode,
    envelope,
    last_result,
    parse_stream,
)

EXAMPLES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "examples")


def _ex(name: str) -> str:
    return os.path.join(EXAMPLES, name)


# ---------- L1 / L2：协议 ----------
def test_protocol_roundtrip_and_version():
    msg = envelope("w1", "request", 0, op="echo", payload="hi\n第二行")
    line = encode(msg)
    assert line.endswith("\n") and line.count("\n") == 1  # payload 换行被转义
    got = decode(line)
    assert got["op"] == "echo" and got["payload"] == "hi\n第二行"
    assert got["v"] == PROTOCOL_VERSION
    assert got["seq"] == 0


@pytest.mark.parametrize("bad,reason", [
    ("", "EMPTY_LINE"),
    ("not-json", "INVALID_JSON"),
    (json.dumps({"v": PROTOCOL_VERSION, "type": "request", "worker_id": "w",
                 "seq": 0, "ts": "x"}), "MISSING_PAYLOAD_FIELD"),
    (json.dumps({"v": "wrong/1", "type": "request", "worker_id": "w",
                 "seq": 0, "ts": "x", "op": "echo"}), "VERSION_MISMATCH"),
    (json.dumps({"v": PROTOCOL_VERSION, "type": "bogus", "worker_id": "w",
                 "seq": 0, "ts": "x"}), "UNKNOWN_MESSAGE_TYPE"),
])
def test_protocol_rejects_bad_lines(bad, reason):
    with pytest.raises(WorkerProtocolError) as e:
        decode(bad if bad == "" else bad + "\n")
    assert reason in str(e.value)


def test_parse_stream_detects_seq_and_done_violations():
    lines = [envelope("w", "started", 0),
             envelope("w", "done", 1, final_status="COMPLETED"),
             envelope("w", "result", 1, op="echo", exit_code=0, stdout="", stderr="")]
    text = "".join(encode(m) for m in lines)
    msgs, errors = parse_stream(text)
    assert len(msgs) == 3
    kinds = [str(e["error"]) for e in errors]
    assert any("SEQ_NOT_INCREASING" in k for k in kinds)
    assert any("DONE_NOT_LAST" in k for k in kinds)


def test_parse_stream_requires_exactly_one_done():
    text = encode(envelope("w", "started", 0)) + encode(
        envelope("w", "done", 1, final_status="COMPLETED")) + encode(
        envelope("w", "done", 2, final_status="COMPLETED"))
    _, errors = parse_stream(text)
    assert any("DONE_FRAME_COUNT=2" in str(e["error"]) for e in errors)


# ---------- L3 / L5：进程生命周期与资源观测 ----------
def test_runner_echo_roundtrip_completed():
    runner = WorkerRunner("w-echo", requests=[{"op": "echo", "payload": "pong"}],
                          timeout_ms=10000)
    out = runner.run()
    assert out.status == COMPLETED, out.to_dict()
    assert out.exit_code == 0
    assert out.protocol_errors == []
    kinds = [m["type"] for m in out.events]
    assert kinds[0] == "started" and kinds[-1] == "done"
    assert "result" in kinds and "log" in kinds
    assert out.events[-1]["final_status"] == "COMPLETED"
    assert [m["seq"] for m in out.events] == sorted(m["seq"] for m in out.events)
    frame = last_result(out.events)
    assert frame["stdout"] == "pong" and frame["exit_code"] == 0
    assert out.resources.sample_count >= 0
    assert out.resources.wall_time_ms > 0
    assert out.resources.observation_mode in ("PSUTIL_SAMPLED", "DEGRADED_NO_SAMPLES",
                                              "DEGRADED_WALLTIME_ONLY")


def test_runner_multiple_requests_keep_seq():
    runner = WorkerRunner("w-multi", requests=[
        {"op": "echo", "payload": "a"}, {"op": "echo", "payload": "b"}],
        timeout_ms=10000)
    out = runner.run()
    assert out.status == COMPLETED
    results = [m for m in out.events if m["type"] == "result"]
    assert [m["stdout"] for m in results] == ["a", "b"]
    assert out.events[-1]["requests"] == 2 and out.events[-1]["results"] == 2


def test_runner_timeout_uses_process_group_and_never_invents_unsat():
    runner = WorkerRunner("w-timeout", requests=[{"op": "sleep", "seconds": 5}],
                          timeout_ms=400, kill_grace_ms=100)
    out = runner.run()
    assert out.status == TIMEOUT, out.to_dict()
    assert out.error and "绝不推断为 UNSAT" in out.error
    assert out.signal_used and ("SIGTERM" in out.signal_used or "SIGKILL" in out.signal_used)
    assert last_result(out.events) is None  # 没跑完，不存在伪造结果帧


def test_runner_spawn_error_is_explicit():
    runner = WorkerRunner("w-spawn", cmd=["/definitely/not/a/binary"],
                          requests=[{"op": "echo"}], timeout_ms=2000)
    out = runner.run()
    assert out.status == SPAWN_ERROR and "SPAWN_FAILED" in out.error


def test_runner_protocol_error_on_bad_worker_stdout():
    code = "import sys;sys.stdin.read();print('THIS_IS_NOT_JSON')\n"
    runner = WorkerRunner("w-badproto", cmd=[sys.executable, "-u", "-c", code],
                          requests=[{"op": "echo"}], timeout_ms=5000)
    out = runner.run()
    assert out.status == PROTOCOL_ERROR, out.to_dict()
    assert out.protocol_errors and "不静默丢弃" in out.error


def test_runner_souffle_real_execution_via_jsonl():
    """真实 Soufflé 二进制经 Worker 子进程执行（不是 mock）。"""
    exe = souffle_adapter._exe()
    if not os.path.isfile(exe):
        pytest.skip("vendored souffle 不存在")
    program = (
        '.type Node <: symbol\n'
        '.decl edge(x: Node, y: Node)\n'
        '.decl reachable(x: Node, y: Node)\n'
        '.output reachable()\n'
        'edge("0","1").\nedge("1","2").\n'
        'reachable(x,y) :- edge(x,y).\n'
        'reachable(x,y) :- edge(x,z), reachable(z,y).\n')
    runner = WorkerRunner("w-souffle", requests=[{
        "op": "souffle", "program": program, "exe": exe,
        "env_patch": {"LD_LIBRARY_PATH": os.path.join(souffle_adapter.TP, "lib"),
                      "PATH": os.path.join(souffle_adapter.TP, "bin")},
    }], timeout_ms=20000)
    out = runner.run()
    assert out.status == COMPLETED, out.to_dict()
    frame = last_result(out.events)
    assert frame["exit_code"] == 0
    assert "0\t2" in frame["stdout"]  # 传递闭包含 0→2
    assert out.resources.wall_time_ms > 0


# ---------- L3 / L5：Artifact ----------
def test_artifact_commit_verify_and_tamper_detection(tmp_path):
    store = ArtifactStore(str(tmp_path / "arts"))
    info = store.commit("run-1", {"worker/events.jsonl": "a\nb\n",
                                  "worker/outcome.json": {"status": "COMPLETED"}},
                        metadata={"backend": "souffle"})
    assert info["status"] == "COMMITTED"
    v = store.verify("run-1")
    assert v["status"] == "PASS" and v["checked_files"] >= 3
    assert store.read_manifest("run-1")["metadata"]["backend"] == "souffle"

    with pytest.raises(FileExistsError):
        store.commit("run-1", {"x": "y"})
    with pytest.raises(ValueError):
        store.commit("run-2", {"../escape": "y"})

    with open(os.path.join(info["path"], "worker", "events.jsonl"), "w",
              encoding="utf-8") as f:
        f.write("TAMPERED\n")
    bad = store.verify("run-1")
    assert bad["status"] == "FAIL" and "worker/events.jsonl" in bad["hash_mismatches"]


# ---------- 集成：CLI 与 adapter 回归 ----------
def test_cli_worker_run_pass_and_artifact_verified(tmp_path):
    out = cmd_worker_run(_ex("reach-chain-001.json"), RunConfig(),
                         str(tmp_path / "out"))
    assert out["status"] == "PASS", out
    assert out["runner"]["status"] == COMPLETED
    assert out["runner"]["event_count"] >= 5
    assert out["runner"]["resources"]["wall_time_ms"] > 0
    assert out["result_frame"]["exit_code"] == 0
    assert out["artifact"]["verify"]["status"] == "PASS"
    assert os.path.isfile(os.path.join(out["artifact"]["path"], "worker", "events.jsonl"))


def test_souffle_adapter_still_sat_with_worker_observability():
    """接入 Worker 层后不改变已验收的求解语义。"""
    from polyglotlab.adapters import get_adapter
    from polyglotlab.frontend import load_reachability_problem
    from polyglotlab.ir import build_reachability_ir

    a = get_adapter("souffle")
    if not a.health_check()[0]:
        pytest.skip("Soufflé G3 未通过")
    ir = build_reachability_ir(load_reachability_problem(_ex("reach-chain-001.json")))
    r = a.run(a.lower(ir, RunConfig()), RunConfig())
    assert r.status == ResultStatus.SAT
    assert r.solution["witness_source"] == "platform-side-BFS-reconstruction"
    w = r.metrics["worker"]
    assert w["status"] == COMPLETED
    assert w["protocol_version"] == PROTOCOL_VERSION
    assert w["resources"]["wall_time_ms"] > 0


# ---------- 第 23 轮：默认预算 vs 故障注入，不得互相污染 ----------
def test_default_budget_covers_worker_cold_start_without_touching_fault_injection():
    """默认预算放宽只为消除 virtiofs 抖动造成的假 TIMEOUT；TIMEOUT 语义不变。"""
    from pathlib import Path

    from polyglotlab.adapters.base import DEFAULT_TIMEOUT_MS

    # 实测 Worker 单次 2.0–2.2 s，virtiofs 小文件抖动可达 325 ms/个，
    # 15 s 给连续 100+ 次调用留足余量；但绝不能把默认值写回 5 s
    assert DEFAULT_TIMEOUT_MS >= 15000
    assert RunConfig().timeout_ms == DEFAULT_TIMEOUT_MS

    # 所有故障注入都显式传小预算，与默认值解耦
    assert RunConfig(timeout_ms=0).timeout_ms == 0
    assert RunConfig(timeout_ms=400).timeout_ms == 400
    src = Path(__file__).read_text(encoding="utf-8")
    assert "timeout_ms=400, kill_grace_ms=100" in src
    assert "timeout_ms=2000" in src

    # CLI 五处 argparse 必须共用同一常量，不能残留写死的 5000
    cli = (Path(__file__).resolve().parent.parent / "src" / "polyglotlab"
           / "cli.py").read_text(encoding="utf-8")
    assert "default=DEFAULT_TIMEOUT_MS" in cli
    assert "default=5000" not in cli


def test_timeout_never_becomes_unsat_after_budget_change():
    """预算数值变了，但 TIMEOUT 绝不推断成 UNSAT 的契约一字未动。"""
    from polyglotlab.contracts import SolverResult
    from polyglotlab.diff import compare_all, compare_reachability
    from polyglotlab.frontend import load_reachability_problem
    from polyglotlab.ir import build_reachability_ir

    ir = build_reachability_ir(load_reachability_problem(_ex("reach-unreachable-001.json")))

    def mk(status, backend):
        return SolverResult("r", ir.problem_id, ir.problem_hash, {"id": backend},
                            status, None, None, {}, {"status": "NOT_APPLICABLE"}, 1, {})

    rep = compare_all(ir, [mk(ResultStatus.UNSAT, "native-bfs"),
                           mk(ResultStatus.TIMEOUT, "souffle")],
                      compare_fn=compare_reachability)
    assert rep["comparable"] is False
    assert rep["agreement"] is None
    assert "不推断为不可达" in rep["pairwise"][0]["reason"]


# ---------- 第 23 轮：探针移出 virtiofs 抖动面 ----------
def test_health_check_caches_success_and_failure_is_retryable(monkeypatch):
    """每次 solve 会做 2–3 次 health_check；成功结果必须缓存，失败绝不缓存。"""
    from polyglotlab.adapters import souffle_adapter as sa

    sa._HEALTH_CACHE.clear()
    real_run = sa.subprocess.run
    calls: list[int] = []

    def counting(*args, **kwargs):
        calls.append(1)
        return real_run(*args, **kwargs)

    monkeypatch.setattr(sa.subprocess, "run", counting)
    a = sa.SouffleAdapter()
    r1 = a.health_check()
    r2 = a.health_check()
    assert r1[0] is True, r1
    assert r2[0] is True, r2
    assert len(calls) == 1, "成功结果必须缓存，避免每次 solve 都 fork --version"

    # 失败结果不缓存：签名变化后必须重新做完整门禁
    sa._HEALTH_CACHE.clear()
    monkeypatch.setattr(sa, "SPIKE_RESULT", "/nonexistent/evidence.json")
    assert a.health_check()[0] is False
    assert len(sa._HEALTH_CACHE) == 0, "失败不得缓存，否则瞬时抖动会固化成永久 UNSUPPORTED"


def test_bootstrap_syncs_solver_assets_to_local_disk():
    """运行时副本必须在 overlay2，且 bootstrap 导出运行时根供 adapter 使用。"""
    from pathlib import Path

    src = (Path(__file__).resolve().parent.parent / "tools" / "bootstrap_env.sh").read_text(
        encoding="utf-8")
    assert "sync_solver_assets" in src
    assert "POLYGLOTLAB_RUNTIME_ROOT" in src
    assert "third_party/souffle" in src
    assert "souffle_install_result.json" in src
    adapter = (Path(__file__).resolve().parent.parent / "src" / "polyglotlab"
               / "adapters" / "souffle_adapter.py").read_text(encoding="utf-8")
    assert "_runtime_asset" in adapter and "_HEALTH_CACHE" in adapter
    assert "失败不缓存" in adapter
