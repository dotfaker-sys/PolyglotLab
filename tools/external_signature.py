"""第 37 轮：外部发布签名接收 / 验证器（评审意见「完成剩余边界项」）。

密码学事实先写死：**自签不能自证信任根**，所以本工具不试图把 DEMO 变成 PASS。
它解决的是此前一直挂着的另一半——「你签我验」在接收侧仍是零代码、零实测。
现在做到：三个文件丢进 supply_chain/ 即可切换外部信任根，且整条链路
（含 6 类失败路径）用**模拟外部密钥对**端到端跑通。

模拟密钥明确标 SIMULATED_EXTERNAL_ROOT_NOT_A_TRUST_ROOT，绝不冒充真实信任根。
"""
from __future__ import annotations

import base64
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

ROOT = Path(__file__).resolve().parent.parent
SC = ROOT / "supply_chain"
SIG = SC / "SHA256SUMS.external.sig"
PUB = SC / "external_public_key.pem"
META = SC / "external_signature_meta.json"
OUT = ROOT / "spikes" / "round37" / "external_signature_replay.json"

REQUIRED_META = ("algorithm", "key_id", "signed_at", "signer",
                 "revoked_key_ids", "trust_root_note")


def key_id(pub: Ed25519PublicKey) -> str:
    raw = pub.public_bytes(serialization.Encoding.Raw,
                           serialization.PublicFormat.Raw)
    return "sha256:" + hashlib.sha256(raw).hexdigest()[:24]


def verify(sums: bytes, sig_b64: str, pub_pem: bytes,
           meta: dict, *, simulated: bool = False) -> dict:
    """返回结构化结果；任何异常都变成明确 FAIL，不崩溃、不静默。"""
    try:
        if not all(k in meta for k in REQUIRED_META):
            return {"status": "FAIL", "reason": "META_MISSING_REQUIRED_FIELDS",
                    "missing": [k for k in REQUIRED_META if k not in meta]}
        if meta["algorithm"] != "Ed25519":
            return {"status": "FAIL", "reason": "UNSUPPORTED_ALGORITHM"}
        if not meta["signer"] or not meta["trust_root_note"]:
            return {"status": "FAIL", "reason": "EMPTY_SIGNER_OR_TRUST_ROOT_NOTE"}
        try:
            datetime.fromisoformat(str(meta["signed_at"]))
        except (ValueError, AttributeError):
            return {"status": "FAIL", "reason": "INVALID_SIGNED_AT"}
        try:
            pub = serialization.load_pem_public_key(pub_pem)
            if not isinstance(pub, Ed25519PublicKey):
                return {"status": "FAIL", "reason": "NOT_ED25519_PUBLIC_KEY"}
        except (ValueError, TypeError):
            return {"status": "FAIL", "reason": "INVALID_PUBLIC_KEY_PEM"}
        kid = key_id(pub)
        if kid != meta["key_id"]:
            return {"status": "FAIL", "reason": "KEY_ID_MISMATCH",
                    "expected": meta["key_id"], "actual": kid}
        if kid in (meta.get("revoked_key_ids") or []):
            return {"status": "FAIL", "reason": "KEY_REVOKED", "key_id": kid}
        try:
            sig = base64.b64decode(sig_b64, validate=True)
        except (ValueError, TypeError):
            return {"status": "FAIL", "reason": "INVALID_BASE64_SIGNATURE"}
        try:
            pub.verify(sig, sums)
        except InvalidSignature:
            return {"status": "FAIL", "reason": "SIGNATURE_INVALID"}
        return {"status": "PASS", "key_id": kid,
                "signer": meta["signer"], "signed_at": meta["signed_at"],
                "sums_sha256": hashlib.sha256(sums).hexdigest(),
                "trust_level": ("SIMULATED_EXTERNAL_ROOT_NOT_A_TRUST_ROOT"
                                if simulated else "EXTERNAL_SIGNATURE_VERIFIED"),
                "note": "验签只证明清单未被改动；信任根的主体、密钥托管与轮换"
                        "由签发方治理，不由本工具断言"}
    except Exception as exc:  # noqa: BLE001 - 校验器必须把任何畸形输入变成 FAIL 而非崩溃
        return {"status": "FAIL", "reason": "UNEXPECTED_INPUT",
                "detail": f"{type(exc).__name__}"}


def replay() -> dict:
    """用模拟外部密钥对跑正向 + 6 类负向；不写真实 supply_chain 三文件。"""
    sums = (SC / "SHA256SUMS").read_bytes()
    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key()
    pub_pem = pub.public_bytes(serialization.Encoding.PEM,
                               serialization.PublicFormat.SubjectPublicKeyInfo)
    sig = base64.b64encode(priv.sign(sums)).decode("ascii")
    meta = {"algorithm": "Ed25519", "key_id": key_id(pub),
            "signed_at": datetime.now(UTC).isoformat(),
            "signer": "SIMULATED_EXTERNAL_SIGNER_NOT_A_REAL_TRUST_ROOT",
            "revoked_key_ids": [],
            "trust_root_note": "本密钥对由本工具现场生成，仅用于链路实测；"
                               "不构成任何发布信任根"}
    ok = verify(sums, sig, pub_pem, meta, simulated=True)
    tampered = sums + b"\n# tampered\n"
    other = Ed25519PrivateKey.generate().public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    revoked = dict(meta); revoked["revoked_key_ids"] = [meta["key_id"]]
    bad_kid = dict(meta); bad_kid["key_id"] = "sha256:" + "0" * 24
    no_meta = {k: v for k, v in meta.items() if k != "signer"}
    cases = {
        "01_valid_simulated": ok,
        "02_tampered_sums_must_fail": verify(tampered, sig, pub_pem, meta),
        "03_wrong_public_key_must_fail": verify(sums, sig, other, meta),
        "04_revoked_key_must_fail": verify(sums, sig, pub_pem, revoked),
        "05_key_id_mismatch_must_fail": verify(sums, sig, pub_pem, bad_kid),
        "06_missing_meta_field_must_fail": verify(sums, sig, pub_pem, no_meta),
        "07_invalid_base64_must_fail": verify(sums, "!!!not-base64!!!", pub_pem, meta),
        "08_broken_pem_must_fail": verify(sums, sig, b"not a pem", meta),
        "09_plaintext_signature_must_fail": verify(sums, "x" * 40, pub_pem, meta),
    }
    expected = {"01_valid_simulated": "PASS"}
    failures = {k: v for k, v in cases.items()
                if v["status"] != expected.get(k, "FAIL")}
    return {
        "schema": "polyglotlab-external-signature-replay/1.0",
        "generated_by": "tools/external_signature.py --replay",
        "trust_level_engineering_artifact": "DEMO_SELF_SIGNED_UNCHANGED",
        "receiver_ready": True,
        "receiver_files": [SIG.name, PUB.name, META.name],
        "switch_command": "python3 tools/external_signature.py --verify "
                          "（三文件就位后；否则返回 RECEIVER_EMPTY_NOT_A_FAILURE）",
        "cases": cases,
        "cases_total": len(cases), "cases_unexpected": failures,
        "status": "PASS" if not failures else "FAIL",
        "honest_boundary": [
            "模拟密钥对明确标 SIMULATED_EXTERNAL_ROOT_NOT_A_TRUST_ROOT",
            "工程制品的 trust_level 仍 DEMO_SELF_SIGNED，本工具不改变它",
            "真实转正需要签发方在 KMS/HSM 里签；私钥不进沙盒",
            "密钥托管 / 轮换 / 撤销策略属治理证据，不由验签器断言",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    import sys
    args = sys.argv[1:] if argv is None else argv
    OUT.parent.mkdir(parents=True, exist_ok=True)
    if "--verify" in args:
        if not (SIG.is_file() and PUB.is_file() and META.is_file()):
            print(json.dumps({"status": "RECEIVER_EMPTY_NOT_A_FAILURE",
                              "missing": [p.name for p in (SIG, PUB, META)
                                          if not p.is_file()]}, ensure_ascii=False))
            return 0
        d = verify((SC / "SHA256SUMS").read_bytes(),
                   SIG.read_text(encoding="ascii").strip(),
                   PUB.read_bytes(),
                   json.loads(META.read_text(encoding="utf-8")))
        OUT.write_text(json.dumps(d, ensure_ascii=False, indent=2,
                                  sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps(d, ensure_ascii=False))
        return 0
    d = replay()
    OUT.write_text(json.dumps(d, ensure_ascii=False, indent=2,
                              sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"status": d["status"], "cases_total": d["cases_total"],
                      "cases_unexpected": list(d["cases_unexpected"])},
                     ensure_ascii=False))
    return 0 if d["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
