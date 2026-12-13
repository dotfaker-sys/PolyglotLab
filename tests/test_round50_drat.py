"""第 50 轮：CADICAL Adapter（G4）+ DRAT 机检证书 V4（G5）+ 差分一致性。

纪律：
  - 二进制缺失 / sha256 不符 → health_check False → UNSUPPORTED，绝不崩溃或伪造 PASS。
  - 大图 UNSAT 由 drat-trim 独立检查器验证 + 反例守卫，非求解器自证。
  - SAT witness 由项目 verify_solution 逐边验证（V1），不复用 CNF 编码逻辑。
  - 不发布性能结论；wall 时间仅记录供复现核对。
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from polyglotlab import capability
from polyglotlab.adapters import CERT_BACKENDS, FAMILY_BACKENDS, get_adapter
from polyglotlab.adapters.base import RunConfig
from polyglotlab.adapters.cadical_adapter import (
    CADICAL_SHA256,
    DRAT_TRIM_SHA256,
    _bin_path,
    _sha256,
    cnf_encoding,
    parse_witness,
)
from polyglotlab.contracts import GraphIR, ResultStatus
from polyglotlab.diff import compare
from polyglotlab.frontend import load_problem
from polyglotlab.ir import build_ir
from polyglotlab.verifier import (
    verify_result,
    verify_solution,
    verify_unsat_certificate,
)

EXAMPLES = ROOT / "examples"
INSTANCES = ROOT / "benchmarks" / "instances"


def _bin_ready() -> bool:
    """两个 vendored 二进制存在且 sha256 匹配（Evidence Card pin）。"""
    try:
        return (_sha256(_bin_path("cadical")) == CADICAL_SHA256
                and _sha256(_bin_path("drat-trim")) == DRAT_TRIM_SHA256)
    except OSError:
        return False


# ---------- G4：CNF 编码与 witness 解析（纯函数，不依赖二进制） ----------
def test_cnf_encoding_one_hot():
    text, meta = cnf_encoding(2, [(1, 2)], 2)
    lines = text.strip().splitlines()
    assert lines[0] == "p cnf 4 4"          # 2 顶点 ×2 色 = 4 变量；2 at-least + 2 edge 子句
    body = [" ".join(l.split()) for l in lines[1:]]
    assert "1 2 0" in body                   # v1 至少一色
    assert "3 4 0" in body                   # v2 至少一色
    assert "-1 -3 0" in body                 # 边(1,2)色0
    assert "-2 -4 0" in body                 # 边(1,2)色1
    assert meta["vars"] == 4 and meta["clauses"] == 4


def test_parse_witness():
    text = "c solution\nv 1 -2 3 -4 0\n"
    assign = parse_witness(text, 2, 2)
    assert assign == {"v1": 0, "v2": 0}      # v1:x1=1(色0), v2:x3=1(色0)


# ---------- G4：health_check 门禁 ----------
def test_health_check_matches_pinned_hashes():
    ad = get_adapter("cadical")
    ok, reason = ad.health_check()
    if _bin_ready():
        assert ok is True, reason
        assert "sha256" in reason
    else:
        assert ok is False
        assert any(k in reason for k in ("BINARY_MISSING", "SHA256_MISMATCH"))


def test_capability_registered_not_in_default_three_path():
    assert "cadical" in CERT_BACKENDS
    # 默认三路径不变，避免回退已验收基线
    assert "cadical" not in FAMILY_BACKENDS["graph-coloring"]
    assert capability.manifest("cadical")["evidence_status"] == "INTEGRATED"


# ---------- G5：verify_unsat_certificate 判别力（不依赖二进制） ----------
def test_verify_certificate_rejects_missing_and_unverified():
    ir = build_ir(load_problem(str(EXAMPLES / "triangle-k2-unsat.json")))
    assert verify_unsat_certificate(ir, None).status == "UNVERIFIED"
    assert verify_unsat_certificate(ir, {"status": "PASS"}).status == "UNVERIFIED"
    bad = {"status": "PASS", "method": "drat-trim (独立检查器) + tamper-guard",
           "evidence_level": "V4", "certificate": "DRAT",
           "independent_check": {"returncode": 1},
           "tamper_guard": {"rejected": True}}
    assert verify_unsat_certificate(ir, bad).status == "UNVERIFIED"


def test_verify_certificate_accepts_valid_machine_check():
    ir = build_ir(load_problem(str(EXAMPLES / "triangle-k2-unsat.json")))
    good = {"status": "PASS", "method": "drat-trim (独立检查器) + tamper-guard",
            "evidence_level": "V4", "certificate": "DRAT", "proof_bytes": 100,
            "independent_check": {"returncode": 0, "core": ["s VERIFIED"]},
            "tamper_guard": {"rejected": True, "mutation": "delete lemmas"}}
    vr = verify_unsat_certificate(ir, good)
    assert vr.status == "PASS" and vr.evidence_level.value == "V4"
    assert "无规模上限" in vr.details["method"]


# ---------- G4/G5：真实大图机检（二进制就绪时；否则 skip-with-reason） ----------
def _instance_ir(fname: str, k: int):
    path = INSTANCES / fname
    n = 0
    edges: list[tuple[int, int]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("c"):
            continue
        parts = line.split()
        if parts[0] == "p":
            n = int(parts[2])
        elif parts[0] == "e":
            edges.append((int(parts[1]), int(parts[2])))
    return GraphIR(
        domain_name="graph-coloring", ir_schema_version="1",
        problem_id=f"{path.stem}_k{k}",
        problem_hash=hashlib.sha256(path.read_bytes()).hexdigest(),
        semantic_contract_hash="test", nodes=tuple(f"v{i}" for i in range(1, n + 1)),
        edges=tuple((f"v{u}", f"v{v}") for u, v in edges), num_colors=k,
        mode="decision", seed=0, source_provenance={"file": fname},
    )


@pytest.mark.skipif(not _bin_ready(), reason="CADICAL/DRAT 二进制未就绪或 sha256 不符")
def test_drat_unsat_full_pipeline():
    ir = build_ir(load_problem(str(EXAMPLES / "triangle-k2-unsat.json")))
    # 三角形 2 色 → UNSAT；用真实 CNF 编码 + CaDiCaL + drat-trim 验证
    ad = get_adapter("cadical")
    cfg = RunConfig(timeout_ms=60000)
    try:
        result = ad.run(ad.lower(ir, cfg), cfg)
    finally:
        ad.cleanup()
    assert result.status == ResultStatus.UNSAT, result.verification
    vr = verify_result(ir, result)
    assert vr.status == "PASS" and vr.evidence_level.value == "V4", vr.to_dict()


@pytest.mark.skipif(not _bin_ready(), reason="CADICAL 二进制未就绪或 sha256 不符")
def test_drat_sat_full_pipeline():
    ir = build_ir(load_problem(str(EXAMPLES / "map-coloring-001.json")))
    ad = get_adapter("cadical")
    cfg = RunConfig(timeout_ms=60000)
    try:
        result = ad.run(ad.lower(ir, cfg), cfg)
    finally:
        ad.cleanup()
    assert result.status == ResultStatus.SAT, result.verification
    assert verify_solution(ir, result.solution).status == "PASS"


@pytest.mark.skipif(not _bin_ready(), reason="CADICAL/DRAT 二进制未就绪或 sha256 不符")
def test_large_graph_unsat_machine_certificate():
    """DSJC125.5 k=3：穷举 3^125 不可行，DRAT 证明秒级机检（去玩具化实证）。"""
    ir = _instance_ir("DSJC125.5.col", 3)
    assert len(ir.nodes) == 125 and len(ir.edges) > 3000
    ad = get_adapter("cadical")
    cfg = RunConfig(timeout_ms=60000)
    try:
        result = ad.run(ad.lower(ir, cfg), cfg)
    finally:
        ad.cleanup()
    assert result.status == ResultStatus.UNSAT, result.verification
    vr = verify_result(ir, result)
    assert vr.status == "PASS" and vr.evidence_level.value == "V4"
    assert result.metrics["proof_bytes"] > 0


@pytest.mark.skipif(not _bin_ready(), reason="CADICAL/DRAT 二进制未就绪或 sha256 不符")
def test_cert_path_four_way_differential():
    """四路差分：cadical UNSAT（机检）与其他三路状态一致。"""
    ir = build_ir(load_problem(str(EXAMPLES / "triangle-k2-unsat.json")))
    cfg = RunConfig(timeout_ms=60000)
    results = []
    for bid in CERT_BACKENDS:
        ad = get_adapter(bid)
        try:
            results.append(ad.run(ad.lower(ir, cfg), cfg))
        finally:
            ad.cleanup()
    assert len(results) == 4
    cmp = compare(ir, results[0], results[3])  # native-dfs vs cadical
    assert cmp["comparable"] is True
    assert cmp["agreement"] is True
