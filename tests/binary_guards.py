"""依赖真实二进制的测试共用门（第 55 轮，评审问题 1）。

第 54 轮评审：只认「二进制文件缺失」为干净克隆环境边界（带原因跳过）；
二进制存在但不健康（哈希不符 / 不可读 / 跑不起来）必须照常失败——
CI 上必须看得见，不能被 skip 掩盖。
"""
from __future__ import annotations

import pytest


def require_cadical_binary() -> None:
    """实际执行 CaDiCaL 的测试前置门。所有依赖真实二进制的测试统一引用本函数。"""
    from polyglotlab.adapters.cadical_adapter import CadicalAdapter
    ok, reason = CadicalAdapter().health_check()
    if not ok and reason.startswith("BINARY_MISSING"):
        pytest.skip(f"CADICAL_BINARY_ABSENT_IN_CLEAN_CLONE: {reason}")
    assert ok, f"cadical 二进制存在但不健康: {reason}"
