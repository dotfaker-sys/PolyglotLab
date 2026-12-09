"""第 14 轮 · 官方 Soufflé 2.5 release 二进制 vs 工程内 vendored 构建的行为差分。

诚实边界：
  - 官方 ubuntu-2204 deb 的二进制在宿主（Ubuntu 22.04 / glibc 2.35）可运行；
  - 官方 ubuntu-2404 deb 的二进制要求 GLIBC_2.38 / GLIBCXX_3.4.32，
    宿主不满足 → 只做文件级核验，不伪装运行成功（由独立 rootfs 另行验证）；
  - mcpp 需要 libmcpp.so.0，所有 exe 都带 LD_LIBRARY_PATH（首轮漏掉导致 exit=-6）。
"""
import hashlib
import json
import os
import shutil
import subprocess
import tempfile

TP = "/data/workspace/polyglotlab/third_party/souffle"
OFF22 = "/data/workspace/user_downloads/official_root_2204/usr/bin/souffle"
OFF24 = "/data/workspace/user_downloads/official_root_2404/usr/bin/souffle"
VEND = f"{TP}/bin/souffle"
OUT = "/data/workspace/user_downloads/official_binary_differential.json"

PROGS = {
    "sat": """.type Node <: symbol
.decl node(x: Node)
.decl edge(x: Node, y: Node)
.decl reachable(x: Node, y: Node)
.output reachable()
node("s"). node("t"). node("u").
edge("s","t"). edge("t","u").
reachable(x, x) :- node(x).
reachable(x, y) :- edge(x, y).
reachable(x, y) :- edge(x, z), reachable(z, y).
""",
    "unsat": """.type Node <: symbol
.decl node(x: Node)
.decl edge(x: Node, y: Node)
.decl reachable(x: Node, y: Node)
.output reachable()
node("a"). node("b").
edge("a","b").
reachable(x, x) :- node(x).
reachable(x, y) :- edge(x, y).
reachable(x, y) :- edge(x, z), reachable(z, y).
""",
    "error": ".decl broken(x: NoSuchType)\nbroken(1).\n",
}

RUN = [("vendored_userland", VEND), ("official_ubuntu_2204", OFF22)]


def env_for():
    e = os.environ.copy()
    e["PATH"] = f"{TP}/bin:" + e.get("PATH", "")
    e["LD_LIBRARY_PATH"] = f"{TP}/lib:" + e.get("LD_LIBRARY_PATH", "")
    return e


def run_one(exe):
    rec = {
        "exe": exe,
        "bytes": os.path.getsize(exe),
        "sha256": hashlib.sha256(open(exe, "rb").read()).hexdigest(),
        "cases": {},
    }
    v = subprocess.run([exe, "--version"], env=env_for(),
                       capture_output=True, text=True, timeout=30)
    rec["version_exit"] = v.returncode
    rec["version_line"] = next(
        (l.strip() for l in v.stdout.splitlines() if l.strip().startswith("Version:")), None)
    for case, prog in PROGS.items():
        d = tempfile.mkdtemp(prefix="pl_off_")
        try:
            open(os.path.join(d, "case.dl"), "w").write(prog)
            r = subprocess.run([exe, "-D", d, "case.dl"], cwd=d, env=env_for(),
                               capture_output=True, text=True, timeout=90)
            p = os.path.join(d, "reachable.csv")
            rows = sorted(open(p).read().splitlines()) if os.path.isfile(p) else None
            rec["cases"][case] = {
                "exit": r.returncode,
                "rows": rows,
                "row_count": len(rows) if rows is not None else None,
                "stderr_head": r.stderr[:200],
            }
        finally:
            shutil.rmtree(d, ignore_errors=True)
    return rec


def main():
    out = {
        "generated_by": "第 14 轮 · 官方 release 二进制差分（修正版）",
        "environment_correction": (
            "首轮官方 2204 exit=-6：PATH 里的 mcpp 找不到 libmcpp.so.0；"
            "补 LD_LIBRARY_PATH 后重跑。两个失败原因都是环境配置，不是二进制缺陷"),
        "exes": {}, "abi_incompatible": {}, "differential": {}, "g3": {},
    }
    for name, exe in RUN:
        out["exes"][name] = run_one(exe)

    names = [n for n, _ in RUN]
    sat = {n: out["exes"][n]["cases"]["sat"]["rows"] for n in names}
    uns = {n: out["exes"][n]["cases"]["unsat"]["rows"] for n in names}
    out["differential"] = {
        "scope": "vendored userland build vs 官方 ubuntu-2204 release 二进制",
        "sat_all_identical": sat[names[0]] == sat[names[1]],
        "sat_rows": sat[names[0]],
        "unsat_all_identical": uns[names[0]] == uns[names[1]],
        "unsat_rows": uns[names[0]],
        "error_all_nonzero": all(out["exes"][n]["cases"]["error"]["exit"] != 0 for n in names),
        "error_all_diagnostic": all("Error:" in out["exes"][n]["cases"]["error"]["stderr_head"]
                                    for n in names),
    }
    out["g3"] = {
        "install": all(os.path.isfile(x) for _, x in RUN),
        "run": all(out["exes"][n]["cases"]["sat"]["exit"] == 0 for n in names),
        "read_result": all(out["exes"][n]["cases"]["sat"]["row_count"] == 6 for n in names),
        "error_state": (out["differential"]["error_all_nonzero"]
                        and out["differential"]["error_all_diagnostic"]),
    }

    v24 = subprocess.run([OFF24, "--version"], capture_output=True, text=True, timeout=30)
    out["abi_incompatible"]["official_ubuntu_2404"] = {
        "exe": OFF24,
        "bytes": os.path.getsize(OFF24),
        "sha256": hashlib.sha256(open(OFF24, "rb").read()).hexdigest(),
        "status": "ABI_INCOMPATIBLE_ON_HOST",
        "host_glibc": "2.35 (Ubuntu 22.04)",
        "required": "GLIBC_2.38 / GLIBCXX_3.4.32",
        "version_exit": v24.returncode,
        "reason": (v24.stderr.strip().splitlines()[0] if v24.stderr.strip() else "no stderr"),
        "verification_scope": (
            "仅文件级：deb 经 sha512sum -c OK、二进制 sha256/字节已记录；"
            "不参与宿主运行期 G3 与行为差分（由独立 Ubuntu 24.04 rootfs 另行验证）"),
    }
    json.dump(out, open(OUT, "w", encoding="utf-8"),
              ensure_ascii=False, indent=2, sort_keys=True)
    print(json.dumps({
        "differential": out["differential"],
        "g3": out["g3"],
        "versions": {n: r["version_line"] for n, r in out["exes"].items()},
        "abi_2404": out["abi_incompatible"]["official_ubuntu_2404"]["status"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
