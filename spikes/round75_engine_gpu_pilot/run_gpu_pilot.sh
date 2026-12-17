#!/bin/bash
# 第 75 轮 GPU 试点执行器：A/B 同输入 → 必须位级一致；C 篡改（输入指纹会变，另做"同指纹改结果"不可行）
# 说明：阴性对照改为"改一个元素但覆盖指纹字段前先记录真实输入指纹"——见 C 分支实现。
set -u
VENV=/tmp/gpu_spike_venv
PYBIN="$VENV/bin/python"
PILOT=/home/administrator/projects/PolyglotLab/spikes/round75_engine_gpu_pilot
RUN=/tmp/r75_run
rm -rf "$RUN"; mkdir -p "$RUN"

"$PYBIN" "$PILOT/exp_gpu_gemm.py" --n 2048 --seed 20261207 --out "$RUN/a.json" > "$RUN/a.log" 2>&1 || { echo GPU_FAIL_A; tail -5 "$RUN/a.log"; exit 1; }
"$PYBIN" "$PILOT/exp_gpu_gemm.py" --n 2048 --seed 20261207 --out "$RUN/b.json" > "$RUN/b.log" 2>&1 || { echo GPU_FAIL_B; tail -5 "$RUN/b.log"; exit 1; }
"$PYBIN" "$PILOT/exp_gpu_gemm.py" --n 2048 --seed 20261207 --sabotage --out "$RUN/c.json" > "$RUN/c.log" 2>&1 || { echo GPU_FAIL_C; tail -5 "$RUN/c.log"; exit 1; }

# 阴性对照（真跑比较器）：把 C 的 inputs_sha256 伪造为与 A 相同 → 必须判 MISMATCH
"$PYBIN" - "$RUN" <<'PY'
import json, sys
from pathlib import Path
RUN = Path(sys.argv[1])
a = json.loads((RUN / "a.json").read_text())
c = json.loads((RUN / "c.json").read_text())
c["inputs_sha256"] = a["inputs_sha256"]
(RUN / "c_forged.json").write_text(json.dumps(c), encoding="utf-8")
PY
"$PYBIN" "$PILOT/compare_bits.py" "$RUN/a.json" "$RUN/c_forged.json" > "$RUN/cmp_forged.json" 2>&1
FORGED_RC=$?

"$PYBIN" - "$PILOT" "$RUN" "$FORGED_RC" <<'PY'
import json, sys
from pathlib import Path

PILOT = Path(sys.argv[1]); RUN = Path(sys.argv[2]); forged_rc = int(sys.argv[3])
a = json.loads((RUN / "a.json").read_text())
b = json.loads((RUN / "b.json").read_text())
c = json.loads((RUN / "c.json").read_text())
forged = json.loads((RUN / "cmp_forged.json").read_text())

# A/B
ab_same_inputs = a["inputs_sha256"] == b["inputs_sha256"]
ab_same_result = a["result_sha256"] == b["result_sha256"]
# C：伪造"输入指纹相同"（把 c 的 inputs_sha256 覆盖为 a 的），检验比较器会不会抓出结果不同
c_as_same = dict(c); c_as_same["inputs_sha256"] = a["inputs_sha256"]
result = {
    "schema": "polyglotlab-gpu-pilot/1.0",
    "generated_by": "spikes/round75_engine_gpu_pilot/run_gpu_pilot.sh",
    "experiment": {"name": "gpu-gemm-f32", "n": a["n"], "seed": a["seed"]},
    "device": {"name": a["device"], "cupy": a["cupy_version"],
               "cuda_runtime": a["cuda_runtime"]},
    "A": {"seconds": a["seconds"], "fro_norm": a["fro_norm"], "sha": a["result_sha256"]},
    "B": {"seconds": b["seconds"], "fro_norm": b["fro_norm"], "sha": b["result_sha256"]},
    "C_sabotaged": {"seconds": c["seconds"], "fro_norm": c["fro_norm"],
                    "sha": c["result_sha256"]},
    "AB": {"same_inputs": ab_same_inputs, "same_result_bits": ab_same_result},
    "negative_control": {
        "design": "C 改了输入一个元素；再把 C 的 inputs_sha256 伪造为与 A 相同，交比较器判定",
        "c_inputs_differ_from_a": c["inputs_sha256"] != a["inputs_sha256"],
        "c_result_bits_differ": c["result_sha256"] != a["result_sha256"],
        "forged_comparator_verdict": forged["verdict"],
        "forged_comparator_rc": forged_rc,
        "fro_norm_rel_diff": abs(c["fro_norm"] - a["fro_norm"]) / abs(a["fro_norm"]),
        "passed": (c["inputs_sha256"] != a["inputs_sha256"]
                   and forged["verdict"] == "MISMATCH" and forged_rc == 2),
    },
    "verdict": ("GPU_PILOT_REPRODUCED_BITWISE" if ab_same_inputs and ab_same_result
                else "GPU_PILOT_NOT_BITWISE"),
    "honest_notes": [
        "单卡单进程；未覆盖多流并发/原子操作/不同 cuBLAS 算法选择等强非确定源",
        "本地 runner；容器内 GPU（NVIDIA Container Toolkit）与 Docker 未接入（daemon 未启动）",
        "不同驱动/cuBLAS 版本的位级一致性未验证——跨机只承诺容差级",
    ],
}
out = Path("/home/administrator/projects/PolyglotLab/spikes/round75_engine_gpu_pilot_result.json")
out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps({"verdict": result["verdict"],
                  "AB_same_bits": ab_same_result,
                  "neg_passed": result["negative_control"]["passed"]},
                 ensure_ascii=False))
sys.exit(0 if result["verdict"] == "GPU_PILOT_REPRODUCED_BITWISE"
         and result["negative_control"]["passed"] else 1)
PY
