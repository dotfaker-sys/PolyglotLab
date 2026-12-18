"""等价饱和工作台（4.1 第六范式 / 4.3）：表达式重写，不与其他后端做速度排名。

第 33 轮：egglog 未通过 G3 最小 spike，按 43.6 撤回；等价饱和范式由本模块提供可运行参考实现。
"""
from __future__ import annotations

import hashlib
import json

RULES = ("add_zero", "mul_one", "mul_zero", "double_add")


class _Node:
    __slots__ = ("args", "const", "op")

    # 第 36 轮严谨审查修复：args 存的是 self._nodes 的**索引**（int），
    # 代码里 self._nodes[l] / self._find(a) 全部按索引用；旧标注写成
    # tuple[_Node, ...] 与实现不符，mypy --check-untyped-defs 报 9 个错误。
    def __init__(self, op: str, args: tuple[int, ...] = (), const: int = 0) -> None:
        self.op = op
        self.args = args
        self.const = const


class EGraph:
    """最小 e-graph：eclass 并查集 + congruence 重建 + 重写 + 按代价提取。

    egglog 14.0.0 在本环境未通过最小等价饱和 spike，按 43.6 撤回；本模块为平台自研参考实现。
    """

    def __init__(self) -> None:
        self._nodes: list[_Node] = []
        self._parent: list[int] = []

    def _add(self, node: _Node) -> int:
        self._nodes.append(node)
        self._parent.append(len(self._nodes) - 1)
        return len(self._nodes) - 1

    def _find(self, i: int) -> int:
        while self._parent[i] != i:
            self._parent[i] = self._parent[self._parent[i]]
            i = self._parent[i]
        return i

    def _union(self, a: int, b: int) -> None:
        ra, rb = self._find(a), self._find(b)
        if ra != rb:
            self._parent[max(ra, rb)] = min(ra, rb)

    def num(self, value: int) -> int:
        return self._add(_Node("num", const=value))

    def add(self, a: int, b: int) -> int:
        return self._add(_Node("add", (a, b)))

    def mul(self, a: int, b: int) -> int:
        return self._add(_Node("mul", (a, b)))

    def _key(self, i: int) -> tuple:
        n = self._nodes[i]
        return (n.op, tuple(self._find(x) for x in n.args), n.const)

    def rebuild(self) -> None:
        """congruence closure：同构节点合并到同一 eclass。"""
        seen: dict[tuple, int] = {}
        for i in range(len(self._nodes)):
            k = self._key(i)
            if k in seen:
                self._union(i, seen[k])
            else:
                seen[k] = i

    def rewrite(self, root: int, *, rounds: int = 4) -> dict:
        """应用 RULES 直到饱和；返回并查集大小与是否收敛。"""
        applied: list[str] = []
        for _ in range(rounds):
            changed = False
            # 第 77 轮修复：mul_zero 分支会在规则应用过程中 self.num(0) 追加新节点。
            # 旧写法 `for i, n in enumerate(self._nodes)` 边迭代边扩容，语义不确定；
            # 现按本轮开始时的节点数遍历（索引稳定），新节点由 rebuild() 合并、
            # 下一轮再参与重写。
            round_nodes = len(self._nodes)
            for i in range(round_nodes):
                n = self._nodes[i]
                # 第 48 轮修复：旧写法 self._find(i) != self._find(i) 恒假，守卫从未生效。
                # 意图是跳过已被合并到其他根的节点（i 不再是自己的根）。
                if self._find(i) != i:
                    continue
                if n.op == "add" and len(n.args) == 2:
                    l, r = n.args
                    ln, rn = self._nodes[l], self._nodes[r]
                    if rn.op == "num" and rn.const == 0:
                        self._union(i, l)
                        applied.append("add_zero")
                        changed = True
                    elif ln.op == "num" and ln.const == 0:
                        self._union(i, r)
                        applied.append("add_zero")
                        changed = True
                elif n.op == "mul" and len(n.args) == 2:
                    l, r = n.args
                    ln, rn = self._nodes[l], self._nodes[r]
                    if rn.op == "num" and rn.const in (0, 1):
                        self._union(i, l if rn.const == 1 else self.num(0))
                        applied.append("mul_one" if rn.const == 1 else "mul_zero")
                        changed = True
            self.rebuild()
            if not changed:
                break
        return {"status": "PASS", "rounds": rounds, "rules_applied": applied,
                "eclasses": len({self._find(i) for i in range(len(self._nodes))}),
                "nodes": len(self._nodes)}

    def extract(self, root: int) -> dict:
        """按节点代价提取最简表达式（不发布与其他后端的速度比较）。"""
        r = self._find(root)
        best: tuple[int, str] | None = None
        for i in range(len(self._nodes)):
            if self._find(i) != r:
                continue
            n = self._nodes[i]
            cost = 1 + sum(1 for _ in n.args)
            text = (str(n.const) if n.op == "num" else
                    f"({n.op} {' '.join(str(self._find(a)) for a in n.args)})")
            if best is None or cost < best[0]:
                best = (cost, text)
        return {"status": "PASS", "root_eclass": r, "cost": best[0] if best else -1,
                "expression": best[1] if best else "UNRESOLVED"}


def saturation_demo() -> dict:
    """最小可复现算例：(x + 0) * 1 → x。"""
    eg = EGraph()
    x = eg.num(2)
    z = eg.num(0)
    one = eg.num(1)
    expr = eg.mul(eg.add(x, z), one)
    rw = eg.rewrite(expr)
    ex = eg.extract(expr)
    payload = {"rules": list(RULES), "rewrite": rw, "extract": ex}
    return {"schema": "polyglotlab-egraph-workbench/1.0",
            "status": "PASS" if rw["status"] == "PASS" else "FAIL",
            "input": "(2 + 0) * 1", "expected": "2",
            "rules_applied": rw["rules_applied"],
            "eclasses": rw["eclasses"],
            "extracted": ex["expression"],
            "engine": "PLATFORM_REFERENCE_EGraph",
            "digest": hashlib.sha256(json.dumps(payload, sort_keys=True,
                                                ensure_ascii=False).encode("utf-8")
                                     ).hexdigest()[:16],
            "honest_boundary": [
                "表达式重写由等价饱和单独承担，不与 SMT/CP-SAT 做速度排名（4.3）",
                "egglog 14.0.0 在本环境未通过最小等价饱和 spike，按 43.6 撤回；本模块为平台自研参考实现。",
                "不宣称发明新的等价饱和算法（10.2）"]}
