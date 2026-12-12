"""第 37 轮「解决全部问题」：把五项挂起里本机能做的全部落地并固定断言。

用户此前明确指出过多次「说做不了其实没查到底」，本轮把边界逐项写死：
  - 能做的：逐项事实转录、符号实读、外部签名接收链路、跨机器零准备重放、L6 受限观测
  - 不能自证的：真实发布信任根的签发主体（密码学事实）
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest  # 第48轮:制品缺失skip守卫

ROOT = Path(__file__).resolve().parent.parent


def _j(rel: str) -> dict:
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


# ---------- A. L5 逐项判定 ----------
def test_l5_determinations_is_fact_transcription_not_legal_opinion():
    d = _j("supply_chain/l5_determinations.json")
    assert d["legal_opinion"] == "NOT_RENDERED"
    assert d["l5_status"] == "PARTIAL_DETERMINED_NO_LEGAL_OPINION"
    assert d["determination_kind"] == "MECHANICAL_TRANSCRIPTION_AND_TEXT_FINGERPRINT"
    # 只在「正式字段」里查；not_claimed 的说明句里本就含这个词，不算字段
    formal = {k: v for k, v in d.items() if k != "not_claimed"}
    assert "licenseConcluded" not in json.dumps(formal, ensure_ascii=False)
    assert any("不写" in x and "法律结论" in x for x in d["not_claimed"])


def test_l5_python_packages_all_but_duckdb_determined():
    d = _j("supply_chain/l5_determinations.json")["layers"]["declared_python_packages"]
    assert d["count"] == 32
    assert d["with_spdx"] == 31
    assert d["left_blank"] == ["duckdb"]
    duck = next(r for r in d["records"] if r["name"] == "duckdb")
    assert duck["spdx_expression"] is None
    assert duck["determination_kind"] == "NO_LOCAL_DECLARATION_LEFT_BLANK"
    for r in d["records"]:
        assert len(r["metadata_sha256"]) == 64


def test_l5_archived_texts_have_real_hashes_and_ffmpeg_source():
    a = _j("supply_chain/l5_determinations.json")["layers"]["archived_license_texts"]
    assert a["count"] >= 40 and a["fingerprint_matched"] >= 35
    assert a["mixed_requires_per_file_read"] >= 3
    for r in a["records"]:
        assert len(r["sha256"]) == 64 and r["bytes"] > 0
        assert r["determination_kind"] == "NOT_LEGAL_OPINION"
    related = [x["file"] for x in a["related_materials"]]
    # 用户第 34 轮点名的 LGPL 合规材料：文件本来就在本地，不需要「等 tarball」
    assert "FFMPEG-SOURCE.md" in related
    assert "PATENTS-LIBWEBP" in related


def test_l5_static_linked_inventory_still_partial():
    d = _j("supply_chain/l5_determinations.json")
    assert d["layers"]["static_linked_full_inventory"]["status"] == "PARTIAL_NOT_FULL_REBUILD"
    assert d["layers"]["binary_symbol_evidence"]["status"] == "SYMBOL_LEVEL_EVIDENCE"


# ---------- B. 符号级二进制实读 ----------
def test_symbol_linkage_glpk_is_parameter_messages_not_dlopen_stub():
    d = _j("spikes/round37/symbol_linkage.json")
    m = d["records"][0]
    assert m["symbol_string_hits"]["glpk"] == 0
    assert m["descriptor_and_loader_messages"]["glpk_descriptor"] > 0
    assert d["verdicts"]["glpk"]["status"] == "NOT_IN_UPSTREAM_WHEEL_PARAMETER_MESSAGES_ONLY"


def test_symbol_linkage_commercial_solvers_and_header_only():
    d = _j("spikes/round37/symbol_linkage.json")
    v = d["verdicts"]
    assert v["gurobi"]["status"] == "DL_OPEN_ADAPTER_STUB_NOT_SHIPPED"
    assert v["xpress"]["status"] == "DL_OPEN_ADAPTER_STUB_NOT_SHIPPED"
    assert v["soplex"]["status"] == "NOT_IN_UPSTREAM_WHEEL_BUILD_OFF"
    assert v["scip"]["status"] == "SHIPPED_IN_UPSTREAM_WHEEL_DYNAMIC"
    assert v["eigen"]["status"] == "HEADER_ONLY_SYMBOL_EVIDENCE"
    assert v["pybind11"]["status"] == "HEADER_ONLY_SYMBOL_EVIDENCE_IN_EXTENSION_MODULE"
    assert "dlopen" in d["records"][0]["dlopen_dlsym_relocs"]
    assert "libscip.so.10.0" in json.dumps(d["records"][0]["NEEDED"])


# ---------- C. 外部签名接收链路 ----------
def test_external_signature_replay_all_nine_cases():
    d = _j("spikes/round37/external_signature_replay.json")
    assert d["status"] == "PASS" and d["cases_total"] == 9
    assert d["cases_unexpected"] == {}
    assert d["cases"]["01_valid_simulated"]["status"] == "PASS"
    assert d["cases"]["01_valid_simulated"]["trust_level"] == \
        "SIMULATED_EXTERNAL_ROOT_NOT_A_TRUST_ROOT"
    for k, v in d["cases"].items():
        if k != "01_valid_simulated":
            assert v["status"] == "FAIL", k
    assert d["trust_level_engineering_artifact"] == "DEMO_SELF_SIGNED_UNCHANGED"


def test_external_signature_receiver_files_and_boundary():
    d = _j("spikes/round37/external_signature_replay.json")
    assert d["receiver_ready"] is True
    assert set(d["receiver_files"]) == {
        "SHA256SUMS.external.sig", "external_public_key.pem",
        "external_signature_meta.json"}
    assert any("私钥不进沙盒" in x for x in d["honest_boundary"])


# ---------- D. 跨机器 / 跨架构分层 ----------
def test_cross_machine_manifest_is_self_contained():
    if not (ROOT.parent / "PolyglotLab_跨机器一键重放包").is_dir():
        pytest.skip("REPLAY_PACK_ABSENT_IN_CLEAN_CLONE: 跑 tools/cross_machine_replay.py 可重建")
    # 工程内留痕只含稳定摘要（不含制品自指数据）
    s = _j("spikes/round37/cross_machine_manifest.json")
    assert s["schema"].endswith("stable/1.0")
    assert "expected_zip_sha256" not in s and "member_sha256" not in s
    assert len(s["source_py_sha256"]) >= 80
    assert s["status_second_physical_host"] == "NOT_EXECUTED_NEEDS_REAL_HOST"
    # 完整清单在仓外包
    d = json.loads((ROOT.parent / "PolyglotLab_跨机器一键重放包" /
                    "expected_manifest.json").read_text(encoding="utf-8"))
    assert d["expected_members"] == len(d["member_sha256"])
    assert len(d["expected_zip_sha256"]) == 64


def test_architecture_independence_is_split_not_conflated():
    a = _j("spikes/round37/cross_machine_manifest.json")["architecture"]
    assert a["source_archive_arch_independent"]["status"] == "VERIFIED"
    assert a["vendored_binaries"]["status"] == "X86_64_ONLY"
    assert len(a["elf_members"]) == 4
    assert len(a["official_package_members"]) == 6
    assert a["execution_on_non_x86_64"] == "NOT_EXECUTED_NEEDS_REAL_HOST"


def test_replay_pack_exists_outside_repo():
    if not (ROOT.parent / "PolyglotLab_跨机器一键重放包").is_dir():
        pytest.skip("REPLAY_PACK_ABSENT_IN_CLEAN_CLONE: 跑 tools/cross_machine_replay.py 可重建")
    p = ROOT.parent / "PolyglotLab_跨机器一键重放包"
    for name in ("replay.sh", "expected_manifest.json", "README.md"):
        assert (p / name).is_file(), name
    assert "PL_MANIFEST" in (p / "replay.sh").read_text(encoding="utf-8")


# ---------- E. L6 受限观测 ----------
def test_l6_observation_is_sandbox_only_and_no_ranking():
    d = _j("supply_chain/l6_observation.json")
    assert d["performance_conclusion"] == "SANDBOX_ONLY_OBSERVATION_NOT_GENERALIZABLE"
    assert d["comparative_ranking"] == "NOT_PUBLISHED"
    assert d["sla_or_capacity_commitment"] == "NONE"
    m = d["measurement"]
    assert m["sample_count"] == 9 and m["warmup_statuses"] == ["WARMUP", "WARMUP"]
    assert len(m["failures"]) == 0 and set(m["statuses"]) == {"SAT"}
    assert m["median_ms"] is not None and m["p95_ms"] is not None
    assert len(d["environment"]) >= 15
    assert any("UNAVAILABLE" in str(v) for v in d["environment"].values())
    assert any("不重采" in x for x in d["limitations"])


# ---------- F. 门禁与文档 ----------
def test_g6_release_enforces_all_round37_evidence():
    t = (ROOT / "tools" / "g6_release.py").read_text(encoding="utf-8")
    assert "l5_determinations.json" in t
    assert "PARTIAL_DETERMINED_NO_LEGAL_OPINION" in t
    assert "SANDBOX_ONLY_OBSERVATION_NOT_GENERALIZABLE" in t
    assert "external_signature_replay.json" in t
    assert "left_blank" in t


def test_claim_gate_guards_new_honest_items():
    t = (ROOT / "tools" / "claim_gate.py").read_text(encoding="utf-8")
    assert "r37_l5_status" in t and "r37_legal_opinion" in t
    assert "r37_l6_conclusion" in t and "r37_glpk_verdict" in t
    assert "NOT_RENDERED" in t and "NOT_PUBLISHED" in t


def test_round37_docs_and_coverage():
    assert (ROOT / "docs" / "第三十七轮_解决全部问题.md").is_file()
    c = _j("spikes/round37_coverage.json")
    assert c["items_resolved"] >= 5
    assert c["l5_legal_opinion"] == "NOT_RENDERED"
    assert c["trust_level"] == "DEMO_SELF_SIGNED"
    assert c["performance_conclusion"] == "SANDBOX_ONLY_OBSERVATION_NOT_GENERALIZABLE"
    assert len(c["remaining_physical_facts"]) >= 3
