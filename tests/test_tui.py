"""第 34 轮：真交互式 OpenTUI 工作台验收（白皮书 7.1–7.3 / 42 / 43.6）。

真交互证据必须来自 pty，不是文本快照，也不是 headless 帧：
  - 真 TTY 启动 createCliRenderer
  - 键盘喂 Tab / 数字键 / Enter / q
  - 断言屏幕出现四面板名、后端执行结果、终端恢复 ANSI 序列
  - 退出路径 trace 含 cleanup，且不留 Python Compute Core 孤儿进程
"""
from __future__ import annotations

import json
import os
import select
import shutil
import signal
import subprocess
import sys
import time
from functools import partial
from pathlib import Path

import pytest

# pty 仅 POSIX 可用；Windows 上收集期直接跳过（第 84 轮跨平台适配）
pty = pytest.importorskip("pty")

ROOT = Path(__file__).resolve().parent.parent
TUI = ROOT / "tui"
ENTRY = "tui/src/main.ts"
PANELS = ["Token Explorer", "AST-IR", "Backend Matrix", "Run Diff"]

# 测试里所有子进程都自己断言返回码，故显式 check=False（ruff PLW1510）
_run = partial(subprocess.run, check=False)


def _tui_demo_enabled() -> bool:
    """TUI 已降级 DEPRECATED_DEMO（第 61 轮），CI 无 bun 按设计跳过。

    第 78 轮：改为显式 opt-in——仅当 bun 在 PATH **且** POLYGLOTLAB_TUI_DEMO=1 时运行。
    否则本机装了 bun 的机器会把已降级的计时演示测试跑成假红（全量负载下偶发超时）。
    """
    return shutil.which("bun") is not None and \
        os.environ.get("POLYGLOTLAB_TUI_DEMO") == "1"


def _env(**extra: str) -> dict:
    env = dict(os.environ)
    env["PYTHONPATH"] = f"{ROOT / 'src'}{os.pathsep}{env.get('PYTHONPATH', '')}"
    env.setdefault("TERM", "xterm-256color")
    env["POLYGLOTLAB_ROOT"] = str(ROOT)
    env.update(extra)
    return env


def _rpc(requests: list[dict]) -> tuple[int, list[dict], str]:
    lines = "\n".join(json.dumps(r, ensure_ascii=False) for r in requests) + "\n"
    proc = _run(
        [sys.executable, "-m", "polyglotlab.cli", "rpc"],
        input=lines, text=True, capture_output=True, cwd=str(ROOT),
        env=_env(), timeout=150)
    events = [json.loads(x) for x in proc.stdout.splitlines() if x.strip()]
    return proc.returncode, events, proc.stderr


def _envelope(request_id: str, method: str, params: dict | None = None) -> dict:
    return {"schema": "polyglotlab-jsonl-rpc/1.0", "request_id": request_id,
            "event_type": "request",
            "payload": {"method": method, "params": params or {}}}


# ---------- 7.3：JSON Lines over stdio 进程协议 ----------
def test_rpc_envelope_progress_result_and_stderr_separation():
    rc, events, err = _rpc([
        _envelope("r1", "ping"),
        _envelope("r2", "compile", {"problem": "examples/map-coloring-001.json"}),
        _envelope("r3", "run", {"problem": "examples/map-coloring-001.json",
                                "backend": "z3"}),
        _envelope("r4", "compare", {"problem": "examples/map-coloring-001.json",
                                    "backends": ["native-dfs", "z3"]}),
    ])
    assert rc == 0
    types = {e["event_type"] for e in events}
    assert {"progress", "diagnostic", "result"} <= types
    for e in events:
        assert e["schema"] == "polyglotlab-jsonl-rpc/1.0"
        assert e["request_id"].startswith("r")
        assert e["event_type"] in ("progress", "diagnostic", "result", "error")
    results = {e["request_id"]: e["payload"] for e in events
               if e["event_type"] == "result"}
    assert results["r1"]["data"]["pong"] is True
    assert results["r2"]["data"]["ir"]["ir_schema_version"] == "graph-ir/1.0"
    assert results["r3"]["data"]["status"] == "SAT"
    assert results["r3"]["data"]["verification"]["status"] != "PENDING"
    assert results["r4"]["data"]["differential"]["agreement"] is True
    # stdout 只有协议流；日志只在 stderr
    assert "[compute-core]" in err
    assert all("payload" in e for e in events)


def test_rpc_invalid_json_and_unknown_method_are_loud():
    proc = _run(
        [sys.executable, "-m", "polyglotlab.cli", "rpc"],
        input="not-json\n" + json.dumps(_envelope("r9", "nope")) + "\n",
        text=True, capture_output=True, cwd=str(ROOT), env=_env(), timeout=60)
    events = [json.loads(x) for x in proc.stdout.splitlines() if x.strip()]
    codes = [e["payload"].get("code") for e in events
             if e["event_type"] == "error"]
    assert "INVALID_JSON" in codes
    assert "UNKNOWN_METHOD" in codes
    assert proc.returncode == 0   # 单条坏包不杀服务，43.1 I-B 不静默继续


def test_rpc_cancel_is_cooperative_not_state_folding():
    """cancel 命中后 run 回 cancelled=true，绝不折叠成 TIMEOUT / UNSAT。"""
    rc, events, _ = _rpc([
        {"schema": "polyglotlab-jsonl-rpc/1.0", "request_id": "c0",
         "event_type": "cancel", "payload": {"target_request_id": "c1"}},
        _envelope("c1", "run", {"problem": "examples/map-coloring-001.json",
                                "backend": "z3"}),
    ])
    assert rc == 0
    payloads = [e["payload"] for e in events if e["event_type"] == "result"]
    assert any(p.get("cancelled_ack") for p in payloads)
    cancelled = [p for p in payloads if p.get("cancelled") is True]
    assert cancelled, "被取消的请求必须显式回 cancelled"
    dumped = json.dumps(payloads)
    assert '"status": "TIMEOUT"' not in dumped
    assert '"status": "UNSAT"' not in dumped
    assert cancelled[0]["cancelled"] is True


def test_rpc_doctor_and_evidence_methods():
    rc, events, _ = _rpc([_envelope("d1", "doctor"), _envelope("d2", "evidence"),
                          _envelope("d3", "backends")])
    assert rc == 0
    results = {e["request_id"]: e["payload"]["data"] for e in events
               if e["event_type"] == "result"}
    assert "native-dfs" in results["d1"]["backends"]
    assert results["d1"]["backends"]["z3"]["ok"] is True
    assert results["d2"]["count"] >= 5
    assert "clingo" in results["d2"]["cards"] or any("clingo" in c for c in results["d2"]["cards"])
    assert "clingo" in results["d3"]["backends"]


# ---------- G4：headless 帧（不能替代真交互） ----------
def test_opentui_headless_frame_contains_all_panels():
    if not _tui_demo_enabled():
        pytest.skip("TUI 已降级 DEPRECATED_DEMO：需 bun 在 PATH 且 POLYGLOTLAB_TUI_DEMO=1")
    proc = _run(
        ["bun", "src/headless.ts"], cwd=str(TUI), env=_env(),
        capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr
    d = json.loads(proc.stdout.strip().splitlines()[-1])
    assert d["status"] == "PASS"
    assert d["headless_no_tty"] is True
    assert d["frame_width"] == 100
    assert d["panels_missing"] == []
    assert d["panels_expected"] == PANELS
    assert d["renderer_disposed"] is True
    assert d["has_header"] and d["has_footer"]


# ---------- 真交互式：pty + 键盘 + 生命周期 ----------
def _pty_session(keys: list[tuple[float, bytes]], trace: Path,
                 total: float = 32.0) -> tuple[subprocess.Popen, str, int | None]:
    """在伪终端里跑 sh -c wrapper（沙盒 subreaper 下 bun 直接作为 Popen
    子进程会留 zombie 无法 reap；shell wrapper 给出可靠退出码）。"""
    master, slave = pty.openpty()
    env = _env(POLYGLOTLAB_TUI_TRACE=str(trace))
    cmd = ["sh", "-c", f"bun {ENTRY}; echo \"SHELL_DONE=$?\""]
    proc = subprocess.Popen(cmd, cwd=str(ROOT), stdin=slave, stdout=slave,
                            stderr=slave, env=env, close_fds=True)
    os.close(slave)
    out: list[bytes] = []
    start = time.monotonic()
    idx = 0
    while time.monotonic() - start < total:
        if idx < len(keys) and time.monotonic() - start >= keys[idx][0]:
            try:
                os.write(master, keys[idx][1])
            except OSError:
                pass
            idx += 1
        readable, _, _ = select.select([master], [], [], 0.2)
        if readable:
            try:
                out.append(os.read(master, 65536))
            except OSError:
                break
        if proc.poll() is not None:
            # 退出后把管道余量读完
            try:
                while True:
                    readable, _, _ = select.select([master], [], [], 0.1)
                    if not readable:
                        break
                    out.append(os.read(master, 65536))
            except OSError:
                pass
            break
    os.close(master)
    return proc, b"".join(out).decode(errors="replace"), proc.poll()


def test_real_tty_interaction_and_renderer_cleanup(tmp_path):
    """真 TTY：键盘切面板 → 执行后端 → 差分 → q 退出 → 终端恢复。"""
    if not _tui_demo_enabled():
        pytest.skip("TUI 已降级 DEPRECATED_DEMO：需 bun 在 PATH 且 POLYGLOTLAB_TUI_DEMO=1")
    trace = tmp_path / "tui_trace.jsonl"
    keys = [
        (3.0, b"\t"),        # Token Explorer → AST-IR
        (4.2, b"3"),          # 直选 Backend Matrix
        (5.0, b"\r"),        # Enter → run
        (11.0, b"4"),         # Run Diff
        (11.8, b"\r"),       # Enter → compare
        (20.0, b"q"),         # 退出
    ]
    def rpc_pids() -> set:
        out = _run(["ps", "-eo", "pid,args"], capture_output=True,
                            text=True).stdout
        return {l.strip().split(None, 1)[0] for l in out.splitlines()
                if len(l.strip().split(None, 1)) == 2
                and l.strip().split(None, 1)[1] == "python3 -m polyglotlab.cli rpc"}
    before = rpc_pids()
    proc, screen, rc = _pty_session(keys, trace, total=34.0)
    # 真交互：四个面板都进过屏幕
    assert all(name in screen for name in PANELS), "四面板未全部渲染"
    assert "PolyglotLab TUI" in screen
    assert "OpenTUI Core" in screen
    # Enter 触发 Python 计算核心，结果真的回到屏幕
    assert "SAT" in screen
    assert "comparable" in screen
    # 7.3：所有退出路径销毁 renderer 并恢复终端
    assert "\x1b[?1049l" in screen, "未离开 alternate screen"
    assert "\x1b[?25h" in screen, "未恢复光标"
    assert "SHELL_DONE=0" in screen
    assert rc == 0
    events = [json.loads(x) for x in trace.read_text(encoding="utf-8").splitlines()
              if x.strip()]
    kinds = [e["event"] for e in events]
    assert "ready" in kinds and "cleanup" in kinds
    assert "panel_switch" in kinds and kinds.count("execute") >= 2
    assert any(e.get("reason", "").startswith("key:q") for e in events)
    assert any(e.get("protocol_events", 0) >= 4 for e in events)
    # 13.4：不留 Compute Core 孤儿
    orphans = rpc_pids() - before
    assert not orphans, f"本次会话残留 Compute Core 孤儿进程: {orphans}"
    if proc.poll() is None:
        proc.send_signal(signal.SIGKILL)


def test_no_tty_degrades_to_explicit_error():
    """9.1：无 TTY 时普通 CLI 子命令仍可运行；TUI 明确报错而不是假交互。"""
    if not _tui_demo_enabled():
        pytest.skip("TUI 已降级 DEPRECATED_DEMO：需 bun 在 PATH 且 POLYGLOTLAB_TUI_DEMO=1")
    p1 = _run(["bun", ENTRY], cwd=str(ROOT), env=_env(),
                        capture_output=True, text=True, timeout=60)
    assert p1.returncode == 2
    assert "NO_TTY" in (p1.stderr + p1.stdout)
    p2 = _run([sys.executable, "-m", "polyglotlab.cli", "ui"],
                        cwd=str(ROOT), env=_env(), capture_output=True,
                        text=True, timeout=60)
    assert p2.returncode == 2
    assert "NO_TTY" in p2.stderr
    assert "fallback" in p2.stderr
    # 无 TTY 下普通 CLI 仍可运行
    p3 = _run([sys.executable, "-m", "polyglotlab.cli", "doctor"],
                        cwd=str(ROOT), env=_env(), capture_output=True,
                        text=True, timeout=60)
    assert p3.returncode == 0 and "capability_registry" in p3.stdout


def test_normal_cli_still_works_after_tui_addition():
    proc = _run(
        [sys.executable, "-m", "polyglotlab.cli", "compile",
         "examples/map-coloring-001.json"], cwd=str(ROOT), env=_env(),
        capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0
    assert json.loads(proc.stdout)["ir_schema_version"] == "graph-ir/1.0"


# ---------- 供应链 / 证据卡 ----------
def test_tui_lock_and_exclusion_rules():
    lock = (TUI / "bun.lock").read_text(encoding="utf-8")
    assert "@opentui/core" in lock and "0.9.17" in lock
    pkg = json.loads((TUI / "package.json").read_text(encoding="utf-8"))
    assert pkg["dependencies"]["@opentui/core"] == "0.9.17"
    gate = (ROOT / "tools" / "g6_release.py").read_text(encoding="utf-8")
    assert '"node_modules"' in gate
    assert "node_modules/" in (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert (TUI / "src" / "main.ts").is_file()
    assert (TUI / "src" / "protocol.ts").is_file()
    assert (TUI / "src" / "headless.ts").is_file()


def test_opentui_evidence_card_now_integrated():
    card = (ROOT / "backend-references" / "opentui.yaml").read_text(
        encoding="utf-8")
    assert "status: INTEGRATED" in card
    assert "G4" in card and "G5" in card and "G6" in card
    assert "RUNTIME_UNSUPPORTED" in card  # Node 路径负例保留，不外推
    assert "JSONL" in card or "jsonl" in card


def test_registry_marks_opentui_integrated():
    from polyglotlab.layers.registry import default_registry
    comp = {c["name"]: c for c in
            default_registry().manifest()["components"]}
    assert comp["opentui"]["state"] == "INTEGRATED"
    assert "bun" in comp["opentui"]["evidence"].lower()
    assert comp["egglog"]["state"] == "REJECTED"


def test_bun_lock_is_reproducible():
    """bun install --frozen-lockfile 不改 lock（精确版本 + integrity）。"""
    if not _tui_demo_enabled():
        pytest.skip("TUI 已降级 DEPRECATED_DEMO：需 bun 在 PATH 且 POLYGLOTLAB_TUI_DEMO=1")
    before = (TUI / "bun.lock").read_bytes()
    proc = _run(["bun", "install", "--frozen-lockfile"],
                          cwd=str(TUI), env=_env(), capture_output=True,
                          text=True, timeout=180)
    assert proc.returncode == 0, proc.stderr
    assert (TUI / "bun.lock").read_bytes() == before
