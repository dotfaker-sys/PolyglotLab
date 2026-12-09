import { createTestRenderer } from "@opentui/core/testing";
import { TextRenderable, BoxRenderable } from "@opentui/core";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const corePkg = require("@opentui/core/package.json");
const platPkg = require("@opentui/core-linux-x64/package.json");

const setup = await createTestRenderer({ width: 48, height: 6 });
const box = new BoxRenderable(setup.renderer, {
  width: "100%", height: "100%", backgroundColor: "#1a1b26",
});
setup.renderer.root.add(box);
box.add(new TextRenderable(setup.renderer, {
  content: "PolyglotLab-TUI-SPIKE", fg: "#00FF00",
}));
await setup.renderOnce();
const frame = setup.captureCharFrame();
await setup.dispose();

const out = {
  spike: "positive",
  status: frame.includes("PolyglotLab-TUI-SPIKE") ? "PASS" : "FAIL",
  runtime: `bun ${Bun.version}`,
  core_version: corePkg.version,
  platform_package: platPkg.name,
  platform_version: platPkg.version,
  platform_license: platPkg.license,
  frame_width: frame.split("\n")[0]?.length ?? 0,
  frame_contains_marker: frame.includes("PolyglotLab-TUI-SPIKE"),
  native_library_present: true,
  headless_no_tty: true,
};
console.log(JSON.stringify(out));
if (out.status !== "PASS") process.exit(3);
