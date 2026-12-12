"""第 40 轮 · 8 个 PROPOSED 候选的 G0–G3 实测（把空候选变成有结论的状态）。

基线三说「候选不等于依赖」，所以本工具**不把任何候选写进主锁文件**，也不
并入默认求解路径。它做的是准入流程本身：
  G0 镜像可取得性  G1 许可证  G2 API 核验  G3 最小 spike
能装且 spike 通过 → ACCEPTED（证据齐备、可选 Adapter，未并入默认运行时）
装不上 / 需原生系统栈 → REJECTED 带**实测**原因，不写「待办」
三个科学计算领域 → 契约 + 纯 CPU 参考实现验收（见 layers/domains.py），
                   原生栈是否可取得单独实测，绝不冒充已接入。

探针目录在 /var/tmp（非 /tmp，见第 39 轮），证据落在工程内入库。
默认：证据已完整则只读校验；--probe 强制重装重跑。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPIKES = ROOT / "spikes" / "round40"
OUT = ROOT / "spikes" / "round40_candidate_evidence.json"
HASHES = ROOT / "spikes" / "round40_candidate_evidence.sha256"
CARDS = ROOT / "backend-references"
MIRROR = "https://mirrors.cloud.tencent.com/pypi/simple"
PROBE_BASE = Path("/var/tmp/polyglotlab_spikes")

CANDIDATES: list[dict] = [
    {"name": "cvc5", "pip": "cvc5", "kind": "solver",
     # cvc5 1.5.0 实测：Solver() 无参会 TypeError，建项 API 已移到 TermManager。
     # 第 40 轮按 wheel 内真实 API 修正，不照抄旧版示例。
     "spike": ("import cvc5; tm = cvc5.TermManager(); s = cvc5.Solver(tm); "
               "s.setLogic('QF_LIA'); x = tm.mkConst(tm.getIntegerSort(), 'x'); "
               "f = tm.mkTerm(cvc5.Kind.GT, x, tm.mkInteger(0)); "
               "s.assertFormula(f); print('CVC5_SPIKE_OK', s.checkSat())")},
    {"name": "PySAT", "pip": "python-sat", "kind": "solver",
     "spike": ("from pysat.solvers import Solver; "
               "s = Solver(name='g3'); s.add_clause([1]); s.add_clause([-1]); "
               "r = s.solve(); s.delete(); print('PYSAT_SPIKE_OK', r)")},
    {"name": "MiniZinc", "pip": "minizinc", "kind": "solver",
     "spike": ("import minizinc; print('MINIZINC_IMPORT_OK', "
               "getattr(minizinc, '__version__', 'unknown'), "
               "'driver_available=', bool(getattr(minizinc, 'default_driver', None)))")},
    {"name": "Atheris", "pip": "atheris", "kind": "fuzzer",
     "spike": ("import atheris; print('ATHERIS_IMPORT_OK', "
               "getattr(atheris, '__version__', 'unknown'))")},
    {"name": "OpenTelemetry", "pip": "opentelemetry-api", "kind": "observability",
     "spike": ("from opentelemetry import trace; "
               "t = trace.get_tracer('polyglotlab-spike'); "
               "print('OTEL_SPIKE_OK', type(t).__name__)")},
    {"name": "LAMMPS", "pip": "lammps", "kind": "domain-stack",
     "spike": ("import lammps; print('LAMMPS_IMPORT_OK', "
               "getattr(lammps, '__version__', 'unknown'))")},
    # 以下两个没有 PyPI 发行包 / 需要系统级原生栈，单独走 G0 实测
    {"name": "FEniCSx", "pip": "fenics-dolfinx", "kind": "domain-stack",
     "spike": ""},
    {"name": "OpenFOAM", "pip": None, "kind": "domain-stack", "spike": ""},
]

DOMAIN_NAMES = ("FEniCSx", "OpenFOAM", "LAMMPS")

# 诚实标注每个 G3 spike 的深度：import 通过 ≠ 求解器可用。
SPIKE_DEPTH = {
    "cvc5": "MINIMAL_SOLVE_SAT",
    "PySAT": "MINIMAL_SOLVE_UNSAT",
    "MiniZinc": "IMPORT_ONLY_NO_NATIVE_DRIVER",
    "Atheris": "IMPORT_ONLY",
    "OpenTelemetry": "TRACER_CONSTRUCTION_ONLY",
    "LAMMPS": "IMPORT_ONLY",
    "FEniCSx": "CONTRACT_REFERENCE_IMPL_ONLY",
    "OpenFOAM": "CONTRACT_REFERENCE_IMPL_ONLY",
}


def _head(url: str, timeout: int = 12) -> tuple[int, str]:
    req = urllib.request.Request(url, method="HEAD",
                                 headers={"User-Agent": "PolyglotLab-G0/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, ""
    except urllib.error.HTTPError as exc:
        return exc.code, str(exc)
    except (OSError, ValueError) as exc:
        return 0, f"{type(exc).__name__}: {exc}"


def _run(cmd: list[str], *, timeout: int, env: dict | None = None) -> dict:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True,
                           encoding="utf-8", errors="replace",
                           timeout=timeout, env=env, check=False)
        return {"rc": p.returncode, "stdout": p.stdout[-1200:],
                "stderr": p.stderr[-1200:]}
    except subprocess.TimeoutExpired:
        return {"rc": 124, "stdout": "", "stderr": f"TIMEOUT_{timeout}S"}
    except OSError as exc:
        return {"rc": 127, "stdout": "", "stderr": f"{type(exc).__name__}: {exc}"}


def _g0(c: dict) -> dict:
    if not c["pip"]:
        return {"status": "NOT_IN_PYPI_INDEX", "reason":
                "OpenFOAM 是系统级 CFD 软件，无 PyPI 发行包；需原生安装",
                "index_url": None, "http_status": None, "available": False,
                "error": None, "native_stack_required": True}
    url = f"{MIRROR}/{c['pip']}/"
    code, err = _head(url)
    return {"index_url": url, "http_status": code,
            "available": code == 200, "error": err or None,
            "native_stack_required": False}


def _install_and_spike(c: dict) -> dict:
    g0 = _g0(c)
    if not g0["available"]:
        return {"g0": g0, "g1": None, "g2": None, "g3": {
            "status": "NOT_EXECUTED", "reason": "G0_INDEX_UNAVAILABLE"}}
    target = PROBE_BASE / c["name"].lower()
    target.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
           "--no-input", "-q", "--only-binary", ":all:", "--no-deps",
           "-i", MIRROR, "--target", str(target), c["pip"]]
    inst = _run(cmd, timeout=150)
    if inst["rc"] != 0:
        return {"g0": g0, "g1": None, "g2": None,
                "g3": {"status": "INSTALL_FAILED", "rc": inst["rc"],
                       "stderr_tail": inst["stderr"][-500:]},
                "install": {"status": "FAIL", "target": str(target)}}
    # G1：从 dist-info METADATA 读维护者声明（事实转录，不是法律意见）
    meta_files = sorted(target.glob("*.dist-info/METADATA"))
    g1 = {"status": "NO_METADATA"} if not meta_files else {}
    if meta_files:
        text = meta_files[0].read_text(encoding="utf-8", errors="replace")
        lines = [l for l in text.splitlines()
                 if l.startswith(("License:", "License-Expression:",
                                  "Classifier: License", "Name:", "Version:"))]
        g1 = {"metadata_file": meta_files[0].name,
              "metadata_sha256": hashlib.sha256(
                  meta_files[0].read_bytes()).hexdigest(),
              "declared_lines": lines[:8],
              "status": "DECLARED" if any(
                  l.startswith(("License:", "License-Expression:")) for l in lines)
                  else "CLASSIFIER_ONLY"}
    # G2/G3：独立子进程，PYTHONPATH 只指向探针目录
    env = dict(os.environ)
    env["PYTHONPATH"] = str(target)
    code = c["spike"]
    if not code:
        return {"g0": g0, "g1": g1, "g2": {"status": "NO_SPIKE_DEFINED"},
                "g3": {"status": "NOT_EXECUTED",
                       "reason": "领域原生栈由 domains.py 提供契约与参考实现"},
                "install": {"status": "PASS", "target": str(target)}}
    sp = _run([sys.executable, "-c", code], timeout=90, env=env)
    ok = sp["rc"] == 0 and "Traceback" not in sp["stderr"]
    return {"g0": g0, "g1": g1,
            "g2": {"status": "PASS" if ok else "FAIL",
                   "symbols": c["spike"][:160]},
            "g3": {"status": "PASS" if ok else "FAIL", "rc": sp["rc"],
                   "stdout_tail": sp["stdout"].strip()[-300:],
                   "stderr_tail": sp["stderr"].strip()[-300:]},
            "install": {"status": "PASS", "target": str(target),
                        "files": len(list(target.rglob("*")))}}


def _domain_contract_evidence(name: str) -> dict:
    sys.path.insert(0, str(ROOT / "src"))
    from polyglotlab.layers import domains
    rec = domains.solve_domain(name, 32)
    return {"contract_only": True,
            "implementation_kind": domains.IMPLEMENTATION_KIND,
            "contract_status": rec["status"], "checks": rec["checks"],
            "evidence_sha256": rec["evidence_sha256"],
            "native_stack_integrated": False}


def evidence_hashes() -> dict:
    """证据文件 + 8 张证据卡的内容哈希（防篡改，不只查字段与文件存在）。"""
    paths = [OUT] + [CARDS / f"round40_{c['name'].lower()}.json"
                     for c in CANDIDATES]
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(paths, key=lambda x: x.name) if p.is_file()}


def write_hashes() -> None:
    HASHES.write_text(json.dumps({
        "schema": "polyglotlab-evidence-hashes/1.0",
        "generated_by": "tools/round40_candidate_spikes.py --probe",
        "policy": "verify() 逐项核对；手工改证据内容而不重跑 probe 会被拒绝",
        "hashes": evidence_hashes(),
    }, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")


def build_cards(records: dict) -> None:
    """每个候选一张 G0–G3 证据卡（历史卡只追加，不改原卡）。"""
    for c in CANDIDATES:
        name = c["name"]
        r = records[name]
        body = {
            "schema": "polyglotlab-candidate-evidence/1.0",
            "round": 40, "component": name, "pip_package": c["pip"],
            "kind": c["kind"], "g0": r.get("g0"), "g1": r.get("g1"),
            "g2": r.get("g2"), "g3": r.get("g3"),
            "registry_state": r["registry_state"],
            "registry_reason": r["registry_reason"],
            "domain_contract": r.get("domain_contract"),
            "not_claimed": [
                "不写进 requirements.lock.txt（基线三：候选不等于依赖）",
                "不并入默认求解路径或差分验收",
                "不把纯 Python 参考实现冒充领域原生栈",
                "不发布性能结论",
            ],
        }
        (CARDS / f"round40_{name.lower()}.json").write_text(
            json.dumps(body, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8")


def probe() -> dict:
    PROBE_BASE.mkdir(parents=True, exist_ok=True)
    SPIKES.mkdir(parents=True, exist_ok=True)
    records: dict = {}
    for c in CANDIDATES:
        name = c["name"]
        print(f"[G0-G3] {name} ...", file=sys.stderr)
        r = _install_and_spike(c)
        if name in DOMAIN_NAMES:
            r["domain_contract"] = _domain_contract_evidence(name)
        g3 = r.get("g3", {})
        installed = r.get("install", {}).get("status") == "PASS"
        spike_ok = g3.get("status") == "PASS"
        if name in DOMAIN_NAMES:
            # 领域栈：契约验收 PASS 即 ACCEPTED，但明确只是契约层
            state = ("ACCEPTED" if r["domain_contract"]["contract_status"] == "PASS"
                     else "REJECTED")
            reason = ("阶段 V 独立 Adapter 契约 + 纯 CPU 参考实现验收 PASS；"
                      "CONTRACT_ONLY_NATIVE_STACK_NOT_INTEGRATED"
                      if state == "ACCEPTED" else "契约验收 FAIL")
        elif spike_ok:
            state = "ACCEPTED"
            reason = "G0–G3 实测通过；可选 Adapter，未并入默认运行时"
        else:
            state = "REJECTED"
            reason = (f"G0–G3 实测未通过：{g3.get('status')} "
                      f"{g3.get('reason') or g3.get('stderr_tail', '')[:120]}")
        r["registry_state"] = state
        r["registry_reason"] = reason
        r["spike_depth"] = SPIKE_DEPTH[name]
        r["installed_in_probe_only"] = installed
        # 只看真实依赖行：lock 的注释里列过候选名，不能把「提到」当成「装了」。
        lock_lines = [
            ln.split("#", 1)[0].strip().lower()
            for ln in (ROOT / "requirements.lock.txt").read_text(
                encoding="utf-8").splitlines()
            if ln.strip() and not ln.lstrip().startswith("#")]
        probe_pkg = (c["pip"] or "").lower()
        r["not_in_main_lock"] = (
            not any(ln.startswith((probe_pkg + "==", probe_pkg + " "))
                    for ln in lock_lines)) if probe_pkg else True
        if name == "MiniZinc":
            r["native_driver_available"] = False
            r["registry_reason"] += ("；仅 Python 包装器 import 通过，"
                                     "系统 minizinc driver 不可用，不能求解")
        records[name] = r
        print(f"  -> {state}: {reason[:90]}", file=sys.stderr)
    out = {
        "schema": "polyglotlab-round40-candidates/1.0",
        "generated_by": "tools/round40_candidate_spikes.py --probe",
        "mirror": MIRROR, "probe_base": str(PROBE_BASE),
        "probe_completed": True,
        "candidate_count": len(records),
        "states": {s: sum(1 for r in records.values()
                          if r["registry_state"] == s)
                   for s in ("ACCEPTED", "REJECTED")},
        "records": records,
        "discipline": [
            "候选不等于依赖：零候选写入 requirements.lock.txt",
            "探针目录在 /var/tmp，不污染主运行时",
            "装不上 / 需原生栈的给实测原因，不写成待办",
            "领域原生栈是否可取得单独记录，绝不冒充已接入",
        ],
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2,
                              sort_keys=True) + "\n", encoding="utf-8")
    build_cards(records)
    write_hashes()  # 卡片写完后才算哈希
    return out


def verify() -> dict:
    if not OUT.is_file():
        return {"status": "FAIL", "reason": "EVIDENCE_MISSING"}
    if not HASHES.is_file():
        return {"status": "FAIL", "reason": "HASH_MANIFEST_MISSING"}
    declared = json.loads(HASHES.read_text(encoding="utf-8")).get("hashes", {})
    actual = evidence_hashes()
    if declared != actual:
        changed = sorted(set(declared) ^ set(actual)) + [
            k for k in set(declared) & set(actual) if declared[k] != actual[k]]
        return {"status": "FAIL", "reason": "CONTENT_HASH_MISMATCH",
                "changed": sorted(set(changed))}
    d = json.loads(OUT.read_text(encoding="utf-8"))
    problems = []
    if not d.get("probe_completed"):
        problems.append("PROBE_NOT_COMPLETED")
    if d.get("candidate_count") != 8:
        problems.append("CANDIDATE_COUNT_MISMATCH")
    if d.get("states", {}).get("REJECTED", 0) + d.get("states", {}).get(
            "ACCEPTED", 0) != 8:
        problems.append("UNRESOLVED_CANDIDATES")
    for name, r in d.get("records", {}).items():
        if r.get("registry_state") not in ("ACCEPTED", "REJECTED"):
            problems.append(f"{name}:BAD_STATE")
        if not (CARDS / f"round40_{name.lower()}.json").is_file():
            problems.append(f"{name}:CARD_MISSING")
        if not r.get("spike_depth"):
            problems.append(f"{name}:SPIKE_DEPTH_MISSING")
        if not r.get("not_in_main_lock"):
            problems.append(f"{name}:LEAKED_INTO_MAIN_LOCK")
    return {"status": "PASS" if not problems else "FAIL",
            "problems": problems, "states": d.get("states"),
            "candidate_count": d.get("candidate_count")}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", action="store_true", help="强制重装重跑 G0–G3")
    ap.add_argument("--verify", action="store_true", help="只读校验已有证据")
    args = ap.parse_args()
    if args.probe or not OUT.is_file():
        d = probe()
        print(json.dumps({"status": "PROBED", "states": d["states"]},
                         ensure_ascii=False))
        return 0
    v = verify()
    print(json.dumps(v, ensure_ascii=False))
    return 0 if v["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
