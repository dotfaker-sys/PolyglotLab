/**
 * PolyglotLab 真交互式终端工作台 · 白皮书 7.3
 *
 * - 唯一 TUI 渲染框架：OpenTUI Core（@opentui/core 0.9.17）
 * - TUI 只负责交互呈现；求解 / IR / 验证 / 实验全部由 Python Compute Core 完成
 * - 进程边界：JSON Lines over stdio（RpcClient）
 * - 生命周期硬约束：所有退出路径都停 RPC 子进程 → destroy renderer →
 *   await renderer.closed → 退出；exitOnCtrlC:false 防止框架绕过清理
 *
 * 运行：polyglot ui（需真 TTY）或 POLYGLOTLAB_ROOT=<root> bun run src/main.ts
 */
import { appendFileSync } from "node:fs";
import { resolve } from "node:path";
import {
  BoxRenderable, createCliRenderer, TextRenderable,
} from "@opentui/core";
import { RpcClient, type Envelope } from "./protocol.ts";
import { probeToken } from "./token_probe.ts";
import {
  PANELS, backendIds, bodyLines, footerLines, headerLines,
  initialState, tabLines, type TuiState,
} from "./panels.ts";

const tracePath = process.env.POLYGLOTLAB_TUI_TRACE;
function trace(event: Record<string, unknown>): void {
  if (!tracePath) return;
  try { appendFileSync(tracePath, JSON.stringify({ ts: Date.now(), ...event }) + "\n"); }
  catch { /* trace 是可选观测通道，失败不影响 TUI */ }
}

if (!process.stdin.isTTY || !process.stdout.isTTY) {
  console.error("NO_TTY: 真交互式 TUI 需要 TTY；非 TTY 请使用普通 CLI 子命令（9.1）");
  process.exit(2);
}

const root = process.env.POLYGLOTLAB_ROOT ?? resolve(import.meta.dir, "../..");
const problem = process.env.POLYGLOTLAB_PROBLEM ?? "examples/map-coloring-001.json";
const state: TuiState = initialState();
state.messages.push(`root=${root}  problem=${problem}`);

const rpc = new RpcClient(root);
let renderer: any;
let quitting = false;

const rendererConfig = { exitOnCtrlC: false, useMouse: false };

function onRpcEvent(env: Envelope): void {
  state.protocolEvents.push(env.event_type);
  const p = env.payload ?? {};
  if (env.event_type === "progress") {
    state.status = "RUNNING";
    state.progress = `${p.stage} ${p.percent}% · ${p.message}`;
  } else if (env.event_type === "diagnostic") {
    state.messages.push(`[${p.severity}] ${p.message}`);
  } else if (env.event_type === "result") {
    state.status = "READY";
    state.progress = `done · ${p.method ?? "cancel"}`;
    const data: any = (p as any).data;
    if (data) {
      if (p.method === "doctor") state.backends = data;
      else if (p.method === "backends") state.backends = data;
      else if (p.method === "compile") state.ir = data.ir;
      else if (p.method === "run") state.runResult = data;
      else if (p.method === "compare") state.compareResult = data;
    }
    state.messages.push(`result: ${p.method ?? "cancel_ack"}`);
  } else if (env.event_type === "error") {
    state.status = "ERROR";
    state.messages.push(`[error] ${(p as any).code}: ${(p as any).message ?? ""}`);
  }
  redraw();
}

function redraw(): void {
  if (!renderer || quitting) return;
  header.content = headerLines(state);
  tabs.content = tabLines(state);
  body.content = bodyLines(state, Math.max(8, renderer.height - 9)).join("\n");
  foot.content = footerLines();
  renderer.requestLive();
  setTimeout(() => { if (!quitting) renderer.dropLive(); }, 220);
}

let header: any, tabs: any, body: any, foot: any;

async function quit(code: number, reason: string): Promise<void> {
  if (quitting) return;
  quitting = true;
  rpc.cancel(rpc.currentRequestId);
  rpc.stop();
  renderer.destroy();
  await renderer.closed;   // 7.3：等终端恢复完成再退出
  trace({ event: "cleanup", reason, code,
    protocol_events: state.protocolEvents.length,
    panel: PANELS[state.panel].name });
  trace({ event: "calling_exit", code });
  // 给子进程 reap 留一个 tick；renderer 已完成清理，终端处于恢复状态。
  setTimeout(() => { trace({ event: "exit_timer_fired" }); process.exit(code); }, 50);
}

async function runAction(): Promise<void> {
  const ids = backendIds(state);
  const method = PANELS[state.panel].method;
  if (method === "compare") {
    state.messages.push("compare → Python 计算核心");
    redraw();
    await rpc.request("compare", { problem, backends: ids }, onRpcEvent);
  } else if (method === "run") {
    const backend = ids[state.backendIndex % Math.max(1, ids.length)];
    state.messages.push(`run ${backend} → Python 计算核心`);
    redraw();
    await rpc.request("run", { problem, backend }, onRpcEvent);
  } else {
    state.messages.push("compile → Python 计算核心");
    redraw();
    await rpc.request("compile", { problem }, onRpcEvent);
  }
  redraw();
}

async function refresh(): Promise<void> {
  state.messages.push("refresh doctor / compile / token");
  redraw();
  // 复用 lark 既有能力：读 token ledger（只读探针，不动 rpc.py / 生产 .py）
  state.token = probeToken(root);
  trace({ event: "token_probe", ok: state.token.ok,
    token_count: state.token.token_count });
  await rpc.request("doctor", {}, onRpcEvent);
  await rpc.request("compile", { problem }, onRpcEvent);
  redraw();
}

async function main(): Promise<void> {
  renderer = await createCliRenderer(rendererConfig);
  renderer.maxFps = 30;
  const box = new BoxRenderable(renderer, {
    width: "100%", height: "100%", backgroundColor: "#11121a",
    flexDirection: "column", padding: 1,
  });
  renderer.root.add(box);
  header = new TextRenderable(renderer, { content: headerLines(state), fg: "#7dd3fc" });
  tabs = new TextRenderable(renderer, { content: tabLines(state), fg: "#c4b5fd" });
  body = new TextRenderable(renderer, { content: bodyLines(state).join("\n"), fg: "#e2e8f0" });
  foot = new TextRenderable(renderer, { content: footerLines(), fg: "#94a3b8" });
  for (const t of [header, tabs, body, foot]) box.add(t);
  renderer.start();
  trace({ event: "ready", runtime: `bun ${Bun.version}`, tty: true,
    panels: PANELS.map((p) => p.name) });

  renderer.keyInput.on("keypress", (key: any) => {
    const name = String(key.name ?? "");
    const seq = String(key.sequence ?? "");
    if (name === "q" || name === "escape" || (key.ctrl && name === "c")) {
      // OpenTUI 的 keypress 是原生输入回调；实测在该回调里直接 process.exit
      // 会被挂起（终端已恢复但进程不退出）。把整个清理放到 macrotask 执行。
      setTimeout(() => { void quit(0, `key:${name}`); }, 0);
      return;
    }
    if (name === "tab" || name === "right" || seq === "\t") {
      state.panel = key.shift ? (state.panel + 3) % 4 : (state.panel + 1) % 4;
      state.messages.push(`panel → ${PANELS[state.panel].name}`);
      trace({ event: "panel_switch", panel: PANELS[state.panel].name });
    } else if (name === "left") {
      state.panel = (state.panel + 3) % 4;
      state.messages.push(`panel → ${PANELS[state.panel].name}`);
    } else if (["1", "2", "3", "4"].includes(name)) {
      state.panel = Number(name) - 1;
      state.messages.push(`panel → ${PANELS[state.panel].name}`);
      trace({ event: "panel_switch", panel: PANELS[state.panel].name, via: name });
    } else if (name === "up" || name === "k" || name === "down" || name === "j") {
      const ids = backendIds(state);
      const delta = name === "up" || name === "k" ? -1 : 1;
      state.backendIndex = (state.backendIndex + delta + ids.length) % ids.length;
    } else if (name === "return" || name === "enter") {
      trace({ event: "execute", panel: PANELS[state.panel].name });
      void runAction();
    } else if (name === "r") {
      void refresh();
    } else if (name === "c") {
      rpc.cancel(rpc.currentRequestId);
      state.messages.push("cancel sent");
    }
    redraw();
  });

  for (const sig of ["SIGINT", "SIGTERM", "SIGHUP"] as const) {
    process.on(sig, () => { void quit(0, `signal:${sig}`); });
  }
  process.on("uncaughtException", (err) => {
    trace({ event: "uncaught", message: String(err) });
    void quit(1, "uncaughtException");
  });
  process.on("unhandledRejection", (err) => {
    trace({ event: "unhandled_rejection", message: String(err) });
    void quit(1, "unhandledRejection");
  });

  await refresh();
  redraw();
}

void main().catch((err) => {
  trace({ event: "startup_failed", message: String(err) });
  console.error(`TUI_STARTUP_FAILED: ${String(err)}`);
  rpc.stop();
  process.exit(1);
});
