"""第 77 轮：外部全量审计发现的缺陷回归（逐条修复，逐条守）。

每条用例对应一处「修复前会产出错误结论或会静默失败」的现场：
- clingo 零模型 → 曾被判 UNSAT（不确定写成确定，最严重）
- native-bfs 预算耗尽 → 曾以异常形式冒出，与 native-dfs 不对称
- egraph 重写在迭代中扩容列表 → 语义不确定
- adapter.cleanup() 失败 → 曾被 `except Exception: pass` 裸吞
- manifest 的 git_commit → 曾硬编码「本沙盒没有 git 仓库」，现场即为假
- OpenTUI 状态 → workbench 与 registry / 证据卡互相矛盾
"""
from __future__ import annotations

import os
import sys
import types

import polyglotlab.adapters.clingo_adapter as ca
from polyglotlab import cli, layers
from polyglotlab.adapters.base import RunConfig
from polyglotlab.contracts import REACHABILITY_IR_VERSION, ReachabilityIR, ResultStatus
from polyglotlab.layers.egraph import EGraph

ROOT = os.path.join(os.path.dirname(__file__), "..")


# ── clingo：零模型 ≠ UNSAT ──────────────────────────────────────────
class _SolveResult:
    def __init__(self, satisfiable, exhausted=True):
        self.satisfiable = satisfiable
        self.exhausted = exhausted


class _Handle:
    def __init__(self, symbols, solve_result):
        self._symbols = symbols
        self._result = solve_result

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def __iter__(self):
        return iter(self._symbols)

    def get(self):
        return self._result


def _install_fake_clingo(monkeypatch, solve_result):
    class _Ctl:
        def __init__(self, *a, **k):
            self.configuration = types.SimpleNamespace(
                solve=types.SimpleNamespace(time_limit=0))

        def add(self, *a, **k):
            pass

        def ground(self, *a, **k):
            pass

        def solve(self, **k):
            return _Handle([], solve_result)

    fake = types.ModuleType("clingo")
    fake.Control = _Ctl
    monkeypatch.setitem(sys.modules, "clingo", fake)


def _run_clingo(monkeypatch, solve_result):
    from polyglotlab.frontend import load_problem
    from polyglotlab.ir import build_ir

    _install_fake_clingo(monkeypatch, solve_result)
    adapter = ca.ClingoAdapter()
    prob = load_problem(os.path.join(ROOT, "examples", "map-coloring-001.json"))
    ir = build_ir(prob)
    model = adapter.lower(ir, RunConfig(timeout_ms=60000))
    return adapter.run(model, RunConfig(timeout_ms=60000))


def test_clingo_unknown_zero_models_is_unknown_not_unsat(monkeypatch):
    """旧写法 `if not models: UNSAT` —— UNKNOWN 的零模型曾被记成 UNSAT。"""
    res = _run_clingo(monkeypatch, _SolveResult(satisfiable=None, exhausted=False))
    assert res.status is ResultStatus.UNKNOWN
    assert res.status is not ResultStatus.UNSAT
    assert any(d["diagnostic_id"] == "ASP002" for d in res.diagnostics)
    assert res.metrics["clingo_satisfiable"] is None


def test_clingo_unsat_requires_exhausted_search(monkeypatch):
    res = _run_clingo(monkeypatch, _SolveResult(satisfiable=False, exhausted=True))
    assert res.status is ResultStatus.UNSAT
    # UNSAT 仍须平台侧独立佐证：ASP001 必须在
    assert any(d["diagnostic_id"] == "ASP001" for d in res.diagnostics)


def test_clingo_unsatisfiable_but_not_exhausted_is_unknown(monkeypatch):
    res = _run_clingo(monkeypatch, _SolveResult(satisfiable=False, exhausted=False))
    assert res.status is ResultStatus.UNKNOWN


def test_clingo_sat_without_model_is_error(monkeypatch):
    res = _run_clingo(monkeypatch, _SolveResult(satisfiable=True, exhausted=True))
    assert res.status is ResultStatus.ERROR
    assert any(d["diagnostic_id"] == "ASP003" for d in res.diagnostics)


# ── native-bfs：预算耗尽 → TIMEOUT，不冒异常 ────────────────────────
def _reach_ir(n: int = 6) -> ReachabilityIR:
    nodes = tuple(f"n{i}" for i in range(n))
    edges = tuple((nodes[i], nodes[i + 1]) for i in range(n - 1))
    return ReachabilityIR(
        domain_name="reachability",
        ir_schema_version=REACHABILITY_IR_VERSION,
        problem_id="round77-reach",
        problem_hash="sha256:round77",
        semantic_contract_hash="sha256:round77-contract",
        nodes=nodes,
        edges=edges,
        source=nodes[0],
        target=nodes[-1],
        mode="decision",
        seed=20261207,
        source_provenance={"source": "synthetic/round77"},
    )


def test_native_bfs_budget_exhaustion_maps_to_timeout():
    from polyglotlab.adapters.native_bfs import NativeBFSAdapter

    ir = _reach_ir(6)
    ad = NativeBFSAdapter()
    cfg = RunConfig(timeout_ms=60000, max_nodes_explored=1)
    res = ad.run(ad.lower(ir, cfg), cfg)   # 修复前：BudgetExceeded 直接冒出
    assert res.status is ResultStatus.TIMEOUT
    assert res.status is not ResultStatus.UNSAT
    assert res.metrics["budget_exhausted"] is True
    assert any(d["diagnostic_id"] == "T001" for d in res.diagnostics)


def test_native_bfs_within_budget_still_finds_path():
    from polyglotlab.adapters.native_bfs import NativeBFSAdapter

    ir = _reach_ir(4)
    ad = NativeBFSAdapter()
    cfg = RunConfig(timeout_ms=60000)
    res = ad.run(ad.lower(ir, cfg), cfg)
    assert res.status is ResultStatus.SAT
    assert res.solution["path"] == ["n0", "n1", "n2", "n3"]
    assert res.metrics["budget_exhausted"] is False


# ── egraph：迭代中不扩容列表 ───────────────────────────────────────
def test_egraph_mul_zero_terminates_and_bounded_growth():
    eg = EGraph()
    x = eg.num(5)
    z = eg.num(0)
    m = eg.mul(x, z)
    before = len(eg._nodes)
    rw = eg.rewrite(m)
    assert rw["status"] == "PASS"
    assert "mul_zero" in rw["rules_applied"]
    # 每轮至多新增 1 个 num(0)；若边迭代边扩容，增长会随 enumerate 失稳
    assert len(eg._nodes) - before <= 8
    ex = eg.extract(m)
    assert ex["status"] == "PASS" and ex["cost"] >= 1


# ── cleanup：失败必须留痕 ─────────────────────────────────────────
def test_cleanup_failure_is_reported_not_swallowed():
    class _Bad:
        def cleanup(self):
            raise RuntimeError("cleanup-boom")

    warn = cli._cleanup_warning(_Bad())
    assert warn and "cleanup-boom" in warn and "RuntimeError" in warn


def test_cleanup_success_returns_none():
    class _Ok:
        def cleanup(self):
            return None

    assert cli._cleanup_warning(_Ok()) is None


def test_pipeline_surfaces_cleanup_failure_in_diagnostics(tmp_path, monkeypatch):
    real = cli.get_adapter

    class _Wrap:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def cleanup(self):
            raise RuntimeError("cleanup-boom")

    monkeypatch.setattr(cli, "get_adapter", lambda bid: _Wrap(real(bid)))
    out = cli.execute(os.path.join(ROOT, "examples", "map-coloring-001.json"),
                      "native-dfs", RunConfig(timeout_ms=60000),
                      out_root=str(tmp_path))
    diags = out["result"].diagnostics
    assert any(d["diagnostic_id"] == "C002" and "cleanup-boom" in d["message"]
               for d in diags), diags


# ── manifest：git_commit 不再是硬编码假话 ─────────────────────────
def test_git_commit_is_real_or_explicitly_unavailable():
    from polyglotlab.experiment import _git_commit

    v = _git_commit()
    assert v
    assert "construction sandbox has no git repository" not in v
    assert v.startswith("UNVERIFIED") or len(v.split("-")[0]) >= 7


# ── OpenTUI：workbench 与 registry 口径一致 ───────────────────────
def test_workbench_boundary_agrees_with_registry():
    snap = layers.workbench.render({"tokens": []})
    boundary = " ".join(snap["honest_boundary"])
    assert "G3_SPIKE_PASS_NOT_INTEGRATED" not in boundary
    comps = layers.registry.default_registry().manifest()["components"]
    state = next(c["state"] for c in comps if c["name"] == "opentui")
    assert state == "INTEGRATED"
    assert "已接入" in boundary
    # 仍须保留 Node 26 的实测负例，不能靠改文案把负例抹掉
    assert "RUNTIME_UNSUPPORTED" in boundary
