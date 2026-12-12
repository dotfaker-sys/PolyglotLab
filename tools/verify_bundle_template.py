#!/usr/bin/env python3
"""跨机器重放包的独立验签：SHA256SUMS 逐行 + Ed25519（若可用）。

第 43 轮：此前重放包不含 SHA256SUMS / .sig / 公钥，接收方拿到包根本跑不了
验签，本机的「验签 PASS」只是自证。此脚本随包交付，不依赖工程内
supply_chain/ 目录，只依赖包内伴随文件与目标机重建出来的制品。

SHA256SUMS 里的相对路径以「工程根目录的父目录」为基准（与
tools/verify_release.py 的 WORKSPACE 口径一致）。
"""
import base64
import binascii
import hashlib
import json
import os
from pathlib import Path

PACK = Path(os.environ.get("PL_PACK", Path(__file__).resolve().parent))
ROOT = Path(os.environ.get("PL_ROOT", Path.cwd()))
BASE = ROOT.parent


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    sums = PACK / "SHA256SUMS"
    out = {"status": "FAIL", "checked": 0, "problems": [],
           "signature_status": "NOT_CHECKED",
           "trust_level": "DEMO_SELF_SIGNED",
           "note": "签名有效只证明清单由本地演示私钥签发；不构成发布信任链"}
    if not sums.is_file():
        out["problems"].append("SHA256SUMS_MISSING_IN_BUNDLE")
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 1
    raw = sums.read_bytes()
    for line in raw.decode("utf-8").splitlines():
        if "  " not in line:
            continue
        hexv, rel = line.split("  ", 1)
        target = BASE / rel
        out["checked"] += 1
        if not target.is_file():
            out["problems"].append("MISSING " + rel)
        elif sha(target) != hexv.lower():
            out["problems"].append("HASH_MISMATCH " + rel)
    sig, pub = PACK / "SHA256SUMS.sig", PACK / "signing_public_key.pem"
    if sig.is_file() and pub.is_file():
        try:
            from cryptography.exceptions import InvalidSignature
            from cryptography.hazmat.primitives import serialization
            from cryptography.hazmat.primitives.asymmetric.ed25519 import (
                Ed25519PublicKey,
            )
        except ImportError:
            # 目标机未装 cryptography 时明确标注跳过，不冒充验签通过
            out["signature_status"] = "SKIPPED_NO_CRYPTOGRAPHY"
        else:
            try:
                key = serialization.load_pem_public_key(pub.read_bytes())
                if isinstance(key, Ed25519PublicKey):
                    key.verify(base64.b64decode(sig.read_text().strip()), raw)
                    out["signature_status"] = "VALID_DEMO_SELF_SIGNED"
                else:
                    out["signature_status"] = "INVALID_KEY_TYPE"
            except (InvalidSignature, ValueError, TypeError, OSError,
                    binascii.Error):
                out["signature_status"] = "INVALID"
    else:
        out["signature_status"] = "COMPANION_MISSING"
    if out["signature_status"] == "INVALID":
        out["problems"].append("SIGNATURE_INVALID")
    out["status"] = "PASS" if not out["problems"] else "FAIL"
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
