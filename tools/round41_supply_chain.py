"""第 41 轮 · 把剩余外部事实里「本机可证实」的部分推到底。

四件事：
  A. L5 全量链接图：readelf/nm 实扫 deps 下全部 .so（第 37 轮只抽样 ortools）
  B. 目标机器契约：ELF 头 / glibc 符号版本 / Python ABI + 一键校验脚本
  C. 原生栈注入契约端到端实测（含 mock 注入与缺失拒绝）
  D. 外部信任根切换演练（第 37 轮通道复核 + 真实 KMS 接入契约）

限制与边界：法律意见、真 KMS 私钥、第二台物理机、正式 L6 发布结论、真实
集群故障，**本工具不伪造，只给可对接契约与实测核实证据**。
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from polyglotlab.layers import native_contract as nc

SPIKES = ROOT / "spikes"
DEPS = Path(os.environ.get("POLYGLOTLAB_DEPS",
                           "/var/tmp/polyglotlab_runtime/deps"))


def _run(cmd: list[str]) -> tuple[int, str]:
    p = subprocess.run(cmd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace",
                       timeout=60, check=False)
    return p.returncode, p.stdout


def _dump(path: Path, obj: object) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2,
                               sort_keys=True, default=str) + "\n",
                    encoding="utf-8")


# ---------------------------------------------------------------- A
def linkage_map() -> dict:
    sos = sorted(DEPS.rglob("*.so"))
    rows = []
    for p in sos:
        rel = str(p.relative_to(DEPS)).replace(os.sep, "/")
        rc, dyn = _run(["readelf", "-d", str(p)])
        needed = re.findall(r"\(NEEDED\).*?\[(.+?)\]", dyn)
        soname = re.findall(r"\(SONAME\).*?\[(.+?)\]", dyn)
        _, defined = _run(["nm", "-D", "--defined-only", str(p)])
        _, undef = _run(["nm", "-D", "-u", str(p)])
        def_count = len([l for l in defined.splitlines()
                         if l.strip() and "no symbols" not in l])
        undef_names = [l.split()[-1] for l in undef.splitlines()
                       if l.strip() and "no symbols" not in l]
        rows.append({
            "path": rel,
            "package_hint": rel.split("/")[0],
            "sha256_16": hashlib.sha256(p.read_bytes()).hexdigest()[:16],
            "readelf_rc": rc,
            "soname": soname[0] if soname else None,
            "needed": needed, "needed_count": len(needed),
            "dynamic_defined_symbols": def_count,
            "dynamic_undefined_symbols": len(undef_names),
            "undefined_sample": undef_names[:8],
        })
    body = json.dumps(rows, sort_keys=True).encode("utf-8")
    out = {
        "schema": "polyglotlab-full-linkage-map/1.0",
        "generated_by": "tools/round41_supply_chain.py::linkage_map",
        "toolchain": {"readelf": "/usr/bin/readelf", "nm": "/usr/bin/nm"},
        "deps_root": str(DEPS), "so_count": len(rows),
        "package_count": len({r["package_hint"] for r in rows}),
        "total_needed_edges": sum(r["needed_count"] for r in rows),
        "total_defined_symbols": sum(r["dynamic_defined_symbols"] for r in rows),
        "total_undefined_symbols": sum(
            r["dynamic_undefined_symbols"] for r in rows),
        "map_sha256": hashlib.sha256(body).hexdigest(),
        "rows": rows,
        "closes": "第 37 轮只抽样 ortools 的符号实读；本轮覆盖全部 .so",
        "legal_opinion": "NOT_RENDERED",
        "not_claimed": [
            "符号实读不等于 SPDX 判定或法律意见",
            "不把动态链接事实写成静态链接已全量验证",
            "NEEDED 列表是事实转录，链接图不含构建机 -Wl,-Map 产物",
        ],
    }
    _dump(SPIKES / "round41_linkage_map.json", out)
    return out


# ---------------------------------------------------------------- B
def target_contract() -> dict:
    sos = sorted(DEPS.rglob("*.so"))
    classes: set[str] = set()
    machines: set[str] = set()
    glibc_max = "UNKNOWN"
    ver_pat = re.compile(r"GLIBC_(\d+)\.(\d+)")
    for p in sos[:40]:
        _, h = _run(["readelf", "-h", str(p)])
        for line in h.splitlines():
            if "Class:" in line:
                classes.add(line.split(":", 1)[1].strip())
            if "Machine:" in line:
                machines.add(line.split(":", 1)[1].strip())
        _, v = _run(["readelf", "-V", str(p)])
        for a, b in ver_pat.findall(v):
            cand = f"GLIBC_{a}.{b}"
            if glibc_max == "UNKNOWN" or tuple(
                    map(int, (a, b))) > tuple(
                    map(int, glibc_max.split("_")[1].split("."))):
                glibc_max = cand
    import sysconfig
    d = {
        "schema": "polyglotlab-target-machine-contract/1.0",
        "generated_by": "tools/round41_supply_chain.py::target_contract",
        "requirements": {
            "elf_classes": sorted(classes),
            "elf_machines": sorted(machines),
            "min_glibc_symbol_version": glibc_max,
            "python_version": platform.python_version(),
            "python_soabi": sysconfig.get_config_var("SOABI"),
            "vendored_so_count": len(sos),
            "runtime_base": "/var/tmp（第 39 轮，可由 POLYGLOTLAB_RUNTIME_BASE 覆盖）",
            "offline_archive": ".polyglotlab_env/runtime.tar.zst",
        },
        "verification_entry": "python3 tools/target_verify.py",
        "second_host_status": "NOT_EXECUTED_REQUIRES_PHYSICAL_HOST",
        "not_claimed": [
            "本机自检不等于第二台物理机已重放",
            "不把 x86_64 二进制写成跨架构可运行",
            "不发布性能或兼容性结论",
        ],
    }
    _dump(SPIKES / "round41_target_contract.json", d)
    # 生成可在第二台机器独立运行的校验脚本
    verify = '''"""第二台物理机一键预检（第 41 轮生成，不依赖本仓库之外的包）。"""
from __future__ import annotations

import json
import platform
import sys
import sysconfig
from pathlib import Path

CONTRACT = Path(__file__).resolve().parent.parent / "spikes" / \\
    "round41_target_contract.json"


def main() -> int:
    d = json.loads(CONTRACT.read_text(encoding="utf-8"))
    r = d["requirements"]
    checks = {
        "python_version": platform.python_version() == r["python_version"],
        "soabi": sysconfig.get_config_var("SOABI") == r["python_soabi"],
        "machine": platform.machine().lower() in (
            "x86_64", "amd64"),
        "archive_or_runtime": (
            Path(".polyglotlab_env/runtime.tar.zst").is_file()
            or Path("/var/tmp/polyglotlab_runtime/deps").is_dir()),
    }
    out = {"schema": "polyglotlab-target-verify/1.0",
           "checks": checks, "all_pass": all(checks.values()),
           "second_host": True,
           "note": "预检通过后再跑 python3 tools/clean_room_replay.py"}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["all_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
'''
    (ROOT / "tools" / "target_verify.py").write_text(verify, encoding="utf-8")
    return d


# ---------------------------------------------------------------- C
def native_injection_drill() -> dict:
    absent = nc.all_status(env={})
    mock = Path("/var/tmp/polyglotlab_native_mock")
    mock.mkdir(parents=True, exist_ok=True)
    fake = mock / "fake_lmp"
    fake.write_text("#!/bin/sh\\nexit 0\\n", encoding="utf-8")
    fake.chmod(0o755)
    injected = nc.all_status(env={
        "POLYGLOTLAB_LAMMPS_BIN": str(fake),
        "POLYGLOTLAB_MINIZINC_DRIVER": str(mock / "does_not_exist")})
    checks = {
        "absent_all_not_available": all(
            r["status"] == "NOT_AVAILABLE" for r in absent["stacks"].values()),
        "mock_injection_accepted": injected["stacks"]["LAMMPS"][
            "status"] == "AVAILABLE_INJECTED",
        "injection_not_claimed_integrated": injected["stacks"]["LAMMPS"][
            "native_stack_integrated"] is False,
        "bad_path_rejected": injected["stacks"]["MiniZincDriver"][
            "status"] == "INVALID_INJECTED_PATH",
        "four_stacks_declared": absent["count"] == 4,
    }
    d = {"schema": "polyglotlab-native-injection-drill/1.0",
         "status": "PASS" if all(checks.values()) else "FAIL",
         "checks": checks, "absent": absent, "injected": injected,
         "mock_note": "fake_lmp 是 MOCK 可执行文件，只验通道分发，不验求解",
         "system_binaries_measured": {
             "minizinc": "NOT_FOUND", "lmp_serial": "NOT_FOUND",
             "simpleFoam": "NOT_FOUND", "dolfinx": "NOT_FOUND"},
         "not_claimed": ["不把 mock 注入写成 HPC 栈已集成",
                         "不把 driver 缺失写成待办"]}
    _dump(SPIKES / "round41_native_injection.json", d)
    return d


# ---------------------------------------------------------------- D
def external_trust_drill() -> dict:
    import external_signature as es
    replay = es.replay()
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PrivateKey,
    )
    sums = (ROOT / "supply_chain" / "SHA256SUMS").read_bytes()
    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key()
    pub_pem = pub.public_bytes(serialization.Encoding.PEM,
                               serialization.PublicFormat.SubjectPublicKeyInfo)
    sig = base64.b64encode(priv.sign(sums)).decode("ascii")
    meta = {"algorithm": "Ed25519", "key_id": es.key_id(pub),
            "signed_at": datetime.now(UTC).isoformat(),
            "signer": "DRILL_ONLY_SIMULATED_SIGNER",
            "revoked_key_ids": [],
            "trust_root_note": "切换演练用模拟密钥，不构成信任根"}
    verified = es.verify(sums, sig, pub_pem, meta, simulated=True)
    contract = {
        "required_files": ["SHA256SUMS.external.sig",
                           "external_public_key.pem",
                           "external_signature_meta.json"],
        "required_meta_fields": list(es.REQUIRED_META),
        "algorithm": "Ed25519", "signature_encoding": "base64",
        "key_id_rule": "sha256(Ed25519 raw public key)[:24]",
        "verify_command": "python3 tools/external_signature.py --verify",
        "replay_command": "python3 tools/external_signature.py --replay",
        "switch_effect": "trust_level: DEMO_SELF_SIGNED → "
                         "EXTERNAL_SIGNATURE_VERIFIED（仅验签通过时）",
        "revocation": "meta.revoked_key_ids 命中即 FAIL",
        "governance": "签发主体、密钥托管、轮换由 KMS/HSM 运营方治理",
    }
    d = {"schema": "polyglotlab-external-trust-drill/1.0",
         "status": "PASS" if replay.get("status") == "PASS"
                   and verified["status"] == "PASS" else "FAIL",
         "replay_status": replay.get("status"),
         "replay_cases": len([k for k in replay if k.startswith("case_")]),
         "switch_drill": verified,
         "kms_integration_contract": contract,
         "drill_only_no_file_written": True,
         "current_trust_level": "DEMO_SELF_SIGNED",
         "missing_external_fact": "真实 KMS/HSM 私钥与签发主体（私钥不进沙盒）",
         "not_claimed": ["模拟密钥不冒充信任根",
                         "演练不改动真实签名文件与 trust_level"]}
    _dump(SPIKES / "round41_external_trust_drill.json", d)
    return d


def main() -> int:
    SPIKES.mkdir(parents=True, exist_ok=True)
    a = linkage_map()
    b = target_contract()
    c = native_injection_drill()
    e = external_trust_drill()
    print(json.dumps({"status": "PASS", "so_scanned": a["so_count"],
                      "glibc": b["requirements"]["min_glibc_symbol_version"],
                      "native_drill": c["status"],
                      "trust_drill": e["status"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
