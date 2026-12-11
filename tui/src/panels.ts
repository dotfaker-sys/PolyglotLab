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
  token: import("./token_probe.ts").TokenProbeResult | null;
  protocolEvents: string[];
}

export function initialState(): TuiState {
  return { panel: 0, backendIndex: 0, status: "READY", progress: "",
    messages: ["polyglot ui · OpenTUI Core / Bun → Python JSONL 计算核心"],
    ir: null, backends: null, runResult: null, compareResult: null,
    token: null, protocolEvents: [] };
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
    const t = state.token;
    if (!t || !t.ok) {
      lines.push("  token 探针待执行；按 r 刷新读取 lark token 流。");
      lines.push(`  ${t?.note ?? "等待 refresh"}`);
    } else {
      lines.push(`  engine   : lark 1.3.1 · ${t.status} · ${t.note.slice(0, 26)}`);
      lines.push(`  tokens   : ${t.token_count} total / ${t.matched} NAME / ${t.token_violations} violations`);
      lines.push(`  stream   : sha256:${t.token_stream_sha256}…`);
      lines.push("  idx  type        value                line:col  span_ok");
      for (const r of t.rows) {
        const flag = r.slice_matches && r.line_col_matches ? "OK" : "FAIL";
        lines.push(`  ${String(r.index).padStart(3)}  ${r.type.padEnd(11)} ${r.value.slice(0, 19).padEnd(20)} ${String(r.line).padStart(2)}:${String(r.column).padEnd(3)}   ${flag}`);
      }
    }
    lines.push(`  IR schema : ${state.ir?.ir_schema_version ?? "待 compile"}`);
    lines.push(`  problem_id: ${state.ir?.problem_id ?? "待 compile"}`);
    lines.push("  Enter → 重新 compile；r → 重读 token 流");
  } else if (panel === "AST-IR") {
    const t = state.token;
    lines.push(`  schema   : ${state.ir?.ir_schema_version ?? "待 compile"}`);
    lines.push(`  domain   : ${state.ir?.domain_name ?? "graph-coloring"}`);
    lines.push(`  nodes    : ${JSON.stringify(state.ir?.nodes ?? []).slice(0, 70)}`);
    lines.push(`  edges    : ${JSON.stringify(state.ir?.edges ?? []).slice(0, 70)}`);
    lines.push(`  colors   : ${state.ir?.num_colors ?? "?"}`);
    lines.push(`  token→IR : ${t?.ok ? `${t.token_count} tokens / rule_meta.line=${t.rule_meta_line}` : "待 r 刷新"}`);
    lines.push(`  JSON≟DSL : ${t?.diff_equivalent === true ? "equivalent (语义差分 PASS)" : t?.diff_equivalent === false ? "NOT equivalent" : "待 r 刷新"}`);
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
