# DSL / Token 溯源 G3 最小 spike（可复现）

> 只做版本核验与最小 spike，**未接入平台**。见 `backend-references/lark.yaml`。

## 复现

```bash
python3 -m pip install --index-url https://mirrors.cloud.tencent.com/pypi/simple/ \
  --target ./deps --no-deps "lark==1.3.1"
PYTHONPATH=./deps python3 positive.py   # 期望 exit 0，JSON status=PASS
PYTHONPATH=./deps python3 negative.py   # 期望 exit 2，stderr 含 UnexpectedCharacters + line/column
```

`pypi.org` 在本环境 403；腾讯 PyPI 镜像的 `/pypi/web/json/` 端点 404，
故版本与 `#sha256` 从 **PEP 503 simple 索引**解析（`artifact_integrity.json` 留完整值）。
wheel / sdist 本体不入库，按文件内 URL 可复取。

## 这个 spike 到底验了什么

不是「Token 有 line/column 字段」就算溯源，而是**从源文本切片逐项回验**：

```
SOURCE[token.start_pos : token.end_pos] == str(token)
```

并用**独立于 Lark** 的方式重算行列（`text[:start_pos]` 的换行计数 + 末换行偏移）
做交叉核对，避免自证。8 个 Token 全部 `slice_matches / line_col_match / span_matches = True`。

## 初版假设被源码推翻（如实保留）

初版以为 `propagate_positions=False` 会让 Token 失去位置，**实测 FAIL**。
查源码后修正为两层溯源：

| 层 | 来源 | 受 `propagate_positions` 控制 |
| --- | --- | --- |
| Token 级 | `BasicLexer.next_token` 直接构造（`lexer.py:631`） | **否**，始终带位置 |
| 规则级 `Tree.meta` | `PropagatePositions`（`parse_tree_builder.py:28`） | **是**，关闭时 `meta.empty=True` 且无 `line` 属性 |

`positive.py` 里 `two_layer_provenance` 字段同时验证这两层，不混为一谈。

## 错误态

`negative.py` 传入 `edge ?? -> u` → `UnexpectedCharacters`，`line=2 / column=6`，
`exit 2`。解析失败绝不静默当成空结果，上层可显式映射为 ERROR。
