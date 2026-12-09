"""G3 负向 spike · 错误态必须可判别、可定位、非零退出。

平台纪律：解析失败绝不静默当成空结果；必须抛出 UnexpectedInput 子类并带
line/column，且进程以非零码退出，便于上层（Worker / CLI）显式映射为 ERROR。
"""
from __future__ import annotations

import json
import sys

from lark import Lark
from lark.exceptions import UnexpectedInput

GRAMMAR = r"""
start: stmt+
!stmt: "edge" NAME "->" NAME
NAME: /[a-z_][a-z0-9_]*/
%ignore /[ \t\f\r\n]+/
"""

BAD_INPUT = "edge s -> t\nedge ?? -> u\n"

try:
    Lark(GRAMMAR, parser="lalr", propagate_positions=True).parse(BAD_INPUT)
except UnexpectedInput as exc:
    print(json.dumps({
        "spike": "negative",
        "status": "EXPECTED_FAILURE",
        "exception": type(exc).__name__,
        "line": exc.line, "column": exc.column,
        "positioned": exc.line is not None and exc.column is not None,
        "message_head": str(exc).splitlines()[0][:120],
    }, ensure_ascii=False, indent=2), file=sys.stderr)
    sys.exit(2)  # 预期非零：外层据此确认错误态可判别
else:
    print("NEGATIVE_SPIKE_UNEXPECTED_SUCCESS: 非法输入被静默接受", file=sys.stderr)
    sys.exit(0)
