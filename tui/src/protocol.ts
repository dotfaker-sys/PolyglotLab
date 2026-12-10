/**
 * JSON Lines over stdio 客户端（白皮书 7.3 图 3 / 40.1）。
 * TUI 侧只发 request / cancel，只认 progress / diagnostic / result / error。
 * stdout 是协议流，stderr 由 Python 计算核心单独写日志——这里把子进程
 * stderr 收进内存，绝不转发到终端屏幕，避免 ANSI 日志破坏渲染帧。
 */

export interface Envelope {
  schema: string;
  protocol_version?: string;
  request_id: string;
  event_type: string;
  payload: Record<string, unknown>;
}

export const SCHEMA = "polyglotlab-jsonl-rpc/1.0";

export class RpcClient {
  private child: any;
  private reader: any = null;
  private buffer = "";
  private handlers = new Map<string, (e: Envelope) => void>();
  private seq = 0;
  private stopped = false;
  currentRequestId: string | null = null;
  readonly stderrLog: string[] = [];

  constructor(private root: string) {
    const env: Record<string, string> = { ...process.env } as Record<string, string>;
    env.PYTHONPATH = `${root}/src${env.PYTHONPATH ? ":" + env.PYTHONPATH : ""}`;
    env.PYTHONUNBUFFERED = "1";
    this.child = Bun.spawn(["python3", "-m", "polyglotlab.cli", "rpc"], {
      cwd: root,
      env,
      stdin: "pipe",
      stdout: "pipe",
      stderr: "pipe",
    });
    void this.pumpStdout();
    void this.pumpStderr();
  }

  private async pumpStdout(): Promise<void> {
    const reader = this.child.stdout.getReader();
    this.reader = reader;
    const decoder = new TextDecoder();
    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        this.buffer += decoder.decode(value, { stream: true });
        let idx = this.buffer.indexOf("\n");
        while (idx >= 0) {
          const line = this.buffer.slice(0, idx).trim();
          this.buffer = this.buffer.slice(idx + 1);
          if (line) {
            try {
              const env = JSON.parse(line) as Envelope;
              const handler = this.handlers.get(env.request_id);
              if (handler) handler(env);
            } catch {
              this.stderrLog.push(`non-json line: ${line.slice(0, 120)}`);
            }
          }
          idx = this.buffer.indexOf("\n");
        }
      }
    } catch (err) {
      this.stderrLog.push(`stdout pump ended: ${String(err)}`);
    }
  }

  private async pumpStderr(): Promise<void> {
    const reader = this.child.stderr.getReader();
    const decoder = new TextDecoder();
    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        const text = decoder.decode(value, { stream: true });
        if (text.trim()) this.stderrLog.push(text.trim().slice(0, 300));
      }
    } catch { /* 子进程退出，忽略 */ }
  }

  private send(env: Envelope): void {
    if (this.stopped) return;
    this.child.stdin.write(JSON.stringify(env) + "\n");
    this.child.stdin.flush();
  }

  request(method: string, params: Record<string, unknown>,
          onEvent: (e: Envelope) => void): Promise<Envelope> {
    const id = `ui-${++this.seq}-${Date.now().toString(36)}`;
    this.currentRequestId = id;
    return new Promise((resolve) => {
      this.handlers.set(id, (env) => {
        onEvent(env);
        if (env.event_type === "result" || env.event_type === "error") {
          this.handlers.delete(id);
          if (this.currentRequestId === id) this.currentRequestId = null;
          resolve(env);
        }
      });
      this.send({ schema: SCHEMA, request_id: id, event_type: "request",
        payload: { method, params } });
    });
  }

  cancel(targetRequestId: string | null): void {
    const id = `ui-cancel-${++this.seq}`;
    this.send({ schema: SCHEMA, request_id: id, event_type: "cancel",
      payload: { target_request_id: targetRequestId ?? "" } });
  }

  stop(): void {
    if (this.stopped) return;
    this.stopped = true;
    // 13.4：退出路径必须终止整棵进程树，避免只停 TUI 留下孤儿 Compute Core。
    // 三层兜底：关 stdin 让 Python 读到 EOF 自行退出 → Bun kill →
    // 按 pid 直接 SIGKILL（实测 Bun Subprocess.kill 在原生输入回调上下文
    // 可能未生效，留下 python3 -m polyglotlab.cli rpc 孤儿进程）。
    try { this.child.stdin.end(); } catch { /* stdin 已关闭 */ }
    try { this.child.kill(); } catch { /* 已退出 */ }
    try {
      if (this.child.pid) process.kill(this.child.pid, "SIGKILL");
    } catch { /* 已退出 */ }
    try { void this.reader?.cancel(); } catch { /* reader 已结束 */ }
  }
}
