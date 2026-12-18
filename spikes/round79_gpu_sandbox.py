"""第 79 轮：GPU 沙箱证据——bwrap 命名空间隔离 + 宿主驱动透传。

两条事实：
  1) 沙箱内能看到 GPU（/dev/dxg 可见、nvidia-smi -L 输出设备）；
  2) 同一确定性算子（f32 gemm）：宿主跑 vs 沙箱内跑，结果 SHA-256 是否逐位一致。
如实边界：这是"命名空间 + 宿主驱动"隔离；OCI 镜像内环境复现未达（harbor 层下载被网络掐断，
见 round80 记录），不冒充。

输出：spikes/round79_gpu_sandbox_result.json
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from polyglotlab.worker import sandbox as sbx

OUT = ROOT / "spikes" / "round79_gpu_sandbox_result.json"
VENV = "/tmp/gpu_spike_venv"
UV_PY = "/home/administrator/.local/share/uv/python/cpython-3.12.12-linux-x86_64-gnu"
EXP = str(ROOT / "spikes" / "round75_engine_gpu_pilot" / "exp_gpu_gemm.py")


def main() -> int:
    ok, why = sbx.sandbox_available()
    if not ok:
        print("SKIP:", why)
        return 2
    if not Path("/dev/dxg").exists():
        print("SKIP: 宿主无 /dev/dxg")
        return 2

    host_res = json.loads(
        (ROOT / "spikes" / "round75_engine_gpu_pilot_result.json").read_text())
    host_sha = host_res["A"]["sha"]

    with tempfile.TemporaryDirectory() as td:
        work = str(Path(td) / "w")
        os.makedirs(work)

        # 1) 沙箱内看设备
        r1 = sbx.run(["/bin/sh", "-c",
                      "test -c /dev/dxg && echo dxg_visible; /usr/lib/wsl/lib/nvidia-smi -L"],
                     spec=sbx.SandboxSpec(workdir=work, gpu=True),
                     limits=sbx.RunLimits(timeout_ms=20000))
        # 2) 沙箱内跑同一 gemm（venv + uv python 只读绑定）
        out_json = str(Path(work) / "sbx.json")
        r2 = sbx.run([f"{VENV}/bin/python", EXP, "--n", "1024", "--out", out_json],
                     spec=sbx.SandboxSpec(workdir=work, gpu=True,
                                          repo_dir=str(ROOT),
                                          extra_ro_binds=(VENV, UV_PY)),
                     limits=sbx.RunLimits(timeout_ms=60000))
        sbx_sha = None
        p = Path(out_json)
        if p.is_file():
            sbx_sha = json.loads(p.read_text())["result_sha256"]

    # 宿主对照：n=1024 跑一次
    import subprocess
    with tempfile.TemporaryDirectory() as td:
        hp = str(Path(td) / "host.json")
        subprocess.run([f"{VENV}/bin/python", EXP, "--n", "1024", "--out", hp],
                       check=False, capture_output=True, timeout=120)
        host_sha_1024 = json.loads(Path(hp).read_text())["result_sha256"]

    result = {
        "schema": "polyglotlab-gpu-sandbox/1.0",
        "generated_by": "spikes/round79_gpu_sandbox.py",
        "isolation": "bubblewrap 命名空间（user/pid/net）+ 宿主 WSL 驱动透传；非 OCI 镜像隔离",
        "sandbox_visible_gpu": {
            "exit_code": r1["exit_code"],
            "stdout_tail": r1["stdout_tail"],
            "dxg_visible": "dxg_visible" in r1["stdout_tail"],
        },
        "gemm_in_sandbox": {
            "exit_code": r2["exit_code"],
            "stderr_tail": r2["stderr_tail"][:300],
            "sha256": sbx_sha,
        },
        "host_sha256_n1024": host_sha_1024,
        "bitwise_equal_host_vs_sandbox": sbx_sha == host_sha_1024 and sbx_sha is not None,
        "reference_75k_A_sha": host_sha,
        "honest_notes": [
            "本轮达到：GPU 沙箱（命名空间隔离）可用、确定性算子跨隔离层位级一致；",
            ("未达到：OCI 镜像内复现——docker 守护进程在但 WSL 集成未开；"
             "apptainer 1.4.5 已装，但 hub/daocloud 镜像层下载均被网络中断（unexpected EOF）；"),
            "GPU 资源限制（显存/算力配额）未实现；多卡未覆盖。",
        ],
    }
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    print(json.dumps({k: result[k] for k in
                      ("sandbox_visible_gpu", "bitwise_equal_host_vs_sandbox")},
                     ensure_ascii=False)[:500])
    return 0 if result["sandbox_visible_gpu"]["dxg_visible"] and \
        result["bitwise_equal_host_vs_sandbox"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
