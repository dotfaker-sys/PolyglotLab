"""第 39 轮：运行时目录搬出 /tmp，且归档必须含全部锁定包。

用户：「能避免不在那个区装东西就不装，你不会换位置吗？不要在 Tep 区装」。
本轮固定旧结论被推翻后的事实，防止以后又悄悄改回 /tmp。
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest  # 第48轮:制品缺失skip守卫

ROOT = Path(__file__).resolve().parent.parent
WS = ROOT.parent
BOOT = ROOT / "tools" / "bootstrap_env.sh"
ENV_HOME = WS / ".polyglotlab_env"


def _sh(*args: str) -> tuple[int, str, str]:
    # 第 56 轮：把当前解释器目录前置到 PATH，并用 POLYGLOTLAB_PYTHON 注入绝对路径，
    # 使 bootstrap_env.sh 的自检与 pip 重装都用启动测试的同一个解释器。否则用 3.12
    # 解释器起 pytest、脚本内部却解析到 PATH 里的系统 3.11，按 cp312 锁重装即失败。
    env = os.environ.copy()
    exe = os.path.realpath(sys.executable)
    env["PATH"] = os.path.dirname(exe) + os.pathsep + env.get("PATH", "")
    env["POLYGLOTLAB_PYTHON"] = exe
    r = subprocess.run(["sh", str(BOOT), *args], cwd=ROOT, env=env,
                       capture_output=True, text=True, check=False)
    return r.returncode, r.stdout, r.stderr


def test_runtime_base_is_not_tmp_by_default():
    src = BOOT.read_text(encoding="utf-8")
    assert 'RUNTIME_BASE="${POLYGLOTLAB_RUNTIME_BASE:-/var/tmp}"' in src
    assert 'RUNTIME_ROOT="$RUNTIME_BASE/polyglotlab_runtime"' in src
    # 旧写法不能再出现
    assert '${TMPDIR:-/tmp}/polyglotlab_runtime' not in src
    assert '"$TMPDIR"' not in src


def test_bootstrap_exports_runtime_outside_tmp():
    # requirements.lock.txt 的 networkx==3.7 隐含 Python >=3.12；
    # 干净克隆若无预置归档，3.11 主机会在按锁重装时失败——环境不符，非脚本缺陷。
    import sys as _sys
    if _sys.version_info < (3, 12):  # noqa: UP036 - 施工机实际可能低于锁文件要求的 3.12，必须真检测
        pytest.skip("BOOTSTRAP_NEEDS_PY312: 锁文件 networkx==3.7 需 Python>=3.12；"
                    "本环境 3.11 且无预置归档，跳过后由 test_runtime_base_is_not_tmp_by_default 守住路径语义")
    rc, out, err = _sh()
    assert rc == 0, err
    assert "export POLYGLOTLAB_RUNTIME_BASE=/var/tmp" in out
    assert "export POLYGLOTLAB_RUNTIME_ROOT=/var/tmp/polyglotlab_runtime" in out
    assert "/tmp/polyglotlab_runtime" not in out.replace(
        "/var/tmp/polyglotlab_runtime", "")
    assert "export POLYGLOTLAB_DEPS=/var/tmp/polyglotlab_runtime/deps" in out


def test_no_hardcoded_absolute_paths_in_bootstrap():
    # 制品不得夹带本机绝对路径（第 12/18/21 轮反复守住的纪律）
    src = BOOT.read_text(encoding="utf-8")
    for bad in ("/tmp/pl_deps", "/data/workspace/polyglotlab",
                "/opt/yb/runtimes", "/tmp/polyglotlab_runtime/deps"):
        assert bad not in src, bad


def test_bootstrap_interpreter_is_injectable_not_hardcoded():
    """第 56 轮：自检与三处 pip 重装不得写死 python3，须走可注入的解释器变量。

    否则 3.12 解释器起 pytest、脚本内部仍解析到系统 3.11 时，按 cp312 wheel
    锁重装失败（评审核实 bootstrap_env.sh 根因）。默认 python3 兼容仍在，但
    必须存在 POLYGLOTLAB_PYTHON 注入点且运行命令都引用它。
    """
    src = BOOT.read_text(encoding="utf-8")
    assert 'PYTHON_BIN="${POLYGLOTLAB_PYTHON:-python3}"' in src
    # 自检与三处安装都必须用变量，不得再出现裸 `python3 -m` / `python3 -c`
    assert "python3 -c" not in src
    assert "python3 -m pip" not in src
    assert '"$PYTHON_BIN" -c' in src
    assert src.count('"$PYTHON_BIN" -m pip') == 3


def test_runtime_ok_covers_all_new_dependencies():
    src = BOOT.read_text(encoding="utf-8")
    # 旧自检只查 z3/ortools/pytest/cryptography，导致第 22 轮归档缺
    # duckdb/clingo/pyarrow 却「看起来恢复成功」
    for name in ("z3", "ortools", "pytest", "cryptography",
                 "duckdb", "clingo", "pyarrow"):
        assert name in src.split("runtime_ok()")[1].split("return 0")[0], name


def test_archive_contains_all_new_packages():
    if not (ENV_HOME / "runtime.tar.zst").is_file():
        pytest.skip("RUNTIME_ARCHIVE_ABSENT: WS 级离线归档不在干净克隆；跑 tools/bootstrap_env.sh 可重建")
    archive = ENV_HOME / "runtime.tar.zst"
    sums = ENV_HOME / "RUNTIME.sha256"
    assert archive.is_file() and sums.is_file()
    expect = sums.read_text(encoding="utf-8").split()[0]
    h = hashlib.sha256()
    with archive.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    assert h.hexdigest() == expect
    r = subprocess.run(["tar", "--zstd", "-tf", str(archive)],
                       capture_output=True, text=True, check=False)
    assert r.returncode == 0
    names = r.stdout
    for pkg in ("duckdb", "clingo", "pyarrow"):
        assert f"deps/{pkg}-" in names, f"归档缺 {pkg}"


def test_archive_and_marker_live_outside_tmp():
    if not ENV_HOME.is_dir():
        pytest.skip("RUNTIME_ENV_HOME_ABSENT: WS 级环境目录不在干净克隆")
    assert ENV_HOME.is_dir() and str(ENV_HOME).startswith(str(WS))
    marker = Path("/var/tmp/.polyglotlab_runtime_marker")
    if marker.is_file():
        assert "/var/tmp" in marker.read_text(encoding="utf-8")


def test_cross_session_persistence_is_documented_not_claimed():
    cov = json.loads((ROOT / "spikes" / "round39_coverage.json").read_text(
        encoding="utf-8"))
    assert cov["persistent_archive_cross_session"] == "VERIFIED"
    assert cov["var_tmp_cross_session"] == "PENDING_NEXT_SESSION"
    assert any("PENDING" in x or "待下轮复核" in x or "无法自证" in x
               for x in cov["honest_boundary"])
    assert cov["runtime_base"] == "/var/tmp"
    assert cov["tmp_runtime_removed"] is True


def test_three_level_fallback_is_documented():
    src = BOOT.read_text(encoding="utf-8")
    assert "restore" in src and "build_and_pack" in src
    assert "三级回退" in src
    assert "POLYGLOTLAB_RUNTIME_BASE" in src
