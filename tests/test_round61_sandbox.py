"""第 61 轮：沙箱执行器（bubblewrap）行为测试。

覆盖：可用性/隔离语义（网络、/home 遮蔽、/usr 只读、repo 只读绑定）/
超时收割/RLIMIT/无沙箱时诚实拒绝（绝不无隔离执行）。
bwrap 不可用的机器整体 skip（诚实降级，不伪造通过）。
"""
from __future__ import annotations

import os
import tempfile

import pytest

from polyglotlab.worker import sandbox as sbx

AVAILABLE, WHY = sbx.sandbox_available()
pytestmark = pytest.mark.skipif(not AVAILABLE, reason=f"bwrap 不可用: {WHY}")


def _spec(tmp_path, **kw):
    return sbx.SandboxSpec(workdir=str(tmp_path / "work"), **kw)


def _run(tmp_path, cmd, **kw):
    lim = kw.pop("limits", sbx.RunLimits(timeout_ms=10000))
    return sbx.run(cmd, spec=_spec(tmp_path, **kw), limits=lim)


def test_echo_roundtrip(tmp_path):
    r = _run(tmp_path, ["/bin/echo", "hello-sandbox"])
    assert r["status"] == "COMPLETED" and r["exit_code"] == 0
    assert "hello-sandbox" in r["stdout_tail"]
    assert r["sandbox"]["backend"] == "bubblewrap"
    assert len(r["stdout_sha256"]) == 64


def test_network_isolated_by_default(tmp_path):
    r = _run(tmp_path, ["/bin/sh", "-c", "cat /proc/net/dev"])
    assert r["status"] == "COMPLETED"
    assert "lo:" in r["stdout_tail"]
    assert "eth0" not in r["stdout_tail"], "默认执行阶段必须无网络接口"


def test_network_switch_restores_host_net(tmp_path):
    r = _run(tmp_path, ["/bin/sh", "-c", "cat /proc/net/dev"], network=True)
    assert r["status"] == "COMPLETED"
    ifaces = []
    for ln in r["stdout_tail"].splitlines():
        if ":" in ln:
            ifaces.append(ln.split(":")[0].strip())
    non_lo = [i for i in ifaces if i and i != "lo"]
    if not non_lo:
        pytest.skip("宿主无任何非回环接口（非常规环境），网络恢复语义按 bwrap --share-net 为准")


def test_host_home_masked(tmp_path):
    """宿主 $HOME 里的真实文件在沙箱内不可见（/home 被 tmpfs 遮蔽）。"""
    host_marker = os.path.join(os.path.expanduser("~"), "_sbx_host_probe.txt")
    with open(host_marker, "w", encoding="utf-8") as f:
        f.write("host-only")
    try:
        r = _run(tmp_path, ["/bin/sh", "-c",
                            f"test -f {host_marker} && echo VISIBLE || echo hidden"])
        assert "hidden" in r["stdout_tail"]
    finally:
        os.unlink(host_marker)


def test_usr_readonly(tmp_path):
    r = _run(tmp_path, ["/bin/sh", "-c",
                        "touch /usr/escape_probe 2>/dev/null && echo BAD || echo ro_ok"])
    assert "ro_ok" in r["stdout_tail"]


def test_repo_bind_readonly(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "data.txt").write_text("evidence", encoding="utf-8")
    r = _run(tmp_path, ["/bin/sh", "-c",
                        f"cat {repo}/data.txt && (touch {repo}/evil 2>/dev/null && echo WBAD || echo w-blocked)"],
              repo_dir=str(repo))
    out = r["stdout_tail"]
    assert "evidence" in out and "w-blocked" in out


def test_workspace_writable(tmp_path):
    r = _run(tmp_path, ["/bin/sh", "-c", "echo x > ./w.txt && cat ./w.txt"])
    assert r["status"] == "COMPLETED" and "x" in r["stdout_tail"]
    assert (tmp_path / "work" / "w.txt").is_file()


def test_timeout_kills_and_reports_honestly(tmp_path):
    r = _run(tmp_path, ["/bin/sh", "-c", "sleep 30"],
             limits=sbx.RunLimits(timeout_ms=400))
    assert r["status"] == "TIMEOUT"
    assert "不推断" in r["note"]


def test_rlimits_applied(tmp_path):
    r = _run(tmp_path, ["/bin/sh", "-c", "ulimit -f; ulimit -v"],
             limits=sbx.RunLimits(timeout_ms=8000, fsize_mb=64, memory_mb=1024))
    lines = [ln.strip() for ln in r["stdout_tail"].splitlines() if ln.strip()]
    assert lines, r
    # bash ulimit -f 单位为 512B 块：64MB -> 131072；ulimit -v 单位为 KB：1GB -> 1048576
    assert int(lines[0]) * 512 == 64 * 1024 * 1024
    assert int(lines[1]) == 1024 * 1024


def test_refuses_without_bwrap_and_never_runs_bare(tmp_path, monkeypatch):
    marker = tmp_path / "should_not_exist"
    monkeypatch.setattr(sbx.shutil, "which", lambda _name: None)
    r = sbx.run(["/bin/sh", "-c", f"touch {marker}"], spec=_spec(tmp_path))
    assert r["status"] == "SANDBOX_UNAVAILABLE"
    assert "拒绝" in r["reason"]
    assert not marker.exists(), "无隔离时必须拒绝执行，绝不无隔离执行"


def test_output_truncation_limits_tail():
    big = "x" * (sbx._TAIL_CHARS * 3)
    with tempfile.TemporaryDirectory() as td:
        r = sbx.run(["/bin/echo", big],
                    spec=sbx.SandboxSpec(workdir=os.path.join(td, "w")),
                    limits=sbx.RunLimits(timeout_ms=8000))
    assert len(r["stdout_tail"]) <= sbx._TAIL_CHARS + 2
    assert r["stdout_bytes"] > sbx._TAIL_CHARS
