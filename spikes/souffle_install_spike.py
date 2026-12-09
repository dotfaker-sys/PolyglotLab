"""Soufflé G3 安装 spike（可重放、实际执行 Datalog，不编造结论）。

命令：PYTHONPATH=src python spikes/souffle_install_spike.py

G3 要求四项全部实测：安装/导入、建模运行、读结果、错误态。
二进制来源见 third_party/souffle/BUILD.md（官方 2.5 源码用户态编译）。
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TP = os.path.join(ROOT, "third_party", "souffle")
OUT = os.path.join(ROOT, "spikes", "souffle_install_result.json")


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _env() -> dict:
    env = dict(os.environ)
    lib = os.path.join(TP, "lib")
    bin_dir = os.path.join(TP, "bin")
    env["LD_LIBRARY_PATH"] = lib + os.pathsep + env.get("LD_LIBRARY_PATH", "")
    env["PATH"] = bin_dir + os.pathsep + env.get("PATH", "")
    return env


def _run_datalog(program: str, timeout: int = 20) -> dict:
    with tempfile.TemporaryDirectory(prefix="pl_g3_souffle_") as d:
        p = os.path.join(d, "case.dl")
        with open(p, "w", encoding="utf-8") as f:
            f.write(program)
        try:
            r = subprocess.run([os.path.join(TP, "bin", "souffle"), "-D-", p],
                               capture_output=True, text=True, timeout=timeout, env=_env(), check=False)
            return {"exit": r.returncode, "stdout": r.stdout, "stderr": r.stderr[:500]}
        except subprocess.TimeoutExpired:
            return {"exit": "TIMEOUT", "stdout": "", "stderr": "subprocess timeout"}


PROGRAM_SAT = """\
.type Node <: symbol
.decl edge(x: Node, y: Node)
edge("0","1").
edge("1","2").
edge("2","3").
.decl reachable(x: Node, y: Node)
.output reachable()
reachable(x, y) :- edge(x, y).
reachable(x, y) :- edge(x, z), reachable(z, y).
"""

PROGRAM_UNSAT = """\
.type Node <: symbol
.decl edge(x: Node, y: Node)
edge("0","1").
.decl reachable(x: Node, y: Node)
.output reachable()
reachable(x, y) :- edge(x, y).
reachable(x, y) :- edge(x, z), reachable(z, y).
"""

PROGRAM_BAD = ".decl broken(x: NoSuchType)\n"


def parse_pairs(stdout: str) -> list[tuple[str, str]]:
    """解析 souffle -D- 的 TSV 输出，只取 reachable 表的数据行。"""
    pairs, in_table = [], False
    for line in stdout.splitlines():
        if line.strip() == "===============":
            in_table = not in_table
            continue
        if in_table and "\t" in line:
            a, b = line.split("\t", 1)
            pairs.append((a.strip(), b.strip()))
    return pairs


def probe() -> dict:
    exe = os.path.join(TP, "bin", "souffle")
    r: dict = {
        "spike": "souffle-install-and-run",
        "candidate": {"tag": "2.5", "license": "UPL-1.0",
                      "repository": "https://github.com/souffle-lang/souffle"},
        "installation": {
            "mode": "vendored-userland-build",
            "path": exe,
            "exists": os.path.isfile(exe),
            "sha256": _sha256(exe) if os.path.isfile(exe) else None,
            "build_recipe": "third_party/souffle/BUILD.md",
            "runtime_libs": ["libmcpp.so.0", "libsigsegv.so.2"],
        },
        "release_asset_note": ("GitHub release-assets.githubusercontent.com 仍被出网策略拒绝(403)；"
                               "本次通过 codeload 官方 tag 源码 + 腾讯 Ubuntu 镜像构建依赖解决，"
                               "不依赖 release .deb"),
    }
    if not r["installation"]["exists"]:
        r.update({"status": "FAIL_ENVIRONMENT",
                  "evidence_gate": "G3 未通过：无可执行二进制"})
        return r

    v = subprocess.run([exe, "--version"], capture_output=True, text=True,
                       timeout=20, env=_env(), check=False)
    r["version"] = {"exit": v.returncode, "output": (v.stdout + v.stderr).strip()[:300]}

    sat = _run_datalog(PROGRAM_SAT)
    unsat = _run_datalog(PROGRAM_UNSAT)
    bad = _run_datalog(PROGRAM_BAD)
    sat_pairs = parse_pairs(sat["stdout"])
    unsat_pairs = parse_pairs(unsat["stdout"])
    r["cases"] = {
        "sat": {"exit": sat["exit"], "pairs": sat_pairs,
                "expected_pair_in_output": ("0", "3"),
                "observed": ("0", "3") in sat_pairs,
                "stderr": sat["stderr"]},
        "unsat": {"exit": unsat["exit"], "pairs": unsat_pairs,
                  "query_pair_absent": ("0", "3") not in unsat_pairs,
                  "stderr": unsat["stderr"]},
        "error": {"exit": bad["exit"], "stderr": bad["stderr"],
                  "nonzero_or_diagnostic": str(bad["exit"]) != "0" or bool(bad["stderr"])},
    }
    ok = (v.returncode == 0 and sat["exit"] == 0 and ("0", "3") in sat_pairs
          and unsat["exit"] == 0 and ("0", "3") not in unsat_pairs
          and r["cases"]["error"]["nonzero_or_diagnostic"])
    r["checks"] = {
        "install_binary_exists": True,
        "version_probe": v.returncode == 0,
        "model_run_sat": sat["exit"] == 0,
        "read_structured_output": ("0", "3") in sat_pairs,
        "negative_case": ("0", "3") not in unsat_pairs,
        "error_state": r["cases"]["error"]["nonzero_or_diagnostic"],
    }
    r["status"] = "PASS" if ok else "FAIL"
    r["evidence_gate"] = ("G3 通过：可进入 G4 Adapter 与 G5 差分"
                          if ok else "G3 未通过：不得执行该后端")
    r["honest_boundary"] = (
        "这是用户态编译的官方 2.5 源码，不是官方 release .deb；"
        "二进制 SHA-256 与构建配方已记录，但跨机器可复现构建仍未验证。"
        "Soufflé 输出的是可达关系集合，不是路径见证；平台侧重建见证的规则"
        "在 backend-references/souffle.yaml 中明确标注。"
    )
    return r


def main() -> int:
    r = probe()
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(r, f, ensure_ascii=False, indent=2)
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0 if r["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
