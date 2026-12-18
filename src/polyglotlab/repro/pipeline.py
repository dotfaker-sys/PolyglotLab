"""复现编排（复现线三号部件）：仓库 → 环境评估 → 声明对照 → 三级结论 → 报告。

命令形态：polyglot repro <本地路径 | git URL> [--provenance]

三级结论（机器判定，写死在代码里）：
  REPRODUCED                        声明全部对上，且执行真实发生
  NOT_REPRODUCIBLE_UNDER_PINNED_ENV 环境 FULLY_PINNED_HASHED 仍出现 MISMATCH
                                    → 这是"被审实验声明不可复现"的证据
  INCONCLUSIVE_ENV                  环境未完整锁定而有 MISMATCH → 不归因实验方
  INCONCLUSIVE_EXECUTION            沙箱不可用/全部超时/无产物 → 不归因任何一方
  PARTIALLY_REPRODUCED              部分对上、部分未执行
  UNEXECUTED_NO_CLAIMS              未发现任何可执行声明

纪律：执行在 bubblewrap 沙箱（默认无网络）；报告含证据哈希；不发布性能结论。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

from ..worker import sandbox as sbx
from . import claims as claims_mod
from . import envbuild

SCHEMA = "polyglotlab-repro-report/1.0"
_EXCLUDE_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", "dist",
                 "build", ".repro", "runs_workspace", ".mypy_cache", ".pytest_cache",
                 ".ruff_cache", ".hypothesis"}
_MAX_COPY_FILES = 8000
_MAX_COPY_BYTES = 300 * 1024 * 1024
_URL = re.compile(r"^(https?://|git@|ssh://)")
_SLUG = re.compile(r"[^a-zA-Z0-9._-]+")


def _slug(target: str) -> str:
    base = target.rstrip("/").split("/")[-1].replace(".git", "") or "repo"
    return _SLUG.sub("-", base)[:40] or "repo"


def _tree_sha256(root: Path, max_files: int = 20000) -> tuple[str, int]:
    h = hashlib.sha256()
    n = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in _EXCLUDE_DIRS)
        for fn in sorted(filenames):
            p = Path(dirpath) / fn
            try:
                rel = p.relative_to(root).as_posix()
                h.update(rel.encode("utf-8") + b"\0")
                h.update(hashlib.sha256(p.read_bytes()).digest())
            except OSError:
                continue
            n += 1
            if n >= max_files:
                return h.hexdigest() + f":TRUNCATED@{n}", n
    return h.hexdigest(), n


def _fetch(target: str, dest: Path) -> dict[str, Any]:
    if _URL.match(target):
        dest.parent.mkdir(parents=True, exist_ok=True)
        p = subprocess.run(["git", "clone", "--quiet", target, str(dest)],
                           capture_output=True, text=True, timeout=600, check=False)
        if p.returncode != 0:
            return {"status": "FETCH_FAILED", "target": target,
                    "reason": (p.stderr or "")[-400:]}
        cloned_commit = subprocess.run(["git", "-C", str(dest), "rev-parse", "HEAD"],
                                       capture_output=True, text=True,
                                       check=False).stdout.strip()
        return {"status": "CLONED", "target": target, "dir": str(dest),
                "commit": cloned_commit, "network_used": True}
    src = Path(target).resolve()
    if not src.is_dir():
        return {"status": "TARGET_NOT_FOUND", "target": target}
    local_commit: str | None = None
    if (src / ".git").is_dir():
        local_commit = subprocess.run(["git", "-C", str(src), "rev-parse", "HEAD"],
                                      capture_output=True, text=True,
                                      check=False).stdout.strip() or None
    return {"status": "LOCAL", "target": str(src), "dir": str(src),
            "commit": local_commit, "network_used": False}


def _copy_for_execution(src: Path, dst: Path) -> dict[str, Any]:
    """把仓库复制进沙箱工作区（执行可写；原树绝不动）。"""
    files = 0
    total = 0
    dst.mkdir(parents=True, exist_ok=True)

    def _ignore(_d: str, names: list[str]) -> set[str]:
        return {n for n in names if n in _EXCLUDE_DIRS}

    for dirpath, dirnames, filenames in os.walk(src):
        dirnames[:] = sorted(d for d in dirnames if d not in _EXCLUDE_DIRS)
        for fn in sorted(filenames):
            s = Path(dirpath) / fn
            try:
                size = s.stat().st_size
            except OSError:
                continue
            total += size
            files += 1
            if files > _MAX_COPY_FILES or total > _MAX_COPY_BYTES:
                return {"status": "SKIPPED_TOO_LARGE", "files": files, "bytes": total,
                        "reason": "仓库超过执行快照上限（8000 文件 / 300MB）"}
            rel = s.relative_to(src)
            d = dst / rel
            d.parent.mkdir(parents=True, exist_ok=True)
            try:
                shutil.copy2(s, d)
            except OSError:
                continue
    return {"status": "COPIED", "files": files, "bytes": total}


def _runtime_binds() -> tuple[tuple[str, ...], str]:
    """沙箱要看到的解释器运行时闭包。

    - sys.prefix：venv 根（含 pyvenv.cfg 与 site-packages），非 venv 时等于 base_prefix；
    - sys.base_prefix：标准库；
    - sys.executable 所在目录：解释器入口可能是 PATH 上的符号链接 shim
      （如 /var/tmp/polyglotlab_runtime/pyshim/python3），链接本体在 prefix 之外，
      不单独绑定会让 bwrap 的 execvp 直接 ENOENT。
    """
    binds: set[str] = set()
    for p in (sys.prefix, sys.base_prefix):
        if p and os.path.isdir(p):
            binds.add(p)
    if sys.executable and os.path.isabs(sys.executable):
        binds.add(os.path.dirname(sys.executable))
    pp = [p for p in os.environ.get("PYTHONPATH", "").split(":") if p]
    for p in pp:
        if os.path.exists(p):
            binds.add(p)
    return tuple(sorted(binds)), ":".join(pp)


def _conclusion(env_status: str, results: list[dict[str, Any]]) -> str:
    if not results:
        return "UNEXECUTED_NO_CLAIMS"
    executed = [r for r in results if r["verdict"] in ("MATCH", "MISMATCH")]
    mism = [r for r in executed if r["verdict"] == "MISMATCH"]
    if not executed:
        return "INCONCLUSIVE_EXECUTION"
    if mism:
        return ("NOT_REPRODUCIBLE_UNDER_PINNED_ENV"
                if env_status == "FULLY_PINNED_HASHED" else "INCONCLUSIVE_ENV")
    if len(executed) < len(results):
        return "PARTIALLY_REPRODUCED"
    return "REPRODUCED"


_CONCLUSION_NOTES = {
    "REPRODUCED": "全部可执行声明与实测一致（执行真实发生，非推断）",
    "NOT_REPRODUCIBLE_UNDER_PINNED_ENV":
        "环境为全量精确+哈希锁定，且仍有声明与实测不符——这是被审实验声明不可复现的机器证据",
    "INCONCLUSIVE_ENV": "环境未完整锁定（非 FULLY_PINNED_HASHED）且存在不符——差异可能来自环境，不归因实验方",
    "INCONCLUSIVE_EXECUTION": "本次未取得任何真实执行（沙箱不可用/超时/无产物），不归因任何一方",
    "PARTIALLY_REPRODUCED": "部分声明对上，部分未执行（理由逐条见 claims）",
    "UNEXECUTED_NO_CLAIMS": "未发现可执行声明（无 repro.claims.json 且 README 无可抽取数字）",
}


def _render_md(report: dict[str, Any]) -> str:
    lines = [f"# 复现报告 · {report['target']}", "",
             f"**结论：{report['conclusion']}**",
             f"_{_CONCLUSION_NOTES.get(report['conclusion'], '')}_", "",
             "## 仓库", "",
             f"- 来源：`{report['fetch'].get('target')}`（{report['fetch']['status']}）",
             f"- commit：`{report['fetch'].get('commit') or 'N/A'}`",
             f"- 树指纹：`{report['tree_sha256']}`（{report['tree_files']} 文件）", "",
             "## 环境还原度", ""]
    env = report["env"]
    lock = env.get("lock") or {}
    lines.append(f"- 锁定格式：`{lock.get('format') or '无'}`"
                 f"（{lock.get('file') or '-'}）")
    lines.append(f"- pin_status：**{env['pin_status']}**")
    if env.get("deps"):
        d = env["deps"]
        lines.append(f"- 依赖：共 {d['total']}，精确 {d['pinned_exact']}，"
                     f"带哈希 {d['hashed']}，未锁定 {d['unpinned']}")
    lines += ["", "## 声明对照", "",
              "| 声明 | 期望 | 实测 | 判定 |", "|---|---|---|---|"]
    for r in report["claims"]:
        exp = json.dumps(r["claim"].get("expected"), ensure_ascii=False)
        act = json.dumps(r["actual"], ensure_ascii=False)
        lines.append(f"| {r['claim'].get('id')} | `{exp}` | `{act}` | **{r['verdict']}** |")
        if r.get("reason"):
            lines.append(f"|  |  | 理由：{r['reason']} |  |")
    st = report.get("standards_alignment") or {}
    if st:
        acm = st.get("acm_badge_self_assessment") or {}
        mm = st.get("machine_readable_metadata") or {}
        lines += ["", "## 标准对齐（自评）", "",
                  "- ACM 徽章自评：Available=" + str(acm.get("Available"))
                  + "；Functional=" + str(acm.get("Functional"))
                  + "；Results Reproduced=" + str(acm.get("Results_Reproduced")),
                  "- 元数据：CodeMeta=" + ("有" if mm.get("codemeta") else "无")
                  + " / CITATION.cff=" + ("有" if mm.get("citation_cff") else "无"),
                  "- 引用口径：ACM Artifact Review and Badging；CodeMeta/CITATION.cff；REFORMS checklist"]
    if report.get("provenance"):
        pv = report["provenance"]
        lines += ["", "## 来源台账（红旗扫描）", ""]
        if pv.get("status") != "OK":
            lines.append(f"- 未完成：{pv.get('reason')}")
        else:
            counts = pv.get("counts") or {}
            lines.append(f"- 扫描文件：{pv.get('files_scanned')}；"
                         f"verdict：`{json.dumps(counts, ensure_ascii=False)}`")
            flags = pv.get("undeclared_matches") or []
            for f in flags[:20]:
                lines.append(f"- **红旗** `{f}`")
    lines += ["", "## 证据", "",
              f"- report.json sha256：`{report.get('report_json_sha256', '')}`",
              f"- 执行：bubblewrap 沙箱（默认无网络）；沙箱 `{report['sandbox_backend']}`", ""]
    lims = report.get("limitations") or []
    if lims:
        lines += ["## 局限", ""] + [f"- {x}" for x in lims]
    return "\n".join(lines) + "\n"


def reproduce(target: str, *, out_root: str = "runs_workspace/repro",
              do_provenance: bool = False, provenance_max_files: int = 60,
              default_timeout_ms: int = 180000,
              claim_memory_mb: int = 4096) -> dict[str, Any]:
    t0 = time.perf_counter()
    out_dir = Path(out_root) / f"repro-{_slug(target)}-{uuid.uuid4().hex[:8]}"
    out_dir.mkdir(parents=True, exist_ok=True)

    fetch = _fetch(target, out_dir / "repo")
    if fetch["status"] in ("FETCH_FAILED", "TARGET_NOT_FOUND"):
        return {"schema": SCHEMA, "status": "ERROR", "conclusion": "INCONCLUSIVE_EXECUTION",
                "target": target, "fetch": fetch, "error": fetch.get("reason")}
    repo = Path(fetch["dir"])
    tree_sha, tree_files = _tree_sha256(repo)
    env = envbuild.analyze(repo)
    claim_list, claims_meta = claims_mod.load_claims(repo)

    work = out_dir / "work"
    copy = _copy_for_execution(repo, work / "src")
    binds, pythonpath = _runtime_binds()
    sandbox_env = {"PYTHONPATH": pythonpath, "PYTHONUNBUFFERED": "1"} if pythonpath else {}
    py = sys.executable

    results: list[dict[str, Any]] = []
    for c in claim_list:
        if copy["status"] != "COPIED":
            results.append({"claim": c, "verdict": "UNEXECUTED", "actual": None,
                            "reason": f"执行快照未建立：{copy.get('reason')}"})
            continue
        results.append(claims_mod.run_claim(
            c, workdir=str(work), chdir="src", python_exe=py,
            ro_binds=binds, sandbox_env=sandbox_env,
            default_timeout_ms=default_timeout_ms,
            memory_mb=claim_memory_mb))

    prov: dict[str, Any] | None = None
    if do_provenance:
        try:
            from ..layers import provenance
            ledger = provenance.scan(repo, max_files=provenance_max_files)
            entries = ledger.get("entries") or []
            counts: dict[str, int] = {}
            flags = []
            for e in entries:
                st = str(e.get("verdict") or e.get("status") or "?")
                counts[st] = counts.get(st, 0) + 1
                if st == "UNDECLARED_MATCH":
                    flags.append(str(e.get("path")))
            prov = {"status": "OK", "verdict": ledger.get("verdict"),
                    "files_scanned": len(entries), "counts": counts,
                    "undeclared_matches": flags[:50],
                    "queried_at": (ledger.get("corpus") or {}).get("queried_at")}
        except Exception as exc:  # noqa: BLE001 - 台账失败如实记，不让整份复现报告崩溃
            prov = {"status": "ERROR", "reason": repr(exc)[:300]}

    conclusion = _conclusion(env.get("pin_status", "NO_DECLARATION"), results)
    _meta = env.get("metadata") or {}
    meta_ok = bool(_meta.get("codemeta") or _meta.get("citation_cff"))
    executed = [r for r in results if r["verdict"] in ("MATCH", "MISMATCH")]
    standards = {
        "acm_badge_self_assessment": {
            "Available": ("仓库已公开获取（URL 目标）" if fetch["status"] == "CLONED"
                          else "仅本地路径（未评估）"),
            "Functional": ("声明执行成功" if executed else "无可执行声明"),
            "Results_Reproduced": ("满足前提（结论 REPRODUCED）"
                                   if conclusion == "REPRODUCED"
                                   else "未满足（结论 " + conclusion + "）"),
            "note": "自评非认证；徽章须由独立评估者授予（ACM Artifact Review and Badging 术语）",
        },
        "machine_readable_metadata": {
            "codemeta": bool(_meta.get("codemeta")),
            "citation_cff": bool(_meta.get("citation_cff")),
            "status": "PRESENT" if meta_ok else "ABSENT",
        },
        "references": [
            "ACM Artifact Review and Badging（Available/Functional/Results Reproduced 术语）",
            "CodeMeta / CITATION.cff（机器可读软件元数据）",
            "REFORMS checklist（问作者声称而非实际；本工具补的是后者）",
        ],
    }
    report: dict[str, Any] = {
        "schema": SCHEMA,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "target": target,
        "fetch": fetch,
        "tree_sha256": tree_sha,
        "tree_files": tree_files,
        "env": env,
        "claims_meta": claims_meta,
        "claims": results,
        "conclusion": conclusion,
        "standards_alignment": standards,
        "provenance": prov,
        "sandbox_backend": "bubblewrap" if sbx.sandbox_available()[0] else "UNAVAILABLE",
        "wall_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        "out_dir": str(out_dir),
        "limitations": [
            "声明抽取与对照是确定性的；README 散文中的模糊说法不在 v1 抽取范围",
            "环境评估只分析依赖声明（不自动安装）；未锁定的仓库，MISMATCH 不归因实验方",
            "执行在 bubblewrap 沙箱（默认无网络）；沙箱不可用时报告 INCONCLUSIVE_EXECUTION，绝不无隔离执行",
            "来源台账 v1 仅整文件精确匹配；查询失败记 NOT_QUERIED，不冒充结论",
            "本报告不发布任何性能结论",
        ],
    }
    rj = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    (out_dir / "report.json").write_text(rj, encoding="utf-8")
    report["report_json_sha256"] = hashlib.sha256(rj.encode("utf-8")).hexdigest()
    (out_dir / "report.md").write_text(_render_md(report), encoding="utf-8")
    return report
