/**
 * 7.2 页面结构 + 7.1 末尾「TUI 内可切换 Token Explorer / AST-IR /
 * Backend Matrix / Run Diff」。本模块只做纯数据 → 文本行，不碰渲染器，
 * 这样 headless 帧断言与真 TTY 交互共用同一份内容源。
 */

export const PANELS = [
  { name: "Token Explorer", key: "1", method: "compile" },
  { name: "AST-IR", key: "2", method: "compile" },
  { name: "Backend Matrix", key: "3", method: "run" },
  { name: "Run Diff", key: "4", method: "compare" },
] as const;

export interface TuiState {
  panel: number;
  backendIndex: number;
  status: string;
  progress: string;
  messages: string[];
  ir: any;
  backends: any;
  runResult: any;
  compareResult: any;
  protocolEvents: string[];
}

export function initialState(): TuiState {
  return { panel: 0, backendIndex: 0, status: "READY", progress: "",
    messages: ["polyglot ui · OpenTUI Core / Bun → Python JSONL 计算核心"],
    ir: null, backends: null, runResult: null, compareResult: null,
    protocolEvents: [] };
}

export function backendIds(state: TuiState): string[] {
  const ids = Object.keys(state.backends?.backends ?? state.backends?.registry ?? {});
  return ids.length ? ids.filter((b) => b !== "native-bfs" && b !== "souffle")
                    : ["native-dfs", "z3", "ortools", "clingo"];
}

export function headerLines(state: TuiState): string {
  return ` PolyglotLab TUI  |  OpenTUI Core 0.9.17 / Bun ${Bun.version}  |  ${state.status}`;
}

export function tabLines(state: TuiState): string {
  return PANELS.map((p, i) => `[${i === state.panel ? "*" : " "}] ${p.key}:${p.name}`)
    .join("   ");
}

export function bodyLines(state: TuiState, height = 14): string[] {
  const lines: string[] = [];
  const ids = backendIds(state);
  const panel = PANELS[state.panel].name;
  lines.push(`  === ${panel} ===`);
  if (panel === "Token Explorer") {
    lines.push("  本版采用 JSON 输入，未启用完整 token stream（9.1）。");
    lines.push("  Token 级前端检查与溯源属后续阶段；此处显示契约占位与诊断通道。");
    lines.push(`  IR schema : ${state.ir?.ir_schema_version ?? "待 compile"}`);
    lines.push(`  problem_id: ${state.ir?.problem_id ?? "待 compile"}`);
    lines.push(`  hash      : ${String(state.ir?.problem_hash ?? "待 compile").slice(0, 40)}`);
    lines.push("  Enter → 重新 compile（计算核心返回规范化 IR）");
  } else if (panel === "AST-IR") {
    lines.push(`  schema   : ${state.ir?.ir_schema_version ?? "待 compile"}`);
    lines.push(`  domain   : ${state.ir?.domain_name ?? "graph-coloring"}`);
    lines.push(`  nodes    : ${JSON.stringify(state.ir?.nodes ?? []).slice(0, 70)}`);
    lines.push(`  edges    : ${JSON.stringify(state.ir?.edges ?? []).slice(0, 70)}`);
    lines.push(`  colors   : ${state.ir?.num_colors ?? "?"}`);
    lines.push("  完整 Token→AST→IR provenance 属后续前端阶段（9.1）");
    lines.push("  Enter → 重新 compile");
  } else if (panel === "Backend Matrix") {
    lines.push("  ↑/↓ 或 j/k 选择后端；Enter 执行；c 取消在飞请求");
    ids.forEach((id, i) => {
      const cap = state.backends?.backends?.[id] ?? state.backends?.registry?.[id] ?? {};
      const mark = i === state.backendIndex ? ">" : " ";
      lines.push(`  ${mark} ${id.padEnd(12)} evidence=${String(cap.evidence_status ?? "?").padEnd(12)} ir=${String(cap.supported_ir_versions?.[0] ?? "?").slice(0, 18)}`);
    });
    if (state.runResult) {
      lines.push(`  last run: ${state.runResult.status} / ${state.runResult.backend?.id ?? "?"}`);
      lines.push(`  verify  : ${JSON.stringify(state.runResult.verification?.status ?? "?")}`);
    }
  } else {
    lines.push("  Enter → 多后端差分 compare（独立验证器不复用 lowering）");
    if (state.compareResult) {
      state.compareResult.backends.forEach((b: string, i: number) => {
        lines.push(`  ${b.padEnd(12)} ${state.compareResult.statuses[i]}`);
      });
      lines.push(`  comparable: ${state.compareResult.differential?.comparable}`);
    } else {
      lines.push("  尚无差分结果；按 Enter 由 Python 计算核心执行。");
    }
  }
  lines.push("");
  lines.push(`  ${state.progress || "progress: idle"}`);
  for (const m of state.messages.slice(-3)) lines.push(`  · ${m.slice(0, 82)}`);
  lines.push(`  protocol events: ${state.protocolEvents.length}`);
  return lines.slice(0, height);
}

export function footerLines(): string {
  return " Tab/1-4 切面板  ↑↓/jk 选后端  Enter 执行  r 刷新  c 取消  q/Esc/Ctrl+C 退出（清理 renderer）";
}
