# 第九轮 · TUI（OpenTUI Core）G0–G3 版本核验与最小 spike

> 2026-12-08 · 对应施工流程第 8 节第 4 项。
> 按「每阶段只设一个主攻」，本轮**只推 TUI 的 G0–G3**，DSL/Token 溯源不动。
> 按 v1.7 基线四，OpenTUI/TUI 仍是**后移项**：本轮不接入主 CLI、不改主依赖锁。

## 1. 结论

精确版本 `@opentui/core@0.9.17` 可从放行镜像取得，两个 tarball 的 SHA-1 与
SHA-512 integrity 双双比对通过；用官方 `@opentui/core/testing` 的
`createTestRenderer` 在**无 TTY** 沙盒里跑通 headless 渲染、读帧与错误态，
**G3 四项全 PASS**。

但**没有接入平台**：G4/G5/G6 全部未开工，Evidence Card 明确写
`G3_SPIKE_PASS_NOT_INTEGRATED`。

## 2. G0–G3 逐项

### G0 识别与版本锁定
- `dist-tags.latest = 0.9.17`，发布于 `2026-12-07T14:42:03.640Z`，registry 内 184 个稳定版
- `registry.npmjs.org` / `registry.npmmirror.com` / `api.npmjs.org` 均 403；
  `mirrors.cloud.tencent.com/npm` 放行，metadata 1,585,976 B
- 锁定 `gitHead cb9e089dc…`、精确版本（不用浮动范围）、`bunfig.toml` 固定镜像 + `exact=true`

### G1 许可证核验（本轮最重要的发现）
| 制品 | 声明许可 | 核验 |
| --- | --- | --- |
| `@opentui/core` | `MIT` | 包内 `LICENSE` 与 GitHub `main` 分支 `LICENSE` **逐字节一致**（SHA-256 `d9c397a5…`） |
| `@opentui/core-linux-x64` | **`MIT AND LGPL-2.1-or-later`** | 与 core **不同**；包内另有 **16 份**第三方许可/归属文件 |

16 份内嵌清单（已落盘 `spikes/opentui_spike/artifact_integrity.json`）：
`LICENSE-FFMPEG`(26.5 KB)、`LICENSE-LLVM`(16.7 KB)、`LICENSE-GHOSTTY`、
`LICENSE-WUFFS`、`LICENSE-LIBWEBP` + `AUTHORS-LIBWEBP` + `PATENTS-LIBWEBP`、
`LICENSE-YOGA`、`LICENSE-ZIG`、`LICENSE-STB`、`LICENSE-ZLIB`、
`LICENSE-LCMS2`、`LICENSE-GDTOA`、`LICENSE-MINGW-W64`、`LICENSE`、`FFMPEG-SOURCE.md`。

**裁定**：官方仓库 README 写「MIT」只覆盖 TypeScript 包；**平台原生包不是纯 MIT**。
G6 若接入必须逐项复核这 16 份许可与 `libopentui.so`（8.6 MB）内嵌组件，
不能用一句 MIT 带过。这也正好呼应工程里一直挂着的「原生二进制内嵌第三方组件审计 UNVERIFIED」。

### G2 API 核验
从 pinned tarball 内的 `.d.ts` 核验（不靠二手博客）：

| 符号 | 位置 |
| --- | --- |
| `createCliRenderer(config?): Promise<CliRenderer>` | `renderer.d.ts:209` |
| `createTestRenderer(options): Promise<TestRendererSetup>` | `testing/test-renderer.d.ts` |
| `TextRenderable extends TextBufferRenderable` | `renderables/Text.d.ts:11` |
| `BoxRenderable extends Renderable` | `renderables/Box.d.ts:25` |
| `renderOnce / captureCharFrame / dispose / mockInput / mockMouse` | `TestRendererSetup` |

`engines`: `bun >=1.3.14`（本机 **Bun 1.4.0 → PASS**）、
`node >=26.4.0`（本机 **Node v24.21.0 → 不满足**）。
本机无 Zig，但平台包带预编译 `.so`，无需源码编译。
**本卡只证明 Bun 路径**；Node 路径未验证，不外推。

### G3 最小 spike（`spikes/opentui_spike/`）

| 项 | 结果 |
| --- | --- |
| 安装 | `bun install` → 12 packages，core/plat/web-tree-sitter 精确版本齐 |
| 完整性 | core SHA-1 `384d35bf…`、plat SHA-1 `e7c24731…` 与 registry `shasum` 逐字一致；两条 `sha512-…` integrity 均 MATCH |
| 运行 | `positive.ts`：`createTestRenderer({width:48,height:6})` 无 TTY 启动成功 |
| 读结果 | `captureCharFrame()` 首行宽 48、含标记 `PolyglotLab-TUI-SPIKE`，`exit 0` |
| 错误态 | `negative.ts`：`width=-1/height=0` → `exit 2` + `ot_session_attach_renderer_with_env failed: InvalidArgument` |

错误态是**预期非零退出**，平台据此能判别失败；绝不静默当成功帧。

## 3. 完整性证据

| 制品 | 字节 | SHA-1 | integrity |
| --- | --- | --- | --- |
| `core-0.9.17.tgz` | 3,008,698 | `384d35bf385b86e2e0589256ec31622062162361` | `sha512-utniPS7Qs…` |
| `core-linux-x64-0.9.17.tgz` | 3,643,276 | `e7c247310b51123ea46876fe274632ff2fc2d07c` | `sha512-2jzIAeVdR…` |

完整值见 `spikes/opentui_spike/artifact_integrity.json` 与
`backend-references/opentui.yaml`。tarball 本体不入库（6.6 MB），只留哈希与可复现命令。

## 4. 为什么停在这里

基线四把 OpenTUI/TUI 后移。本轮把「能不能拿、是什么许可、API 长什么样、
无 TTY 能不能跑」查清了，**但没把 TUI 接进任何求解管线**：

- 未改 `src/polyglotlab/cli.py`、未加 CLI 命令、未动 `capability.REGISTRY`
- 未进 `requirements.lock.txt`（那是 Python 主锁）、未进 CycloneDX SBOM / release 依赖闭包
- 16 份许可证与 `.so` 组件审计未做
- Node ≥26.4.0 路径、真实交互式 TTY 渲染、L6 性能全部未做，**不发布任何性能结论**
- TUI 不是求解后端，G5 差分验收不适用

## 5. 与既有工程的关系

第八轮阶段 I 的 Worker 层是本轮 spike 的**宿主参照**：本轮没有复用 Worker Runner
（TUI 不参与求解），但沿用了同一套 Evidence-First 纪律（精确版本 → 完整性 →
许可证 → API → 四项 spike → 明确未开工清单）。阶段 I 的双路径差分、
`76→93` 用例基线、Artifact 验签均未改动。

## 6. 下一步

按施工流程第 8 节第 4 项，剩下 **DSL / Token 溯源**独立做 G0–G3；
之后才轮到 G6 两条需外部条件的收尾（2.5 `sha512sum.txt`、正式发布信任链）。
TUI 若要真正接入，必须单独重跑 G4–G6 并把 16 份许可证纳入 SBOM。

---

## 第 14 轮补记（2026-12-08 · 结论已更新）

本文写作时「2.5 官方 `sha512sum.txt` 未取得 / UNVERIFIED」在**当时成立**；
根因判定（L7 透明网关按 Host 白名单拒绝 `release-assets.githubusercontent.com`）
**至今未推翻**，沙盒自身访问该域仍 403，本文记录的尝试路径与结果原样保留。

第 14 轮由用户在能访问该域的环境取回**全套 7 个官方资产**，经
`/data/inputs/Downloads.zip` 交付：`sha512sum -c` **6/6 OK**，
7 资产字节与 `api.github.com` + `expanded_assets` 双源清单逐项一致。
`official_sha512_status` 已转正 **VERIFIED**；官方 ubuntu-2204 deb 解出的二进制
与自编译版 SAT/UNSAT/错误态逐行一致、G3 四项全 PASS。

这是**外部协助**，不是本文所列某条路径突然生效。
详见 `docs/第十四轮_官方release校验链收口.md` 与
`third_party/souffle_official_release/VERIFICATION.json`。

**仍 UNVERIFIED**：跨机器/跨内核字节级可复现构建、L5 静态链接组件清单与 SPDX、
正式发布信任链；官方 deb 与 vendored 产物是不同构建、不同字节，不互相替代。

---

## 第 20 轮补记（2026-12-09 · Node 路径已实测）

本文写作时写「Node v24.21.0 不满足 `engines.node >=26.4.0`，故本 spike 只用 Bun」，
该表述在**当时成立**，原样保留。第 20 轮自行下载 Node 26.4.0 官方发行副本
（腾讯镜像，`SHASUMS256.txt` 同源 SHA-256 逐字一致）后补测：

- `engines.node >=26.4.0` **已满足**，但 `createTestRenderer` 抛
  `OpenTUI native FFI is not available for this runtime yet` → `RUNTIME_UNSUPPORTED`
- 源码级证据：`@opentui/core/chunk-node-0d21k9fy.js:2771` 定义 `FFI_UNAVAILABLE`，
  `:2797` 抛出；包 `exports` 虽有 `node` 条件分支，但 `./testing` 无 `node` 条件
- 同一份 `node_modules` 对照：Node v26.4.0 FFI `UNAVAILABLE`，Bun 1.4.0 `AVAILABLE` 且正例 PASS
- **两个陷阱写死**：engines 满足 ≠ 运行时可用；负例 `exit 2` 是 FFI 不可用导致的假通过，
  **不计入 G3 错误态验收**（与第 12 轮「假 SAME」同类）

Evidence Card 状态仍 `G3_SPIKE_PASS_NOT_INTEGRATED`，TUI 未接入、G4–G6 未做。
完整证据：`spikes/opentui_spike/node26_g3_result.json`。
