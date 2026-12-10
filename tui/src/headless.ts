/**
 * G4 无 TTY 帧断言：OpenTUI 官方 @opentui/core/testing 的 createTestRenderer。
 * 用途是证明四个面板内容确实进了渲染帧，不依赖真 TTY；
 * **不能替代** tests/test_tui.py 里的 pty 真交互测试。
 */
import { BoxRenderable, TextRenderable } from "@opentui/core";
import { createTestRenderer } from "@opentui/core/testing";
import {
  PANELS, bodyLines, footerLines, headerLines, initialState, tabLines,
} from "./panels.ts";

const setup = await createTestRenderer({ width: 100, height: 24 });
const box = new BoxRenderable(setup.renderer, {
  width: "100%", height: "100%", backgroundColor: "#11121a",
  flexDirection: "column",
});
setup.renderer.root.add(box);
const state = { ...initialState(), panel: 3 };
for (const line of [headerLines(state), tabLines(state),
  ...bodyLines(state, 12), footerLines()]) {
  box.add(new TextRenderable(setup.renderer, { content: line, fg: "#e2e8f0" }));
}
await setup.renderOnce();
const frame = setup.captureCharFrame();
const width = frame.split("\n")[0]?.length ?? 0;
const missing = PANELS.map((p) => p.name).filter((n) => !frame.includes(n));
const out = {
  schema: "polyglotlab-tui-headless/1.0",
  status: missing.length === 0 && width === 100 ? "PASS" : "FAIL",
  runtime: `bun ${Bun.version}`,
  headless_no_tty: true,
  frame_width: width,
  panels_expected: PANELS.map((p) => p.name),
  panels_missing: missing,
  has_header: frame.includes("PolyglotLab TUI"),
  has_footer: frame.includes("Ctrl+C"),
  renderer_disposed: false,
};
await setup.dispose();
out.renderer_disposed = true;
console.log(JSON.stringify(out));
if (out.status !== "PASS") process.exit(3);
