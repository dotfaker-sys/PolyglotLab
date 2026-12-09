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
| `r` | 刷新 doctor / backends |
| `c` | 取消在飞请求（协作式 cancel） |
| `q` / `Esc` / `Ctrl+C` | 退出（所有路径都销毁 renderer 并恢复终端） |

## 生命周期（7.3 硬约束）

所有退出路径（q / Esc / Ctrl+C / SIGTERM / 异常）都经过同一个 `quit()`：
停 RPC 子进程 → `renderer.destroy()` → `await renderer.closed` → 退出。
`exitOnCtrlC: false` 是为了不让框架绕过清理。

## 验证

```sh
bun run src/headless.ts     # createTestRenderer 无 TTY 帧断言（G4）
python3 -m pytest tests/test_tui.py -q   # JSONL 协议 + pty 真交互 + 生命周期
```
