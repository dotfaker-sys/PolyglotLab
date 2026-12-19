"""第 61 轮：沙箱执行器（复现线的执行边界）。

复现外部论文仓库 = 执行陌生代码，安全是生命线。本模块用 bubblewrap 提供
进程/网络/文件系统隔离，纪律：

- **默认无网络执行**（--unshare-all，仅 lo）；安装依赖阶段须显式
  `network=True`（独立 netns 内共享宿主网络，仍不绑定宿主 HOME/密钥）。
- **bwrap 不可用 → 拒绝执行**（SANDBOX_UNAVAILABLE），绝不降级为无隔离执行。
- 宿主只读绑定（/usr /bin /lib /lib64 /sbin /etc）；/home 以 tmpfs 遮蔽；
  被测仓库目录只读绑定；工作目录 rw。
- RLIMIT（地址空间/文件大小/进程数/CPU）+ 外层超时 + 进程组收割。
- 输出只回传哈希与截尾；时间等易变量不进结论。

残余风险（如实）：bwrap 依赖内核 userns/seccomp 边界与 WSL 内核质量；
阶段 1（共享网络安装）仍存在外联面；/etc 为只读宿主绑定（配置可见性）；
RLIMIT_NPROC 按 UID 全系统计数，故上限取"当前 UID 进程数 + 余量"。
"""
from __future__ import annotations

import hashlib
import os

try:
    import resource  # POSIX-only；Windows 上不存在（第 84 轮跨平台适配）
except ImportError:  # pragma: no cover - Windows
    resource = None  # type: ignore[assignment]

import shutil
import signal
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_RO_BINDS = ("/usr", "/bin", "/lib", "/lib64", "/sbin", "/etc")
_TAIL_CHARS = 4000
BWRAP = "bwrap"


@dataclass(frozen=True)
class RunLimits:
    timeout_ms: int = 60000
    memory_mb: int = 2048
    fsize_mb: int = 256
    nproc_slack: int = 128
    cpu_seconds: int = 0  # 0 = 与 timeout 对齐


@dataclass(frozen=True)
class SandboxSpec:
    workdir: str
    repo_dir: str | None = None
    network: bool = False
    gpu: bool = False
    gpu_devices: tuple[int, ...] = ()
    env: dict[str, str] = field(default_factory=dict)
    chdir: str | None = None
    extra_ro_binds: tuple[str, ...] = ()


def sandbox_available() -> tuple[bool, str]:
    exe = shutil.which(BWRAP)
    if not exe:
        return False, "bubblewrap 未安装：拒绝在无隔离环境下执行陌生代码"
    return True, exe


def _uid_process_count() -> int:
    """当前 UID 的**线程数**（RLIMIT_NPROC 按 task 计数，不只进程）。

    第 78 轮修复：旧实现只数进程（psutil.process_iter），全量测试下线程数（OpenBLAS/
    ortools 线程）会超过 prlimit --nproc 上限 → bwrap clone 失败
    "Creating new namespace failed: Resource temporarily unavailable"。
    第 79 轮加固：直接读 /proc（零依赖）——在未装 psutil 的解释器里旧实现返回 0，
    会退回 128 的硬上限，同样触发 EAGAIN。psutil 仅在无 /proc 平台兜底。
    """
    uid = os.getuid()
    total = 0
    try:
        for st in Path("/proc").iterdir():
            if not st.name.isdigit():
                continue
            try:
                txt = (st / "status").read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            real_uid = None
            threads = 1
            for line in txt.splitlines():
                if line.startswith("Uid:"):
                    real_uid = int(line.split()[1])
                elif line.startswith("Threads:"):
                    threads = int(line.split()[1])
                if real_uid is not None and threads != 1:
                    break
            if real_uid == uid:
                total += max(threads, 1)
        if total > 0:
            return total
    except OSError:
        pass
    try:
        import psutil
    except ImportError:
        return 0
    n = 0
    for p in psutil.process_iter(["uids"]):
        info = p.info.get("uids")
        if info is not None and getattr(info, "real", None) == uid:
            try:
                n += p.num_threads()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                n += 1
    return n


def build_bwrap_argv(spec: SandboxSpec) -> list[str]:
    argv = [BWRAP, "--unshare-all", "--die-with-parent", "--new-session"]
    for d in _RO_BINDS:
        if os.path.isdir(d) or os.path.islink(d):
            argv += ["--ro-bind", d, d]
    argv += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--tmpfs", "/home"]
    if spec.gpu:
        # 第 79 轮：GPU 透传（命名空间隔离 + 宿主驱动；不是 OCI 镜像隔离）。
        # WSL2 经 /dev/dxg 暴露显卡；实测只透 dxg 时 cuInit 报
        # "OS call failed or operation not supported"，需整棵 /dev 透传。
        # 代价：GPU 模式下 /dev 隔离弱于默认模式——如实记录，不改默认路径。
        if not os.path.exists("/dev/dxg"):
            raise ValueError("宿主无 /dev/dxg：拒绝声明 GPU 沙箱可用（本机 GPU 透传不可用）")
        argv += ["--dev-bind", "/dev", "/dev", "--ro-bind", "/sys", "/sys"]
    for extra in spec.extra_ro_binds:
        if os.path.exists(extra):
            argv += ["--ro-bind", extra, extra]
    argv += ["--bind", spec.workdir, spec.workdir]
    argv += ["--chdir", os.path.join(spec.workdir, spec.chdir) if spec.chdir else spec.workdir]
    if spec.repo_dir:
        argv += ["--ro-bind", spec.repo_dir, spec.repo_dir]
    if spec.network:
        argv += ["--share-net"]
    env = {"HOME": spec.workdir, "TMPDIR": "/tmp", "PATH": "/usr/local/bin:/usr/bin:/bin",
           "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1"}
    if spec.gpu and spec.gpu_devices:
        # 第 82 轮：设备选择（显存/算力配额在当前 NVIDIA 运行时不可用，如实边界）
        env["CUDA_VISIBLE_DEVICES"] = ",".join(str(d) for d in spec.gpu_devices)
    env.update(spec.env)
    for k, v in sorted(env.items()):
        argv += ["--setenv", k, v]
    return argv


def run(command: list[str], *, spec: SandboxSpec, limits: RunLimits | None = None) -> dict[str, Any]:
    """在 sandbox 中执行命令；返回结构化结果（绝不降级无隔离执行）。"""
    ok, why = sandbox_available()
    if not ok:
        return {"status": "SANDBOX_UNAVAILABLE", "reason": why,
                "command": command, "note": "诚实拒绝：无隔离不执行陌生代码"}
    lim = limits or RunLimits()
    os.makedirs(spec.workdir, exist_ok=True)
    argv = build_bwrap_argv(spec) + ["--", *command]

    nproc_limit = _uid_process_count() + max(32, lim.nproc_slack)
    cpu_s = lim.cpu_seconds or max(1, lim.timeout_ms // 1000 + 1)

    # 优先用 util-linux prlimit 注入 rlimit（无 preexec_fn 的线程安全问题）；
    # prlimit 缺失才回退 preexec_fn，且回退点已登记审计豁免。
    # 第 79 轮：GPU 模式跳过 RLIMIT_AS——WSL 的 libcuda 会预留巨大虚拟地址空间
    # （实测 8GB 仍报 cudaErrorMemoryAllocation，32GB 可），地址空间配额对 GPU 实验
    # 本就不成立；此代价写入结果 sandbox.limits（as_limited=False），不静默。
    as_limited = not spec.gpu
    prlimit = shutil.which("prlimit")
    preexec: Any = None
    if prlimit:
        argv = [prlimit,
                f"--fsize={lim.fsize_mb * 1024 * 1024}",
                "--core=0",
                f"--nproc={nproc_limit}",
                f"--cpu={cpu_s}",
                "--", *argv]
        if as_limited:
            argv = [prlimit, f"--as={lim.memory_mb * 1024 * 1024}", "--", *argv]
    else:
        def preexec() -> None:  # pragma: no cover - 仅在无 prlimit 的环境
            # Windows 上 resource 为 None（无 POSIX rlimit）：跳过限额，沙箱本身不可用，
            # 由 sandbox_available() 在入口处拒绝执行（本函数仅 POSIX 回退路径会到达）。
            if resource is None:
                return
            if as_limited:
                resource.setrlimit(resource.RLIMIT_AS, (lim.memory_mb * 1024 * 1024,) * 2)
            resource.setrlimit(resource.RLIMIT_FSIZE, (lim.fsize_mb * 1024 * 1024,) * 2)
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
            try:
                resource.setrlimit(resource.RLIMIT_NPROC, (nproc_limit, nproc_limit))
            except (ValueError, OSError):
                pass
            resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s))

    t0 = time.perf_counter()
    proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            stdin=subprocess.DEVNULL, start_new_session=True,
                            preexec_fn=preexec)  # noqa: PLW1509 - 仅 prlimit 缺失时回退；本路径无线程
    try:
        out_b, err_b = proc.communicate(timeout=lim.timeout_ms / 1000.0)
        status = "COMPLETED"
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except ProcessLookupError:
            pass
        out_b, err_b = proc.communicate()
        status = "TIMEOUT"
    wall_ms = round((time.perf_counter() - t0) * 1000.0, 1)

    def _tail(b: bytes) -> str:
        return b.decode("utf-8", "replace")[-_TAIL_CHARS:]

    return {
        "status": status,
        "exit_code": proc.returncode,
        "wall_ms": wall_ms,
        "stdout_sha256": hashlib.sha256(out_b).hexdigest(),
        "stdout_bytes": len(out_b),
        "stdout_tail": _tail(out_b),
        "stderr_sha256": hashlib.sha256(err_b).hexdigest(),
        "stderr_bytes": len(err_b),
        "stderr_tail": _tail(err_b),
        "sandbox": {
            "backend": "bubblewrap",
            "network": spec.network,
            "repo_readonly": bool(spec.repo_dir),
            "limits": {"timeout_ms": lim.timeout_ms, "memory_mb": lim.memory_mb,
                       "fsize_mb": lim.fsize_mb, "cpu_seconds": cpu_s,
                       "nproc_limit": nproc_limit,
                       "as_limited": as_limited,
                       "gpu": spec.gpu},
            "argv_sha256": hashlib.sha256(
                "\0".join(argv).encode("utf-8", "replace")).hexdigest(),
        },
        "note": ("阶段纪律：执行阶段默认无网络；TIMEOUT 只说明超预算，不推断被测"
                 "代码的正确性；输出仅回传哈希与截尾"),
    }
