"""声明抽取与对照（复现线二号部件）。

回答：**这个仓库声称了什么，本机在沙箱里跑出来是不是这样。**

声明来源（优先级）：
1. `repro.claims.json`（作者可手写的确定性清单）；
2. README*.md 的确定性正则抽取（"N passed" / "N tests" / "N failed"）。

声明种类（v1）：
  pytest_counts  运行 pytest（junit 计数对照 passed/failed/skipped/tests）
  command_exit   命令退出码对照

判定（claim 级）：
  MATCH        期望字段全部对上
  MISMATCH     任一期望字段不符
  INCOMPARABLE 抽取有歧义（README 多个数字），不下结论
  UNEXECUTED   沙箱不可用/超时/产物缺失——不归因于被审实验

纪律：执行一律在 bubblewrap 沙箱（默认无网络）；不用 LLM 判决。
"""
from __future__ import annotations

import hashlib
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from ..worker import sandbox as sbx

JUNIT_NAME = "._repro_junit.xml"
CLAIMS_FILE = "repro.claims.json"
SCHEMA = "polyglotlab-repro-claims/1.0"

_PASSED = re.compile(r"(\d{1,7})\s+(?:tests?\s+)?passed\b", re.IGNORECASE)
_TESTS = re.compile(r"(\d{1,7})\s+tests?\b(?!\s+passed)", re.IGNORECASE)
# shields.io 徽章：/badge/tests-<N>%20passed（README 内嵌徽章数字）
_BADGE = re.compile(
    r"img\.shields\.io/badge/(?:tests?|build)-([0-9]{1,7})(?:%20passed|%20pass)",
    re.IGNORECASE)
_FAILED = re.compile(r"(\d{1,7})\s+failed\b", re.IGNORECASE)
_SKIPPED = re.compile(r"(\d{1,7})\s+skipped\b", re.IGNORECASE)


def _readme_text(repo: Path) -> str:
    for name in ("README.md", "README.rst", "README.txt", "README"):
        p = repo / name
        if p.is_file():
            return p.read_text(encoding="utf-8", errors="replace")
    return ""


def _readme_claims(repo: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    text = _readme_text(repo)
    meta: dict[str, Any] = {"source": "readme", "readme_found": bool(text)}
    if not text:
        return [], meta
    passed = sorted({int(m.group(1)) for m in _PASSED.finditer(text)})
    badge_passed = sorted({int(m.group(1)) for m in _BADGE.finditer(text)})
    failed = sorted({int(m.group(1)) for m in _FAILED.finditer(text)})
    skipped = sorted({int(m.group(1)) for m in _SKIPPED.finditer(text)})
    tests = sorted({int(m.group(1)) for m in _TESTS.finditer(text)})
    meta.update({"candidates": {"passed": passed, "failed": failed,
                                "skipped": skipped, "tests": tests,
                                "badge_passed": badge_passed}})
    if badge_passed:
        passed = sorted(set(passed) | set(badge_passed))
    if not passed and not tests:
        return [], meta
    ambiguous = len(passed) > 1 or len(tests) > 1 or len(failed) > 1
    expected: dict[str, Any] = {}
    if passed and not ambiguous:
        expected["passed"] = passed[0]
    elif tests and not ambiguous and not passed:
        expected["tests"] = tests[0]
    if failed and not ambiguous:
        expected["failed"] = failed[0]
    if skipped and not ambiguous:
        expected["skipped"] = skipped[0]
    if not expected:
        meta["ambiguous"] = True
        return [], meta
    claim = {
        "id": "readme-counts", "kind": "pytest_counts", "expected": expected,
        "ambiguous": ambiguous, "source": "readme",
        "note": "从 README 数字确定性抽取；ambiguous=true 时判 INCOMPARABLE",
    }
    return [claim], meta


def _load_manifest_claims(repo: Path) -> tuple[list[dict[str, Any]], dict[str, Any]] | None:
    p = repo / CLAIMS_FILE
    if not p.is_file():
        return None
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [], {"source": "manifest", "error": f"claims 清单不是合法 JSON: {exc}"}
    claims = d.get("claims") if isinstance(d, dict) else None
    if not isinstance(claims, list):
        return [], {"source": "manifest", "error": "缺少 claims 数组"}
    good: list[dict[str, Any]] = []
    for c in claims:
        if not isinstance(c, dict) or not c.get("id") or c.get("kind") not in (
                "pytest_counts", "command_exit", "numeric"):
            continue
        good.append({**c, "source": "manifest"})
    return good, {"source": "manifest", "schema": d.get("schema"), "count": len(good)}


def load_claims(repo: str | Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    root = Path(repo).resolve()
    man = _load_manifest_claims(root)
    if man is not None and man[0]:
        return man
    return _readme_claims(root)


def junit_counts(path: Path) -> dict[str, int] | None:
    """解析 junit XML 计数（passed = tests - failures - errors - skipped）。"""
    if not path.is_file():
        return None
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError:
        return None
    tests = failures = errors = skipped = 0
    for tc in root.iter("testcase"):
        tests += 1
        if tc.find("failure") is not None:
            failures += 1
        if tc.find("error") is not None:
            errors += 1
        if tc.find("skipped") is not None:
            skipped += 1
    return {"tests": tests, "failed": failures, "errors": errors,
            "skipped": skipped, "passed": tests - failures - errors - skipped}


def _default_command(claim: dict[str, Any], py: str) -> list[str] | None:
    if claim["kind"] == "pytest_counts":
        return [py, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                f"--junitxml={JUNIT_NAME}"]
    return None


def _compare(expected: dict[str, Any], actual: dict[str, Any] | None) -> str:
    if actual is None:
        return "UNEXECUTED"
    for k, v in expected.items():
        if k in actual and actual[k] != v:
            return "MISMATCH"
    return "MATCH"


def run_claim(claim: dict[str, Any], *, workdir: str, chdir: str,
              python_exe: str, ro_binds: tuple[str, ...],
              sandbox_env: dict[str, str], default_timeout_ms: int,
              memory_mb: int = 4096, fsize_mb: int = 1024,
              nproc_slack: int = 512) -> dict[str, Any]:
    """在沙箱里执行一条声明并判定；绝不降级无隔离执行。"""
    base = {"claim": claim, "verdict": "UNEXECUTED", "actual": None,
            "reason": "", "sandbox": None}
    if claim.get("ambiguous"):
        return {**base, "verdict": "INCOMPARABLE",
                "reason": "README 数字存在多个候选，抽取有歧义，不下结论"}
    cmd = claim.get("command")
    if isinstance(cmd, list) and cmd:
        cmd = [str(x).replace("{python}", python_exe).replace("{junit}", JUNIT_NAME)
               for x in cmd]
    else:
        cmd = _default_command(claim, python_exe)
    if not cmd:
        return {**base, "reason": f"kind={claim['kind']} 缺可执行 command"}
    timeout_ms = int(claim.get("timeout_ms") or default_timeout_ms)
    r = sbx.run(cmd, spec=sbx.SandboxSpec(workdir=workdir, chdir=chdir,
                                          network=False, env=sandbox_env,
                                          extra_ro_binds=ro_binds),
                limits=sbx.RunLimits(timeout_ms=timeout_ms, memory_mb=memory_mb,
                                     fsize_mb=fsize_mb, nproc_slack=nproc_slack))
    base["sandbox"] = {k: r.get(k) for k in
                       ("status", "exit_code", "wall_ms", "stdout_sha256", "stderr_sha256")}
    if r["status"] == "SANDBOX_UNAVAILABLE":
        return {**base, "reason": f"沙箱不可用：{r.get('reason')}（拒绝无隔离执行）"}
    if r["status"] == "TIMEOUT":
        return {**base, "reason": "执行超预算（TIMEOUT 不推断结论）"}
    actual: dict[str, Any] | None
    if claim["kind"] == "numeric":
        # 论文数字复现通道：命令 stdout 中按确定性 regex 抽取数值，按容差对照。
        expect = claim.get("expected") or {}
        rx = str(expect.get("regex") or "")
        val = expect.get("value")
        tol = float(expect.get("tolerance") or 0.0)
        if not rx or val is None:
            return {**base, "reason": "numeric 声明缺少 expected.regex/value"}
        m = re.search(rx, str(r.get("stdout_tail") or ""))
        try:
            got = float(m.group(1)) if m else None
        except (IndexError, ValueError):
            got = None
        if got is None:
            return {**base, "actual": None,
                    "reason": "命令输出中未按 regex 抽到数值（见 stdout 哈希留证）"}
        verdict = "MATCH" if abs(got - float(val)) <= tol else "MISMATCH"
        return {**base, "actual": {"value": got},
                "verdict": verdict, "reason": ""}
    if claim["kind"] == "pytest_counts":
        jp = Path(workdir) / chdir / JUNIT_NAME
        actual = junit_counts(jp)
        if actual is not None:
            base["junit_sha256"] = hashlib.sha256(jp.read_bytes()).hexdigest()
        reason = "" if actual is not None else "未产出 junit 计数（命令失败或非 pytest）"
    else:
        actual = {"exit_code": r["exit_code"]}
        reason = ""
    expected = claim.get("expected") or {}
    return {**base, "actual": actual, "verdict": _compare(expected, actual),
            "reason": reason or ("" if actual is not None else "无实测值")}


def ensure_claims_file(repo: str | Path, out: str | Path) -> Path:
    """把当前可用声明导出为 repro.claims.json 模板（供作者修订）。"""
    claims, meta = load_claims(repo)
    doc = {"schema": SCHEMA, "extracted_from": meta, "claims": claims}
    p = Path(out)
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return p

