"""校验清单（`<sha256>  <rel>`）的统一解析规则。

三处复用同一套判定，避免规则漂移：
  - `experiment.verify_bundle()`      Bundle 重放校验
  - `worker/artifacts.ArtifactStore`  Artifact 篡改检测
  - `tools/verify_release.py`         发布制品验签（独立脚本，内置同规则副本）

历史问题：`line.split("  ", 1)` 在畸形行上会抛 ValueError 让校验脚本崩溃；
`os.path.join(base, rel)` 在 `rel` 为绝对路径或含 `..` 时会读到清单范围之外的文件。
篡改检测工具本身必须能安全处理**被篡改的清单**，否则等于把攻击面留在校验器里。
"""
from __future__ import annotations

import os
import re

_HEX64 = re.compile(r"[0-9a-f]{64}\Z")


class ChecksumLineError(ValueError):
    """清单行不合法。reason 为可机读的稳定枚举值。"""

    def __init__(self, reason: str, line: str):
        super().__init__(f"{reason}: {line[:120]!r}")
        self.reason = reason
        self.line = line


def is_safe_rel(rel: str) -> bool:
    """rel 必须解析为 base 之内的相对路径，且不含控制字符。"""
    if not rel or "\x00" in rel or "\n" in rel or "\r" in rel:
        return False
    if rel.startswith(("/", "\\")) or os.path.isabs(rel):
        return False
    if "\\" in rel:  # 本工程清单统一用 /，反斜杠一律拒绝（也挡住 Windows 盘符/UNC）
        return False
    norm = os.path.normpath(rel)
    return not (norm == ".." or norm.startswith(".." + os.sep) or os.path.isabs(norm))


def parse_checksum_line(line: str) -> tuple[str, str]:
    """解析一行 `<64 位小写 hex>  <相对路径>`。

    正常返回 `(hex, rel)`；任何畸形或不安全输入抛 `ChecksumLineError`，
    由调用方转成明确的 FAIL 结果，而不是让校验脚本崩溃或越界读文件。
    """
    if "  " not in line:
        raise ChecksumLineError("MALFORMED_LINE", line)
    hexpart, rel = line.split("  ", 1)
    if not _HEX64.fullmatch(hexpart.lower()):
        raise ChecksumLineError("MALFORMED_HASH", line)
    if not is_safe_rel(rel):
        raise ChecksumLineError("UNSAFE_PATH", line)
    return hexpart.lower(), rel
