#!/bin/bash
# 第 79 轮执行器：原子散射加 A/B 双进程（默认流）+ 多流 C/D 双进程；
# 结论如实写：若同模式双跑逐位不同 → 该算子不允许位级承诺（判 MISMATCH 是正确行为）。
set -u
VENV=/tmp/gpu_spike_venv
PYBIN="$VENV/bin/python"
PILOT=/home/administrator/projects/PolyglotLab/spikes/round79_gpu_nondet
RUN=/tmp/r79_run
rm -rf "$RUN"; mkdir -p "$RUN"

run() { # name streams
  "$PYBIN" "$PILOT/exp_atomic.py" --streams "$2" --out "$RUN/$1.json" > "$RUN/$1.log" 2>&1 \
    || { echo FAIL "$1"; tail -5 "$RUN/$1.log"; exit 1; }
}

run a1 0; run a2 0
run s1 4; run s2 4

"$PYBIN" - <<'PY'
import json
from pathlib import Path
RUN = Path("/tmp/r79_run")
def L(n): return json.loads((RUN / f"{n}.json").read_text())
a1, a2, s1, s2 = L("a1"), L("a2"), L("s1"), L("s2")
same_atomic = a1["result_sha256"] == a2["result_sha256"]
same_multi = s1["result_sha256"] == s2["result_sha256"]
rel_atomic = abs(a1["fro_norm"] - a2["fro_norm"]) / max(abs(a1["fro_norm"]), 1e-30)
rel_multi = abs(s1["fro_norm"] - s2["fro_norm"]) / max(abs(s1["fro_norm"]), 1e-30)
out = {
    "schema": "polyglotlab-gpu-nondet/1.0",
    "generated_by": "spikes/round79_gpu_nondet/run_probe.sh",
    "experiment": "gpu-atomic-scatter-add（重复索引 dup=8）",
    "device": a1["device"],
    "default_stream": {"a1_sha": a1["result_sha256"], "a2_sha": a2["result_sha256"],
                       "bitwise_same": same_atomic,
                       "fro_norm_rel_diff": rel_atomic},
    "multi_stream_4": {"s1_sha": s1["result_sha256"], "s2_sha": s2["result_sha256"],
                       "bitwise_same": same_multi,
                       "fro_norm_rel_diff": rel_multi},
    "verdict": ("NONDET_OBSERVED" if not (same_atomic and same_multi)
                else "NO_NONDET_OBSERVED_THIS_RUN"),
    "implication": ("原子散射加属非确定算子：即使本机本次逐位一致，也不得把"
                    "位级承诺推广到该算子；平台对这类实验只允许容差/统计比较。"),
    "honest_notes": [
        "单卡单驱动；结论只描述本机本驱动本次运行",
        "若两模式均逐位一致，说明本次竞争未改变求和顺序——不能反证该算子确定性",
    ],
}
p = Path("/home/administrator/projects/PolyglotLab/spikes/round79_gpu_nondet_result.json")
p.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps({"atomic_same": same_atomic, "multi_same": same_multi,
                  "verdict": out["verdict"], "rel_atomic": rel_atomic,
                  "rel_multi": rel_multi}, ensure_ascii=False))
PY