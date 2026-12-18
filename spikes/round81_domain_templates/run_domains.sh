#!/bin/bash
# 第 81 轮执行器：材料/生信/金融 三个模板，各跑 A/B 两次（Snakemake 编排）+ 判据 + 阴性对照。
set -u
VENV=/tmp/smk_pilot_venv
SMK="$VENV/bin/snakemake"
PYBIN="$VENV/bin/python"
TPL=/home/administrator/projects/PolyglotLab/spikes/round81_domain_templates
RUN=/tmp/r81_run
rm -rf "$RUN"; mkdir -p "$RUN"

mkrun() { # dir domain script args
  local d="$RUN/$1"
  mkdir -p "$d/run"
  cp "$TPL/Snakefile" "$d/run/Snakefile"
  cat > "$d/run/config.yaml" <<EOF
python: $PYBIN
script: $TPL/$2/exp_$3.py
args: "$4"
EOF
}

mkrun mat_A materials lj "--steps 2000 --dt 0.001"
mkrun mat_B materials lj "--steps 2000 --dt 0.001"
mkrun bio_A bioinfo kmer "--k 4"
mkrun bio_B bioinfo kmer "--k 4"
mkrun fin_A finance bs_mc "--paths 200000"
mkrun fin_B finance bs_mc "--paths 200000"
mkrun fin_C finance bs_mc "--paths 200000 --seed 7"   # 阴性对照：不同种子=不同实验

for d in mat_A mat_B bio_A bio_B fin_A fin_B fin_C; do
  ( cd "$RUN/$d/run" && "$SMK" --cores 1 -q --configfile config.yaml > smk.log 2>&1 ) \
    || { echo "SNAKEMAKE FAIL $d"; tail -4 "$RUN/$d/run/smk.log"; exit 1; }
done

python3 - "$RUN" "$PYBIN" "$TPL" <<'PY'
import json, subprocess, sys
from pathlib import Path
RUN = Path(sys.argv[1]); PYBIN = sys.argv[2]; TPL = Path(sys.argv[3])

def M(d): return json.loads((RUN / d / "run" / "metrics.json").read_text())

mat_a, mat_b = M("mat_A"), M("mat_B")
bio_a, bio_b = M("bio_A"), M("bio_B")
fin_a, fin_b, fin_c = M("fin_A"), M("fin_B"), M("fin_C")

mat_same = (mat_a["final_pos_sha256"] == mat_b["final_pos_sha256"])
mat_drift_ok = mat_a["energy_drift_rel"] < 1e-3
bio_same = (bio_a["counts_sha256"] == bio_b["counts_sha256"])
bio_gc_ok = bio_a["gc_abs_error"] < 1e-12
fin_same = (abs(fin_a["mc_price"] - fin_b["mc_price"]) == 0.0)
fin_stat_ok = fin_a["within_4se"] and fin_a["abs_error_vs_bs"] <= 4 * fin_a["stderr"]
fin_neg_diff = abs(fin_c["mc_price"] - fin_a["mc_price"]) > 0

res = {
    "schema": "polyglotlab-domain-templates/1.0",
    "generated_by": "spikes/round81_domain_templates/run_domains.sh",
    "orchestrator": "snakemake（每个模板 A/B 两次独立运行）",
    "materials": {
        "experiment": mat_a["experiment"], "kind": "numeric-tolerance(浮点确定性)",
        "A_sha": mat_a["final_pos_sha256"], "B_sha": mat_b["final_pos_sha256"],
        "bitwise_same": mat_same,
        "energy_drift_rel_A": mat_a["energy_drift_rel"],
        "energy_drift_threshold_ok": mat_drift_ok,
        "verdict": "REPRODUCED" if (mat_same and mat_drift_ok) else "FAIL",
    },
    "bioinfo": {
        "experiment": bio_a["experiment"], "kind": "deterministic(counts)",
        "counts_same": bio_same, "gc_abs_error_A": bio_a["gc_abs_error"],
        "formula_check_ok": bio_gc_ok,
        "verdict": "REPRODUCED" if (bio_same and bio_gc_ok) else "FAIL",
    },
    "finance": {
        "experiment": fin_a["experiment"], "kind": "确定性种子 + 统计正确性",
        "mc_price_A": fin_a["mc_price"], "mc_price_B": fin_b["mc_price"],
        "bs_price": fin_a["bs_price"], "stderr": fin_a["stderr"],
        "same_seed_bitwise_same": fin_same,
        "within_4se": fin_stat_ok,
        "negative_control": {"seed_C": 7, "price_differs": fin_neg_diff},
        "verdict": "REPRODUCED" if (fin_same and fin_stat_ok) else "FAIL",
    },
}
res["all_reproduced"] = (res["materials"]["verdict"] == "REPRODUCED"
                        and res["bioinfo"]["verdict"] == "REPRODUCED"
                        and res["finance"]["verdict"] == "REPRODUCED"
                        and res["finance"]["negative_control"]["price_differs"])
p = Path("/home/administrator/projects/PolyglotLab/spikes/round81_domain_templates_result.json")
p.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps({k: res[k]["verdict"] for k in ("materials", "bioinfo", "finance")},
                 ensure_ascii=False), "| neg:", res["finance"]["negative_control"]["price_differs"])
sys.exit(0 if res["all_reproduced"] else 1)
PY