"""第 58 轮：CI 门禁 / 中等规模基准 / git 提交绑定 / 哈希锁。

结构（对应审计发现的三件事）：
1. `.github/workflows/ci.yml` + `tools/local_ci.sh` —— 自动化门禁落盘；
2. `benchmarks/medium_bench.py` —— n≥100 已知真值正确性基准（诚实分支断言）；
3. `tools/vcs_binding.py` + `requirements.lock.hashes.txt` —— 提交绑定与 --require-hashes。

纪律：基准里超时/缺后端一律走诚实分支断言；不为通过而放松标准。
"""
from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from polyglotlab.adapters import get_adapter

_HEX64 = re.compile(r"[0-9a-f]{64}\Z")


def _load_bench():
    spec = importlib.util.spec_from_file_location(
        "medium_bench", ROOT / "benchmarks" / "medium_bench.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _git_ok() -> bool:
    p = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT,
                       capture_output=True, text=True, check=False)
    return p.returncode == 0


# ---------- 1. CI 自动化门禁 ----------
def test_ci_workflow_and_local_runner_exist():
    wf = ROOT / ".github" / "workflows" / "ci.yml"
    assert wf.is_file(), "缺少 CI 工作流"
    text = wf.read_text(encoding="utf-8")
    assert "require-hashes" in text and "pytest" in text
    assert "ruff==0.17.6" in text and "mypy==1.18.2" in text
    local = ROOT / "tools" / "local_ci.sh"
    assert local.is_file(), "缺少开发机本地 CI"
    ltext = local.read_text(encoding="utf-8")
    assert "claim_gate" in ltext and "pytest" in ltext


# ---------- 2. 哈希锁 ----------
def test_hash_lock_covers_full_closure(tmp_path):
    import gen_hash_lock as g
    lines, problems = g.build()
    assert not problems, problems
    recs = g.closure_records()
    assert len(lines) == len(recs) >= 32
    roots = {g._norm(n) for n, _ in g.lock_roots()}
    covered = set()
    for line in lines:
        m = re.match(r"^([A-Za-z0-9_.-]+)==([^\s]+) --hash=sha256:([0-9a-f]{64})$", line)
        assert m, f"非法哈希行: {line}"
        covered.add(g._norm(m.group(1)))
    assert roots <= covered, f"锁文件根未全覆盖: {roots - covered}"
    out = tmp_path / "hl.txt"
    assert g.main(["--out", str(out)]) == 0
    assert out.read_text(encoding="utf-8").count("--hash=sha256:") >= 32


def test_committed_hash_lock_is_fresh():
    """已提交的 requirements.lock.hashes.txt 必须与生成器输出一致（防手改漂移）。"""
    import gen_hash_lock as g
    committed = (ROOT / "requirements.lock.hashes.txt").read_text(encoding="utf-8")
    lines, problems = g.build()
    assert not problems
    for line in lines:
        assert line in committed, f"已提交哈希锁缺少: {line}"


# ---------- 3. git 提交绑定 ----------
@pytest.mark.skipif(not _git_ok(), reason="非 git 仓库（解包分发树）")
def test_vcs_binding_binds_commit_and_dirty_flag(tmp_path):
    import vcs_binding as v
    out = tmp_path / "vcs.json"
    assert v.main(["--out", str(out)]) == 0
    d = json.loads(out.read_text(encoding="utf-8"))
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT,
                          capture_output=True, text=True, check=True).stdout.strip()
    assert d["commit"] == head
    assert isinstance(d["dirty"], bool)
    assert _HEX64.fullmatch(d["source_tree_sha256"])
    assert d["source_tree_files"] > 0
    # dirty 标志必须与 git 现场一致
    st = subprocess.run(["git", "status", "--porcelain", "-uall"], cwd=ROOT,
                        capture_output=True, text=True, check=True).stdout
    assert d["dirty"] == bool(st.strip())


# ---------- 4. 中等规模基准 ----------
BENCH_SKIP = not (get_adapter("z3").health_check()[0]
                  and get_adapter("ortools").health_check()[0])


@pytest.mark.skipif(BENCH_SKIP, reason="z3/ortools 未安装")
def test_medium_bench_known_truth_and_honesty(tmp_path):
    bench = _load_bench()
    d = bench.run(z3_ms=15000, ortools_ms=15000, native_ms=3000)
    assert d["schema"] == "polyglotlab-medium-bench/1.0"
    assert len(d["cases"]) == 2
    by_case = {c["case"]: c for c in d["cases"]}

    # A. DSJC125.1 k=2：真值 UNSAT（BFS 找出奇环，独立于求解器）
    a = by_case["DSJC125.1-k2"]
    assert a["nodes"] == 125 and a["expected"] == "UNSAT"
    assert a["bipartite_check"]["bipartite"] is False  # 真值依据成立
    statuses = {b["backend"]: b["status"] for b in a["backends"]}
    # 每个完成的路径都必须是 UNSAT；超时必须如实记 TIMEOUT
    for b in a["backends"]:
        assert b["status"] in ("SAT", "UNSAT", "TIMEOUT", "UNAVAILABLE"), b
        if b["status"] == "UNSAT":
            assert b["verification_status"] == "PASS"
            assert b["evidence_level"] in ("V4", "V2")
    assert "SAT" not in statuses.values(), "真值 UNSAT 下出现 SAT 即为矛盾"
    if statuses.get("z3") == "UNSAT" and statuses.get("ortools") == "UNSAT":
        assert a["differential"]["comparable"] is True
        assert a["differential"]["agreement"] is True
    if (ROOT / "third_party/cadical/bin/cadical").is_file() and \
            (ROOT / "third_party/drat-trim/bin/drat-trim").is_file():
        assert a["drat_machine_check"] == "PASS", "k=2 UNSAT 应可被 DRAT 机检"
    assert a["verdict"] in ("CONSISTENT", "CONSISTENT_SINGLE_PATH")

    # B. planted k5 n=100：真值 SAT（植入见证）
    b_case = by_case["planted-k5-n100"]
    assert b_case["nodes"] == 100 and b_case["expected"] == "SAT"
    for bk in b_case["backends"]:
        assert bk["status"] in ("SAT", "UNSAT", "TIMEOUT", "UNAVAILABLE")
        if bk["status"] == "SAT":
            assert bk["verification_status"] == "PASS"
            assert bk["evidence_level"] in ("V1", "V2")
    assert "UNSAT" not in {bk["status"] for bk in b_case["backends"]}
    sat_backends = [bk for bk in b_case["backends"] if bk["status"] == "SAT"]
    assert len(sat_backends) >= 2, "至少两条路径应完成 SAT"
    assert b_case["verdict"] in ("CONSISTENT", "CONSISTENT_SINGLE_PATH")


@pytest.mark.skipif(BENCH_SKIP, reason="z3/ortools 未安装")
def test_committed_bench_result_matches_schema():
    """已提交基准结果是本机快照：结构必须完整（耗时字段不比较）。"""
    p = ROOT / "benchmarks" / "results" / "medium_bench_result.json"
    if not p.is_file():
        pytest.skip("基准结果尚未生成：python3 benchmarks/medium_bench.py")
    d = json.loads(p.read_text(encoding="utf-8"))
    assert d["schema"] == "polyglotlab-medium-bench/1.0"
    cases = {c["case"] for c in d["cases"]}
    assert cases == {"DSJC125.1-k2", "planted-k5-n100"}
    for c in d["cases"]:
        assert c["verdict"].startswith("CONSISTENT")
        assert _HEX64.fullmatch(c["instance_sha256"])
