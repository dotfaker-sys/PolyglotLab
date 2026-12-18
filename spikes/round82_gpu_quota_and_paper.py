"""第 82 轮：GPU 配额边界证据 + 真实论文仓库端到端验证（karpathy/micrograd）。

注意：这是 beta 加速的 GPU 许可证边界 + 复现线首次真实论文仓库端到端（非自造样本）。

输出：spikes/round82_gpu_quota_and_paper_result.json
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

OUT = ROOT / "spikes" / "round82_gpu_quota_and_paper_result.json"


def _sh(cmd: list[str], timeout: int = 300) -> dict:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=timeout, check=False)
        return {"rc": p.returncode,
                "out_tail": (p.stdout or "").strip().splitlines()[-2:],
                "err_tail": (p.stderr or "").strip().splitlines()[-2:]}
    except subprocess.TimeoutExpired:
        return {"rc": "TIMEOUT"}


def gpu_quota_probe() -> dict:
    base = ["docker", "run", "--rm"]
    dev = _sh(base + ["--gpus", '"device=0"', "ubuntu:24.04", "nvidia-smi", "-L"])
    mem = _sh(base + ["--gpus", '"device=0,memory=1024"', "ubuntu:24.04",
                      "nvidia-smi", "-L"])
    cap = _sh(base + ["--gpus", '"all,capabilities=compute"', "ubuntu:24.04",
                      "nvidia-smi", "-L"])
    return {
        "device_selection": {"supported": dev["rc"] == 0, "probe": dev},
        "vram_quota": {"supported": mem["rc"] == 0, "probe": mem},
        "compute_capability_flag": {"supported": cap["rc"] == 0, "probe": cap},
        "note": ("显存/算力配额在 NVIDIA Container Toolkit 当前版本不可用（运行时直接拒绝）；"
                 "RTX 5060 Laptop 不支持 MIG。平台如实标注 UNSUPPORTED，不假装限流。"),
    }


def sandbox_device_env() -> dict:
    from polyglotlab.worker import sandbox as sbx
    ok, why = sbx.sandbox_available()
    if not ok or not Path("/dev/dxg").exists():
        return {"status": "SKIPPED", "reason": why}
    with tempfile.TemporaryDirectory() as td:
        w = str(Path(td) / "w")
        Path(w).mkdir()
        r = sbx.run(["/bin/sh", "-c", "echo CVD=$CUDA_VISIBLE_DEVICES"],
                    spec=sbx.SandboxSpec(workdir=w, gpu=True, gpu_devices=(0,)),
                    limits=sbx.RunLimits(timeout_ms=15000))
    return {"status": "OK", "exit_code": r["exit_code"],
            "stdout_tail": r["stdout_tail"], "stderr_tail": r["stderr_tail"][:300]}


def micrograd_repro() -> dict:
    from polyglotlab.repro import reproduce
    keep = ("status", "conclusion", "target", "fetch", "tree_sha256", "env",
            "claims", "sandbox_backend", "out_dir", "report_json_sha256")
    out = {}
    for name, url in (
        ("micrograd", "https://github.com/karpathy/micrograd"),
        ("bayesopt", "https://github.com/fmfn/BayesianOptimization"),
    ):
        rep = reproduce(url, out_root="runs_workspace/repro-round82",
                        default_timeout_ms=120000)
        out[name] = {k: rep.get(k) for k in keep}
    return out


def main() -> int:
    result = {
        "schema": "polyglotlab-gpu-quota-paper/1.0",
        "generated_by": "spikes/round82_gpu_quota_and_paper.py",
        "gpu_quota": gpu_quota_probe(),
        "sandbox_device_env": sandbox_device_env(),
        "paper_repo": micrograd_repro(),
    }
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    print(json.dumps({"quota_device": result["gpu_quota"]["device_selection"]["supported"],
                      "quota_vram": result["gpu_quota"]["vram_quota"]["supported"],
                      "sandbox_env": result["sandbox_device_env"].get("stdout_tail"),
                      "papers": {k: v.get("conclusion")
                                 for k, v in result["paper_repo"].items()}},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
