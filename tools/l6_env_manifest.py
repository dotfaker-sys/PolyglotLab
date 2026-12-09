"""第 35 轮：44.4「性能声明模板」字段清单采集器。

**本脚本不产出任何性能结论**。它只把 44.4 要求的字段逐项标成
AVAILABLE / UNAVAILABLE / NOT_CONDUCTED，并给出取值与来源：

- 本机可读且稳定的硬件 / 软件字段 → AVAILABLE + source
- 本机读不到（DMI 主板、NUMA 硬件计数器）→ UNAVAILABLE + reason，**不伪造**
- 需要受控重复实验才有意义的字段（预热策略、重复次数、统计量、
  失败样本处理、对照基线）→ NOT_CONDUCTED，**不填占位数字**

输出必须是确定性的（两次运行字节一致），因为它会进入发布制品：
只采稳定白名单字段，不写时间戳、主机名、绝对路径、可用内存等易变量。
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import resource
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "supply_chain" / "l6_environment_manifest.json"

# 固定白名单：避免把整个 site-packages 版本表扫进来（既不确定也无意义）
SOFTWARE = ("z3-solver", "ortools", "clingo", "duckdb", "pyarrow",
            "pytest", "hypothesis", "lark", "networkx", "cryptography")

RLIMITS = ("RLIMIT_CPU", "RLIMIT_AS", "RLIMIT_NPROC", "RLIMIT_NOFILE")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_text(path: str) -> str | None:
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        return None


def _avail(value, source: str, note: str = "") -> dict:
    d = {"status": "AVAILABLE", "value": value, "source": source}
    if note:
        d["note"] = note
    return d


def _unavail(reason: str) -> dict:
    return {"status": "UNAVAILABLE", "value": None, "reason": reason}


def _not_conducted(reason: str) -> dict:
    return {"status": "NOT_CONDUCTED", "value": None, "reason": reason}


def cpu_model() -> dict:
    raw = _read_text("/proc/cpuinfo")
    if raw:
        for line in raw.splitlines():
            if line.lower().startswith("model name"):
                return _avail(line.split(":", 1)[1].strip(), "/proc/cpuinfo:model name")
    return _unavail("/proc/cpuinfo 不可读或无 model name 字段")


def cpu_topology() -> dict:
    nodes = Path("/sys/devices/system/node")
    node_ids = sorted(p.name for p in nodes.glob("node[0-9]*")) if nodes.is_dir() else []
    value = {
        "logical_cpus": os.cpu_count(),
        "affinity_cpus": len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None,
        "numa_node_ids": node_ids,
        "machine": platform.machine(),
    }
    return _avail(value, "os.cpu_count / sched_getaffinity / sysfs node / platform.machine",
                  "只采拓扑计数，不采随负载变化的频率与利用率")


def motherboard() -> dict:
    name = _read_text("/sys/class/dmi/id/board_name")
    vendor = _read_text("/sys/class/dmi/id/board_vendor")
    if name or vendor:
        return _avail({"board_name": name, "board_vendor": vendor},
                      "/sys/class/dmi/id/board_*")
    return _unavail("DMI board_* 不可读（容器/沙盒无权限）；44.4 要求主板型号，"
                    "硬件计数器不可用时不得伪造")


def memory() -> dict:
    raw = _read_text("/proc/meminfo")
    if raw:
        for line in raw.splitlines():
            if line.startswith("MemTotal:"):
                return _avail({"mem_total_kib": int(line.split()[1])},
                              "/proc/meminfo:MemTotal",
                              "只取总量；可用内存易变，不写入确定性清单")
    return _unavail("/proc/meminfo 不可读")


def numa() -> dict:
    nodes = Path("/sys/devices/system/node")
    ids = sorted(p.name for p in nodes.glob("node[0-9]*")) if nodes.is_dir() else []
    if ids:
        d = _avail({"node_count": len(ids), "node_ids": ids},
                   "/sys/devices/system/node",
                   "仅节点枚举；跨节点内存访问需硬件计数器，未采集")
        d["numa_remote_access"] = _unavail(
            "44.3：硬件计数器不可用时不得伪造 NUMA Remote Access")
        return d
    return _unavail("/sys/devices/system/node 不可读；NUMA 拓扑无法确认，不伪造")


def os_kernel() -> dict:
    return _avail({"system": platform.system(), "release": platform.release(),
                   "platform": platform.platform(), "libc": platform.libc_ver()},
                  "platform.system/release/platform/libc_ver")


def software_versions() -> dict:
    out = {}
    for pkg in SOFTWARE:
        try:
            out[pkg] = version(pkg)
        except PackageNotFoundError:
            out[pkg] = "NOT_INSTALLED"
    out["python"] = sys.version.split()[0]
    return _avail(out, "importlib.metadata.version（固定白名单）+ sys.version",
                  "完整锁定版本以 sbom.json / wheel_hashes.json 为准")


def dataset_input_hashes() -> dict:
    ex = ROOT / "examples"
    files = {p.name: _sha(p) for p in sorted(ex.glob("*.json"))} if ex.is_dir() else {}
    if not files:
        return _unavail("examples/ 下无 .json 输入")
    return _avail({"count": len(files), "sha256": files},
                  "examples/*.json 文件级 SHA-256",
                  "44.4 要求的输入哈希；数据集划分见 45.1 Dataset Manifest")


def thread_count() -> dict:
    return _avail({"os_cpu_count": os.cpu_count(),
                   "affinity_cpus": len(os.sched_getaffinity(0))
                                   if hasattr(os, "sched_getaffinity") else None},
                  "os.cpu_count / sched_getaffinity",
                  "实际线程数须在受控实验运行时单独记录；OMP/MKL 等环境变量"
                  "由 environment_fingerprint() 动态采集，不写入确定性清单")


def resource_limits() -> dict:
    limits = {}
    for name in RLIMITS:
        const = getattr(resource, name, None)
        if const is None:
            continue
        soft, hard = resource.getrlimit(const)
        limits[name] = {"soft": soft, "hard": hard,
                        "unlimited": -1 if hard == resource.RLIM_INFINITY else False}
    return _avail(limits, "resource.getrlimit（固定四项）",
                  "cgroup 配额未解析；沙盒内不代表生产资源约束") if limits else \
        _unavail("resource.getrlimit 不可用")


def build() -> dict:
    fields = {
        "cpu_model": cpu_model(),
        "cpu_topology": cpu_topology(),
        "motherboard": motherboard(),
        "memory": memory(),
        "numa_topology": numa(),
        "os_kernel": os_kernel(),
        "software_versions": software_versions(),
        "dataset_input_hashes": dataset_input_hashes(),
        "thread_count": thread_count(),
        "resource_limits": resource_limits(),
        # 44.4 余下五项：没有受控重复实验就有意义地留空，而不是填 0 或占位
        "warmup_policy": _not_conducted("44.4：未开展受控重复实验，不填预热策略"),
        "repetitions": _not_conducted("44.4：未开展受控重复实验，不填重复次数"),
        "statistics": _not_conducted("44.4：无重复样本，不产出均值/分位数/置信区间"),
        "failure_sample_handling": _not_conducted(
            "44.4：无实验样本，不声明失败/超时样本处理方式"),
        "control_baseline": _not_conducted("44.4：未建立对照基线，不发布相对加速比"),
    }
    return {
        "schema": "polyglotlab-l6-env-manifest/1.0",
        "spec": "白皮书 v1.7 44.4 性能声明模板字段清单",
        "generated_by": "tools/l6_env_manifest.py",
        "performance_conclusion": "NONE",
        "gate": "L6_NOT_CLAIMED",
        "honest_statement": (
            "本文件只核实『公开性能声明需要哪些字段、本机哪些可采』。"
            "缺少预热策略、重复次数、统计量、失败样本处理与对照基线，"
            "按 44.4 任何数字只能作为内部观察，不能作为正式性能结论；"
            "本版不发布任何 L6 性能结论。"),
        "field_count": len(fields),
        "status_counts": {
            s: sum(1 for v in fields.values() if v["status"] == s)
            for s in ("AVAILABLE", "UNAVAILABLE", "NOT_CONDUCTED")},
        "fields": fields,
    }


def main() -> int:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(build(), ensure_ascii=False, indent=2,
                              sort_keys=True) + "\n", encoding="utf-8")
    d = build()
    print(json.dumps({"status": "OK", "out": str(OUT.relative_to(ROOT)),
                      "fields": d["field_count"],
                      "status_counts": d["status_counts"],
                      "performance_conclusion": d["performance_conclusion"]},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
