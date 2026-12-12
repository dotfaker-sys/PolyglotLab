"""第 40 轮 · 正式 DSL / Token Ledger / Token Explorer（lark G4–G6 接入）。

第 9 轮 G3 spike 只证明了「Token 溯源可从源文本回验」；本模块把它做成
产品能力：定义正式文法、接入 frontend 契约、完整 token stream 落盘并可查询、
写进 Experiment Bundle，并与既有 JSON 问题文件做语义等价差分。

纪律：
  - 解析器不承担求解、IR 语义或后端适配；只做「文本 → ProblemSpec」。
  - 解析失败绝不静默当空结果：带位置、结构化诊断、非零语义错误。
  - Token 级溯源与规则级溯源分两层记录，不混为一谈（第 9 轮实测裁定）。
  - lark 精确锁定 1.3.1，已在 requirements.lock.txt / SBOM / CycloneDX 中。
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from lark import Lark, Transformer
from lark.exceptions import UnexpectedCharacters, UnexpectedInput, UnexpectedToken

from polyglotlab.contracts import ProblemValidationError
from polyglotlab.frontend import SCHEMA_VERSION, validate_problem_dict

DSL_SCHEMA_VERSION = "polyglotlab-dsl/1.0"

# 正式文法：首版只覆盖已实现的问题族（graph-coloring / decision）。
# 关键字写字符串字面量，lark 会生成具名 TERMINAL，Token Ledger 才有意义。
GRAMMAR = r"""
start: problem

problem: "problem" NAME "{" decl* "}"

?decl: family_decl
     | mode_decl
     | colors_decl
     | nodes_decl
     | edge_decl
     | seed_decl

family_decl : "family" NAME ";"
mode_decl   : "mode" NAME ";"
colors_decl : "colors" INT ";"
nodes_decl  : "nodes" NAME+ ";"
edge_decl   : "edge" NAME "->" NAME ";"
seed_decl   : "seed" INT ";"

NAME: /[A-Za-z_][A-Za-z0-9_-]*/
INT: /[0-9]+/

%import common.WS
%ignore WS
"""

# lark 1.3.1 的 LALR 合法 lexer 是 basic / contextual / dynamic*；
# 第 9 轮 spike 里的 "standard" 是旧版别名，实测会 ConfigurationError。
# 用 basic 才能拿到完整、与上下文无关的 token 流（Token Explorer 需要）。
_PARSER = Lark(GRAMMAR, parser="lalr", lexer="basic",
               propagate_positions=True, maybe_placeholders=False)


class _ProblemTransformer(Transformer):
    """把语法树折叠成 validate_problem_dict 接受的 raw 对象。"""

    def start(self, items: list[Any]) -> Any:
        return items[0]

    def problem(self, items: list[Any]) -> dict:
        name = str(items[0])
        raw: dict = {
            "schema_version": SCHEMA_VERSION,
            "problem_id": name,
            "family": None,
            "mode": None,
            "colors": None,
            "nodes": [],
            "edges": [],
            "seed": 20261207,
        }
        for decl in items[1:]:
            key, value = decl
            if key == "nodes":
                raw[key].extend(value)   # nodes_decl 一次给多个名字
            elif key == "edges":
                raw[key].append(value)   # edge_decl 一次给一条边
            else:
                raw[key] = value
        # 缺字段不补默认值：交给 validate_problem_dict 给精确诊断码。
        for key in ("family", "mode", "colors"):
            if raw[key] is None:
                raw.pop(key, None)
        if not raw["nodes"]:
            raw.pop("nodes", None)
        if not raw["edges"]:
            raw["edges"] = []
        return raw

    def family_decl(self, items: list[Any]) -> tuple[str, Any]:
        return "family", str(items[0])

    def mode_decl(self, items: list[Any]) -> tuple[str, Any]:
        return "mode", str(items[0])

    def colors_decl(self, items: list[Any]) -> tuple[str, Any]:
        return "colors", int(items[0])

    def nodes_decl(self, items: list[Any]) -> tuple[str, Any]:
        return "nodes", [str(x) for x in items]

    def edge_decl(self, items: list[Any]) -> tuple[str, Any]:
        return "edges", [str(items[0]), str(items[1])]

    def seed_decl(self, items: list[Any]) -> tuple[str, Any]:
        return "seed", int(items[0])


_TRANSFORMER = _ProblemTransformer()


def _recompute_line_col(text: str, start_pos: int) -> tuple[int, int]:
    """独立重算 line/column，不信任 lexer 自己填的字段（第 9 轮纪律）。"""
    prefix = text[:start_pos]
    line = prefix.count("\n") + 1
    last = prefix.rfind("\n")
    column = start_pos - last if last >= 0 else start_pos + 1
    return line, column


def build_token_ledger(text: str) -> list[dict]:
    """完整语法 token 流：每个 token 带位置 + 源文本切片回验 + 独立行列重算。

    注意口径：被 %ignore 的空白不是语法 token，不进 ledger；这不是「缺 token」。
    """
    ledger: list[dict] = []
    for i, tok in enumerate(_PARSER.lex(text)):
        start = getattr(tok, "start_pos", None)
        end = getattr(tok, "end_pos", None)
        line = getattr(tok, "line", None)
        column = getattr(tok, "column", None)
        value = str(tok)
        slice_ok = (start is not None and end is not None
                    and text[start:end] == value)
        rline, rcolumn = _recompute_line_col(text, start) if start is not None else (None, None)
        ledger.append({
            "index": i,
            "type": tok.type,
            "value": value,
            "start_pos": start,
            "end_pos": end,
            "line": line,
            "column": column,
            "recomputed_line": rline,
            "recomputed_column": rcolumn,
            "slice_matches": slice_ok,
            "line_col_matches": (rline == line and rcolumn == column),
            "end_line": getattr(tok, "end_line", None),
            "end_column": getattr(tok, "end_column", None),
        })
    return ledger


def token_explorer(ledger: list[dict], *, token_type: str | None = None,
                   line: int | None = None, span: tuple[int, int] | None = None,
                   value_contains: str | None = None) -> dict:
    """图 6 Token Explorer：按类型 / 行 / 跨度 / 值过滤，结果带完整性计数。"""
    rows = list(ledger)
    if token_type is not None:
        rows = [r for r in rows if r["type"] == token_type]
    if line is not None:
        rows = [r for r in rows if r["line"] == line]
    if span is not None:
        a, b = span
        rows = [r for r in rows if r["start_pos"] is not None
                and r["end_pos"] is not None
                and r["start_pos"] < b and r["end_pos"] > a]
    if value_contains is not None:
        rows = [r for r in rows if value_contains in r["value"]]
    return {"schema": "polyglotlab-token-explorer/1.0",
            "filters": {"token_type": token_type, "line": line,
                        "span": list(span) if span else None,
                        "value_contains": value_contains},
            "matched": len(rows), "total": len(ledger), "rows": rows}


def ledger_jsonl(ledger: list[dict]) -> str:
    """Bundle 内嵌格式：一行一个 token，确定性顺序。"""
    return "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n"
                   for r in ledger)


def ledger_violations(ledger: list[dict]) -> list[dict]:
    bad = []
    for r in ledger:
        if not r["slice_matches"] or not r["line_col_matches"]:
            bad.append({"index": r["index"], "type": r["type"],
                        "slice_matches": r["slice_matches"],
                        "line_col_matches": r["line_col_matches"]})
    return bad


def _error_record(exc: UnexpectedInput, text: str) -> dict:
    """解析失败 → 结构化诊断，带位置、上下文、可 machine-read 的 code。"""
    if isinstance(exc, UnexpectedToken):
        kind = "UNEXPECTED_TOKEN"
    elif isinstance(exc, UnexpectedCharacters):
        kind = "UNEXPECTED_CHARACTERS"
    else:
        kind = "UNEXPECTED_INPUT"
    line = getattr(exc, "line", None)
    column = getattr(exc, "column", None)
    context = ""
    if line is not None:
        lines = text.splitlines()
        if 1 <= line <= len(lines):
            context = lines[line - 1]
    return {"status": "ERROR", "code": "E040", "kind": kind,
            "line": line, "column": column, "context": context,
            "message": str(exc).splitlines()[0] if str(exc) else kind,
            "note": "解析失败不得静默当空结果；上层须显式映射为 ERROR"}


def parse_dsl(text: str, source_path: str = "<dsl>") -> dict:
    """文本 → ProblemSpec + 完整 Token Ledger + AST provenance。

    失败返回 status=ERROR 的结构化记录，不抛裸异常、不返回空结果。
    """
    source_bytes = text.encode("utf-8")
    try:
        ledger = build_token_ledger(text)
    except UnexpectedInput as exc:
        return {"status": "ERROR", "schema": DSL_SCHEMA_VERSION,
                "dialect": "graph-coloring/decision",
                "source_path": source_path,
                "source_sha256": hashlib.sha256(source_bytes).hexdigest(),
                "token_ledger": [], "error": _error_record(exc, text)}
    violations = ledger_violations(ledger)
    if violations:
        return {"status": "ERROR", "schema": DSL_SCHEMA_VERSION,
                "source_path": source_path,
                "source_sha256": hashlib.sha256(source_bytes).hexdigest(),
                "token_ledger": ledger,
                "error": {"status": "ERROR", "code": "E041",
                          "kind": "TOKEN_PROVENANCE_VIOLATION",
                          "violations": violations,
                          "note": "Token 切片或行列回验不一致，拒绝继续"}}
    try:
        tree = _PARSER.parse(text)
        raw = _TRANSFORMER.transform(tree)
        spec = validate_problem_dict(raw, source_path, source_bytes)
    except UnexpectedInput as exc:
        return {"status": "ERROR", "schema": DSL_SCHEMA_VERSION,
                "source_path": source_path,
                "source_sha256": hashlib.sha256(source_bytes).hexdigest(),
                "token_ledger": ledger, "error": _error_record(exc, text)}
    except ProblemValidationError as exc:
        return {"status": "ERROR", "schema": DSL_SCHEMA_VERSION,
                "source_path": source_path,
                "source_sha256": hashlib.sha256(source_bytes).hexdigest(),
                "token_ledger": ledger,
                "error": {"status": "ERROR", "code": "E042",
                          "kind": "SEMANTIC_VALIDATION_FAILED",
                          "diagnostics": [d if isinstance(d, dict) else str(d)
                                          for d in getattr(exc, "diagnostics", [])],
                          "message": str(exc)}}
    # 规则级溯源：Tree.meta 由 propagate_positions=True 填充，与 Token 级分开记。
    meta = getattr(tree.meta, "__dict__", {}) if hasattr(tree, "meta") else {}
    rule_provenance = {
        "propagate_positions": True,
        "meta_empty": bool(getattr(tree.meta, "empty", True)) if hasattr(tree, "meta") else True,
        "meta_line": getattr(tree.meta, "line", None) if hasattr(tree, "meta") else None,
        "meta_start_pos": getattr(tree.meta, "start_pos", None) if hasattr(tree, "meta") else None,
        "meta_end_pos": getattr(tree.meta, "end_pos", None) if hasattr(tree, "meta") else None,
        "meta_keys": sorted(k for k in meta if not k.startswith("_")),
    }
    return {
        "status": "PASS", "schema": DSL_SCHEMA_VERSION,
        "dialect": "graph-coloring/decision",
        "source_path": source_path,
        "source_sha256": hashlib.sha256(source_bytes).hexdigest(),
        "problem_id": spec.problem_id,
        "raw": spec.raw,
        "spec_signature": {
            "family": spec.family, "mode": spec.mode, "colors": spec.colors,
            "nodes": list(spec.nodes), "edges": [list(e) for e in spec.edges],
            "seed": spec.seed, "problem_id": spec.problem_id,
        },
        "token_ledger": ledger,
        "token_count": len(ledger),
        "token_violations": violations,
        "token_stream_jsonl_sha256": hashlib.sha256(
            ledger_jsonl(ledger).encode("utf-8")).hexdigest(),
        "rule_level_provenance": rule_provenance,
        "two_layer_note": "Token 级始终带位置；规则级由 propagate_positions 控制，两层分开记",
        "error": None,
    }


def load_problem_dsl(path: str):
    """与 frontend.load_problem 并列的 CLI 入口；失败抛 ProblemValidationError。"""
    from pathlib import Path
    text = Path(path).read_text(encoding="utf-8")
    rec = parse_dsl(text, path)
    if rec["status"] != "PASS":
        err = rec["error"]
        raise ProblemValidationError([{
            "code": err.get("code", "E040"),
            "message": f"{err.get('kind')}: {err.get('message', '')} "
                       f"(line={err.get('line')}, column={err.get('column')})",
        }])
    return validate_problem_dict(rec["raw"], path, text.encode("utf-8"))


# GraphIR 自带输入溯源（source_provenance / problem_hash），JSON 与 DSL
# 是两份不同文本，这两个字段本就应当不同。差分只比语义载荷，不能把
# 「设计上必然不同」误判成「不等价」，也不能假装它们相同。
SEMANTIC_IR_FIELDS = (
    "domain_name", "ir_schema_version", "problem_id", "nodes", "edges",
    "num_colors", "mode", "seed", "semantic_contract_hash",
)
PROVENANCE_IR_FIELDS = ("problem_hash", "source_provenance")


def differential_json_vs_dsl(json_path: str, dsl_text: str) -> dict:
    """G5 差分：JSON 与 DSL 两条输入路径对同一问题是否语义等价。"""
    import json as _json
    from dataclasses import asdict

    from polyglotlab.frontend import load_problem
    from polyglotlab.ir import build_ir
    a = asdict(build_ir(load_problem(json_path)))
    b = asdict(build_ir(validate_problem_dict(
        parse_dsl(dsl_text)["raw"], "<dsl>", dsl_text.encode("utf-8"))))
    canon = lambda d, keys: _json.dumps(
        {k: d.get(k) for k in keys}, sort_keys=True, ensure_ascii=False)
    a_sem, b_sem = canon(a, SEMANTIC_IR_FIELDS), canon(b, SEMANTIC_IR_FIELDS)
    prov_diff = {k: {"json": a.get(k), "dsl": b.get(k)}
                 for k in PROVENANCE_IR_FIELDS if a.get(k) != b.get(k)}
    return {"schema": "polyglotlab-dsl-differential/1.0",
            "json_path": json_path,
            "semantic_fields_compared": list(SEMANTIC_IR_FIELDS),
            "semantic_equivalent": a_sem == b_sem,
            "provenance_fields_expected_different": list(PROVENANCE_IR_FIELDS),
            "provenance_differences": prov_diff,
            "equivalent": a_sem == b_sem,
            "note": ("解析器不是求解后端，差分口径是 IR 语义载荷等价；"
                     "输入溯源字段不同是设计使然，如实记录而非抹掉")}


# ---------------------------------------------------------------------------
# 第 41 轮：lark 可选解析策略（把第 9 轮 not_started 里的可选项做实）
# ---------------------------------------------------------------------------
CYK_GRAMMAR = r"""
start: A B
A: "a"
B: "b"
"""

AMBIGUOUS_GRAMMAR = r"""
start: "a" | "a"
"""

STRATEGY_SPECS: dict[str, dict] = {
    "lalr_basic": {"parser": "lalr", "lexer": "basic",
                   "propagate_positions": True,
                   "grammar": "FORMAL_DSL",
                   "note": "第 40 轮默认路径"},
    "lalr_contextual": {"parser": "lalr", "lexer": "contextual",
                        "propagate_positions": True,
                        "grammar": "FORMAL_DSL",
                        "note": "上下文相关 lexer"},
    "earley": {"parser": "earley", "lexer": "dynamic",
               "propagate_positions": True,
               "grammar": "FORMAL_DSL",
               "note": "Earley 全文法解析"},
    "earley_explicit_ambiguity": {"parser": "earley", "lexer": "dynamic",
                                  "ambiguity": "explicit",
                                  "grammar": "AMBIGUOUS",
                                  "note": "歧义显式保留，用独立歧义小文法"},
    "cyk": {"parser": "cyk", "lexer": None,
            "grammar": "CYK_CNF",
            "note": "CYK 要求 CNF；用等价小文法验证能力，不冒充正式 DSL 文法"},
}


def parse_with_strategy(text: str, strategy: str = "lalr_basic") -> dict:
    """在正式 DSL / 等价小文法上切换 lark 解析策略，返回结构化对照。

    限制与边界：CYK 与歧义演示用的是**独立小文法**（CYK 需 CNF、歧义需歧义
    文法），结果不能写成「正式 DSL 文法支持 CYK」；正式 DSL 本身只验证
    LALR basic / LALR contextual / Earley 三种。
    """
    if strategy not in STRATEGY_SPECS:
        return {"status": "FAIL", "reason": "UNKNOWN_STRATEGY",
                "allowed": sorted(STRATEGY_SPECS)}
    spec = STRATEGY_SPECS[strategy]
    kind = spec["grammar"]
    grammar = GRAMMAR if kind == "FORMAL_DSL" else (
        AMBIGUOUS_GRAMMAR if kind == "AMBIGUOUS" else CYK_GRAMMAR)
    sample = text if kind == "FORMAL_DSL" else (
        "a" if kind == "AMBIGUOUS" else "ab")
    kwargs: dict = {"parser": spec["parser"]}
    if spec.get("lexer") is not None:
        kwargs["lexer"] = spec["lexer"]
    if spec.get("propagate_positions") is not None:
        kwargs["propagate_positions"] = spec["propagate_positions"]
    if spec.get("ambiguity"):
        kwargs["ambiguity"] = spec["ambiguity"]
    try:
        parser = Lark(grammar, **kwargs)
        tree = parser.parse(sample)
        meta = getattr(tree, "meta", None)
        return {"status": "PASS", "strategy": strategy, "spec": spec,
                "grammar_kind": kind, "input": sample[:80],
                "tree_repr": str(tree)[:200],
                "rule_level_provenance": {
                    "meta_present": meta is not None,
                    "meta_empty": bool(getattr(meta, "empty", True)),
                    "meta_line": getattr(meta, "line", None),
                },
                "note": spec["note"]}
    except (UnexpectedInput, ValueError, TypeError) as exc:
        return {"status": "FAIL", "strategy": strategy, "spec": spec,
                "error": f"{type(exc).__name__}: {exc}"[:220]}


def propagate_positions_comparison(text: str) -> dict:
    """第 9 轮两层溯源的完整对照：开 / 关 propagate_positions。"""
    rows = []
    for flag in (True, False):
        p = Lark(GRAMMAR, parser="lalr", lexer="basic",
                 propagate_positions=flag)
        tree = p.parse(text)
        meta = getattr(tree, "meta", None)
        rows.append({"propagate_positions": flag,
                     "meta_empty": bool(getattr(meta, "empty", True)),
                     "meta_line": getattr(meta, "line", None),
                     "meta_start_pos": getattr(meta, "start_pos", None)})
    led = build_token_ledger(text)
    return {"schema": "polyglotlab-provenance-comparison/1.0",
            "rule_level": rows,
            "token_level_always_positioned": all(
                x["line_col_matches"] and x["slice_matches"] for x in led),
            "token_count": len(led),
            "verdict": ("Token 级位置不受 propagate_positions 控制；"
                        "规则级 meta 在关闭时为空 —— 两层不混为一谈")}


def all_optional_strategies(text: str) -> dict:
    rows = {name: parse_with_strategy(text, name)
            for name in STRATEGY_SPECS}
    return {"schema": "polyglotlab-lark-optional-strategies/1.0",
            "lark_version": __import__("lark").__version__,
            "count": len(rows),
            "passed": sum(1 for r in rows.values()
                          if r["status"] == "PASS"),
            "all_pass": all(r["status"] == "PASS" for r in rows.values()),
            "rows": rows,
            "propagate_positions_comparison": propagate_positions_comparison(text),
            "honest_boundary": [
                "CYK / 歧义演示使用独立小文法，不冒充正式 DSL 文法支持",
                "standalone parser 与 extras 由 round41_lark_optional.py 单独实测",
                "不发布解析性能结论",
            ]}
