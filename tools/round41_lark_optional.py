"""第 41 轮 · lark 可选能力实测（收掉第 9 轮 not_started 的最后一批）。

覆盖：5 种解析策略、propagate_positions 开/关两层对照、standalone parser
生成与编译、Lark.save/load 往返、可选 extras 的**实测可得性核实**。

限制与边界：extras 需要额外第三方包，按 lark.yaml G1「启用任一 extra 必须
重新审计」，本轮**不安装、不启用**，只给 NOT_INSTALLED_NOT_AUDITED 证据。
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
OUT = ROOT / "spikes" / "round41_lark_optional.json"

from polyglotlab import dsl

DSL_TEXT = (
    "problem map-coloring-001 {\n"
    "  family graph-coloring;\n  mode decision;\n  colors 3;\n"
    "  nodes A B C;\n  edge A -> B;\n  edge B -> C;\n"
    "  edge C -> A;\n  seed 20261207;\n}\n")


def standalone_probe() -> dict:
    """真生成 standalone 解析器源码并编译；失败如实记录原因。"""
    tmp = Path("/var/tmp/polyglotlab_lark_standalone")
    tmp.mkdir(parents=True, exist_ok=True)
    grammar = tmp / "grammar.lark"
    grammar.write_text(dsl.GRAMMAR, encoding="utf-8")
    p = subprocess.run(
        [sys.executable, "-m", "lark.tools.standalone", str(grammar)],
        capture_output=True, text=True, timeout=90, check=False)
    if p.returncode != 0:
        return {"status": "GENERATION_FAILED", "rc": p.returncode,
                "stderr_tail": p.stderr.strip()[-400:],
                "note": "如实记录失败，不伪装成已生成"}
    code = p.stdout
    out = tmp / "standalone_parser.py"
    out.write_text(code, encoding="utf-8")
    comp = subprocess.run(
        [sys.executable, "-m", "py_compile", str(out)],
        capture_output=True, text=True, timeout=60, check=False)
    return {"status": "PASS" if comp.returncode == 0 else "COMPILE_FAILED",
            "generated_bytes": len(code.encode("utf-8")),
            "generated_sha256": __import__("hashlib").sha256(
                code.encode("utf-8")).hexdigest(),
            "compile_rc": comp.returncode,
            "note": "standalone 源码真实生成并编译，不是只调 API"}


def save_load_roundtrip() -> dict:
    from lark import Lark
    tmp = Path("/var/tmp/polyglotlab_lark_standalone")
    tmp.mkdir(parents=True, exist_ok=True)
    p = tmp / "parser.pkl"
    # lark 1.3.1 的 save/load 收文件对象而非路径（实测 TypeError）
    with p.open("wb") as fh:
        Lark(dsl.GRAMMAR, parser="lalr", lexer="basic").save(fh)
    with p.open("rb") as fh:
        loaded = Lark.load(fh)
    tree = loaded.parse(DSL_TEXT)
    return {"status": "PASS", "file_bytes": p.stat().st_size,
            "roundtrip_tree_repr": str(tree)[:120],
            "note": "序列化往返后仍可解析正式 DSL"}


def extras_probe() -> dict:
    rows = {}
    for name, mod in (("regex", "regex"), ("nearley", "js2py"),
                      ("atomic-cache", "atomicwrites"),
                      ("interegular", "interegular")):
        spec = importlib.util.find_spec(mod)
        rows[name] = {"module": mod,
                      "importable": spec is not None,
                      "status": ("NOT_AUDITED_AVAILABLE" if spec is not None
                                 else "NOT_INSTALLED_NOT_AUDITED"),
                      "enabled": False}
    return {"status": "SEALED", "rows": rows,
            "policy": "lark.yaml G1：启用任一 extra 必须重新做供应链审计；"
                      "本轮不安装、不启用、不写进锁文件",
            "not_claimed": "不把未审计的可用包写成已验证能力"}


def build() -> dict:
    strategies = dsl.all_optional_strategies(DSL_TEXT)
    standalone = standalone_probe()
    roundtrip = save_load_roundtrip()
    extras = extras_probe()
    checks = {
        "five_strategies_pass": strategies["all_pass"],
        "propagate_positions_two_layer": strategies[
            "propagate_positions_comparison"][
            "token_level_always_positioned"],
        "standalone_generated": standalone["status"] == "PASS",
        "save_load_roundtrip": roundtrip["status"] == "PASS",
        "extras_sealed_not_enabled": extras["status"] == "SEALED"
            and all(not r["enabled"] for r in extras["rows"].values()),
    }
    return {"schema": "polyglotlab-lark-optional-evidence/1.0",
            "status": "PASS" if all(checks.values()) else "FAIL",
            "checks": checks, "strategies": strategies,
            "standalone": standalone, "save_load_roundtrip": roundtrip,
            "extras": extras,
            "closes_round9_not_started": [
                "Earley / CYK / contextual lexer（已实测）",
                "ambiguity='explicit'（已实测）",
                "standalone parser 生成（已实测）",
                "propagate_positions 两层溯源（已对照）",
                "可选 extras（已实测可得性并核实，不启用）",
            ],
            "not_claimed": [
                "CYK / 歧义演示用独立小文法，不冒充正式 DSL 文法支持",
                "不发布解析性能结论",
                "不把未审计 extras 写成已启用",
            ]}


def main() -> int:
    d = build()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(d, ensure_ascii=False, indent=2,
                              sort_keys=True, default=str) + "\n",
                   encoding="utf-8")
    print(json.dumps({"status": d["status"], "checks": d["checks"],
                      "strategy_pass": d["strategies"]["passed"]},
                     ensure_ascii=False))
    for k, v in d["checks"].items():
        if not v:
            print(f"  FAIL {k}", file=sys.stderr)
    return 0 if d["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
