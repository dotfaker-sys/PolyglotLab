#!/bin/bash
# 第 80 轮执行器：构建钉版本 GPU 镜像 → 容器内跑同一 gemm → 与宿主结果对位。
set -u
EXP=/home/administrator/projects/PolyglotLab/spikes/round75_engine_gpu_pilot/exp_gpu_gemm.py
DF=/home/administrator/projects/PolyglotLab/spikes/round80_oci_gpu/Dockerfile
RUN=/tmp/r80_run
IMG=polyglotlab-gpu-exp:0.1
VENV=/tmp/gpu_spike_venv

rm -rf "$RUN"; mkdir -p "$RUN"

docker build -q -t "$IMG" -f "$DF" "$(dirname "$DF")" || { echo BUILD_FAIL; exit 1; }
echo "image built: $IMG"

# 容器内跑（驱动由 NCTK 注入；网络断开）
docker run --rm --gpus all --network none \
  -v "$EXP":/exp/exp_gpu_gemm.py:ro -v "$RUN":/out -w /out \
  "$IMG" python /exp/exp_gpu_gemm.py --n 1024 --out /out/container.json \
  || { echo CONTAINER_FAIL; exit 1; }

# 宿主对照（同参数）
"$VENV/bin/python" "$EXP" --n 1024 --out "$RUN/host.json" >/dev/null 2>&1 \
  || { echo HOST_FAIL; exit 1; }

python3 - "$RUN" <<'PY'
import json, subprocess, sys
from pathlib import Path
RUN = Path(sys.argv[1])
c = json.loads((RUN / "container.json").read_text())
h = json.loads((RUN / "host.json").read_text())
img_id = subprocess.run(["docker", "image", "inspect", "polyglotlab-gpu-exp:0.1",
                         "--format", "{{.Id}}"], capture_output=True, text=True,
                        check=False).stdout.strip()
base_digest = subprocess.run(["docker", "image", "inspect", "python:3.12-slim",
                              "--format", "{{index .RepoDigests 0}}"],
                             capture_output=True, text=True, check=False).stdout.strip()
res = {
    "schema": "polyglotlab-oci-gpu/1.0",
    "generated_by": "spikes/round80_oci_gpu/run_oci_gpu.sh",
    "image": {"tag": "polyglotlab-gpu-exp:0.1", "id": img_id,
              "base": base_digest,
              "dockerfile_sha256": __import__("hashlib").sha256(
                  Path("/home/administrator/projects/PolyglotLab/spikes/round80_oci_gpu/Dockerfile").read_bytes()).hexdigest()},
    "runtime": "Docker（WSL 集成已开）+ NVIDIA Container Toolkit（--gpus all）",
    "container": {"device": c.get("device"), "sha256": c["result_sha256"],
                  "fro_norm": c["fro_norm"], "seconds": c["seconds"]},
    "host": {"sha256": h["result_sha256"], "fro_norm": h["fro_norm"],
             "seconds": h["seconds"]},
    "bitwise_equal_container_vs_host": c["result_sha256"] == h["result_sha256"],
    "honest_notes": [
        "容器与宿主使用同一宿主驱动（WSL 直通），CUDA/cuBLAS 来自镜像内 pip 钉版本；",
        "镜像构建时间点相关（基础镜像按 digest 记录）；",
        "网络在容器内为 --network none；仅 GPU/文件系统面参与。",
    ],
}
p = Path("/home/administrator/projects/PolyglotLab/spikes/round80_oci_gpu_result.json")
p.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps({"equal": res["bitwise_equal_container_vs_host"],
                  "container_sha": c["result_sha256"][:16],
                  "host_sha": h["result_sha256"][:16],
                  "device": c.get("device")}, ensure_ascii=False))
sys.exit(0 if res["bitwise_equal_container_vs_host"] else 1)
PY