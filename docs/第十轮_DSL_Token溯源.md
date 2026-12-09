# PolyglotLab 第十轮 · DSL / Token 溯源证据门禁

> 2026-12-08 · 施工流程第 8 节第 4 项的最后一个主攻。只推 DSL/Token，不碰 TUI、不改求解引擎。

## 先给结论

锁定 `lark==1.3.1`，wheel + sdist 双 SHA-256 与索引 fragment 逐字一致，MIT 许可证三方一致，
核心包**零强制传递依赖**。用 mini reachability DSL 跑通 **Token 溯源链**：
8 个 Token 全部满足 `SOURCE[start_pos:end_pos] == str(token)`，并用独立于 Lark 的方式
重算行列做交叉核对，错误态可定位且非零退出——**G3 四项全 PASS**。

但按 v1.7 基线四，**DSL 仍是后移项，本轮没有接进平台**：
Evidence Card 状态 `G3_SPIKE_PASS_NOT_INTEGRATED`，G4/G5/G6 全未开工。

## 1. G0：包名差点装错

白皮书只写「Lark DSL」，没写发行包名。实测：

| 发行包 | 状态 | 最后版本 |
| --- | --- | --- |
| `lark-parser` | **旧名、已停止维护** | `0.12.0`（2021-08-30） |
| `lark` | **当前名** | `1.3.1`（索引内 20 个稳定版） |

**风险实测**：装 `lark-parser==0.12.0` 后 `import lark` 拿到的
`__version__ == 0.12.0`——两个发行包共用同一 import 名，凭直觉写旧名会静默拿到 2021 年的库。
故裁定：**锁定 `lark==1.3.1`，禁止写 `lark-parser`**。

`pypi.org/pypi/lark/json` → 403；腾讯镜像 JSON 端点 → 404；
改用 **PEP 503 simple 索引**的 `#sha256=` fragment 完成完整性核验。

## 2. G1/G2

- MIT：wheel 内 LICENSE 与 GitHub `master` 逐字节一致（SHA-256 `2eee60f5…`）
- `Requires-Python >=3.8`（本机 3.12.12 ✅）；**零强制传递依赖**，
  `regex/js2py/atomicwrites/interegular` 全是 extra，启用任一需重新审计
- 从 pinned wheel 源码核验 `Token(str)`(`lexer.py:142`)、八个 `__slots__`、
  `new_borrow_pos`、`BasicLexer.next_token`(:631)、`propagate_positions`、
  `PropagatePositions`(`parse_tree_builder.py:28`)；另记 `type_` 参数已废弃

对比第九轮 OpenTUI 平台包的 `MIT AND LGPL-2.1-or-later` + 16 份内嵌许可，
这轮干净得多——但这是实测结果，不是默认假设。

## 3. 初版假设被源码推翻（如实保留）

spike 初版以为 `propagate_positions=False` 会让 Token 失去位置，实测 **FAIL**——Token 照样带位置。
查源码后修正为**两层溯源**：

| 层 | 来源 | 受 `propagate_positions` 控制 |
| --- | --- | --- |
| **Token 级** | `BasicLexer.next_token` 直接写入位置 | **否**，始终带位置 |
| **规则级 `Tree.meta`** | `PropagatePositions` | **是**；关闭时 `empty=True` 且无 `line` 属性 |

这和第四轮把 CP-SAT `OPTIMAL` 映射为项目 `SAT`、第三轮拒绝把单路径写成双路径验收，
是同一条纪律：**实测与假设冲突时改假设，不改数据**。

## 4. G3 四项

| 项 | 结果 |
| --- | --- |
| 安装 | `pip install --no-deps lark==1.3.1` → 单包，版本精确 |
| 完整性 | wheel 113,151 B / `c629b661…`、sdist 382,732 B / `b426a7a6…` 双 MATCH |
| 运行 | mini DSL `edge s -> t`（LALR）解析成功，8 个 Token |
| 读结果 | **溯源链**：源切片回验 8/8、独立重算行列 8/8、span 8/8、**0 violations** |
| 两层验证 | 开 → `meta.empty=False / line=2 / start_pos=41 / end_pos=64`；关 → `empty=True` 无 `line` |
| 错误态 | `edge ?? -> u` → `UnexpectedCharacters` `line=2/col=6`，`exit 2` |

溯源的核心不是「Token 有行列字段」，而是**从源文本切片逐字回验** +
独立重算行列交叉核对，避免自证。

## 5. 明确没做的

- 未改 `frontend.py` / `cli.py` / `capability.REGISTRY`，**没接进任何求解管线**
- **没定义 PolyglotLab 正式 DSL 文法**——mini 语法只为验证 Token 溯源，不是产品语言
- 未实现 Token Explorer / 图 6 溯源链持久化与 Bundle 内嵌
- 未进主依赖锁 / CycloneDX SBOM / release 依赖闭包
- 未测 Earley / CYK / contextual lexer / standalone parser / Nearley 导入 / `ambiguity='explicit'`
- L6 未开展，**不发布任何性能结论**；解析器不是求解后端，G5 差分不适用

## 6. 回归与施工流程状态

阶段 I Worker 层、第九轮 TUI 卡、双路径差分、Soufflé G3、官方 PPA 签名链
**一行求解代码都没改**。回归：**111 passed**（第 11 轮统一复测，含新增 18 例；第十轮当时为 93 passed）；
`reach-compare` SAT/UNSAT 仍 `True/True/双路径`；制品两次生成字节一致、签名校验 PASS。

第 8 节四项至此全部走完。剩余均为需外部条件或另行立项的事项：
2.5 官方 `sha512sum.txt`（需可访问 release 资产域）、正式发布信任链（需 KMS/硬件密钥）、
原生二进制内嵌组件逐项审计、跨机器字节级可复现构建；
以及 TUI / DSL 若要真接入，各自必须重跑 G4–G6。

## 交付物

- `backend-references/lark.yaml`：完整 Evidence Card
- `spikes/lark_token_spike/`：可复现的正负 spike、完整性 JSON、README、实测输出
- `docs/第十轮_DSL_Token溯源证据门禁.md`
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
