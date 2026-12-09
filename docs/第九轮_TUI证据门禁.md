# PolyglotLab 第九轮 · TUI 证据门禁（G0–G3 PASS，未接入）

> 2026-12-08 · 按施工流程第 8 节第 4 项，只推 TUI 的版本核验 + 最小 spike，DSL/Token 不动。

## 先给结论

`@opentui/core@0.9.17` 精确版本拿到、两个 tarball 完整性双校验通过，
用官方 headless 测试入口在**无 TTY** 沙盒里跑通渲染/读帧/错误态，**G3 四项全 PASS**。

但按 v1.7 基线四，**TUI 仍是后移项，本轮没有接进平台**：
Evidence Card 状态写的是 `G3_SPIKE_PASS_NOT_INTEGRATED`，G4/G5/G6 全未开工。

## 1. 关键发现：许可证不是「一句 MIT」

| 制品 | 声明许可 |
| --- | --- |
| `@opentui/core` | `MIT`，包内 LICENSE 与 GitHub main 分支**逐字节一致** |
| `@opentui/core-linux-x64` | **`MIT AND LGPL-2.1-or-later`**，另有 **16 份**第三方许可/归属文件 |

16 份里包含 FFMPEG(26.5 KB)、LLVM(16.7 KB)、Ghostty、Wuffs、libwebp + PATENTS、
Yoga、Zig、stb、zlib、lcms2、gdtoa、MinGW-w64 等，原生 `libopentui.so` 8.6 MB。
官方仓库 README 写「MIT」只覆盖 TypeScript 包——**G6 若接入必须逐项审计**，
不能用一句 MIT 带过。这正好补上工程一直挂着的「原生二进制内嵌组件清单 UNVERIFIED」的一半。

## 2. G0–G3 实测

- **G0**：`latest = 0.9.17`（2026-12-07 发布，registry 内 184 个稳定版）；
  npmjs/npmmirror/api 三处 403，腾讯 npm 镜像放行；锁精确版本 + `gitHead`
- **G1**：见上；core LICENSE SHA-256 `d9c397a5…` 与官方仓库一致
- **G2**：从包内 `.d.ts` 核验 `createCliRenderer`(:209)、`createTestRenderer`、
  `TextRenderable`(:11)、`BoxRenderable`(:25)、`renderOnce/captureCharFrame/dispose`；
  `engines` 要求 Bun ≥1.3.14（本机 1.4.0 ✅）/ Node ≥26.4.0（本机 24.21.0 ❌）
- **G3**：`bun install` 12 包 → headless `createTestRenderer({width:48,height:6})`
  → `captureCharFrame()` 首行宽 48、含标记 `PolyglotLab-TUI-SPIKE`、`exit 0`；
  错误态 `width=-1/height=0` → `exit 2` + `ot_session_attach_renderer_with_env failed: InvalidArgument`

两个 tarball：core 3,008,698 B / SHA-1 `384d35bf…`、平台包 3,643,276 B / SHA-1 `e7c24731…`，
与 registry `shasum` 逐字一致，两条 `sha512-…` integrity 均 MATCH。

## 3. 明确没做的

- 未改 CLI、未加命令、未动 `capability.REGISTRY`，**没接进任何求解管线**
- 未进主依赖锁 / CycloneDX SBOM / release 依赖闭包
- 16 份许可证与 `.so` 组件审计、Node ≥26.4 路径、真实交互式 TTY 渲染未做
- L6 未开展，**不发布任何性能结论**
- TUI 不是求解后端，G5 差分验收不适用
- DSL / Token 溯源本轮不动（每阶段只设一个主攻）

## 4. 回归

阶段 I 与既有引擎**一行求解代码都没改**：
`worker-run` 实跑 PASS（6 帧、87 个 psutil 样本、Artifact 校验 PASS）、
`reach-compare` SAT/UNSAT 仍 `True/True/双路径`、
全量 **93 passed**（本轮全量，新增文件未改求解代码；`verify_release.py` PASS）、制品两次生成字节一致、签名校验 PASS。

## 5. 下一步

只剩 **DSL / Token 溯源**独立 G0–G3；之后是两条需外部条件的 G6 收尾
（2.5 官方 `sha512sum.txt`、正式发布信任链）。TUI 要真接入，得单独重跑 G4–G6。

## 交付物

- `backend-references/opentui.yaml`：完整 Evidence Card（含 16 份许可清单指针）
- `spikes/opentui_spike/`：可复现的 bunfig / package.json / 正负 spike / 完整性 JSON
- `docs/第九轮_TUI_EvidenceCard与最小spike.md`
- `PolyglotLab_release.zip`（含上述，签名已重签）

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
