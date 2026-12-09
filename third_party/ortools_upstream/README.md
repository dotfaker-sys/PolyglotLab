# OR-Tools 上游依赖许可证据（第 15 轮）

> 按建议以 `Dependencies.txt` + 各依赖上游 LICENSE 为输入。

- 来源：`https://raw.githubusercontent.com/google/or-tools/v9.15/Dependencies.txt`，SHA-256 `8bee2c9f405419e01989d9e6f6de981f4c0316a319d25f98ccc9eff804fefcf5`
- 声明依赖 19 项，映射到上游仓库 16 项，**实际取回许可原文 13 份**（`LICENSES/`）
- 本次模式：`CACHE_REPLAY`（默认缓存重放，确定性；`--refresh` 才联网重新探测）
- 逐项记录见 `upstream_license_inventory.json`：URL、HTTP、字节、SHA-256、文本特征与状态

## 边界（重要）

1. 这是**上游声明**，不是 wheel 内嵌组件的实测清单。取到 LICENSE 不证明该组件被静态链接进 `libortools.so.9`。
2. **不做自动 SPDX 判定**：实测纯文本规则会把 zlib LICENSE 误标成 `PROPRIETARY-OR-ACADEMIC`。所有条目标 `REQUIRES_MANUAL_REVIEW`，`text_features` 仅作人工复核索引；EPL 版本、BSD 变体、商业/学术许可均需法律复核。
3. **L5 静态链接组件完整清单仍 UNVERIFIED**——Syft/Trivy 扫 ELF 也只能给 NEEDED 动态依赖与包元数据，不能枚举静态链接部分。
4. 版本串来自上游 tag `v9.15`，未与 wheel 的 `9.15.6755` 做二进制级交叉验证。
