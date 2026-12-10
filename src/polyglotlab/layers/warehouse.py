"""Experiment Data Warehouse（24 章 / 43.2 II-D）：DuckDB 本地分析 +
Parquet 列式归档。真实接入 duckdb 2.0.1 / pyarrow 26.0.1（第二批按验收接入）。"""
from __future__ import annotations

import json
from typing import Any


def health_check() -> dict:
    out: dict[str, Any] = {"schema": "polyglotlab-warehouse-health/1.0"}
    try:
        import duckdb
        out["duckdb"] = duckdb.__version__
    except ImportError as exc:
        out["duckdb"] = f"NOT_INSTALLED: {exc!r}"
    try:
        import pyarrow
        out["pyarrow"] = pyarrow.__version__
    except ImportError as exc:
        out["pyarrow"] = f"NOT_INSTALLED: {exc!r}"
    out["status"] = "PASS" if isinstance(out["duckdb"], str) and \
        isinstance(out["pyarrow"], str) and \
        not out["duckdb"].startswith("NOT_") and not out["pyarrow"].startswith("NOT_") \
        else "DEGRADED"
    return out


def analyze(records: list[dict]) -> dict:
    """24 章：原始 run 进 SQL，输出分阶段聚合；不发布速度排名。"""
    if not records:
        return {"status": "FAIL", "reason": "NO_RECORDS"}
    try:
        import duckdb
    except ImportError as exc:
        return {"status": "FAIL", "reason": "DUCKDB_NOT_INSTALLED", "detail": repr(exc)}
    con = duckdb.connect(":memory:")
    con.execute("CREATE TABLE runs (run_id TEXT, backend TEXT, status TEXT, "
                "total_ms DOUBLE, stage TEXT, stage_ms DOUBLE)")
    rows = []
    for r in records:
        for stage, ms in r.get("timings_ms", {}).items():
            rows.append((str(r.get("run_id", "")), str(r.get("backend", "")),
                         str(r.get("status", "")), float(r.get("total_ms", 0.0)),
                         str(stage), float(ms)))
    con.executemany("INSERT INTO runs VALUES (?, ?, ?, ?, ?, ?)", rows)
    agg = con.execute("SELECT backend, stage, count(*) AS n, "
                      "round(avg(stage_ms), 3) AS mean_ms, "
                      "round(median(stage_ms), 3) AS median_ms "
                      "FROM runs GROUP BY backend, stage "
                      "ORDER BY backend, stage").fetchall()
    columns = ["backend", "stage", "n", "mean_ms", "median_ms"]
    con.close()
    return {"status": "PASS", "engine": "duckdb", "input_rows": len(rows),
            "columns": columns,
            "rows": [dict(zip(columns, row, strict=True)) for row in agg],
            "boundary": "聚合结果用于实验审计，不构成后端优劣结论（6.5 / 44.1）"}


def archive(records: list[dict], path: str) -> dict:
    """24 章：Parquet 稳定导出接口，避免被单一追踪工具锁定。"""
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError as exc:
        return {"status": "FAIL", "reason": "PYARROW_NOT_INSTALLED", "detail": repr(exc)}
    keys = ("run_id", "backend", "status", "total_ms", "verified")
    cols = {k: [r.get(k) if r.get(k) is not None else None for r in records]
            for k in keys}
    table = pa.table(cols)
    pq.write_table(table, path)
    back = pq.read_table(path)
    return {"status": "PASS", "engine": "pyarrow.parquet", "path": path,
            "rows_written": table.num_rows, "rows_read_back": back.num_rows,
            "schema": json.dumps({k: str(v) for k, v in
                                  zip(table.schema.names, table.schema.types, strict=True)}),
            "roundtrip_ok": back.num_rows == table.num_rows}
