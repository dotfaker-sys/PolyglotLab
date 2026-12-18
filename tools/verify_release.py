"""G6 制品校验（可重放）：SHA256SUMS + Ed25519 detached 签名。

命令：python tools/verify_release.py

第 18 轮加固：本脚本是**独立校验器**（不 import polyglotlab，避免依赖运行时锁），
内置与 `polyglotlab/checksums.py` 完全相同的清单解析规则副本。
`tests/test_checksum_hardening.py` 对两组实现做同输入比对，防止规则漂移。
篡改检测工具本身必须能安全处理被篡改的清单：畸形行返回明确 FAIL 而非崩溃，
绝对路径 / `..` / 反斜杠 / 非法哈希一律拒绝，不越界读文件。
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SC = os.path.join(ROOT, "supply_chain")
WORKSPACE = os.path.dirname(ROOT)

_HEX64 = re.compile(r"[0-9a-f]{64}\Z")


class _BadLine(ValueError):
    """与 polyglotlab.checksums.ChecksumLineError 同语义的独立副本。"""

    def __init__(self, reason: str, line: str):
        super().__init__(f"{reason}: {line[:120]!r}")
        self.reason = reason
        self.line = line


def _is_safe_rel(rel: str) -> bool:
    if not rel or "\x00" in rel or "\n" in rel or "\r" in rel:
        return False
    if rel.startswith(("/", "\\")) or os.path.isabs(rel):
        return False
    if "\\" in rel:
        return False
    norm = os.path.normpath(rel)
    return not (norm == ".." or norm.startswith(".." + os.sep) or os.path.isabs(norm))


def _parse_checksum_line(line: str) -> tuple[str, str]:
    if "  " not in line:
        raise _BadLine("MALFORMED_LINE", line)
    hexpart, rel = line.split("  ", 1)
    if not _HEX64.fullmatch(hexpart.lower()):
        raise _BadLine("MALFORMED_HASH", line)
    if not _is_safe_rel(rel):
        raise _BadLine("UNSAFE_PATH", line)
    return hexpart.lower(), rel


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def verify() -> dict:
    sums_path = os.path.join(SC, "SHA256SUMS")
    if not os.path.isfile(sums_path):
        return {"status": "FAIL", "reason": "SHA256SUMS 缺失；先运行 tools/g6_release.py"}
    # 第 84 轮：签名以 LF 规范形为准；Windows 检出/写入可能带 CRLF，验签前规范化
    data = Path(sums_path).read_bytes().replace(b"\r\n", b"\n")
    bad: list[dict] = []
    checked = 0
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        bad.append({"file": "SHA256SUMS", "reason": "NON_UTF8"})
        text = ""
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            expected, name = _parse_checksum_line(line)
        except _BadLine as exc:
            bad.append({"file": exc.line[:120], "reason": exc.reason})
            continue
        fp = os.path.join(WORKSPACE, name)
        if not os.path.isfile(fp):
            bad.append({"file": name, "reason": "MISSING"})
            continue
        checked += 1
        if _sha256(fp) != expected:
            bad.append({"file": name, "reason": "HASH_MISMATCH"})

    sig_path = os.path.join(SC, "SHA256SUMS.sig")
    pub_path = os.path.join(SC, "signing_public_key.pem")
    signature_ok = False
    if os.path.isfile(sig_path) and os.path.isfile(pub_path):
        try:
            pub = serialization.load_pem_public_key(Path(pub_path).read_bytes())
            # 不用 assert：python -O 会剥离断言，错误密钥类型应明确判 FAIL
            if isinstance(pub, Ed25519PublicKey):
                signature = base64.b64decode(
                    Path(sig_path).read_text(encoding="utf-8").strip())
                pub.verify(signature, data)
                signature_ok = True
        except (InvalidSignature, ValueError, TypeError, OSError):
            # 公钥损坏 / base64 非法 / 签名长度不对：一律明确判 FAIL，不让校验器崩溃
            signature_ok = False

    return {
        "status": "PASS" if not bad and signature_ok else "FAIL",
        "checked_files": checked,
        "hash_mismatches": bad,
        "signature_valid": signature_ok,
        "trust_level": "DEMO_SELF_SIGNED",
        "note": "签名有效只证明 SHA256SUMS 由本地演示私钥签发；不构成发布信任链",
    }


if __name__ == "__main__":
    r = verify()
    print(json.dumps(r, ensure_ascii=False, indent=2))
    raise SystemExit(0 if r["status"] == "PASS" else 1)
