/**
 * Token 溯源只读探针（复现 lark G0–G6 能力，不自研解析）。
 *
 * 白皮书 9.1 / 12 章：Token Explorer 展示 lark 词法流的类型 / 词面 / 位置。
 * 数据来源不是新写的解析器，而是计算核心已有的 `polyglotlab.cli l3 dsl`
 * ——它由 GitHub 成熟项目 lark-parser/lark 1.3.1 驱动，已 G0–G6 INTEGRATED，
 * 核心实测 36 token / 0 violation / JSON-vs-DSL 语义差分 equivalent。
 *
 * 本探针刻意放在 tui/src/*.ts（非生产 .py 指纹口径内），只读取既有能力，
 * 不改 rpc.py、不触发 417 声明重收敛、不碰司法字段。
 */
import { resolve } from "node:path";

export interface TokenRow {
  index: number;
  type: string;
  value: string;
  line: number;
  column: number;
  start_pos: number;
  end_pos: number;
  slice_matches: boolean;
  line_col_matches: boolean;
}

export interface TokenProbeResult {
  ok: boolean;
  status: string;
  source: string;
  token_count: number;
  token_violations: number;
  token_stream_sha256: string;
  matched: number;
  total: number;
  diff_equivalent: boolean | null;
  rule_meta_line: number | null;
  rows: TokenRow[];
  note: string;
}

const EMPTY: TokenProbeResult = {
  ok: false, status: "UNAVAILABLE", source: "-", token_count: 0,
  token_violations: 0, token_stream_sha256: "-", matched: 0, total: 0,
  diff_equivalent: null, rule_meta_line: null, rows: [],
  note: "token 探针未执行",
};

/**
 * 同步读取 l3 dsl 输出。用 spawnSync 是因为 token ledger 是一次性只读快照，
 * 不需要常驻 RPC 子进程，也不引入新的进程树清理路径。
 */
export function probeToken(root: string): TokenProbeResult {
  const env: Record<string, string> = { ...process.env } as Record<string, string>;
  env.PYTHONPATH = `${resolve(root, "src")}${env.PYTHONPATH ? ":" + env.PYTHONPATH : ""}`;
  env.PYTHONUNBUFFERED = "1";
  const proc = Bun.spawnSync(
    ["python3", "-m", "polyglotlab.cli", "l3", "dsl"],
    { cwd: root, env, stdout: "pipe", stderr: "pipe" });
  if (proc.exitCode !== 0) {
    return { ...EMPTY, note: `l3 dsl 退出码 ${proc.exitCode}` };
  }
  try {
    // l3 dsl 输出的是 json.dumps(indent=2) 美化 JSON（单行协议不适用），
    // 必须整体解析，不能只取最后一行。
    const text = new TextDecoder().decode(proc.stdout).trim();
    const d = JSON.parse(text);
    if (d.status !== "PASS") {
      return { ...EMPTY, status: d.status ?? "ERROR", note: "DSL 解析未通过" };
    }
    const te = d.token_explorer ?? {};
    const diff = d.differential;
    return {
      ok: true,
      status: d.status,
      source: String(d.source ?? "-"),
      token_count: Number(d.token_count ?? 0),
      token_violations: (d.token_violations ?? []).length,
      token_stream_sha256: String(d.token_stream_sha256 ?? "-").slice(0, 16),
      matched: Number(te.matched ?? 0),
      total: Number(te.total ?? 0),
      diff_equivalent: diff && typeof diff === "object"
        ? (diff.equivalent ?? null) : null,
      rule_meta_line: d.rule_level_provenance?.meta_line ?? null,
      rows: (te.rows ?? []).slice(0, 8) as TokenRow[],
      note: "lark 1.3.1 · token 级 + 规则级双层溯源（复用已验证实现）",
    };
  } catch {
    return { ...EMPTY, note: "l3 dsl 输出解析失败" };
  }
}
