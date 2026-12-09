# 第十轮 · DSL / Token 溯源 G0–G3 版本核验与最小 spike

> 2026-12-08 · 施工流程第 8 节第 4 项的最后一个主攻。
> 按「每阶段只设一个主攻」，本轮只推 DSL/Token 溯源，不碰 TUI、不改求解引擎。
> 按 v1.7 基线四，Lark DSL 与 Token Explorer 仍是**后移项**：不接入主 CLI、不进主依赖锁。

## 1. 结论

锁定 `lark==1.3.1`，wheel + sdist 双 SHA-256 与索引 fragment 逐字一致，
MIT 许可证三方一致，核心包**零强制传递依赖**。
用 mini reachability DSL 跑通 **Token 溯源链**：8 个 Token 全部满足
`SOURCE[start_pos:end_pos] == str(token)`，并用独立于 Lark 的方式重算行列做交叉核对，
错误态可定位且非零退出——**G3 四项全 PASS**。

但**没接入平台**：Evidence Card 状态 `G3_SPIKE_PASS_NOT_INTEGRATED`，G4/G5/G6 全未开工。

## 2. G0：包名差点装错（本轮第一个真发现）

白皮书只写「Lark DSL」，没写发行包名。实测 simple 索引：

| 发行包 | 状态 | 最后版本 |
| --- | --- | --- |
| `lark-parser` | **旧名、已停止维护** | `0.12.0`（2021-08-30） |
| `lark` | **当前名** | `1.3.1`（索引内 20 个稳定版） |

**风险实测**：装 `lark-parser==0.12.0` 后 `import lark` 拿到的
`__version__ == 0.12.0`——两个发行包共用同一个 import 名 `lark`，
凭直觉写旧包名会静默拿到 2021 年的库。故 G0 明确裁定：**锁定 `lark==1.3.1`，禁止写 `lark-parser`**。

出网：`pypi.org/pypi/lark/json` → 403（老朋友）；腾讯镜像
`/pypi/web/json/lark` → 404（JSON 端点不存在）。改用 **PEP 503 simple 索引**
解析版本与链接上的 `#sha256=` fragment，实测比对通过。

## 3. G1：许可证与依赖闭包

- METADATA：`License: MIT` + `Classifier: License :: OSI Approved :: MIT License`
- wheel 内 `licenses/LICENSE` 与 GitHub `master` 分支 `LICENSE` **逐字节一致**
  （SHA-256 `2eee60f5…`），版权 `Copyright © 2017 Erez Shinan`
- `Requires-Python: >=3.8`（本机 3.12.12 ✅）
- **核心 wheel 零强制传递依赖**；`regex` / `js2py` / `atomicwrites` / `interegular`
  全是 `extra == ...` 可选项。SBOM 闭包是单组件，但启用任一 extra 必须重新审计。

对比第九轮 OpenTUI 平台包的 `MIT AND LGPL-2.1-or-later` + 16 份内嵌许可，
这一轮干净得多——**但这是实测结果，不是默认假设**。

## 4. G2：从 pinned wheel 源码核验（不靠二手博客）

| 符号 | 位置 |
| --- | --- |
| `__version__ = "1.3.1"` | `lark/__init__.py:17` |
| `class Token(str)` | `lark/lexer.py:142` |
| `__slots__` 八个位置/类型字段 | `lexer.py:161` |
| `new_borrow_pos` / `update` | `lexer.py:253` / `:228` |
| Token 由 `BasicLexer.next_token` 构造 | `lexer.py:631` |
| `propagate_positions` 选项 | `lark/lark.py:56 / :182 / :489` |
| `class PropagatePositions` | `parse_tree_builder.py:28` |

另记：`Token` 构造的 `type_` 参数已废弃（DeprecationWarning），应使用 `type`。

## 5. 初版假设被源码推翻（如实保留，不涂改）

spike 初版假定「`propagate_positions=False` 时 Token 会失去位置」，实测 **FAIL**——
Token 照样带 `start_pos/line/column`。查源码后修正为**两层溯源**：

| 层 | 来源 | 受 `propagate_positions` 控制 |
| --- | --- | --- |
| **Token 级** | `BasicLexer.next_token` 直接写入位置（`lexer.py:631`） | **否**，始终带位置 |
| **规则级 `Tree.meta`** | `PropagatePositions`（`parse_tree_builder.py:28`） | **是**；关闭时 `meta.empty=True` 且对象根本没有 `line` 属性 |

修正后的 spike 同时验证两层，不混为一谈。这和第四轮把 CP-SAT `OPTIMAL`
映射为项目 `SAT`、第三轮拒绝把单路径写成双路径验收，是同一条纪律：
**实测与假设冲突时改假设，不改数据**。

## 6. G3 四项实测（`spikes/lark_token_spike/`）

| 项 | 结果 |
| --- | --- |
| 安装 | `pip install --no-deps lark==1.3.1` → 单包，`import lark.__version__ == 1.3.1` |
| 完整性 | wheel 113,151 B / `c629b661…`、sdist 382,732 B / `b426a7a6…`，与 simple 索引 `#sha256` 双 MATCH |
| 运行 | mini DSL `edge s -> t`（LALR + standard lexer + `keep_all_tokens`）解析成功，8 个 Token |
| 读结果 | **溯源链**：`SOURCE[start_pos:end_pos] == str(token)` 8/8；独立重算 line/column 8/8；`end_pos-start_pos==len(token)` 8/8；**0 violations** |
| 两层验证 | `propagate_positions=True` → `Tree.meta.empty=False / line=2 / start_pos=41 / end_pos=64`；关闭 → `empty=True` 且无 `line` 属性 |
| 错误态 | `edge ?? -> u` → `UnexpectedCharacters`，`line=2 / column=6`，`exit 2` |

溯源的核心不是「Token 有行列字段」，而是**从源文本切片逐字回验**，
并用 `text[:start_pos]` 的换行计数 + 末换行偏移独立重算行列，避免自证。

## 7. 明确没做的

- 未改 `frontend.py` / `cli.py` / `capability.REGISTRY`，**没接进任何求解管线**
- **没定义 PolyglotLab 正式 DSL 文法**——spike 里的 mini 语法只为验证 Token 溯源，不是产品语言
- 未实现 Token Explorer / 图 6 Token 溯源链的持久化与 Bundle 内嵌
- 未进 `requirements.lock.txt` / CycloneDX SBOM / release 依赖闭包
- 未测 Earley / CYK / contextual lexer / standalone parser / Nearley 导入 /
  `ambiguity='explicit'`（只测了 LALR + standard lexer）
- L6 未开展，**不发布任何性能结论**
- 解析器不是求解后端，G5 差分验收不适用

## 8. 与既有工程的关系

第八轮 Worker 层、第九轮 TUI 卡、阶段 I 双路径差分、Soufflé G3 转正、
官方 PPA GPG 签名链——**一行求解代码都没改**。
本轮沿用同一套 Evidence-First 纪律（精确版本 → 完整性 → 许可证 → 源码级 API →
四项 spike → 明确未开工清单），并在「假设被推翻」时保留失败记录。

## 9. 施工流程至此的状态

第 8 节四项全部走完（G6 两条需外部条件的收尾按基线四挂起）：

1. ✅ Soufflé G3 转正 → G4/G5 双路径差分
2. ✅ G6 本环境可做部分（透明网关钉死 / 官方 PPA 签名链 / 独立 Ubuntu rootfs 执行验证）
3. ✅ 阶段 I 工作包（JSONL Worker / 进程组 / 资源观测 / Artifact）
4. ✅ TUI G0–G3（第 9 轮） + **DSL/Token 溯源 G0–G3（第 10 轮）**

**剩余**：2.5 官方 `sha512sum.txt`（需能访问 release 资产域的网络）、
正式发布信任链（需 KMS/硬件密钥）、原生二进制内嵌组件逐项审计、跨机器字节级可复现构建。
以及若要把 TUI 或 DSL 真正接入平台，各自必须重跑 G4–G6。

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
