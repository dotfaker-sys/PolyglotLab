"""第 33 轮 G3 最小 spike：候选组件的真实运行证据（11.8 禁止编造 PASS）。"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path


def spike_clingo() -> dict:
    try:
        import clingo
    except ImportError as exc:
        return {"status": "FAIL", "reason": "NOT_INSTALLED", "detail": repr(exc)}
    ctl = clingo.Control(["--models=1"])
    ctl.add("base", [], "a(1..3). { choose(X) : a(X) } = 1. #show choose/1.")
    ctl.ground([("base", [])])
    with ctl.solve(yield_=True) as handle:
        models = [sorted(str(s) for s in m.symbols(shown=True)) for m in handle]
    return {"status": "PASS" if models else "FAIL", "version": clingo.__version__,
            "models": models[:1]}


def spike_duckdb() -> dict:
    try:
        import duckdb
    except ImportError as exc:
        return {"status": "FAIL", "reason": "NOT_INSTALLED", "detail": repr(exc)}
    con = duckdb.connect(":memory:")
    con.execute("CREATE TABLE r (b TEXT, ms DOUBLE)")
    con.execute("INSERT INTO r VALUES ('z3',1.5),('z3',2.0),('dfs',0.5)")
    rows = con.execute("SELECT b, avg(ms), count(*) FROM r GROUP BY b "
                       "ORDER BY b").fetchall()
    con.close()
    return {"status": "PASS" if rows else "FAIL", "version": duckdb.__version__,
            "rows": rows}


def spike_pyarrow() -> dict:
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError as exc:
        return {"status": "FAIL", "reason": "NOT_INSTALLED", "detail": repr(exc)}
    with tempfile.TemporaryDirectory() as d:
        path = str(Path(d) / "r.parquet")
        table = pa.table({"b": ["z3", "dfs"], "ms": [1.5, 0.5]})
        pq.write_table(table, path)
        back = pq.read_table(path)
    return {"status": "PASS" if back.num_rows == 2 else "FAIL",
            "version": pa.__version__, "rows": back.num_rows}


def spike_egglog_withdrawal() -> dict:
    """43.6 撤回证据：安装/import 可通，但最小等价饱和程序不可用。"""
    try:
        from egglog import EGraph
        eg = EGraph()
        eg.include("(datatype M (N i64)) (let e (N 1)) (check (= e (N 1)))")
        return {"status": "PASS", "note": "文本式 API 可用，须复核撤回裁定"}
    except ImportError as exc:
        return {"status": "REJECTED", "reason": "NOT_INSTALLED",
                "detail": repr(exc),
                "rule": "43.6 撤回：未进主依赖锁文件，运行时目录已移除"}
    except NotImplementedError as exc:
        return {"status": "REJECTED", "reason": "MIN_SPIKE_NOT_IMPLEMENTED",
                "detail": str(exc)[:180],
                "rule": "43.6 撤回：维护成本高于收益，未进主依赖锁文件"}


def main() -> None:
    results = {"schema": "polyglotlab-round33-g3-spikes/1.0",
               "date": "2026-12-09",
               "clingo": spike_clingo(), "duckdb": spike_duckdb(),
               "pyarrow": spike_pyarrow(),
               "egglog_withdrawal": spike_egglog_withdrawal(),
               "lock_file_has_egglog": "egglog==" in Path(
                   "requirements.lock.txt").read_text(encoding="utf-8")}
    print(json.dumps(results, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
