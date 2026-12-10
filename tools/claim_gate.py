"""第 25 轮 · 验收声明门禁（把结论纪律变成机器会拒绝的规则）。

背景：第 24 轮复盘里六条硬规矩只写在仓外文档里，靠人记。本模块把它们变成
「声明 vs 从原始来源重算」的逐项核对，并接入 g6_release.main()：
任一不符，打包直接失败，不抛异常、不静默降级。

刻意不检查文档措辞（那是形式主义），只检查可重算的事实：
  1. 回归数：从持久层原始 pytest 输出按 progress 行首连续点解析，
     不接受全文 count('.')（第 24 轮把 Python 3.16 的点也算进去得过 242）。
  2. 静态检查数：从 ruff / mypy 原始证据重算，且完整口径必须全为 EXE002。
  3. 源码树指纹：52(+新增) 个 .py 逐文件聚合，与声明一致。
  4. 挂起项：UNVERIFIED / NOT_EXECUTED / INPUT_INVENTORY_ONLY 不得被悄悄改成 PASS。
   唯一合法例外是 regen_cross_kernel：第 31 轮带完整 guest 证据转正，
   由 check_charter() 强制校验证据，缺任一证据即拒绝发布。
  5. 验收原始输出必须存在于持久层（不在 /tmp），否则拒绝发布。

声明文件 supply_chain/acceptance_claim.json 由 --build 生成并入包，
内容不含制品自身哈希/签名，因此打包前校验无循环依赖。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SC = os.path.join(ROOT, "supply_chain")
WORKSPACE = os.path.dirname(ROOT)
CLAIM_PATH = os.path.join(SC, "acceptance_claim.json")

# 规矩 6：验收原始输出必须落在持久层，不能只在 /tmp 里留一份会被重置清掉的日志
REGRESSION_LOG = os.path.join(WORKSPACE, "PolyglotLab_最终回归日志.txt")

RUFF_GATED = os.path.join(SC, "..", "spikes", "l0", "ruff_0.17.6_final.json")
RUFF_FULL = os.path.join(SC, "..", "spikes", "l0", "ruff_0.17.6_final_full.json")
MYPY_TXT = os.path.join(SC, "..", "spikes", "l0", "mypy_1.18.2_final.txt")

# 第 26 轮：立项材料纳入发布门禁，防止「写份文档就算做完」或材料被删
CHARTER = os.path.join(SC, "..", "spikes", "round26_regen_charter.json")
PREFLIGHT = os.path.join(SC, "..", "spikes", "round26_preflight.json")
RUNBOOK = os.path.join(SC, "..", "tools", "regen_cross_kernel.py")
REGEN_EVIDENCE = os.path.join(SC, "..", "spikes")
BASELINE_ZIP_SHA256 = "4437791cb4dd9ad3655913bf75de322a3788fe0ccf108188c086e29dd79e0cf8"

CACHE_DIRS = frozenset({
    ".git", ".mypy_cache", ".ruff_cache", "__pycache__",
    ".pytest_cache", ".hypothesis", "runs_workspace",
})


def _p(rel: str) -> str:
    return os.path.normpath(os.path.join(ROOT, rel))


def _read_json(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def parse_regression_log(path: str = REGRESSION_LOG) -> dict:
    """只数 progress 行首的连续点；不用全文 count('.')。"""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        return {"status": "FAIL", "reason": f"REGRESSION_LOG_UNREADABLE: {exc!r}"}
    passed = sum(len(m.group(0)) for m in re.finditer(r"^\.+", text, re.MULTILINE))
    failed = len(re.findall(r"^FAILED", text, re.MULTILINE))
    errors = len(re.findall(r"^ERROR", text, re.MULTILINE))
    if passed == 0:
        return {"status": "FAIL", "reason": "REGRESSION_LOG_NO_PROGRESS_LINES"}
    if "[100%]" not in text:
        return {"status": "FAIL", "reason": "REGRESSION_LOG_INCOMPLETE"}
    if failed or errors:
        return {"status": "FAIL",
                "reason": f"REGRESSION_NOT_GREEN: failed={failed} errors={errors}"}
    return {"status": "PASS", "passed": passed, "failed": failed,
            "errors": errors, "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()}


def parse_ruff() -> dict:
    try:
        gated = _read_json(os.path.normpath(RUFF_GATED))
        full = _read_json(os.path.normpath(RUFF_FULL))
    except (OSError, ValueError) as exc:
        return {"status": "FAIL", "reason": f"RUFF_EVIDENCE_UNREADABLE: {exc!r}"}
    codes = [x.get("code") for x in full]
    other = sorted({c for c in codes if c != "EXE002"})
    n_gated = len(gated)
    # 不只是「记录数字」：未真正达标就拒绝声明，杜绝把非 EXE002 告警写进账本
    if n_gated or other:
        return {"status": "FAIL",
                "reason": f"RUFF_NOT_GATED_ZERO: gated={n_gated} other={other}",
                "gated": n_gated, "full_total": len(full),
                "full_exe002": codes.count("EXE002"), "full_other": other}
    return {"status": "PASS", "gated": n_gated, "full_total": len(full),
            "full_exe002": codes.count("EXE002"), "full_other": other}


def parse_mypy() -> dict:
    try:
        text = Path(os.path.normpath(MYPY_TXT)).read_text(encoding="utf-8")
    except OSError as exc:
        return {"status": "FAIL", "reason": f"MYPY_EVIDENCE_UNREADABLE: {exc!r}"}
    m = re.search(r"Success: no issues found in (\d+) source files", text)
    if not m:
        return {"status": "FAIL", "reason": "MYPY_NOT_ZERO_FINDINGS"}
    return {"status": "PASS", "source_files": int(m.group(1))}


def source_tree_sha256() -> tuple[str, int]:
    """与 check_l0_gate 同口径的独立实现（rel + 内容逐文件聚合）。"""
    h = hashlib.sha256()
    n = 0
    for sub in ("src", "tools", "tests", "spikes"):
        base = os.path.join(ROOT, sub)
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(
                d for d in dirnames if d not in CACHE_DIRS and not d.startswith("demo_runs"))
            for fn in sorted(filenames):
                if not fn.endswith(".py"):
                    continue
                fp = os.path.join(dirpath, fn)
                rel = os.path.relpath(fp, ROOT).replace(os.sep, "/")
                h.update(rel.encode("utf-8") + b"\0")
                h.update(Path(fp).read_bytes() + b"\0")
                n += 1
    return h.hexdigest(), n


def _dig(obj, dotted: str):
    cur = obj
    for part in dotted.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


# 规矩 1/4：挂起项必须有显式状态，且不得被包装成 PASS / COMPLETE
REQUIRED_HONEST = (
    ("supply_chain/native_component_audit.json",
     "layers.L5_static_linked_full_inventory.status", ("UNVERIFIED",)),
    ("supply_chain/native_inventory.json",
     "third_party_license_status", ("UNVERIFIED",)),
    ("supply_chain/l5_input_inventory.json",
     "status", ("INPUT_INVENTORY_ONLY",)),
    # 第 37 轮：新增证据也必须显式标状态，不得被悄悄改成 PASS / 已解决。
    ("supply_chain/l5_determinations.json",
     "legal_opinion", ("NOT_RENDERED",)),
    ("supply_chain/l5_determinations.json",
     "l5_status", ("PARTIAL_DETERMINED_NO_LEGAL_OPINION",)),
    ("supply_chain/l5_determinations.json",
     "layers.static_linked_full_inventory.status", ("PARTIAL_NOT_FULL_REBUILD",)),
    ("supply_chain/l6_observation.json",
     "performance_conclusion", ("SANDBOX_ONLY_OBSERVATION_NOT_GENERALIZABLE",)),
    ("supply_chain/l6_observation.json",
     "comparative_ranking", ("NOT_PUBLISHED",)),
    ("spikes/round37/external_signature_replay.json",
     "trust_level_engineering_artifact", ("DEMO_SELF_SIGNED_UNCHANGED",)),
    ("spikes/round37/cross_machine_manifest.json",
     "status_second_physical_host", ("NOT_EXECUTED_NEEDS_REAL_HOST",)),
    ("spikes/round37/cross_machine_manifest.json",
     "architecture.execution_on_non_x86_64", ("NOT_EXECUTED_NEEDS_REAL_HOST",)),
    # 第 38 轮：主项目协议是权利人指定的事实，但法律意见边界不得被改写。
    ("supply_chain/primary_license.json",
     "spdx_expression", ("AGPL-3.0-only",)),
    ("supply_chain/primary_license.json",
     "legal_opinion", ("NOT_RENDERED",)),
    ("supply_chain/primary_license.json",
     "compatibility_assessment", ("NOT_RENDERED",)),
    ("supply_chain/primary_license.json",
     "distribution", ("INTERNAL_RESEARCH_NO_EXTERNAL_DISTRIBUTION",)),
)


def check_honest_items() -> dict:
    bad = []
    for rel, dotted, allowed in REQUIRED_HONEST:
        try:
            val = _dig(_read_json(_p(rel)), dotted)
        except (OSError, ValueError) as exc:
            bad.append({"item": f"{rel}::{dotted}", "reason": f"UNREADABLE {exc!r}"})
            continue
        if val not in allowed:
            bad.append({"item": f"{rel}::{dotted}", "actual": val,
                        "expected": list(allowed)})
    # regen_cross_kernel 必须在证据里仍是非完成态。
    # 实际证据把标记写在**字符串值**里（如 still_open: "regen_cross_kernel=NOT_EXECUTED"），
    # 也有写在键名里的可能，两种都要覆盖；找不到标记也算被抹掉。
    def walk(obj, prefix=""):
        if isinstance(obj, dict):
            for k, v in obj.items():
                yield from walk(v, f"{prefix}.{k}" if prefix else str(k))
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                yield from walk(v, f"{prefix}[{i}]")
        elif isinstance(obj, str):
            yield prefix, obj

    marker = 0
    for rel in ("spikes/round20_self_download_evidence.json",
                "spikes/round19_repro_matrix.json",
                "supply_chain/l0_static_check.json"):
        try:
            data = _read_json(_p(rel))
        except (OSError, ValueError):
            continue
        for path, val in walk(data):
            if "regen_cross_kernel" not in path and "regen_cross_kernel" not in val:
                continue
            if "NOT_EXECUTED" in val or "PENDING" in val:
                marker += 1
            elif "=PASS" in val or "=COMPLETE" in val:
                bad.append({"item": f"{rel}::{path}",
                            "reason": "挂起标记被改写为完成态", "actual": val})
    if marker == 0:
        bad.append({"item": "regen_cross_kernel",
                    "reason": "证据中找不到 NOT_EXECUTED 挂起标记（可能被删除）"})
    return {"status": "PASS" if not bad else "FAIL", "violations": bad,
            "not_executed_markers_found": marker}


def check_charter() -> dict:
    """第 31 轮：跨内核重放已带完整证据转正；缺任一证据即拒绝发布。

    纪律不变：不能只改状态字符串就算做完。PASS 必须同时满足
    （a）章程/WBS 状态一致；（b）boot log 八项 marker 齐；（c）guest 重放
    逐成员 SAME 且 zip sha 与基线一致；（d）43.6 的 v3 失败记录仍在；
    （e）runbook 仍是只读工具、preflight 仍 PASS。
    历史证据文件里的 NOT_EXECUTED 字样按「只追加不改写」保留，
    由 check_honest_items 继续守护其余挂起项。
    """
    bad = []
    charter = {}
    preflight = {}
    try:
        charter = _read_json(os.path.normpath(CHARTER))
    except (OSError, ValueError) as exc:
        bad.append({"item": "round26_regen_charter.json",
                    "reason": f"MISSING_OR_INVALID: {exc!r}"})
    try:
        preflight = _read_json(os.path.normpath(PREFLIGHT))
    except (OSError, ValueError) as exc:
        bad.append({"item": "round26_preflight.json",
                    "reason": f"MISSING_OR_INVALID: {exc!r}"})
    if charter:
        if charter.get("status") != "EXECUTED_PASS_SAME":
            bad.append({"item": "charter.status", "actual": charter.get("status")})
        if _dig(charter, "current_state.regen_cross_kernel") != "PASS":
            bad.append({"item": "current_state.regen_cross_kernel",
                        "reason": "PASS 必须带完整证据，不得无证据回退或提前改写",
                        "actual": _dig(charter, "current_state.regen_cross_kernel")})
        phases = {w.get("phase"): w.get("status") for w in charter.get("wbs", [])}
        if any(phases.get(p) != "DONE" for p in ("P0", "P1", "P2", "P3", "P4")):
            bad.append({"item": "charter.wbs", "actual": phases,
                        "reason": "P0–P4 必须全部 DONE"})
    if preflight:
        if preflight.get("status") != "PASS":
            bad.append({"item": "preflight.status", "actual": preflight.get("status")})
        if preflight.get("round20_bytes_match") != "7/7":
            bad.append({"item": "preflight.round20_bytes_match",
                        "actual": preflight.get("round20_bytes_match")})

    ev_dir = Path(REGEN_EVIDENCE)
    boot = ev_dir / "round31_cross_kernel_boot.log"
    replay_p = ev_dir / "round31_guest_replay.json"
    manifest_p = ev_dir / "round31_input_manifest.json"
    timeout_p = ev_dir / "round31_v3_timeout.json"
    evidence_p = ev_dir / "round31_cross_kernel_evidence.json"
    for p in (boot, replay_p, manifest_p, timeout_p, evidence_p):
        if not p.is_file():
            bad.append({"item": p.name, "reason": "MISSING_REGEN_EVIDENCE"})
    if boot.is_file():
        text = boot.read_text(encoding="utf-8", errors="replace")
        for marker in ("Linux version 6.8.0-155-generic", "Run /init",
                       "POLYGLOTLAB_CROSS_KERNEL_BOOT_MARKER", "BOOT_OK",
                       "REGEN_RESULT_BEGIN", "PYTHON_EXIT=0", "MARKER_END",
                       "reboot: Power down"):
            if marker not in text:
                bad.append({"item": "round31_cross_kernel_boot.log",
                            "reason": f"缺 marker {marker}"})
    if replay_p.is_file():
        try:
            d = _read_json(str(replay_p))
            cmp_ = d.get("comparison", {})
            if cmp_.get("status") != "SAME":
                bad.append({"item": "guest_replay.comparison.status",
                            "actual": cmp_.get("status")})
            if cmp_.get("guest_member_count") != 226 or cmp_.get("content_changed") != []:
                bad.append({"item": "guest_replay.comparison",
                            "reason": "成员数或内容差异不符", "actual": cmp_})
            if d.get("replay", {}).get("sha256") != BASELINE_ZIP_SHA256:
                bad.append({"item": "guest_replay.replay.sha256",
                            "actual": d.get("replay", {}).get("sha256")})
            if d.get("environment", {}).get("guest_kernel") != "6.8.0-155-generic":
                bad.append({"item": "guest_replay.environment.guest_kernel",
                            "actual": d.get("environment", {}).get("guest_kernel")})
        except (OSError, ValueError) as exc:
            bad.append({"item": "round31_guest_replay.json", "reason": repr(exc)})
    if manifest_p.is_file():
        try:
            m = _read_json(str(manifest_p))
            if m.get("member_count") != 226 or m.get("base_zip_sha256") != BASELINE_ZIP_SHA256:
                bad.append({"item": "round31_input_manifest.json",
                            "reason": "基准清单与第26轮制品不符"})
        except (OSError, ValueError) as exc:
            bad.append({"item": "round31_input_manifest.json", "reason": repr(exc)})
    if timeout_p.is_file():
        try:
            v = _read_json(str(timeout_p))
            if v.get("qemu_exit") != 124 or "TIMEOUT" not in str(v.get("result", "")):
                bad.append({"item": "round31_v3_timeout.json",
                            "reason": "43.6 失败记录被删改"})
        except (OSError, ValueError) as exc:
            bad.append({"item": "round31_v3_timeout.json", "reason": repr(exc)})
    try:
        src = Path(os.path.normpath(RUNBOOK)).read_text(encoding="utf-8")
        if "import subprocess" in src:
            bad.append({"item": "runbook", "reason": "出现了进程启动能力，不再是只读工具"})
        for token in ("EXECUTION_COMMANDS", "qemu_launched", "--input-manifest"):
            if token not in src:
                bad.append({"item": "runbook", "reason": f"缺关键标记 {token}"})
    except OSError as exc:
        bad.append({"item": "runbook", "reason": f"MISSING: {exc!r}"})
    return {"status": "PASS" if not bad else "FAIL", "violations": bad,
            "charter_status": charter.get("status"),
            "regen_cross_kernel": _dig(charter, "current_state.regen_cross_kernel"),
            "preflight_assets_match": preflight.get("round20_bytes_match")}


def recompute() -> dict:
    """从原始来源重算全部可核对事实。"""
    reg = parse_regression_log()
    ruff = parse_ruff()
    mypy = parse_mypy()
    honest = check_honest_items()
    charter = check_charter()
    tree, n = source_tree_sha256()
    parts = [reg, ruff, mypy, honest, charter]
    bad = [x for x in parts if x["status"] != "PASS"]
    claim = {
        "schema": "polyglotlab-acceptance-claim/1.0",
        "regression_passed": reg.get("passed"),
        "regression_failed": reg.get("failed"),
        "regression_errors": reg.get("errors"),
        # 不绑定日志字节哈希：pytest 输出的字节稳定性不是本工程控制的不变式，
        # 绑上去会让「回归→重建声明→再回归」陷入无意义的循环。规矩 6 由
        # REGRESSION_LOG 必须存在于持久层 + 可解析 + 全绿来落实。
        "regression_log": os.path.basename(REGRESSION_LOG),
        "ruff_gated_findings": ruff.get("gated"),
        "ruff_full_total": ruff.get("full_total"),
        "ruff_full_exe002": ruff.get("full_exe002"),
        "mypy_source_files": mypy.get("source_files"),
        "source_tree_sha256": tree,
        "source_tree_py_files": n,
        "honest_items": honest["violations"],
        "not_executed_markers_found": honest["not_executed_markers_found"],
        "charter_status": charter.get("charter_status"),
        "charter_regen_cross_kernel": charter.get("regen_cross_kernel"),
        "preflight_assets_match": charter.get("preflight_assets_match"),
    }
    def _r37(rel: str, dotted: str):
        """第 37 轮字段一律从原始证据重算；读不到返回 None 由 honest 门禁兜住。"""
        try:
            return _dig(_read_json(_p(rel)), dotted)
        except (OSError, ValueError):
            return None
    claim.update({
        "r37_l5_status": _r37("supply_chain/l5_determinations.json", "l5_status"),
        "r37_legal_opinion": _r37("supply_chain/l5_determinations.json", "legal_opinion"),
        "r37_l6_conclusion": _r37("supply_chain/l6_observation.json", "performance_conclusion"),
        "r37_l6_ranking": _r37("supply_chain/l6_observation.json", "comparative_ranking"),
        "r37_external_sig_replay": _r37("spikes/round37/external_signature_replay.json", "status"),
        "r37_external_sig_cases": _r37("spikes/round37/external_signature_replay.json", "cases_total"),
        "r37_second_host": _r37("spikes/round37/cross_machine_manifest.json", "status_second_physical_host"),
        "r37_glpk_verdict": _r37("spikes/round37/symbol_linkage.json", "verdicts.glpk.status"),
    })
    # 第 38 轮：LICENSE 哈希从文件本体重算，不读声明自己；其余从声明重算。
    claim.update({
        "r38_primary_spdx": _r37("supply_chain/primary_license.json", "spdx_expression"),
        "r38_license_sha256": hashlib.sha256(
            Path(_p("LICENSE")).read_bytes()).hexdigest(),
        "r38_legal_opinion": _r37("supply_chain/primary_license.json", "legal_opinion"),
        "r38_section13_verified": _r37(
            "supply_chain/primary_license.json",
            "license_text.cross_check_result.section_13_matches_gnu_official"),
    })
    return {"claim": claim, "problems": bad}


def check_claim_gate() -> dict:
    """逐项重算比对；任何不符返回明确 FAIL，绝不抛异常、绝不静默通过。"""
    try:
        declared = _read_json(CLAIM_PATH)
    except (OSError, ValueError) as exc:
        return {"status": "FAIL", "mismatches": [
            {"item": "acceptance_claim.json", "reason": f"MISSING_OR_INVALID: {exc!r}"}]}
    actual = recompute()
    if actual["problems"]:
        return {"status": "FAIL", "mismatches": actual["problems"]}
    live = actual["claim"]
    mismatches = []
    for key, val in live.items():
        if key not in declared:
            mismatches.append({"item": key, "reason": "声明缺字段", "actual": val})
        elif declared[key] != val:
            mismatches.append({"item": key, "declared": declared[key], "actual": val})
    return {"status": "PASS" if not mismatches else "FAIL",
            "mismatches": mismatches,
            "checked_fields": len(live),
            "mode": "DECLARATION_VS_RECOMPUTED_EVIDENCE"}


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--build" in argv:
        out = recompute()
        if out["problems"]:
            print(json.dumps({"status": "FAIL", "problems": out["problems"]},
                             ensure_ascii=False, indent=2))
            return 1
        os.makedirs(SC, exist_ok=True)
        Path(CLAIM_PATH).write_text(
            json.dumps(out["claim"], ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8")
        print(json.dumps({"status": "BUILT", "path": CLAIM_PATH,
                          "regression_passed": out["claim"]["regression_passed"],
                          "source_tree_sha256": out["claim"]["source_tree_sha256"]},
                         ensure_ascii=False, indent=2))
        return 0
    res = check_claim_gate()
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
