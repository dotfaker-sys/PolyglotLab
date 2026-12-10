# 第三十八轮 · 主项目协议改为 AGPL-3.0

> 2026-12-10 · 背景：「协议使用AGPL-3.0」。
> 本轮是**权利人对自研代码的许可指定**，不是对第三方组件做法律判断。

## 零、先把「AGPL-3.0」这个写法拆清楚

原始要求是 `AGPL-3.0`，但这个 SPDX 短标识符**自 License List 3.0 起已弃用**：SPDX 官方页面明确标注 `Deprecated`，GNU 官方专门发文要求改用 `AGPL-3.0-only` 或 `AGPL-3.0-or-later`，不要再用含糊的旧写法；GNU 家族按 FSF 要求也不用 `+` 后缀。

本工程取 **`AGPL-3.0-only`**：

- 原始要求未包含「或任何更新版本 / or later」
- GNU 官方 AGPL 正文 §14：只有当程序**明确指定** `or any later version` 时才可选用后续版本
- 因此最小、最明确的授权是仅 v3（`AGPL-3.0-only`），`AGPL-3.0-or-later` 记为 `NOT_SELECTED`

要切换：改 `tools/primary_license.py` 的 `SPDX` 常量并同步 LICENSE 附录的授权声明，重跑该工具与全量完成。切换方式写进 `supply_chain/primary_license.json`，不依赖人工记忆。

## 一、全文与交叉验证

| 项 | 值 |
| --- | --- |
| 文件 | `LICENSE`（工程根目录，随包分发） |
| 字节 / SHA-256 | **34020 B** / `d8a6cc31abc16b6748c7a21f21611f5a1ec33f67d22ca23d7da1c19b95496bee` |
| 全文来源 | SPDX `license-list-data` 官方仓库 `text/AGPL-3.0-only.txt` |
| 交叉验证 | GNU 官方 `https://www.gnu.org/licenses/agpl-3.0.html` 的 §13 首段 |
| 校验项 | 标题、版本行 `Version 3, 19 November 2007`、§13 标题、§13 首段逐字规范化比对、无 or-later 授权选择 —— **5/5 PASS** |

gnu.org 的 `.txt` 直链在本沙盒返回 **403**，所以没有假装取到了它：全文用 SPDX 官方文本库，§13 原文用 GNU 官方 HTML 页面做第二条独立来源比对，两条来源与 403 都如实记在声明里。

## 二、范围：只管自研代码，一个第三方都不动

**适用**：`src/` 源码、`tools/` 脚本、`tests/` 测试、`docs/` 与 README 等自撰文档、`examples/` 自造算例。

**不适用**：32 个锁定 Python 第三方组件（各自维护者声明见 `supply_chain/license_evidence.json`）、`third_party/` 下 40 份上游 LICENSE 原文、随包分发的 OR-Tools / OpenTUI / SCIP / z3 / Soufflé 等二进制、6 个官方 deb/rpm 包。

`no_relicensing` 写死：**本声明不改变、不覆盖、不重新许可任何第三方组件的既有许可证**。测试会去 CycloneDX 的第三方 `licenses` 列表和 `license_evidence.json` 里查，一旦出现 `AGPL-3.0-only` 就 FAIL。

这一句是本轮最要紧的边界：把整个制品（含第三方）都标成 AGPL-3.0 是做不到也不合法的，第三方许可由各自权利人决定。

## 三、§13 与法律边界

AGPL-3.0 §13：修改本程序并通过计算机网络与用户交互时，须向这些用户免费提供修改版的 Corresponding Source。GNU 官方原文已逐字核对并写入声明。

- 工程定位仍是 **公开源码发行与可复现实验**（B 定位不变），当前默认不提供网络服务
- **一旦对外以网络服务形式提供，须由运营方履行 §13 义务**
- 此处是条款事实转录，**不是合规结论**
- `legal_opinion: NOT_RENDERED`、`compatibility_assessment: NOT_RENDERED`：不对 AGPL-3.0 与 EPL-2.0 / MPL-2.0 / LGPL-2.1 / UPL-1.0 等第三方许可的兼容性下任何判断
- 不写「合规 / 不合规 / 可分发」，不声称本沙盒已履行 §13

## 四、工程侧落地

- `LICENSE` 全文入包（制品成员 309 → 315，新增 6 个文件）
- `supply_chain/primary_license.json`：标识符解析、来源与哈希、范围、§13、边界、切换方式
- `tools/primary_license.py`：确定性生成 + 5 项校验，任何异常返回明确 FAIL
- `CycloneDX metadata.component.licenses` 标注 `AGPL-3.0-only`（从独立声明读，不硬编码）
- `g6_release.main()` 六项校验：LICENSE 存在、哈希一致、SPDX 正确、法律意见边界、公开源码发行定位、§13 交叉验证通过；打包后再复核 CycloneDX 主组件标注；缺一拒打包
- `claim_gate` 新增 4 个字段（LICENSE 哈希**从文件本体重算**，不读声明自己）+ 4 条诚实项
- `tests/test_round38.py` 12 例；`docs/`、`README.md`、`RELEASE.md` 模板同步
- `spikes/round38_coverage.json` 记录 5 条外部来源与全部边界

## 五、没有动的东西

- 第 36 轮三层证据台账、第 37 轮 L5 逐项判定的 `legal_opinion: NOT_RENDERED` 全部保留
- 32 个组件的 SPDX 转录、duckdb 留空、静态链接清单 `PARTIAL_NOT_FULL_REBUILD` 不变
- `trust_level` 仍 `DEMO_SELF_SIGNED`；KMS / 另一台物理机 / 全量重建链接图等外部事实不变
- 白皮书基线后移项（lark / 候选库 / egglog / 多用户服务）一个没动

## 六、复放

```sh
python3 tools/primary_license.py
python3 -m pytest -q tests/test_round38.py
python3 tools/g6_release.py && python3 tools/verify_release.py
python3 tools/claim_gate.py
```
