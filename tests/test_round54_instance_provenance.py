"""第 54 轮：DSJC125.5 实例溯源与解析守卫。

第 53 轮评审两处未闭合：
  1. 实例文件哈希从未与官方文件比对（125 点/3891 边只是旁证）。
  2. parse_dimacs_col 只读点数，不核对 `p edge N M` 声明的边数。
本轮：官方镜像逐字节比对一致并记入 provenance 证据；解析函数强校验声明边数。
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "spikes"))

from drat_k_sweep import parse_dimacs_col, parse_dimacs_col_with_header

INSTANCE = ROOT / "benchmarks" / "instances" / "DSJC125.5.col"
PROVENANCE = ROOT / "spikes" / "dsjc125_5_provenance.json"


def test_local_instance_matches_recorded_official_sha256():
    """本地实例 sha256 必须与 provenance 记录的官方比对值一致（实例被换即红）。"""
    prov = json.loads(PROVENANCE.read_text(encoding="utf-8"))
    local = hashlib.sha256(INSTANCE.read_bytes()).hexdigest()
    assert local == prov["local_sha256"]
    assert prov["local_sha256"] == prov["official_comparison"]["mirror_sha256"]
    assert prov["official_comparison"]["hash_match"] is True


def test_provenance_parameters_match_instance_header():
    """provenance 登记的点数/头口径与实例文件实况一致（CMU/roars 双索引吻合）。"""
    prov = json.loads(PROVENANCE.read_text(encoding="utf-8"))
    n, edges = parse_dimacs_col(INSTANCE)
    header = prov["file_header"]
    assert n == header["declared_nodes"] == 125
    assert header["declared_edges_in_header"] == 7782
    assert header["edge_lines_parsed"] == len(edges) == 3891
    # 第 55 轮：2× 写成观察到的事实，「有向弧口径」只是未查证解释
    assert header["declared_edges_in_header"] == 2 * header["edge_lines_parsed"]
    assert "两倍" in header["observed_fact"]
    assert "未查证" in header["interpretation_unverified"]
    # 放行口径必须随结果落盘且与实况一致
    assert header["admission_record"]["code"] == "DECLARED_TWICE_PARSED"
    assert (prov["official_comparison"]["secondary_reference_declared"]
            == {"nodes": 125, "edges_undirected": 3891})


def test_provenance_registers_dsjc125_9_observation():
    """DSJC125.9 的观察数据（哈希/文件头）必须在案，且写明「未存入仓库」。"""
    prov = json.loads(PROVENANCE.read_text(encoding="utf-8"))
    x = prov["cross_check_observed_during_comparison"]
    assert len(x["mirror_sha256"]) == 64
    assert x["declared_p_line"] == "p edge 125 13922"
    assert x["edge_lines_parsed"] == 6961
    assert x["declared_p_line"].split()[-1] == str(2 * x["edge_lines_parsed"])
    assert "未存入仓库" in x["file"] or "一次性观察" in x["note"]


def test_parse_rejects_declared_edge_count_mismatch(tmp_path):
    """头声明既非 e 行数也非 2× 时必须抛错，不得静默进入编码链。"""
    bad = tmp_path / "mismatch.col"
    bad.write_text("c 头尾不一致的实例\n"
                   "p edge 4 5\n"
                   "e 1 2\ne 2 3\ne 3 4\n", encoding="utf-8")
    with pytest.raises(ValueError, match="声明"):
        parse_dimacs_col(bad)


def test_parse_accepts_2x_directed_arc_header(tmp_path):
    """DSJ 官方口径（头声明 2× e 行数）必须放行，且口径落盘可查。"""
    ok = tmp_path / "dsj_style.col"
    ok.write_text("c DSJ 口径\np edge 4 6\n"
                  "e 1 2\ne 2 3\ne 3 4\n", encoding="utf-8")
    n, edges, admission = parse_dimacs_col_with_header(ok)
    assert n == 4 and len(edges) == 3
    assert admission == "DECLARED_TWICE_PARSED"
    ok2 = tmp_path / "equal_style.col"
    ok2.write_text("p edge 4 3\ne 1 2\ne 2 3\ne 3 4\n", encoding="utf-8")
    _n, _e, adm2 = parse_dimacs_col_with_header(ok2)
    assert adm2 == "DECLARED_EQUALS_PARSED"


def test_parse_rejects_self_loop_and_duplicate(tmp_path):
    """自环与重复边是结构异常，必须抛错。"""
    loop = tmp_path / "loop.col"
    loop.write_text("p edge 3 1\ne 2 2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="自环"):
        parse_dimacs_col(loop)
    dup = tmp_path / "dup.col"
    dup.write_text("p edge 3 4\ne 1 2\ne 1 2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="重复"):
        parse_dimacs_col(dup)
    oob = tmp_path / "oob.col"
    oob.write_text("p edge 3 1\ne 1 9\n", encoding="utf-8")
    with pytest.raises(ValueError, match="越界"):
        parse_dimacs_col(oob)


def test_parse_accepts_consistent_file():
    """真实官方实例在守卫下照常解析（125 点 / 3891 条无向边）。"""
    n, edges = parse_dimacs_col(INSTANCE)
    assert n == 125 and len(edges) == 3891
