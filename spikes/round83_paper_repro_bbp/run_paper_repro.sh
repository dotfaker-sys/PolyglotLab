#!/bin/bash
# 第 83 轮执行器：BBP 论文复现 + micrograd 测试套件沙箱实跑。
set -u
PY=/home/administrator/.local/share/uv/python/cpython-3.12.12-linux-x86_64-gnu/bin/python3.12
V=/tmp/r83_venv
[ -x "$V/bin/python" ] || { "$PY" -m venv "$V"; "$V/bin/pip" install -q --timeout 90 \
  -i https://pypi.org/simple mpmath pytest; }
ROOT=/home/administrator/projects/PolyglotLab
RUN=/tmp/r83
rm -rf "$RUN"; mkdir -p "$RUN"

# 1) BBP 论文公式复现
"$V/bin/python" "$ROOT/spikes/round83_paper_repro_bbp/exp_bbp.py" \
  --out "$RUN/bbp.json" > "$RUN/bbp.log" 2>&1 || { echo BBP_FAIL; tail -5 "$RUN/bbp.log"; exit 1; }

# 2) micrograd：克隆（记录 commit）→ 沙箱里真跑 pytest
git clone -q --depth 1 https://github.com/karpathy/micrograd "$RUN/micrograd" || { echo CLONE_FAIL; exit 1; }
MC_SHA=$(git -C "$RUN/micrograd" rev-parse HEAD)

export PYTHONPATH="/var/tmp/polyglotlab_runtime/deps:/var/tmp/polyglotlab_runtime/devtools:$ROOT/src"
export TMPDIR=/home/administrator/projects/.pl_tmp
"$PY" - "$V" "$RUN/micrograd" "$MC_SHA" "$RUN" <<'PY'
import json, os, re, sys, tempfile
from pathlib import Path
sys.path.insert(0, "/home/administrator/projects/PolyglotLab/src")
from polyglotlab.worker import sandbox as sbx

VENV, repo, sha, run = sys.argv[1], sys.argv[2], sys.argv[3], Path(sys.argv[4])
UV_PY = "/home/administrator/.local/share/uv/python/cpython-3.12.12-linux-x86_64-gnu"
ok, why = sbx.sandbox_available()
assert ok, why
with tempfile.TemporaryDirectory() as td:
    w = str(Path(td) / "w"); Path(w).mkdir()
    r = sbx.run(["/bin/bash", "-c",
                 f"cd {repo} && {VENV}/bin/python -m pytest -q -p no:cacheprovider"],
                spec=sbx.SandboxSpec(workdir=w, repo_dir=repo, chdir=None,
                                     extra_ro_binds=(VENV, UV_PY),
                                     env={"PYTHONPATH": repo}),
                limits=sbx.RunLimits(timeout_ms=180000))
out = r["stdout_tail"] + "\n" + r["stderr_tail"]
m = re.search(r"(\d+) passed", out)
passed = int(m.group(1)) if m else None
failed = re.search(r"(\d+) failed", out)
res = {
    "repo": "karpathy/micrograd",
    "url": "https://github.com/karpathy/micrograd",
    "snapshot_commit": sha,
    "sandbox": r["sandbox"]["backend"],
    "exit_code": r["exit_code"],
    "tests_passed": passed,
    "tests_failed": int(failed.group(1)) if failed else 0,
    "tail": out.strip().splitlines()[-3:],
    "verdict": "TESTS_PASS" if (r["exit_code"] == 0 and passed) else "TESTS_FAIL",
}
bbp = json.loads((run / "bbp.json").read_text())
combined = {
    "schema": "polyglotlab-paper-repro/1.0",
    "generated_by": "spikes/round83_paper_repro_bbp/run_paper_repro.sh",
    "case_1_bbp_paper": bbp,
    "case_2_micrograd_suite": res,
    "all_reproduced": bbp["verdict"] == "REPRODUCED" and res["verdict"] == "TESTS_PASS",
}
p = Path("/home/administrator/projects/PolyglotLab/spikes/round83_paper_repro_result.json")
p.write_text(json.dumps(combined, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps({"bbp": bbp["verdict"],
                  "micrograd": res["verdict"], "passed": passed,
                  "commit": sha[:7]}, ensure_ascii=False))
sys.exit(0 if combined["all_reproduced"] else 1)
PY