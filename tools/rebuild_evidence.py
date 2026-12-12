#!/usr/bin/env python3
"""第 48 轮 · 一条命令重建活证据（解冻）。

把"改一行代码 → 全部证据作废 → 几天重收敛"变成"改一行代码 → 跑一条命令
→ 证据如实更新"。声明由本脚本从原始事实重算生成（claims.json），
claim_gate --claims 只做一致性比对；RED 不作修饰——数字不重要，
数字与事实一致才重要。

快速证据（本脚本，每次提交跑）：
    python3 tools/rebuild_evidence.py
    1. 环境预检（Python >= 3.12，锁文件隐含要求，不符则明确报错退出）
    2. ruff（可用才跑；缺失记 SKIP 不伪造）
    3. pytest -q --junitxml=spikes/evidence/junit.xml（权威计数从 XML 读）
    4. declaration_tree_sha256（.py 四目录 + tui/src/*.ts + requirements.lock.txt）
    5. check_honest_items（限制与边界不得漂移）
    6. 写 supply_chain/claims.json → claim_gate --claims 自校验

完整证据（发版前跑，旧链不动）：全量绿 + mark_regression + g6_release。
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import claim_gate as cg

EVIDENCE_DIR = ROOT / "spikes" / "evidence"
CLAIMS_PATH = ROOT / "supply_chain" / "claims.json"
JUNIT_XML = EVIDENCE_DIR / "junit.xml"
MIN_PYTHON = (3, 12)


def preflight() -> dict:
    version = sys.version_info[:3]
    ok = version >= MIN_PYTHON
    return {"python": ".".join(map(str, version)),
            "python_ok": ok,
            "lock_target_python": "3.12",
            "note": "requirements.lock.txt 的 networkx/clingo 等 wheel 隐含 Python >=3.12；"
                    "3.11 上 pip 按锁重装会失败（实测 networkx==3.7 Requires-Python >=3.12）。"
                    "但本工具只计算证据（ruff/pytest/声明树指纹/honest），不重装依赖；"
                    "版本差异如实记入 claims，不阻断已就绪环境中的证据重建。"}


def run_lint() -> dict:
    """ruff 可用才跑；缺失/失败记 SKIP 或 FAIL，不伪造 ZERO。"""
    ruff = shutil.which("ruff")
    if not ruff:
        return {"status": "SKIP", "reason": "RUFF_NOT_INSTALLED",
                "note": "完整 L0 门禁见 spikes/l0/ 证据；本字段不冒充 ZERO"}
    p = subprocess.run([ruff, "check", "src", "tools", "tests", "spikes",
                        "--config", str(ROOT / "pyproject.toml")],
                       cwd=ROOT, capture_output=True, text=True, timeout=300, check=False)
    # 与 claim_gate 同口径：完整口径只允许 EXE002（virtiofs 0o777 环境伪告警）
    out_lines = [l for l in (p.stdout or "").splitlines() if l.strip()]
    exe002 = sum(1 for l in out_lines if "EXE002" in l)
    other = [l for l in out_lines if "EXE002" not in l and l.startswith(("E", "W", "F"))]
    if p.returncode not in (0, 1):
        return {"status": "FAIL", "reason": f"RUFF_CRASH: rc={p.returncode}"}
    return {"status": "PASS" if not other else "FAIL",
            "returncode": p.returncode, "exe002_only_findings": exe002,
            "other_findings": len(other)}


def run_pytest() -> dict:
    # junit.xml 是运行时生成物（含本机路径/env），不入库；干净克隆跑本工具
    # 当场重新生成，claims.json 里的哈希即绑定这份现场文件。故不做路径脱敏——
    # 脱敏会破坏 XML 文本结构（< > 被当标签），且生成物不进仓库就无泄漏风险。
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    p = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:pylama", "-q", "--tb=no",
         f"--junitxml={JUNIT_XML}"],
        cwd=ROOT, capture_output=True, text=True, timeout=3600, check=False)
    parsed = cg.parse_junit_xml(str(JUNIT_XML))
    if not parsed.get("parse_ok"):
        return parsed
    return {"status": parsed["status"], "tests": parsed["tests"],
            "passed": parsed["passed"], "failures": parsed["failures"],
            "errors": parsed["errors"], "skipped": parsed["skipped"],
            "failed_cases": parsed["failed_cases"],
            "junit_xml": "spikes/evidence/junit.xml",
            "junit_xml_sha256": hashlib.sha256(JUNIT_XML.read_bytes()).hexdigest(),
            "pytest_exit": p.returncode}


def build_claims(pytest_res: dict, lint_res: dict) -> dict:
    tree, n = cg.declaration_tree_sha256()
    honest = cg.check_honest_items()
    claims = {
        "schema": cg.CLAIMS_SCHEMA,
        "generated_by": "tools/rebuild_evidence.py",
        "generated_at_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "environment": preflight(),
        "declaration_tree_sha256": tree,
        "declaration_tree_files": n,
        "declaration_tree_scope_note": ".py(src/tools/tests/spikes) + tui/src/**/*.ts + "
                                       "requirements.lock.txt；指纹的盲区就是信任的盲区",
        "pytest": pytest_res,
        "lint": lint_res,
        "honest_items": {"status": honest["status"], "violations": honest["violations"],
                         "evidence_files_scanned": honest["evidence_files_scanned"],
                         "evidence_files_with_pending_markers":
                             honest["evidence_files_with_pending_markers"]},
        "grade": "QUICK",
        "full_evidence_note": "发版前完整证据 = 全量绿 + tools/mark_regression.py + "
                              "g6_release.py（旧链，按只追加不改写保留）",
    }
    return claims


def main() -> int:
    env = preflight()
    if not env["python_ok"]:
        # 如实警告但不阻断：证据是可计算的，版本差异会写进 claims.json。
        # 只有「按锁重装环境」才真正要求 >=3.12（见 preflight.note）。
        print(json.dumps({"status": "WARN", "reason": "PYTHON_BELOW_LOCK_TARGET",
                          "required": ">=3.12", "actual": env["python"],
                          "effect": "证据照常重算并如实标注；按锁重装仍需 3.12"},
                         ensure_ascii=False), file=sys.stderr)
    print("[1/4] lint…", file=sys.stderr)
    lint_res = run_lint()
    if lint_res["status"] == "FAIL":
        print(json.dumps({"status": "FAIL", "stage": "lint", "detail": lint_res},
                         ensure_ascii=False, indent=2))
        return 1
    print("[2/4] pytest（全量，JUnit XML 权威计数）…", file=sys.stderr)
    pytest_res = run_pytest()
    if pytest_res.get("status") not in ("GREEN", "RED"):
        print(json.dumps({"status": "FAIL", "stage": "pytest", "detail": pytest_res},
                         ensure_ascii=False, indent=2))
        return 1
    print("[3/4] 写 supply_chain/claims.json …", file=sys.stderr)
    claims = build_claims(pytest_res, lint_res)
    CLAIMS_PATH.parent.mkdir(parents=True, exist_ok=True)
    CLAIMS_PATH.write_text(
        json.dumps(claims, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    print("[4/4] 自校验（claim_gate --claims）…", file=sys.stderr)
    check = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "claim_gate.py"), "--claims"],
        cwd=ROOT, capture_output=True, text=True, check=False)
    verdict = json.loads(check.stdout)
    # 用 .get() 容错：JUnit 解析口径是 failures/errors，旧汇总硬取 failed 键
    # 会在 GREEN 分支 KeyError（第 48 轮实测），导致「claims 已写好却报崩溃」。
    summary = {"status": "REBUILT" if verdict["status"] == "PASS" else "SELF_CHECK_FAIL",
               "claims_path": str(CLAIMS_PATH.relative_to(ROOT)),
               "declaration_tree_sha256": claims["declaration_tree_sha256"],
               "declaration_tree_files": claims["declaration_tree_files"],
               "pytest": {k: pytest_res.get(k) for k in
                          ("status", "tests", "passed", "failed", "failures",
                           "errors", "skipped")},
               "lint": lint_res["status"],
               "self_check": verdict}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if verdict["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
