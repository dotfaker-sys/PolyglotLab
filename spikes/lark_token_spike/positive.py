"""G3 正向 spike · DSL / Token 溯源链。

不只是「Token 有行列字段」，而是逐项**从源文本切片回验**：
  SOURCE[start_pos:end_pos] == str(token)
并用独立于 Lark 的方式重算 line/column 做交叉核对。

实测澄清（初版假设被源码推翻，如实修正）：
  Token 的位置由 lexer 直接构造（lexer.py:631），**与 propagate_positions 无关**；
  propagate_positions 只控制 Tree.meta（规则节点）的位置传播
  （parse_tree_builder.py:28 PropagatePositions）。所以溯源链是两层，不能混为一谈。
"""
from __future__ import annotations

import json
import sys

import lark
from lark import Lark, Token
from lark.exceptions import UnexpectedInput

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
    """不依赖 Lark 的独立重算：用于交叉核对，避免自证。"""
    prefix = text[:pos]
    line = prefix.count("\n") + 1
    last_nl = prefix.rfind("\n")
    column = pos - last_nl  # 1-based；若 last_nl=-1 则 pos+1
    return line, column


def walk_tokens(tree, out: list) -> None:
    if isinstance(tree, Token):
        out.append(tree)
        return
    for child in getattr(tree, "children", []):
        walk_tokens(child, out)


def main() -> int:
    parser = Lark(GRAMMAR, parser="lalr", propagate_positions=True,
                  keep_all_tokens=True)
    tree = parser.parse(SOURCE)
    tokens: list[Token] = []
    walk_tokens(tree, tokens)

    records = []
    violations = []
    for tok in tokens:
        rec = {
            "type": tok.type,
            "value": str(tok),
            "line": tok.line, "column": tok.column,
            "end_line": tok.end_line, "end_column": tok.end_column,
            "start_pos": tok.start_pos, "end_pos": tok.end_pos,
        }
        # 溯源核心：源切片必须逐字等于 token 值
        sliced = SOURCE[tok.start_pos:tok.end_pos]
        rec["source_slice"] = sliced
        rec["slice_matches"] = sliced == str(tok)
        # 独立重算行列做交叉核对
        ind_line, ind_col = _independent_line_col(SOURCE, tok.start_pos)
        rec["independent_line"] = ind_line
        rec["independent_column"] = ind_col
        rec["line_col_match"] = (ind_line == tok.line and ind_col == tok.column)
        rec["span_matches"] = (tok.end_pos - tok.start_pos == len(str(tok)))
        records.append(rec)
        if not (rec["slice_matches"] and rec["line_col_match"] and rec["span_matches"]):
            violations.append(rec)

    # 两层溯源：Token 级（lexer 自带）与 Tree.meta 级（受 propagate_positions 控制）
    plain = Lark(GRAMMAR, parser="lalr", propagate_positions=False,
                 keep_all_tokens=True)
    plain_tree = plain.parse(SOURCE)
    plain_tokens: list[Token] = []
    walk_tokens(plain_tree, plain_tokens)
    token_level_always_positioned = all(
        t.start_pos is not None and t.line is not None and t.column is not None
        for t in plain_tokens)
    meta_with_positions = tree.meta
    meta_without_positions = plain_tree.meta
    rule_level_gated = (
        meta_with_positions.empty is False
        and hasattr(meta_with_positions, "line")
        and meta_without_positions.empty is True
        and not hasattr(meta_without_positions, "line")
    )

    # 错误态：非法输入必须可定位，不静默吞掉
    err_info = None
    try:
        parser.parse("edge s ->\n")
    except UnexpectedInput as exc:
        err_info = {"exception": type(exc).__name__,
                    "line": exc.line, "column": exc.column,
                    "has_position": exc.line is not None and exc.column is not None}

    ok = (len(records) >= 8 and not violations and token_level_always_positioned
          and rule_level_gated
          and err_info is not None and err_info["has_position"]
          and lark.__version__ == "1.3.1")
    out = {
        "spike": "positive",
        "status": "PASS" if ok else "FAIL",
        "lark_version": lark.__version__,
        "grammar": "mini reachability DSL (edge s -> t)",
        "propagate_positions": True,
        "token_count": len(records),
        "provenance_violations": violations,
        "all_slices_match": all(r["slice_matches"] for r in records),
        "all_line_col_match": all(r["line_col_match"] for r in records),
        "independent_recompute": "text[:start_pos] 的换行计数/末换行偏移，不依赖 Lark",
        "two_layer_provenance": {
            "token_level": "由 BasicLexer.next_token 直接构造（lexer.py:631），与 propagate_positions 无关",
            "token_level_always_positioned": token_level_always_positioned,
            "rule_level": "Tree.meta 由 PropagatePositions 填充（parse_tree_builder.py:28）",
            "rule_level_gated_by_propagate_positions": rule_level_gated,
            "meta_with_positions": {"empty": meta_with_positions.empty,
                                    "line": meta_with_positions.line,
                                    "start_pos": meta_with_positions.start_pos,
                                    "end_pos": meta_with_positions.end_pos},
            "meta_without_positions": {"empty": meta_without_positions.empty,
                                       "has_line_attr": hasattr(meta_without_positions, "line")},
        },
        "error_state": err_info,
        "records": records,
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if ok else 3


if __name__ == "__main__":
    sys.exit(main())
