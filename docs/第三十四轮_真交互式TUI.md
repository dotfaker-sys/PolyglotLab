# 第三十四轮 · 真交互式 TUI（OpenTUI Core / Bun）

> 2026-12-09 · 用户「真交互式 TUI」。补第 33 轮清单里唯一被标为「需真实 TTY」的缺口。

## 零、先纠正上一轮的一处不完整表述

第 33 轮把 OpenTUI 写成「需 TTY；Node 26 实测 `RUNTIME_UNSUPPORTED`」——**Node 路径确实不支持**，
但 Bun 1.4.0 路径从第 9 轮起 G3（安装 / 运行 / 读结果 / 错误态）就全 PASS，
且 7.3 工程约束明确写着「**首选 Bun 路线**，避免第一版承担 Node.js experimental FFI 的额外运行约束」。
本轮按白皮书原意真接入，不换框架、不绕开纪律。

## 一、7.3 的四条硬约束，逐条落地

| 白皮书要求 | 实现 |
| --- | --- |
| OpenTUI Core 是唯一 TUI 渲染框架；用 Core 直接 API，不引 React/Solid | `@opentui/core 0.9.17` 的 `createCliRenderer` + `BoxRenderable` + `TextRenderable` + `keyInput.on("keypress")` |
| OpenTUI 只负责交互呈现，**不承担求解 / IR / 后端适配** | `tui/src/main.ts` 只发 JSONL request；全部计算在 `src/polyglotlab/rpc.py` |
| JSON Lines over stdio：`request_id`、`event_type`、`payload`；progress / diagnostic / cancel；stdout 协议流、stderr 日志 | Python Compute Core 8 个方法；事件类型 `request/progress/diagnostic/result/error/cancel`；非法封套显式 error，不静默继续（43.1 I-B） |
| 生命周期：所有退出路径销毁 renderer 并恢复终端 | `exitOnCtrlC:false`；`quit()` 统一走 停 RPC 进程树 → `renderer.destroy()` → `await renderer.closed` → 退出 |

`polyglot ui` 进 TUI，`polyglot rpc` 单独起计算核心；无 TTY 时 `ui` 返回 `NO_TTY`（exit 2），
普通 CLI 子命令仍可运行（9.1）。

## 二、真交互，不是文本快照

- 四个面板：`Token Explorer` / `AST-IR` / `Backend Matrix` / `Run Diff`（7.1 末 + 7.2）
- 键位：`Tab` / `1-4` 切面板、`↑↓` 或 `jk` 选后端、`Enter` 执行（compile / run / compare）、
  `r` 刷新、`c` 协作式取消、`q` / `Esc` / `Ctrl+C` 退出
- `Enter` 真的调 Python 计算核心：`doctor` / `compile` / `run` / `compare` 的结果与
  `progress` 阶段实时回屏，独立验证与差分结果由计算核心给出

**证据分两层，互不冒充**：

1. **G4 headless**：`createTestRenderer` 100×24 帧，四面板名全中，`renderer_disposed=true`
2. **G5 真 TTY**：`pty.openpty` + `TERM=xterm-256color`，真键盘喂
   `Tab → 3 → Enter → 4 → Enter → q`。断言屏幕出现四面板名、`SAT`、`comparable`、
   `ESC[?1049l`（离开 alternate screen）、`ESC[?25h`（恢复光标）、`SHELL_DONE=0`；
   trace 含 `ready / panel_switch / execute×2 / cleanup(key:q)`；退出后无
   `python3 -m polyglotlab.cli rpc` 孤儿进程（13.4）

## 三、踩到并修掉的两个真问题（留痕，不粉饰）

1. **OpenTUI 原生键盘回调里直接 `process.exit` 会被挂起**：终端已恢复但 Bun 不退出。
   把整个清理移到 macrotask，并在退出 timer 里 `process.exit`。
2. **Compute Core 子进程回收**：`Subprocess.kill()` 在该上下文未生效，留下
   `python3 -m polyglotlab.cli rpc` 孤儿。`RpcClient.stop()` 改为三层兜底
   （`stdin.end()` → `kill()` → 按 pid `SIGKILL`）并 `cancel()` stdout reader。
   另注：本沙盒的 execd-supervisor 会让 bun 直接作为 Popen 子进程时留下 zombie
   无法 reap，测试用 `sh -c` wrapper 拿到可靠退出码，TUI 本身 `SHELL_DONE=0`。

## 四、G6 供应链与诚实边界

- `tui/bun.lock` 精确版本 + integrity；`bun install --frozen-lockfile` 实测 lock 字节不变
- 16 份内嵌许可原文归档 `third_party/opentui_licenses/`；平台包实测 13 份 `LICENSE-*`
- `node_modules/` 不入库（`.gitignore`）、不进制品（`g6_release.EXCLUDE_DIRS`）；
  制品只含 TS 源码 + `package.json` + `bun.lock` + README，原生 `.so` 由用户按 lock 重建

**仍 UNVERIFIED / 不宣称**：

- 16 份内嵌许可的**逐项 SPDX 判定**（自动判定第 19 轮已废弃）；L5 静态链接组件许可证
- Node v26.4.0 `RUNTIME_UNSUPPORTED` 负例保留，不把 Bun 的 PASS 外推到 Node
- Token Explorer 无完整 token stream（本版 JSON 输入，9.1），面板如实标注
- L6 性能结论不发布；第 30 轮 B 定位（内部研究原型，不对外分发）不变
- 第二层 4 个硬门槛（KMS / L5 SPDX / 跨真实机器 / 正式 L6）与其余候选库不变

## 五、复放

```sh
cd polyglotlab/tui && bun install --frozen-lockfile && cd ..
PYTHONPATH=src python3 -m polyglotlab.cli ui      # 真 TTY
bun tui/src/headless.ts                           # G4 帧断言
printf '%s\n' '{"schema":"polyglotlab-jsonl-rpc/1.0","request_id":"r1",\
"event_type":"request","payload":{"method":"ping","params":{}}}' \
  | PYTHONPATH=src python3 -m polyglotlab.cli rpc
python3 -m pytest -q tests/test_tui.py
```
