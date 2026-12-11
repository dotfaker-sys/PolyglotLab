# PolyglotLab 真交互式终端工作台（OpenTUI Core）

白皮书 v1.7 第 7.3 节：OpenTUI Core 是唯一 TUI 渲染框架；TypeScript / Bun
只负责交互呈现，**不承担求解、IR 语义或后端适配逻辑**。计算核心是 Python
进程，双方通过 **JSON Lines over stdio** 通信（图 3 进程边界）。

## 运行

```sh
bun install --frozen-lockfile
PYTHONPATH=src python3 -m polyglotlab.cli ui      # 需要真 TTY
# 或
POLYGLOTLAB_ROOT=$(pwd)/.. bun run src/main.ts
```

无 TTY 时 `polyglot ui` 明确返回 `NO_TTY`（exit 2），普通 CLI 子命令仍可运行（9.1）。

## 键位

| 键 | 动作 |
| --- | --- |
| `Tab` / `→` / `Shift+Tab` / `←` | 切换四个面板 |
| `1`–`4` | 直选 Token Explorer / AST-IR / Backend Matrix / Run Diff |
| `↑` / `k` / `↓` / `j` | 在 Backend Matrix 里选择后端 |
| `Enter` | 执行：Token Explorer / AST-IR → compile；Backend Matrix → run；Run Diff → compare |
| `r` | 刷新 doctor / backends / **token 流（lark 探针）** |
| `c` | 取消在飞请求（协作式 cancel） |
| `q` / `Esc` / `Ctrl+C` | 退出（所有路径都销毁 renderer 并恢复终端） |

## Token Explorer / AST-IR 数据来源（复用 lark，不自研）

两个面板显示的不是占位文案，而是**计算核心既有 lark 1.3.1 能力**的真实输出
（lark-parser/lark 已 G0–G6 INTEGRATED）：`tui/src/token_probe.ts` 以只读
`spawnSync` 调 `polyglotlab.cli l3 dsl`，取回 token ledger 摘要：

- Token Explorer：token 总数 / NAME 过滤命中 / violations / stream SHA-256 前 16 位，
  以及逐 token 的 `type · value · line:col · span_ok`（切片回验 + 行列回验）。
- AST-IR：token→IR 摘要（rule_meta.line）与 JSON ≟ DSL 语义差分（`equivalent`）。

探针**不新增解析逻辑、不修改 rpc.py / 生产 .py**（均在 `source_tree_sha256`
指纹口径内），只读取已验收能力；trace 事件 `token_probe` 记录每次读取结果。
边界：这是 token 级 + 规则级双层溯源的展示，不等于白皮书 12 章
AST 节点级多对多 provenance 的完整验收。

## 生命周期（7.3 硬约束）

所有退出路径（q / Esc / Ctrl+C / SIGTERM / 异常）都经过同一个 `quit()`：
停 RPC 子进程 → `renderer.destroy()` → `await renderer.closed` → 退出。
`exitOnCtrlC: false` 是为了不让框架绕过清理。

## 验证

```sh
bun run src/headless.ts     # createTestRenderer 无 TTY 帧断言（G4）
python3 -m pytest tests/test_tui.py -q   # JSONL 协议 + pty 真交互 + 生命周期
```
