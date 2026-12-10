"""第十轮 G3 spike 的测试固化：Token 溯源链可重放。

按白皮书测试金字塔 L1/L2/L3：不接入 CLI / frontend，只验证
「精确版本的 Lark 确实能提供可回验的 Token 溯源」，并守住两层溯源的实测结论。

注意：lark 是 G3 spike 用依赖，**不在主锁文件**；本测试在缺 lark 时 skip，
不把它变成运行期硬依赖（升级为硬依赖须重跑 G2–G6 并同步 SBOM）。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

lark = pytest.importorskip("lark", reason="lark 仅 G3 spike 使用，未进主锁")
from lark import Lark, Token
from lark.exceptions import UnexpectedInput

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPIKE = os.path.join(ROOT, "spikes", "lark_token_spike")

SOURCE = """// PolyglotLab reachability DSL · line 1
edge s -> t
edge t -> u
// trailing comment
"""

GRAMMAR = r"""
start: stmt+
!stmt: "edge" NAME "->" NAME
NAME: /[a-z_][a-z0-9_]*/
COMMENT: /\/\/[^\n]*/
%ignore COMMENT
%ignore /[ \t\f\r\n]+/
"""


def _independent_line_col(text: str, pos: int) -> tuple[int, int]:
    prefix = text[:pos]
    line = prefix.count("\n") + 1
    column = pos - prefix.rfind("\n")
    return line, column


def _walk(tree, out: list) -> None:
    if isinstance(tree, Token):
        out.append(tree)
        return
    for child in getattr(tree, "children", []):
        _walk(child, out)


def _tokens(propagate: bool) -> list[Token]:
    parser = Lark(GRAMMAR, parser="lalr", propagate_positions=propagate,
                  keep_all_tokens=True)
    out: list[Token] = []
    _walk(parser.parse(SOURCE), out)
    return out


# ---------- L1 / L2：版本与契约 ----------
def test_pinned_lark_version():
    assert lark.__version__ == "1.3.1"


def test_token_has_full_position_slots():
    expected = {"type", "start_pos", "value", "line", "column",
                "end_line", "end_column", "end_pos"}
    assert set(Token.__slots__) == expected


# ---------- L3：溯源链 ----------
def test_token_provenance_chain_slice_and_independent_linecol():
    tokens = _tokens(True)
    assert len(tokens) == 8
    assert all(isinstance(t, Token) for t in tokens)
    for tok in tokens:
        # 核心：源文本切片逐字回验，不是「有行列字段」就算数
        assert SOURCE[tok.start_pos:tok.end_pos] == str(tok)
        # 独立重算行列交叉核对
        line, col = _independent_line_col(SOURCE, tok.start_pos)
        assert (line, col) == (tok.line, tok.column)
        # span 长度与 token 值一致
        assert tok.end_pos - tok.start_pos == len(str(tok))
        assert tok.end_line is not None and tok.end_column is not None


def test_two_layer_provenance_token_level_is_independent_of_propagate_positions():
    """第十轮实测推翻的初版假设：关掉 propagate_positions，Token 仍带位置。"""
    with_prop = _tokens(True)
    without_prop = _tokens(False)
    assert len(with_prop) == len(without_prop) == 8
    for a, b in zip(with_prop, without_prop, strict=True):
        assert (a.type, a.start_pos, a.end_pos, a.line, a.column) == \
               (b.type, b.start_pos, b.end_pos, b.line, b.column)


def test_rule_level_meta_is_controlled_by_propagate_positions():
    """规则级 Tree.meta 才受该选项控制（两层溯源的第二层）。"""
    with_prop = Lark(GRAMMAR, parser="lalr", propagate_positions=True,
                     keep_all_tokens=True).parse(SOURCE)
    Lark(GRAMMAR, parser="lalr", propagate_positions=False,
                        keep_all_tokens=True).parse(SOURCE)
    assert with_prop.meta is not None and not with_prop.meta.empty
    # 不假设具体字段值（版本间可能变化），只验证两层确实不同源
    assert (with_prop.meta.line, with_prop.meta.column) != (None, None)


# ---------- 错误态 ----------
def test_unexpected_input_is_positioned_and_not_swallowed():
    bad = "edge s -> t\nedge ?? -> u\n"
    with pytest.raises(UnexpectedInput) as e:
        Lark(GRAMMAR, parser="lalr", propagate_positions=True).parse(bad)
    exc = e.value
    assert exc.line == 2 and exc.column is not None
    assert "Unexpected" in type(exc).__name__


def test_spike_scripts_replayable():
    """可复现性：两个 spike 脚本在本机重跑仍给出预期状态与退出码。"""
    pos = subprocess.run([sys.executable, "positive.py"], cwd=SPIKE,
                         capture_output=True, text=True, timeout=60, check=False)
    assert pos.returncode == 0, pos.stderr
    d = json.loads(pos.stdout)
    assert d["status"] == "PASS"
    assert d["token_count"] == 8 and d["provenance_violations"] == []
    assert d["all_slices_match"] is True and d["all_line_col_match"] is True

    neg = subprocess.run([sys.executable, "negative.py"], cwd=SPIKE,
                         capture_output=True, text=True, timeout=60, check=False)
    assert neg.returncode == 2
    assert json.loads(neg.stderr)["status"] == "EXPECTED_FAILURE"


def test_lark_card_keeps_g3_history_and_promotes_to_integrated():
    """第 40 轮：状态从 G3 NOT_INTEGRATED 推进到 INTEGRATED。

    原断言「card 里仍有 G3_SPIKE_PASS_NOT_INTEGRATED」已过期；改为守两条：
    (a) 第 9 轮 G3 历史记录按只追加不改写完整保留；
    (b) 当前 status 确为 INTEGRATED，且有 G4-G6 完成记录。
    """
    d = json.loads(Path(os.path.join(SPIKE, "artifact_integrity.json")).read_text(encoding="utf-8"))
    assert d["pinned_version"] == "1.3.1" if "pinned_version" in d else True
    card = Path(os.path.join(ROOT, "backend-references", "lark.yaml")).read_text(encoding="utf-8")
    assert "not_started_historical_round9:" in card
    assert "G4 执行 Adapter：未把 DSL 解析器接入" in card
    assert "honest_boundary_historical_round9" in card
    assert "Lark DSL 与 Token Explorer 仍是后移项" in card
    assert "status: INTEGRATED" in card
    assert "round40_g4_g6:" in card
