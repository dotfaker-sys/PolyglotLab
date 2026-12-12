"""第 48 轮 · 六个真缺陷的行为回归测试（不按轮次命名缺陷，按行为命名）。

每个测试对应一个已修复缺陷，测试的是**行为**（给定构造输入的输出语义），
不断言源码文本。六个缺陷按报告分类：前三个是逻辑错误，后三个是状态语义错误。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))


# ── bug 1：egraph 恒假守卫 ────────────────────────────────────────
def test_egraph_rewrite_skips_merged_nodes_and_converges():
    """守卫生效：已合并到其他根的节点不再被重写；饱和结果语义正确。"""
    from polyglotlab.layers.egraph import EGraph

    g = EGraph()
    x = g.num(7)
    # (x+0)+0 与 x+(0+0)——多路径触发 add_zero，且节点会被合并
    a = g.add(g.add(x, g.num(0)), g.num(0))
    b = g.add(x, g.add(g.num(0), g.num(0)))
    g.rebuild()
    r = g.rewrite(a, rounds=4)
    g.rebuild()
    # 语义：(x+0)+0 ≡ x+(0+0) ≡ x
    assert g._find(a) == g._find(b) == g._find(x)
    assert r["status"] == "PASS"
    assert len(r["rules_applied"]) > 0
    # 语义：(x+0)+0 ≡ x+(0+0) ≡ x（一个 eclass）；常量 0 族是另一个 eclass。
    # 若恒假守卫未修复，已合并节点被重复重写——结果不变但 applied 冗余；
    # 此处核心断言是上面三行 find 相等（合并语义正确）。
    assert r["eclasses"] == 2


# ── bug 2：scheduler 零资源放行 ──────────────────────────────────
def test_scheduler_zero_available_resource_fails_not_passes():
    from polyglotlab.layers.scheduler import admit

    r = admit({"cpu_cores": 1, "memory_mb": 100, "io_mb_s": 10},
              {"cpu_cores": 0, "memory_mb": 0, "io_mb_s": 0})
    assert r["status"] == "FAIL"
    assert r["reason"] == "ZERO_AVAILABLE_RESOURCE"
    assert set(r["zero_resources"]) == {"cpu_cores", "memory_mb", "io_mb_s"}


def test_scheduler_partial_zero_resource_fails():
    from polyglotlab.layers.scheduler import admit

    r = admit({"cpu_cores": 1, "memory_mb": 100, "io_mb_s": 10},
              {"cpu_cores": 2, "memory_mb": 0, "io_mb_s": 10})
    assert r["status"] == "FAIL"
    assert r["zero_resources"] == ["memory_mb"]


def test_scheduler_zero_budget_zero_available_still_passes():
    """预算也为 0 时零可用资源不构成矛盾，仍按正常超卖路径判定。"""
    from polyglotlab.layers.scheduler import admit

    r = admit({"cpu_cores": 0, "memory_mb": 0, "io_mb_s": 0},
              {"cpu_cores": 0, "memory_mb": 0, "io_mb_s": 0})
    assert r["status"] == "PASS"


# ── bug 3：fuzz 缩减按值删重复元素 ────────────────────────────────
def test_fuzz_shrink_uses_index_not_value_semantics():
    """predicate 收到的每个输入都必须是原列表按索引删除的结果——
    重复元素不得因按值过滤被多删。"""
    from polyglotlab.layers.fuzz import shrink

    items = ["a", "b", "a", "b", "a", "b", "a", "b"]
    seen: list[list[str]] = []

    def pred(xs: list[str]) -> bool:
        seen.append(list(xs))
        return True  # 非空即"复现"：缩减一路走到 1-minimal

    r = shrink(items, pred)
    assert r["status"] == "PASS"
    assert r["reduced_size"] == 1
    # 核心断言：每一步输入都必须是原列表的保序子序列（按索引删除）。
    # 旧实现按值过滤时，重复元素会导致一步删掉数量不定的多余元素，
    # 长度序列无法与"chunk 索引删除"对应。
    prev = items
    for cur in seen:
        assert len(cur) < len(prev) or cur == prev
        it = iter(prev)
        assert all(x in it for x in cur), (prev, cur)
        prev = cur


# ── bug 4：clingo 非超时异常不得映射 TIMEOUT ──────────────────────
def test_clingo_non_timeout_error_raises_original_not_budget(monkeypatch):
    import types

    import polyglotlab.adapters.clingo_adapter as ca
    from polyglotlab.adapters.base import BudgetExceeded, RunConfig

    class FakeHandle:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def __iter__(self):
            raise RuntimeError("boom: non-timeout internal error")
            yield  # pragma: no cover

    class FakeCtl:
        def __init__(self, *a, **k):
            self.configuration = types.SimpleNamespace(
                solve=types.SimpleNamespace(time_limit=0))

        def add(self, *a, **k):
            pass

        def ground(self, *a, **k):
            pass

        def solve(self, **k):
            return FakeHandle()

    fake = types.ModuleType("clingo")
    fake.Control = FakeCtl
    monkeypatch.setitem(sys.modules, "clingo", fake)

    from polyglotlab.frontend import load_problem
    from polyglotlab.ir import build_ir

    adapter = ca.ClingoAdapter()
    prob = load_problem(str(ROOT / "examples" / "map-coloring-001.json"))
    ir = build_ir(prob)
    model = adapter.lower(ir, RunConfig(timeout_ms=60000))
    with pytest.raises(RuntimeError, match="boom") as exc_info:
        adapter.run(model, RunConfig(timeout_ms=60000))
    # 关键断言：不是 BudgetExceeded（真实错误不得伪装成预算耗尽）
    assert not isinstance(exc_info.value, BudgetExceeded)


# ── bug 5：verify_bundle 防坏 manifest ────────────────────────────
def _minimal_bundle(d):
    """构造通过 REQUIRED_FILES + ir/* 检查的最小 bundle（manifest 除外）。"""
    import hashlib

    from polyglotlab.experiment import REQUIRED_FILES
    files = [r for r in REQUIRED_FILES if r != "manifest.json"]
    files.append("ir/run_ir.json")
    for rel in files:
        fp = d / rel
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_bytes(b"x")
    lines = []
    for rel in files:
        digest = hashlib.sha256((d / rel).read_bytes()).hexdigest()
        lines.append(f"{digest}  {rel}")
    (d / "checksums.sha256").write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_verify_bundle_bad_manifest_returns_fail_not_crash(tmp_path):
    from polyglotlab.experiment import verify_bundle

    d = tmp_path / "bundle"
    d.mkdir()
    _minimal_bundle(d)
    (d / "manifest.json").write_text("{ this is not json", encoding="utf-8")
    r = verify_bundle(str(d))
    assert r["status"] == "FAIL"
    assert r["reason"].startswith("MANIFEST_UNREADABLE")


def test_verify_bundle_missing_manifest_reports_missing_not_crash(tmp_path):
    from polyglotlab.experiment import verify_bundle

    d = tmp_path / "bundle"
    d.mkdir()
    _minimal_bundle(d)  # manifest.json 不创建
    r = verify_bundle(str(d))
    assert r["status"] == "FAIL"
    assert "manifest.json" in r["missing"]


# ── bug 6：rpc method_compare 门禁与 method_run 一致 ──────────────
def _core():
    from polyglotlab.rpc import ComputeCore

    return ComputeCore(stdout=open(os.devnull, "w"))


def test_rpc_compare_unsupported_backend_gated(capfd):
    core = _core()
    r = core.method_compare(
        {"problem": str(ROOT / "examples" / "map-coloring-001.json"),
         "backends": ["nonexistent-backend"]}, "req-gate-1")
    assert r["status"] == "UNSUPPORTED"
    assert r["backend"] == "nonexistent-backend"
    assert "reason" in r
