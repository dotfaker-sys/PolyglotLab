# OpenTUI Core G3 最小 spike（可复现）

> 只做版本核验与最小 spike，**未接入平台**。见 `backend-references/opentui.yaml`。

## 环境
- Bun 1.4.0（满足 `engines.bun >=1.3.14`）
- Node v24.21.0（**不满足** `engines.node >=26.4.0`，故本 spike 只用 Bun）
- 镜像：`https://mirrors.cloud.tencent.com/npm/`（`registry.npmjs.org` 等在本环境 403）

## 复现
```bash
cd spikes/opentui_spike
bun install                 # bunfig.toml 固定镜像 + exact=true
bun run positive.ts         # 期望 exit 0，JSON status=PASS
bun run negative.ts         # 期望 exit 2，stderr 含 InvalidArgument
```

`positive.ts` 用官方 `@opentui/core/testing` 的 `createTestRenderer` 在**无 TTY** 环境
构造 48×6 帧，插入 `BoxRenderable` + `TextRenderable`，`renderOnce()` 后
`captureCharFrame()` 读回文本并校验标记，最后 `dispose()`。
`negative.ts` 传非法尺寸确认错误态可判别、非零退出。

## 完整性
`artifact_integrity.json` 记录两个 tarball 的字节数、SHA-1、SHA-256、
registry 声明的 `shasum` / `sha512-…` integrity、core LICENSE 与 GitHub main
LICENSE 的 SHA-256，以及平台包 16 份内嵌第三方许可证的文件级清单。
tarball 本体（共 6.6 MB）不入库，可按下列 URL 复取：

```
https://mirrors.cloud.tencent.com/npm/@opentui/core/-/core-0.9.17.tgz
https://mirrors.cloud.tencent.com/npm/@opentui/core-linux-x64/-/core-linux-x64-0.9.17.tgz
```

## 注意
平台包声明 `MIT AND LGPL-2.1-or-later`，与 core 的 `MIT` 不同；
G6 供应链接入前必须逐项审计 16 份许可与 `libopentui.so` 内嵌组件。
