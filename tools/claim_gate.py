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
# 第 43 轮：这两个常量只用于校验第 31/32 轮「跨内核 guest 重放」的历史证据，
# 不是当前制品基准。原名 BASELINE_ZIP_SHA256 / 裸 226 容易被误读成当前值，
# 故带轮次重命名；历史证据按只追加不改写保留。
ROUND26_BASELINE_ZIP_SHA256 = "4437791cb4dd9ad3655913bf75de322a3788fe0ccf108188c086e29dd79e0cf8"
ROUND31_GUEST_MEMBER_COUNT = 226

# 第 43 轮：验收声明此前只从「第 18 轮弱口径旧快照」重算 mypy 文件数（24，
# 无 --check-untyped-defs），而 L0 / 审查器 / 真实源码都已是 46。build 写 24、
# gate 读 24，自洽却与当前事实不符。新增严格口径证据作为独立重算来源。
MYPY_STRICT_TXT = os.path.join(SC, "..", "spikes", "round36", "mypy_strict.txt")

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
    """按 pytest -q 进度行逐字符计数（第 56 轮修正退化解析）。

    原实现用 ^\\.+ 只数每行行首连续点：pytest -q 的进度行是 . 与 s 混合的
    72 字符块，遇到 s（skip）就截断，30 个分散的 s 把 502 项的 passed 从
    472 低估成 244。现改为只统计以 [ NN%] 结尾的进度行，逐字符数
    . / s / F / E，得到与 JUnit XML 一致的权威计数；全绿判定仍看失败行。
    """
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        return {"status": "FAIL", "reason": f"REGRESSION_LOG_UNREADABLE: {exc!r}"}
    passed = skipped = failed = errors = 0
    progress_lines = 0
    for line in text.splitlines():
        m = re.match(r"^([.sFE]+)\s+\[\s*\d+%\]\s*$", line)
        if not m:
            continue
        progress_lines += 1
        body = m.group(1)
        passed += body.count(".")
        skipped += body.count("s")
        failed += body.count("F")
        errors += body.count("E")
    # FAILED / ERROR 摘要行做双保险：进度行里的 F/E 已计入，取较大者避免漏判
    failed = max(failed, len(re.findall(r"^FAILED\b", text, re.MULTILINE)))
    errors = max(errors, len(re.findall(r"^ERROR\b", text, re.MULTILINE)))
    if progress_lines == 0 or passed == 0:
        return {"status": "FAIL", "reason": "REGRESSION_LOG_NO_PROGRESS_LINES"}
    if "[100%]" not in text:
        return {"status": "FAIL", "reason": "REGRESSION_LOG_INCOMPLETE"}
    if failed or errors:
        return {"status": "FAIL",
                "reason": f"REGRESSION_NOT_GREEN: failed={failed} errors={errors}"}
    return {"status": "PASS", "passed": passed, "skipped": skipped,
            "failed": failed, "errors": errors,
            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()}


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


def src_py_count() -> int:
    """真实 src/polyglotlab 下 .py 文件数（mypy 严格口径应覆盖的范围）。"""
    return len([q for q in Path(_p("src/polyglotlab")).rglob("*.py")
                if "__pycache__" not in str(q)])


def parse_mypy_strict() -> dict:
    """从审查器真跑的严格口径证据重算，并强制等于真实源码数。

    第 43 轮：这是打破「声明自洽但过期」循环的关键。旧 parse_mypy() 读的是
    spikes/l0/mypy_1.18.2_final.txt —— 第 18 轮 24 文件快照，证据正文明确写着
    'By default the bodies of untyped functions are not checked'，是弱口径。
    """
    try:
        text = Path(os.path.normpath(MYPY_STRICT_TXT)).read_text(encoding="utf-8")
    except OSError as exc:
        return {"status": "FAIL",
                "reason": f"MYPY_STRICT_EVIDENCE_UNREADABLE: {exc!r}"}
    errors = [l for l in text.splitlines() if ": error:" in l]
    m = re.search(r"(\d+) source files", text)
    files = int(m.group(1)) if m else 0
    src = src_py_count()
    if errors or files != src:
        return {"status": "FAIL", "reason":
                f"STRICT_MYPY_STALE_OR_DIRTY errors={len(errors)} "
                f"files={files} src={src}",
                "source_files": files, "errors": len(errors),
                "src_py_files": src}
    return {"status": "PASS", "source_files": files, "errors": len(errors),
            "src_py_files": src}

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


# ── 第 48 轮：活证据链（解冻） ─────────────────────────────────────
# 背景：旧口径只覆盖 src/tools/tests/spikes 的 .py，第 47 轮把 TUI 探针放
# 进 tui/src/*.ts 就"不触发 417 重收敛"——指纹的盲区成了绕过的通道。
# 新口径 declaration_tree_sha256 覆盖所有影响声明的输入（报告规则 1）；
# claims.json 由 tools/rebuild_evidence.py 从原始事实重算生成（规则 3），
# 且允许 RED（如实记录 failed），不再用"全绿"把所有东西绑死（规则 2）。
# 旧链（acceptance_claim/regression_marker/g6_release）按只追加不改写保留，
# 作为发版前的完整证据等级；新链承担日常"改一行 → 跑一条命令"。

DECLARATION_DIRS = (
    ("src", (".py",)),
    ("tools", (".py",)),
    ("tests", (".py",)),
    ("spikes", (".py",)),
    ("tui/src", (".ts",)),
)
DECLARATION_EXTRA_FILES = ("requirements.lock.txt",)
CLAIMS_PATH = os.path.join(SC, "claims.json")
CLAIMS_SCHEMA = "polyglotlab-claims/2.0"


def declaration_tree_sha256() -> tuple[str, int]:
    """声明树指纹：.py 四目录 + tui/src/**/*.ts + requirements.lock.txt。"""
    h = hashlib.sha256()
    n = 0
    for sub, exts in DECLARATION_DIRS:
        base = os.path.join(ROOT, sub)
        if not os.path.isdir(base):
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(
                d for d in dirnames if d not in CACHE_DIRS and not d.startswith("demo_runs"))
            for fn in sorted(filenames):
                if not fn.endswith(tuple(exts)):
                    continue
                fp = os.path.join(dirpath, fn)
                rel = os.path.relpath(fp, ROOT).replace(os.sep, "/")
                h.update(rel.encode("utf-8") + b"\0")
                h.update(Path(fp).read_bytes() + b"\0")
                n += 1
    for rel in DECLARATION_EXTRA_FILES:
        fp = _p(rel)
        h.update(rel.encode("utf-8") + b"\0")
        h.update(Path(fp).read_bytes() + b"\0")
        n += 1
    return h.hexdigest(), n


def parse_junit_xml(path: str) -> dict:
    """从 JUnit XML 读权威计数——不解析人类可读的 pytest stdout。"""
    import xml.etree.ElementTree as ET

    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as exc:
        return {"status": "FAIL", "parse_ok": False,
                "reason": f"JUNIT_XML_UNREADABLE: {exc!r}"}
    suite = root.find("testsuite") if root.tag == "testsuites" else root
    a = suite.attrib if suite is not None else {}
    try:
        counts = {k: int(a.get(k, 0)) for k in ("tests", "failures", "errors", "skipped")}
    except ValueError as exc:
        return {"status": "FAIL", "parse_ok": False,
                "reason": f"JUNIT_XML_BAD_ATTRS: {exc!r}"}
    failed_cases = []
    for tc in suite.iter("testcase") if suite is not None else []:
        if tc.find("failure") is not None or tc.find("error") is not None:
            failed_cases.append(f"{tc.get('classname')}.{tc.get('name')}")
    # 第 51 轮口径修正：passed 只数真跑通过的用例，skipped 单独计数。
    # 旧口径 passed=tests-failures-errors 把 skipped 混进通过数（437 = 406+31），
    # 误导读者以为 437 项全过。现 passed=tests-failures-errors-skipped=406，
    # skipped=31 独立成字段，二者相加才等于 tests。status 只由 failures/errors 决定。
    counts["passed"] = (counts["tests"] - counts["failures"]
                        - counts["errors"] - counts["skipped"])
    counts["status"] = "GREEN" if (counts["failures"] == 0 and counts["errors"] == 0) else "RED"
    counts["failed_cases"] = sorted(failed_cases)
    # status 承载测试结论（GREEN/RED），parse_ok 专门表示「解析成功」。
    # 旧实现用 status=PASS 表解析成功，却被 counts 的 GREEN/RED 覆盖，调用方
    # 误判走错分支（第 48 轮 rebuild_evidence 丢 junit_xml 字段的根因）。
    return {"status": counts["status"], "parse_ok": True, **counts}


def verify_claims() -> dict:
    """第 48 轮：claims.json 活证据校验——只做一致性比对，不要求全绿。

    规则：声明里记录的每个可重算事实（JUnit 计数、指纹、honest items），
    都必须与当前原始来源重算一致。测试红了没关系，红了还谎报绿才是问题。
    """
    try:
        claims = _read_json(CLAIMS_PATH)
    except (OSError, ValueError) as exc:
        return {"status": "FAIL", "reason": f"CLAIMS_MISSING_OR_INVALID: {exc!r}"}
    if claims.get("schema") != CLAIMS_SCHEMA:
        return {"status": "FAIL", "reason": "CLAIMS_SCHEMA_MISMATCH",
                "actual": claims.get("schema")}
    mismatches = []
    # 1) 声明树指纹
    tree, n = declaration_tree_sha256()
    if claims.get("declaration_tree_sha256") != tree:
        mismatches.append({"item": "declaration_tree_sha256",
                           "declared": claims.get("declaration_tree_sha256"),
                           "actual": tree,
                           "reason": "SOURCE_CHANGED_SINCE_CLAIMS_BUILD; 跑 tools/rebuild_evidence.py"})
    if claims.get("declaration_tree_files") != n:
        mismatches.append({"item": "declaration_tree_files",
                           "declared": claims.get("declaration_tree_files"), "actual": n})
    # 2) JUnit XML 计数（证据文件本体哈希 + 解析计数双绑定）
    junit_rel = claims.get("pytest", {}).get("junit_xml")
    if not junit_rel:
        mismatches.append({"item": "pytest.junit_xml", "reason": "MISSING"})
    else:
        jp = _p(junit_rel)
        if not Path(jp).is_file():
            mismatches.append({"item": "pytest.junit_xml", "reason": f"MISSING_FILE {junit_rel}"})
        else:
            sha = hashlib.sha256(Path(jp).read_bytes()).hexdigest()
            if claims.get("pytest", {}).get("junit_xml_sha256") != sha:
                mismatches.append({"item": "pytest.junit_xml_sha256",
                                   "reason": "JUNIT_XML_CHANGED_SINCE_CLAIMS_BUILD"})
            parsed = parse_junit_xml(jp)
            if not parsed.get("parse_ok"):
                mismatches.append({"item": "pytest.junit_xml_parse",
                                   "reason": parsed.get("reason")})
            else:
                for k in ("tests", "passed", "failures", "errors", "skipped"):
                    if claims.get("pytest", {}).get(k) != parsed[k]:
                        mismatches.append({"item": f"pytest.{k}",
                                           "declared": claims.get("pytest", {}).get(k),
                                           "actual": parsed[k]})
                live_failed = parsed["failed_cases"]
                if claims.get("pytest", {}).get("failed_cases") != live_failed:
                    mismatches.append({"item": "pytest.failed_cases",
                                       "declared": claims.get("pytest", {}).get("failed_cases"),
                                       "actual": live_failed})
    # 3) honest items 不得漂移
    honest = check_honest_items()
    declared_honest = claims.get("honest_items")
    live_honest = {"status": honest["status"],
                   "violations": honest["violations"],
                   "evidence_files_scanned": honest["evidence_files_scanned"],
                   "evidence_files_with_pending_markers":
                       honest["evidence_files_with_pending_markers"]}
    if declared_honest != live_honest:
        mismatches.append({"item": "honest_items", "declared": declared_honest,
                           "actual": live_honest,
                           "reason": "诚实边界状态漂移；先跑 rebuild_evidence 重算"})
    # 4) RED 时必须有显式 grade 与 failed_cases（不许静默粉饰）
    if claims.get("pytest", {}).get("status") == "RED" and not claims.get(
            "pytest", {}).get("failed_cases"):
        mismatches.append({"item": "pytest.failed_cases",
                           "reason": "RED 却未列出失败清单"})
    return {"status": "PASS" if not mismatches else "FAIL",
            "mismatches": mismatches,
            "declaration_tree_sha256": tree,
            "declaration_tree_files": n,
            "mode": "CLAIMS_VS_RECOMPUTED_V2"}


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

    # 第 43 轮：原实现只扫 3 个文件找 regen_cross_kernel 标记，但仓内 18 个
    # 证据文件含挂起标记。新增「扫描覆盖面」统计并写进声明，让门禁能发现
    # 证据被批量删除 / 新增证据未纳入 REQUIRED_HONEST 的情况。
    scanned = 0
    pending_files = 0
    # 排除派生的「声明本身」：claims.json / acceptance_claim.json 是重算产物，
    # 不是被扫描的原始证据。旧实现把它们算进去 → 生成 claims 后扫描数 +1，
    # 声明里记的却是生成前的值，测试 self-check 随生成顺序漂移（第 48 轮修）。
    # 第 60 轮：vcs_binding.json（每次账本重建重写的提交戳，git-ignored）与
    # release_manifest.json（g6_release 生成物，git-ignored）同属派生文件，
    # 不排除会让开发机与干净克隆的扫描数漂移（88 vs 87，审计抓到的干净克隆红）。
    derived_claims = {"claims.json", "acceptance_claim.json",
                      "vcs_binding.json", "release_manifest.json"}
    for base in ("spikes", "supply_chain"):
        for q in Path(_p(base)).rglob("*.json"):
            if q.name in derived_claims:
                continue
            scanned += 1
            try:
                s = q.read_text(encoding="utf-8")
            except OSError:
                continue
            if any(x in s for x in ("NOT_EXECUTED", "PENDING",
                                    "NOT_RENDERED", "NOT_CLAIMED")):
                pending_files += 1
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
    if scanned < 10:
        bad.append({"item": "evidence_scan_coverage",
                    "reason": "证据文件数异常偏少，可能被批量删除",
                    "actual": scanned})
    return {"status": "PASS" if not bad else "FAIL", "violations": bad,
            "not_executed_markers_found": marker,
            "evidence_files_scanned": scanned,
            "evidence_files_with_pending_markers": pending_files}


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
            if cmp_.get("guest_member_count") != ROUND31_GUEST_MEMBER_COUNT or cmp_.get("content_changed") != []:
                bad.append({"item": "guest_replay.comparison",
                            "reason": "成员数或内容差异不符", "actual": cmp_})
            if d.get("replay", {}).get("sha256") != ROUND26_BASELINE_ZIP_SHA256:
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
            if m.get("member_count") != ROUND31_GUEST_MEMBER_COUNT or m.get("base_zip_sha256") != ROUND26_BASELINE_ZIP_SHA256:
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
    mypy_strict = parse_mypy_strict()
    honest = check_honest_items()
    charter = check_charter()
    tree, n = source_tree_sha256()
    marker = check_regression_marker(tree)
    parts = [reg, ruff, mypy, mypy_strict, honest, charter, marker]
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
        "regression_marker_tree": marker.get("current_tree"),
        "regression_marker_log_sha256": marker.get("log_sha256"),
        "ruff_gated_findings": ruff.get("gated"),
        "ruff_full_total": ruff.get("full_total"),
        "ruff_full_exe002": ruff.get("full_exe002"),
        # 24 是第 18 轮弱口径历史快照，保留值但显式标注口径，消除「当前只查了
        # 24 个文件」的歧义；当前事实由下面三个严格口径字段承担。
        "mypy_source_files": mypy.get("source_files"),
        "mypy_source_files_scope": "HISTORICAL_ROUND18_SNAPSHOT_WITHOUT_CHECK_UNTYPED_DEFS",
        "mypy_strict_source_files": mypy_strict.get("source_files"),
        "mypy_strict_errors": mypy_strict.get("errors"),
        "mypy_strict_src_py_files": mypy_strict.get("src_py_files"),
        "honest_evidence_files_scanned": honest["evidence_files_scanned"],
        "honest_evidence_files_with_pending_markers": honest["evidence_files_with_pending_markers"],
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
    # 第 38 轮：LICENSE 哈希从文件本体重算，不读声明自己；
    # 其余一律从原始证据文件重算（第 43 轮修正注释与实现不符的措辞）。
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


def check_regression_marker(tree: str) -> dict:
    """第 43 轮：声明不得建立在「上一轮旧绿日志」上。

    校验 marker 里的源码树指纹与日志字节哈希都与当前一致；任何一项不符，
    build / gate 一律 FAIL。这解决的是「本轮回归失败但持久层日志仍是旧的，
    声明照写旧 passed 且门禁 PASS」的自证漏洞。
    """
    path = Path(os.path.normpath(_p("supply_chain/regression_marker.json")))
    if not path.is_file():
        return {"status": "FAIL", "reason": "REGRESSION_MARKER_MISSING",
                "note": "请先跑全量回归并运行 tools/mark_regression.py"}
    try:
        d = _read_json(str(path))
    except (OSError, ValueError) as exc:
        return {"status": "FAIL", "reason": f"REGRESSION_MARKER_INVALID: {exc!r}"}
    log = Path(os.path.normpath(REGRESSION_LOG))
    log_sha = hashlib.sha256(log.read_bytes()).hexdigest() if log.is_file() else ""
    problems = []
    if d.get("source_tree_sha256") != tree:
        problems.append("SOURCE_TREE_CHANGED_SINCE_REGRESSION")
    if d.get("regression_log_sha256") != log_sha:
        problems.append("REGRESSION_LOG_CHANGED_SINCE_MARK")
    # 第 48 轮：必须传上面已解析的 log 路径。旧实现 parse_regression_log()
    # 无参调用会用「定义时绑定的默认路径」，与这里算 log_sha 的 log 不一致；
    # 注入临时日志时计数校验读错文件，门禁输出不可复现。
    reg = parse_regression_log(str(log))
    if reg["status"] == "PASS" and (
            d.get("regression_passed") != reg["passed"] or
            d.get("regression_failed") != reg["failed"]):
        problems.append("REGRESSION_COUNTS_CHANGED_SINCE_MARK")
    return {"status": "PASS" if not problems else "FAIL",
            "reason": ",".join(problems),
            "marker_tree": d.get("source_tree_sha256"),
            "current_tree": tree,
            "log_sha256": log_sha}

def check_claim_gate() -> dict:
    """逐项重算比对；任何不符返回明确 FAIL，绝不抛异常、绝不静默通过。"""
    try:
        declared = _read_json(CLAIM_PATH)
    except (OSError, ValueError) as exc:
        return {"status": "FAIL", "mismatches": [
            {"item": "acceptance_claim.json", "reason": f"MISSING_OR_INVALID: {exc!r}"}]}
    actual = recompute()
    if actual["problems"]:
        # 原始证据层的问题也要用统一的 mismatch 结构（带 item 键）：
        # 否则调用方遍历 mismatches 时 KeyError，门禁输出不可复现。
        # 第 48 轮：源码树漂移时 problems 是字符串/dict 混合，旧实现原样返回，
        # 导致「门禁本该拒绝却抛 KeyError」，连审计结论都不稳定。
        norm = []
        for p in actual["problems"]:
            if isinstance(p, dict):
                item = p.get("item") or p.get("reason", "recompute_problem")
                norm.append({"item": item, **p})
            else:
                norm.append({"item": "recompute_problem", "reason": str(p)})
        return {"status": "FAIL", "mismatches": norm}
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
    if "--claims" in argv:
        res = verify_claims()
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["status"] == "PASS" else 1
    if "--declaration-tree" in argv:
        tree, n = declaration_tree_sha256()
        print(json.dumps({"declaration_tree_sha256": tree,
                          "declaration_tree_files": n}, indent=2))
        return 0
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
