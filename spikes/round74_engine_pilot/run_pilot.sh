#!/bin/bash
# 第 74 轮试点执行器：Snakemake 跑 A/B（同参数）→ 容差比较；C（篡改算法，异参不改指纹）→ 必须抓出。
set -u
VENV=/tmp/smk_pilot_venv
SMK="$VENV/bin/snakemake"
PYBIN="$VENV/bin/python"
PILOT=/home/administrator/projects/PolyglotLab/spikes/round74_engine_pilot
RUN=/tmp/r74_run
OUT_JSON=/home/administrator/projects/PolyglotLab/spikes/round74_engine_pilot_result.json
rm -rf "$RUN"; mkdir -p "$RUN"

prep() { # $1 dir  $2 alpha  $3 sabotage(0/1)
  local d="$RUN/$1"
  mkdir -p "$d"
  cp "$PILOT/exp_heat1d.py" "$PILOT/compare_metrics.py" "$PILOT/Snakefile" "$d/"
  cat > "$d/config.yaml" <<EOF
n: 101
alpha: $2
tfinal: 0.1
python: $VENV/bin/python
EOF
  if [ "$3" = "1" ]; then
    sed -i 's/r \* (u\[2:\]/1.001 * r * (u[2:]/' "$d/exp_heat1d.py"
  fi
}

prep runA 0.1 0
prep runB 0.1 0
prep runC 0.1 1   # 同一参数指纹，但算法被改 → 比较器必须报 MISMATCH

SMKVER=$("$SMK" --version)
for d in runA runB runC; do
  ( cd "$RUN/$d" && "$SMK" --cores 1 -q --configfile config.yaml > smk.log 2>&1 ) || { echo "snakemake FAIL $d"; tail -5 "$RUN/$d/smk.log"; exit 1; }
done

"$PYBIN" "$RUN/runA/compare_metrics.py" "$RUN/runA/metrics.json" "$RUN/runB/metrics.json" > "$RUN/cmp_AB.json" 2>&1
AB_RC=$?
"$PYBIN" "$RUN/runA/compare_metrics.py" "$RUN/runA/metrics.json" "$RUN/runC/metrics.json" > "$RUN/cmp_AC.json" 2>&1
AC_RC=$?

"$PYBIN" - "$SMKVER" "$AB_RC" "$AC_RC" <<'PY'
import hashlib, json, sys
from pathlib import Path

smk_ver, ab_rc, ac_rc = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
RUN = Path("/tmp/r74_run")
PILOT = Path("/home/administrator/projects/PolyglotLab/spikes/round74_engine_pilot")
OUT = Path("/home/administrator/projects/PolyglotLab/spikes/round74_engine_pilot_result.json")

def load(p):
    return json.loads(Path(p).read_text())

ab = load(RUN / "cmp_AB.json")
ac = load(RUN / "cmp_AC.json")
mA = load(RUN / "runA/metrics.json")
mB = load(RUN / "runB/metrics.json")
mC = load(RUN / "runC/metrics.json")

result = {
    "schema": "polyglotlab-engine-pilot/1.0",
    "generated_by": "spikes/round74_engine_pilot/run_pilot.sh",
    "engine": {"orchestrator": "snakemake", "version": smk_ver,
               "runner": "local（容器/GPU 层未接入，如实标注）"},
    "experiment": {
        "name": "heat1d-ftcs（一维热方程，显式格式，与解析解对照）",
        "type": "deterministic-numeric",
        "params": {"n": mA["n"], "alpha": mA["alpha"], "tfinal": mA["tfinal"]},
    },
    "runs": {
        "A": {"max_error": mA["max_error"], "checksum": mA["u_checksum_sha256"]},
        "B": {"max_error": mB["max_error"], "checksum": mB["u_checksum_sha256"]},
        "C_sabotaged": {"max_error": mC["max_error"], "checksum": mC["u_checksum_sha256"]},
    },
    "comparison_AB": ab,
    "comparison_AC": ac,
    "verdict": (
        "PILOT_REPRODUCED_WITH_TOLERANCE" if ab["verdict"] == "REPRODUCED_WITH_TOLERANCE"
        else "PILOT_MISMATCH"
    ),
    "negative_control": {
        "expected": "MISMATCH（同参数指纹、算法被改 1.001 倍）",
        "observed": ac["verdict"],
        "passed": ac["verdict"] == "MISMATCH",
    },
    "evidence_hashes": {
        "snakefile_sha256": hashlib.sha256((PILOT / "Snakefile").read_bytes()).hexdigest(),
        "exp_sha256": hashlib.sha256((PILOT / "exp_heat1d.py").read_bytes()).hexdigest(),
    },
    "honest_notes": [
        "这是引擎的第一次真实数值试验（物理数值类），不是材料/生信/金融领域模板；",
        "本地 runner；容器（Docker daemon 未启动）与 GPU 层尚未接入；",
        "容差 1e-12 为本次实测值下限；不同平台 BLAS 差异未在此覆盖（逐元素运算无归约）。",
    ],
}
OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps({"verdict": result["verdict"],
                  "AB": ab["verdict"], "AC": ac["verdict"],
                  "neg_passed": result["negative_control"]["passed"]},
                 ensure_ascii=False))
sys.exit(0 if result["verdict"] == "PILOT_REPRODUCED_WITH_TOLERANCE"
         and result["negative_control"]["passed"] else 1)
PY