# PolyglotLab · 多后端可复现求解与独立验证研究原型

> 标题说明：早期快照称「v1.7 首个切片」，按只追加不改写保留；截至第 49 轮，实现范围已远超
> 首个切片（见下方状态表与文末轮次节）。当前状态以本节 + 最后一轮 + 代码 + Evidence Card 为准。

## 当前状态（as-of 2026-12-14，第 56 轮）

> 这是 append-only 轮次日志的**状态索引**。下方「本轮已经落地」及后续各轮为历史快照，按只追加不改写保留；
> 同一事实若与本节冲突，以本节为准。状态词来自各组件 Evidence Card（`backend-references/*.yaml`）。

| 组件 / 能力 | 状态 | 依据 |
|---|---|---|
| 图着色三路径（Native DFS + Z3 + OR-Tools CP-SAT） | **INTEGRATED**（首个闭环） | `backend-references/{z3,ortools}.yaml`、100 实例差分回归 |
| 可达性双路径（Native BFS + Soufflé 2.5 Datalog） | **INTEGRATED** | `backend-references/souffle.yaml`、100 随机图对照 Floyd–Warshall |
| Lark DSL / Token Explorer（36 token ledger） | **INTEGRATED** | `backend-references/lark.yaml` G4–G6、`tui/src/token_probe.ts` |
| OpenTUI 展示层（Bun 1.4.x） | **INTEGRATED**（Bun）/ `RUNTIME_UNSUPPORTED`（Node） | `backend-references/opentui.yaml`；Node FFI 负例不外推 |
| DuckDB / PyArrow 离线分析 | **INTEGRATED** | `requirements.lock.txt` 第 33 轮第二批、`layers/warehouse.py` |
| clingo（ASP 第四路径） | **INTEGRATED**（独立验收，非默认路径） | `backend-references/clingo.yaml` |
| egglog 14.0.0 | **REJECTED → SPIKE**（能力具备、成本理由未消除，不进锁文件、不标 INTEGRATED） | `docs/第四十六轮_A类集成收口与冻结决定.md`、`layers/egraph.py`（自研参考实现） |
| 四栈（MiniZinc / OpenFOAM / LAMMPS / FEniCSx） | **SPIKE**（独立 Adapter 候选，白皮书阶段 V，非默认路径） | 同上第 46 轮冻结决定 |
| 科学性实现（`layers/science.py`） | `REFERENCE_PURE_PYTHON_NOT_NATIVE_STACK` | 纯 CPU 参考实现，不冒充 HPC |
| UNSAT 机检证书（CaDiCaL DRAT + drat-trim 独立检查） | **INTEGRATED**（第 50 轮 G4/G5/G6；第 51 轮起为 UNSAT 默认佐证方式，CLI 与 RPC 双入口一致；第 54 轮起 RPC 佐证受请求 `timeout_ms` 硬约束并在启动前发预算消息） | `src/polyglotlab/adapters/cadical_adapter.py`、`src/polyglotlab/rpc.py`、`tests/test_round50_drat.py`、`tests/test_round51_default_corroboration.py`、`tests/test_round53_rpc_corroboration.py`、`tests/test_round54_rpc_corroboration_budget.py`、`backend-references/{cadical,drat_trim}.yaml`；DSJC125.5（125 节点/3891 边，官方镜像逐字节哈希比对一致）k=3/4/5 UNSAT 机检 `s VERIFIED` + 通用反例守卫，SAT witness 逐边 V1；小图证书路径结论与穷举 4/4 一致；契约 `not_in_scope` 已移除「SAT 证书导出」 |
| 图着色 UNSAT 机检**能力曲线** | **MEASURED**（第 52 轮；仅 UNSAT 侧，不声明色数/SAT 侧） | `spikes/drat_k_sweep.py` + `spikes/drat_k_sweep_result.json`；DSJC125.5 逐级 k=3..9 全部 UNSAT 机检通过（求解 0.005→4.786s，证明 1.4KB→40.9MB，检查 0.048→4.428s，均带反例守卫 + 编码↔原图一致性核对 `encoding_fidelity=PASS`），k=10 在 120s 预算下求解超时 → `TIMEOUT`（首个超时点，非能力边界，k≥11 未测试）；deep probe：k=10 加长到 600s 求解成功（407.9s，1.64GB 证明）但检查超 300s → `CHECK_TIMEOUT`（求解用时已接近求解预算，检查所需时长未知，不归因瓶颈）。**第 53 轮已把 k=10 查完**：证明留在仓库外持久目录复用，加长检查预算到 1200s 后 drat-trim 484.9s 验证通过 + 反例守卫拒绝 → `UNSAT_CERTIFIED_TAMPER_OK`，故 k=3..10 全部 UNSAT 机检通过。**第 54 轮推 k=11/12**：1800s 硬超时下两级求解均截断（部分证明 7.8/8.9GB，不完整，不作结论依据），如实记 `TIMEOUT`，不推断 UNSAT/SAT；k≥11 未被证明也未被排除。`last_certified_k=9 / first_timeout_k=10 / higher_k_tested=false`（主曲线口径），`tests/test_round52_k_sweep.py` 16 项结构+诚实断言（按结论分支，不写死本次结果）+ `tests/test_round53_k10_longcheck.py` 8 项 + `tests/test_round54_k11_k12_probe.py` 4 项 |

**测试口径（并列，不覆盖）**：施工机全量 `505 tests / 475 passed / 30 skipped / 0 failures / 0 errors`
（JUnit 权威计数 `tests=505, failures=0, errors=0, skipped=30`；`claims.json` 的
`passed=475` 口径为 `tests−failures−errors−skipped`，skipped 单独计数，故 475 + 30 = 505；
第 51 轮修正了旧口径 `passed=437`（曾把跳过项混入通过数）。
`claim_gate --claims` 自校验 PASS，第 56 轮实测，较第 55 轮（502/472/30）+3 项为本轮新增：
缺实例哈希互引测试、bootstrap 解释器注入守卫、manifest 锁目标口径测试各 1 项。
`regression_passed` 由退化的 244（只数行首连续点、被 skip 打断）修正为完整日志的权威 475。
skip 由 31→30 已定位：用 `aaefa07`（第54轮）与 `43739e5`（第55轮）两个独立 worktree 在**同一干净克隆条件**下各跑一次 `-rs`，逐条 skip 明细 diff 为空——即两提交对同一批 skip 条件的判定完全一致；测试函数集合由 444→448（删 3 增 7，净 +4，对应总数 498→502）。故 31→30 的差异来自运行时环境（制品是否齐备、环境变量是否引导）与测试集合演化，不是任何一条跳过被改判为通过。全部账本树指纹由 `tools/rebuild_ledger.py` 一条命令从原始事实重算，不再手改。30 项跳过全部带理由：制品
（release.zip/SHA256SUMS/RELEASE.md 等 git-ignored 生成物）在干净克隆正常缺失、
无 `/dev/kvm`、`bun` 不在 PATH、`duckdb` 未装、lock 目标 Python≥3.12 而本机 3.11 等
环境边界，非源码缺陷；诚实语义断言（不把 UNVERIFIED 写成 PASS、私钥不入库）永远跑。
独立 Docker 隔离历史实测 `410 passed / 3 failed / 4 skipped / 0 errors`（详见文末 42–47 轮节），
3 项失败属沙箱边界，非源码缺陷。

**已知未完成 / 诚实边界**：正式 KMS 信任链（当前 `DEMO_SELF_SIGNED`）、L5 法律意见与逐项 SPDX
（当前 `NOT_RENDERED` / `UNVERIFIED`）、跨真实物理机字节级复现、正式 L6 性能结论、
AST 节点级 provenance（当前做到 token 级 + 规则级）。法律与供应链结论需外部主体，本仓库不伪造。

## 本轮已经落地

- **问题族一 · 图着色**：Native DFS + Z3 + OR-Tools CP-SAT 三条执行路径，三路径差分、100 实例回归
- **问题族二 · 关系可达性**：独立语义契约、Native BFS、Floyd–Warshall 独立验证器、
  **Soufflé 2.5 真实 Datalog 执行**、双路径差分、100 个随机有向图一致、可重放 Bundle
- **Soufflé 从 UNVERIFIED 转正**：官方 release 资产被出网策略拒绝，改从官方 tag 源码 +
  Ubuntu 镜像在用户态编译出可执行文件；G3 安装/运行/读结果/错误态四项全过，G4/G5 通过
- 独立验证器不复用后端 lowering；SAT 标 V1，UNSAT 须独立佐证才标 V4
- Experiment Bundle（原子提交 + SHA-256 校验）、元数据索引、Markdown 报告
- G6 供应链：精确版本锁 + 全闭包 wheel SHA-256 + CycloneDX 1.6 SBOM + 原生/vendored 二进制清单 +
  确定性制品 + SHA256SUMS + Ed25519 演示签名 + NOTICE
- **阶段 I 工作包**：`worker-protocol/1.0` JSONL 协议、进程组生命周期与超时收割、
  psutil 资源观测（缺失诚实降级）、Artifact 原子提交与篡改检测；
  Soufflé Adapter 已切到统一 Worker Runner，双路径差分未回退
- **L0 门禁已接入**：ruff 0.17.6（408 规则，`--ignore EXE002`）0 项；**当前树的权威类型检查证据是 `spikes/round36/mypy_strict.txt`（严格口径 47 文件 0 项，锁定 mypy 1.18.2 真跑，版本登记于 `round36_code_rigor.json` 的 `mypy_version`，第 54 轮起由审查器自己产生并经测试断言）**。`l0_static_check.json` 的 `current.mypy_1_18_2` 那段（24 文件、无 `--check-untyped-defs`）是第 18 轮弱口径历史快照，第 55 轮起显式标注 `WEAK_SCOPE_HISTORICAL_SNAPSHOT_ROUND18`，不再以「当前」名义呈现（第 16 轮基线 213/27 与 5 份原始输出原样保留）。52 项 EXE002 是 virtiofs `0o777` 环境伪告警，显式排除并留证；26 行 noqa 为逐行附理由的文档化抑制；门禁同时锁定证据哈希与源码树指纹，源码树与证据不一致即拒绝打包（第 17 轮收尾加固）
- **归因修正 + 独立 userland 验证**：解包慢不是 proot 的锅（virtiofs 不支持 hard link，
  换 overlay2 从 150 s → 1.2 s）；官方 2404 二进制在独立 Ubuntu 24.04 userland 内
  G3 四项 + 三方差分 PASS。跨内核维度仍 UNVERIFIED（qemu 四项前置全缺）
- **SBOM 输入补齐**：OR-Tools `Dependencies.txt` + 13 份上游 LICENSE、
  OpenTUI 16 份内嵌许可原文 + 2 份 lock；自动 SPDX 判定实测不可靠已废弃，
  全部 `REQUIRES_MANUAL_REVIEW`，L5 仍 UNVERIFIED
- **官方 2.5 release 校验链 VERIFIED**：用户代下全套 7 资产，`sha512sum -c` 6/6 OK、
  字节与双源清单逐项一致；官方 deb 二进制与 vendored 构建行为差分 PASS。
  **不替换运行期二进制**，跨机器字节级可复现仍 UNVERIFIED
- **本机可复现性第一层 PASS**：锁文件自足、证据无绝对路径泄漏、
  7 组环境扰动（含从零重装到第三依赖路径）制品字节一致；跨真实机器仍 UNVERIFIED
- **G6 原生二进制分层审计**：`native_inventory.json` 含 118 个 wheel 原生文件
  （含 OR-Tools `.libs/` 99 个带版本后缀库）与 4 个 vendored 二进制；
  `native_component_audit.json` 分五层，L5 静态链接组件许可证仍 UNVERIFIED
- 稳定 CLI（无 TTY 可运行，含 `worker-run`）、Evidence Card ×5（含 OpenTUI / Lark 两张 G3 未接入卡）、测试金字塔 L1–L5 用例

> ⚠️ 状态语义一：CP-SAT 在无目标模型上返回的 `OPTIMAL` 只表示模型求解完成，
> **不等于**图着色最小色数最优性证明。本平台一律映射为 `SAT`，绝不升级为 `OPTIMAL`。
>
> ⚠️ 状态语义二：Soufflé 输出的是**可达关系集合**，不是路径见证。平台侧用确定性 BFS
> 把结果补成契约要求的 `path`，并在 `solution` 中标注 `witness_source`，不伪装成后端求解结果。
>
> ⚠️ 供应链边界：Soufflé 是工程内自带的用户态编译二进制，不是官方 release `.deb`；
> 官方 `sha512sum.txt` 未取得、二进制内嵌第三方组件清单与跨机器可复现构建仍 **UNVERIFIED**。

## 明确未开工（按 v1.7 基线后移）

clingo、egglog、DuckDB/Parquet、OpenTUI/TUI、Lark DSL 与 Token Explorer（G3 核验完成、未接入）、插件 SDK、
六层缓存、工作站级调度、NUMA、多用户服务、科学计算扩展、L6 性能/扩展性测试、
二进制内嵌第三方组件审计、跨机器可复现构建与正式发布信任链（KMS/硬件密钥）。
历史章节与图片中出现的这些组件属于中长期路线，不代表当前版本。

## 运行

```bash
# 供应链与发布门禁（先跑一次）
python tools/sbom.py
python tools/generate_benchmark_manifest.py
python tools/g6_release.py
python tools/verify_release.py

PYTHONPATH=src python -m polyglotlab.cli doctor
PYTHONPATH=src python -m polyglotlab.cli compare examples/map-coloring-001.json
PYTHONPATH=src python -m polyglotlab.cli reach-run examples/reach-chain-001.json --backend souffle
PYTHONPATH=src python -m polyglotlab.cli reach-compare examples/reach-chain-001.json
PYTHONPATH=src python -m polyglotlab.cli refs souffle
PYTHONPATH=src python -m polyglotlab.cli worker-run examples/reach-chain-001.json
PYTHONPATH=src python spikes/souffle_install_spike.py
PYTHONPATH=src python -m pytest
```

> 施工沙盒的 user site-packages 会在会话间重置；若 `python -m pytest` 提示缺包，
> 按 `requirements.lock.txt` 重装精确版本即可（已验证重装后全量回归仍通过）。

## 门禁

`AGENTS.md` 写入 Research First 提示模板；`backend-references/*.yaml` 为各后端的 Evidence Card；
`spikes/` 保存最小 spike 与真实运行日志。任何新后端必须通过 G0–G6 才可写入主依赖锁文件；
G3 未通过时按基线三延长周期，不压缩验收、不伪造多路径结论。
- **第 18 轮代码严谨度**：新增 `src/polyglotlab/checksums.py` 统一三处校验清单（Bundle / Artifact / 独立验签）的行解析与路径安全；畸形行、绝对路径、`..`、非法哈希一律明确 FAIL 而非崩溃或越界读文件。修正 `assert` 守卫与 JSONL 句柄泄漏。独立验签脚本保持不依赖运行时锁，靠回归测试守住两套实现同规则。
- **第 19 轮 L5 输入台账**：`tools/build_l5_inputs.py` 把 OR-Tools 19 项版本声明、13 份上游 LICENSE、`bun.lock` 749 包、`Cargo.lock` 204 crate、OpenTUI 16 份内嵌许可原文结构化为 **988 条**逐项可复核台账，一律 `REQUIRES_MANUAL_REVIEW`。`Cargo.lock` 不含 license 字段、cargo deny/about 未跑，故不填任何许可证；**L5 仍 UNVERIFIED**。另在新快照上按第 12 轮口径复验 10 组环境扰动，全 SAME。
- **第 20 轮自行下载**：18 文件 / 122.5 MB 全部自行取得（未由用户代下）。Node v26.4.0 路径实测为 `RUNTIME_UNSUPPORTED`（engines 满足但 FFI 未实现，负例假通过留案）；qemu 6.2.0 TCG 成功启动 **6.8.0-155-generic** guest（宿主 6.6.69），跨内核 guest 启动 PASS。`regen_cross_kernel` 仍 `NOT_EXECUTED`。详见 `docs/第二十轮_自行下载与跨内核启动.md`。
- **第 21 轮版本控制**：工程已纳入 git（`core.filemode=false` 应对 virtiofs `0o777`，`safe.directory` 应对 nobody/box 属主差异）。本地自签名私钥 `.gitignore` 首条排除，仓库元数据不进发布制品。git 解决源码/证据版本化与回滚，不解决 `/tmp` 重置——真相源是 `requirements.lock.txt`。详见 `docs/环境规范_批量IO与跨内核分工.md` 第 21 轮补记。
- **第 22 轮离线环境引导**：实测 pip 装到 virtiofs 直接 `rc=2 [Errno 1]`（utime/hard link 不支持），且 444 MB 散装依赖放不进 500 MB 配额，故持久层只放单个 133 MB `runtime.tar.zst`，运行时仍在 overlay2。`tools/bootstrap_env.sh` 在环境重置后离线解包恢复（7.75 s，对比 pip 重装 22.3 s）；真相源仍是 `requirements.lock.txt`，归档不入库、不进制品。用法：`eval "$(sh tools/bootstrap_env.sh)"`。
- **第 23 轮默认预算修正**：第 22 轮把 Soufflé flaky 挂起的理由（「改默认预算会让故障注入失真」）经核实是错的——所有 TIMEOUT 故障注入用例都显式传 `timeout_ms`，契约也未规定 5000。真因是 virtiofs 小文件抖动（20 个写+删 6.5 s）叠加 Worker 单次 2.0–2.2 s、5 s 预算余量过薄。新增 `DEFAULT_TIMEOUT_MS=15000` 并让 CLI 五处共用，TIMEOUT 映射规则一字未动；`tests/test_worker.py` 追加 2 例守住解耦。另在模拟完整重置（删运行时 + 删 HOME git 配置）后重跑全量回归，证明重置已不影响工程。

## 第 33 轮：白皮书第三层补全（2026-12-09）

> 上方「明确未开工」是第 26 轮快照，按只追加不改写保留；本节为实时状态。

- **六范式 6/6**：ASP 由 `clingo 5.8.3` 真实接入（`adapters/clingo_adapter.py`，第四路径，
  不并入默认三路径差分）；等价饱和由 `layers/egraph.py` 平台自研最小 e-graph 工作台提供。
  `egglog 14.0.0` 按 43.6 撤回，未进锁文件，运行时已移除，证据见
  `backend-references/egglog_withdrawn.yaml`。
- **43 章 22 个工作包**全部有可运行实现：II-B/C/D、III-C/D、IV-A/B/D、V-A～V-E
  （一维 Poisson 有限差分，含解析解/残差/收敛阶/可复现 Bundle）。
- **26.1 v1.4 验收清单 11 条**全部有实现：Semantic Observatory、Adapter SDK、
  Benchmark/Dataset Manifest、Counterexample Laboratory、六层缓存、性能分阶段、仓库边界。
- **24 章实验数据仓库**：`duckdb 2.0.1` SQL 聚合 + `pyarrow 26.0.1` Parquet round-trip。
- **46 章组件状态机**：六态 + 合法迁移拒绝，18 个组件真实状态。
- **L6 框架**：受控重复测量 + 44.4 声明完整性检查；**仍不发布任何性能结论**。
- **7.2 文本工作台**：`l3 workbench` 输出四面板快照，明确标 `TEXT_WORKBENCH_NOT_OPENTUI`；
  真交互式 OpenTUI 仍未接入。
- 统一入口：`PYTHONPATH=src python -m polyglotlab.cli l3 <action>`，14 个 action。

仍未开工（白皮书明确排除或需外部条件）：真交互式 TUI、FEniCSx/OpenFOAM/LAMMPS、
多用户服务与集群调度（v1.5/v1.6 明确排除）、跨真实机器可复现、L5 逐项 SPDX、
KMS 信任链、正式 L6 性能结论。详见 `docs/第三十三轮_第三层补全.md`。

## 第 34 轮：真交互式 TUI（OpenTUI Core / Bun）

> 第 33 轮「明确未开工」里的 TUI 项在本轮结清；上方快照按只追加不改写保留。

- **唯一 TUI 框架**：`@opentui/core 0.9.17` + **Bun 1.4.0**（7.3 首选路线）。
  Node v26.4.0 路径实测 `RUNTIME_UNSUPPORTED` 的负例原样保留，不外推。
- **进程边界**：`polyglot rpc` 是 Python Compute Core（JSON Lines over stdio，
  request_id / event_type / progress / diagnostic / cancel）；`polyglot ui` 进 TUI。
  TUI **不承担求解、IR 语义或后端适配逻辑**。
- **真交互**：`Tab`/`1-4` 切四面板、`↑↓`/`jk` 选后端、`Enter` 执行 run/compare、
  `r` 刷新、`c` 取消、`q`/`Esc`/`Ctrl+C` 退出。pty 实测键盘驱动、
  SAT 与 comparable 回屏、`ESC[?1049l` / `ESC[?25h` 终端恢复、无孤儿进程。
- **生命周期**：所有退出路径 `destroy renderer → await renderer.closed → 停进程树`。
- **无 TTY 明确降级**：`polyglot ui` 返回 `NO_TTY`（exit 2），普通 CLI 子命令仍可运行（9.1）。
- **供应链**：`tui/bun.lock` exact + integrity、frozen install 字节不变；
  16 份内嵌许可原文归档 `third_party/opentui_licenses/`；`node_modules/` 不入库不进制品。

```sh
cd tui && bun install --frozen-lockfile && cd ..
PYTHONPATH=src python3 -m polyglotlab.cli ui    # 需真 TTY
bun tui/src/headless.ts                         # 无 TTY 帧断言
python3 -m pytest -q tests/test_tui.py          # 协议 + pty 真交互
```

详见 `docs/第三十四轮_真交互式TUI.md` 与 `backend-references/opentui.yaml`。

## 第 35 轮：干净树可复现重放 + 44.4 字段清单

> 用户「继续」。上方快照按只追加不改写保留。**本轮不发布任何性能结论。**

- **修掉一个真实缺陷**：干净树重放发现制品夹带 3 份未入库的派生文档
  （`SBOM.md` / `NOTICE.md` / `native_component_audit.md`），它们被
  `.gitignore` 排除却漏出 `EXCLUDE_FILES`，导致「只能靠本机残留重建」。
  已补进排除清单，并强制「制品成员 ⊆ 入库文件」。
- **干净树重放**：`tools/clean_room_replay.py` 用 `git archive HEAD` 导出隔离树，
  同解释器重建制品，验 L0 门禁、两次构建字节一致、与主仓制品比对。
  **同机 / 同解释器 / 干净源码树**，不冒充跨真实机器 / 跨架构。
- **44.4 字段清单**：`tools/l6_env_manifest.py` 把性能声明模板的 15 个字段
  逐项标成 `AVAILABLE`(9) / `UNAVAILABLE`(1) / `NOT_CONDUCTED`(5)，
  读不到的不伪造、没做实验的不填占位数字；输出确定性，进制品。
  `gate: L6_NOT_CLAIMED`、`performance_conclusion: NONE`。
- **没动**：KMS 仍 `DEMO_SELF_SIGNED`、L5 逐项 SPDX 仍 `UNVERIFIED`、
  跨机器仍 `UNVERIFIED`、lark 仍 `SPIKE`、Token Explorer 无完整 token stream
  （v1.7 基线明确后移，不为「继续」擅自翻案）。

```sh
python3 tools/l6_env_manifest.py
python3 tools/clean_room_replay.py
python3 -m pytest -q tests/test_round35.py
```

详见 `docs/第三十五轮_干净重放与L6字段清单.md` 与 `spikes/round35_coverage.json`。

## 第 36 轮：严谨代码审查 与 开源依赖三层溯源

> 用户要求「代码严谨度严格审查、开源项目搜索极其严谨」。上方快照按只追加不改写保留。

- **抓到并修复 L0 证据过期**：旧证据写 mypy `0 / 24 文件`，真跑严格口径
  （`--check-untyped-defs`，41 文件）曾有 **15 个类型错误**。全部真修，
  **不用 `# type: ignore`**；egraph 的 `args` 标注按实现改为 `tuple[int, ...]`。
- **审查工具** `tools/code_rigor_audit.py`：mypy / ruff 四口径 / AST 白皮书纪律 /
  契约一致性 四类可复放；容错降级允许但**必须逐条登记理由**，未登记即 FAIL。
  gated ruff 0、AST 未登记豁免 0。
- **开源三层证据** `tools/license_evidence.py` → `supply_chain/license_evidence.json`：
  L1 本地 dist-info 一手元数据 32 项（随 wheel 哈希固定）、L2 归档原文 35 份带 SHA-256、
  L3 联网官方声明 + 变更节点 7 项。独立 21 轮联网溯源报告入库
  `docs/第三十六轮_开源依赖溯源核验.md`。SCIP 8.0.3 许可变更取得 ZIB 官方原文。
- **写死的边界**：`spdx_determination: LEFT_BLANK_BY_DESIGN`，L5 仍 `UNVERIFIED`，
  信任链仍 `DEMO_SELF_SIGNED`，不把推断升级为官方声明、不把读不到写成不存在、
  不发布性能结论。

```sh
python3 tools/license_evidence.py
python3 tools/code_rigor_audit.py
python3 -m pytest -q tests/test_round36.py
```

详见 `docs/第三十六轮_严谨审查与开源溯源.md` 与 `spikes/round36_coverage.json`。

## 第 37 轮：解决全部问题（纠正「外部条件」的过度保守）

> 上方快照按只追加不改写保留。用户「你来解决全部问题」后逐项复核，
> 发现第 36 轮把六件本机能做的事打包成了外部条件。

- **L5 逐项判定落地**：32 项 Python 组件逐项转录维护者声明（31 带 SPDX，
  `duckdb` 留空）；40 份归档原文逐文件文本指纹（36 命中、4 混合不硬填）；
  **16 份 OpenTUI 内嵌 LICENSE 与 `FFMPEG-SOURCE.md` 本来就在本地**，不需「等 tarball」。
  `legal_opinion: NOT_RENDERED`，静态链接完整清单仍 `PARTIAL_NOT_FULL_REBUILD`。
- **符号级二进制实读**：`readelf -d/-r` + `nm -DC` 对已发布 wheel 判定
  Gurobi/Xpress 为 dlopen 适配层、**GLPK 为 protobuf 参数消息（非本体非桩）**、
  Soplex 未构建、SCIP 随 wheel、Eigen/pybind11 header-only 符号证据。
- **外部签名接收链路**：三文件即切换外部信任根，模拟外部密钥对端到端
  9 例（1 正向 + 8 负向）全对；`trust_level` 仍 `DEMO_SELF_SIGNED` 不冒充。
- **跨机器零准备**：`PolyglotLab_跨机器一键重放包/` 含 309 成员逐成员哈希与
  `replay.sh`；架构拆成「源码归档 VERIFIED 无关」/「4 ELF+6 包 X86_64_ONLY」。
- **L6 受限观测**（用户指令视为 44.4 的授权例外）：预热 2 / 重复 9，
  44.4 字段填实；结论 `SANDBOX_ONLY_OBSERVATION_NOT_GENERALIZABLE`，
  排名 `NOT_PUBLISHED`，不承诺 SLA。

真实剩下的只有物理/密码学事实：信任根签发主体、另一台物理机、非 x86_64
执行、全量重建链接图、密钥治理证据。详见
`docs/第三十七轮_解决全部问题.md` 与 `spikes/round37_coverage.json`。

## 第 38 轮：主项目协议 AGPL-3.0

> 上方快照按只追加不改写保留。用户：「协议使用AGPL-3.0」。

- 按 SPDX 规则落为 **`AGPL-3.0-only`**：`AGPL-3.0` 这个短标识符自
  License List 3.0 起已弃用，GNU 官方要求明确 `-only` / `-or-later`；
  用户未指定「或更新版本」，取最小授权。`AGPL-3.0-or-later` 记 `NOT_SELECTED`，
  切换方式写在 `supply_chain/primary_license.json`。
- 根目录 `LICENSE`：AGPL-3.0 全文 34020 B，`SHA-256 d8a6cc31…`，取自
  SPDX 官方文本库；与 GNU 官方 `agpl-3.0.html` 的 §13 首段做逐字规范化比对，
  5 项校验全过（gnu.org 的 .txt 直链在本沙盒 403，如实记录）。
- **只适用于自研源码 / 文档**：32 个 Python 组件、`third_party/` 40 份上游
  LICENSE 原文、vendored 二进制与 6 个官方 deb/rpm **全部保持原许可，
  不重新许可、不覆盖**；测试会检查这一点。
- `legal_opinion: NOT_RENDERED`、`compatibility_assessment: NOT_RENDERED`：
  不出具合规或兼容性结论。§13 网络交互源码提供义务作事实转录；
  内部研究 / 不对外分发的 B 定位不变。
- CycloneDX 主组件标注 SPDX；`g6_release` 六项校验缺一拒打包；
  `claim_gate` 新增 4 字段 + 4 诚实项；`tests/test_round38.py` 12 例。

详见 `docs/第三十八轮_主项目协议AGPL-3.0.md`。

## 第 40 轮：第三层完结（后移 / 排除 / PROPOSED 全部收口）

> 上方快照按只追加不改写保留。用户：「把没做完的第三层做完」。

- **lark `INTEGRATED`（G4–G6）**：正式 `graph-coloring/decision` 文法、
  `load_problem_dsl()` 并列入口、`l3 dsl`；**36 个语法 token 完整位置化流**
  （切片回验 + 独立行列重算，0 violations）、Token Explorer、Bundle 内嵌
  JSONL+SHA-256、G5 与 JSON 的 IR 语义差分、G6 本就在 lock/SBOM。
  **未引入新包，DSL 不取代默认 JSON 格式**。
- **8 个 `PROPOSED` 清零**：`/var/tmp` 逐个真实安装 + G0–G3 最小 spike，
  8 张证据卡；cvc5 1.5.0 按 wheel 内真实 `TermManager` API 修正后真跑出 `sat`；
  零候选写入 `requirements.lock.txt`；`egglog` 43.6 撤回案复核维持 `REJECTED`。
- **阶段验收 `1/5 → 5/5`**：31/31 判据（并发/取消/异常/磁盘满注入、准入、
  fuzz+缩减、原始 run 重算排名、领域契约）；43.6 不以接入库数量替代；
  磁盘满明确标 `SIMULATED`，不等于生产 SLA。
- **三领域独立 Adapter 契约**：FEniCSx / OpenFOAM / LAMMPS 各有
  方程/单位/离散/验证/停止条件 + 纯 CPU 参考实现（收敛阶 2.0005、
  FVM 守恒残差 3.6e-15、弹簧链残力 8.9e-16）。实现标
  `REFERENCE_PURE_PYTHON_NOT_NATIVE_STACK`，**不冒充 HPC 原生栈已接入**。
- **产品边界守卫**：15 项排除项从文档陈述变成机器可校验 `OUT_OF_SCOPE`
  （`guard` / `assert_in_scope`），未知能力不默认放行。
- 组件快照：`9 INTEGRATED / 8 ACCEPTED / 0 PROPOSED / 0 SPIKE / 1 REJECTED`。

仍剩 8 类外部事实（KMS 签发主体、L5 法律意见与全量链接图、另一台物理机、
正式 L6 结论、三套 HPC 原生栈、MiniZinc driver、真实故障演练、lark 可选能力）。
默认求解路径、AGPL-3.0-only 主项目协议、B 定位与全部历史证据链未动。详见
`docs/第四十轮_第三层完结.md` 与 `spikes/round40_coverage.json`。

## 第 41 轮：剩余 8 类事实推到本机极限

> 上方快照按只追加不改写保留。用户：「就现在这个项目还缺什么？全部做了呗」。

- **真实故障演练**（`fake_injection_count=0`）：`/dev/full` 内核真 ENOSPC(28)、
  `RLIMIT_FSIZE` 真 EFBIG(27)、空指针真 SIGSEGV(-11)、真超时与排队 Future
  真取消、Bundle 写路径 ENOSPC 显式上抛。第 40 轮的 `SIMULATED` 被真实
  内核/进程错误取代；集群故障仍属 46 章边界，不伪装演练。
- **L6 真测**：20 次/后端重复 + 3 次预热，中位数/标准差/p95/bootstrap 95% CI；
  `performance_conclusion=NONE`、`SANDBOX_ONLY`、不发布排名与 SLA。
- **lark 可选能力全实测**：5 种解析策略全 PASS、standalone 真生成 130201 B
  并编译、save/load 往返、两层溯源对照；4 个 extras 未装未审计并封口。
  `CYK`/歧义用独立小文法，不冒充正式 DSL 文法支持。
- **L5 全量链接图**：`readelf`/`nm` 实扫全部 116 个 `.so`，逐文件哈希与
  NEEDED 边；`legal_opinion=NOT_RENDERED` 不变。目标机契约 +
  `tools/target_verify.py` 一键预检（本机自检不冒充第二台物理机）。
- **KMS / 原生栈 / driver**：外部签名接收通道复核 + 模拟密钥切换演练 +
  KMS 接入契约（不改 `DEMO_SELF_SIGNED`）；4 个外部栈环境变量注入契约，
  缺失 `NOT_AVAILABLE`、mock 注入验通道、系统二进制实测 NOT_FOUND 封口。
- **第 39 轮复核点**：`/var/tmp` 为 `PARTIAL_PERSISTENCE`（runtime 留住、
  marker 与探针目录被清），持久层 208 MB 归档仍是兜底。

仍缺 7 类**外部事实**：真 KMS 私钥、L5 法律意见与构建机链接图、第二台
物理机、正式 L6 发布、三套 HPC 原生二进制、MiniZinc driver、真实集群故障。
它们缺的是物理/法律/外部主体条件，不是本机代码；每项都已给实测封口证据与
一键对接契约。详见 `docs/第四十一轮_剩余项封口.md` 与
`spikes/round41_coverage.json`。

## 第 42–47 轮：对抗审查、冻结决定与不成熟代码盘点（2026-12-10 ~ 12-11）

> 上方快照按只追加不改写保留。本节是截至第 47 轮的实时状态；版本与声明均按实测口径陈述。

- **第 42–43 轮 对抗性严谨审查**：不信任上一轮全绿结论，先列可证伪假设再逐条实测
  （验签覆盖范围、验证器是否读自己写的文件、制品是否含私钥、测试是否被 skip、
  接收方能否真验签），证伪项也留痕。修复了「声明与旧快照自洽但过期」的自证循环：
  `claim_gate.py` 改为从原始证据重算声明，任一不符拒打包。
- **第 44–45 轮 不成熟代码盘点**：对 `src/`/`tools/`/`tui/`/`tests/` 全量扫描占位标记，
  按 A 成熟复用件 / B 真占位 / C 设计自研件三分类处理。
- **第 46 轮 A 类集成收口（方案 A 冻结）**：egglog 维持 `REJECTED → SPIKE`，
  MiniZinc/OpenFOAM/LAMMPS/FEniCSx 四栈保持独立 Adapter 候选，均**不进默认路径、
  不进 `requirements.lock.txt`**。理由：四栈属白皮书阶段 V 独立领域（CSP/CFD/MD/FEM），
  与默认路径的图着色三路径 + 可达性双路径非同一问题族，塞进默认路径是架构错误。
- **第 47 轮 GitHub 成熟方案替换**：遵循「不成熟功能不由 AI 自行编写、先复用 GitHub
  已验证实现」原则；正式文法解析用 `lark 1.3.1`（36 token 位置化 ledger），
  展示层用现成 `@opentui/core`（Bun 1.4.5），运行时探针 `token_probe.ts` 直接复用
  `l3 dsl` 能力，不另写解析器。当前 `claim_gate` 36 字段 PASS，源码树指纹 `c3608de…`。

**声明口径（诚实边界）**：施工机自述 `417 passed / 0 failed`，隔离为唯一口径的
`src/tools/tests/spikes` 下 `.py`。在独立 Docker 隔离环境（audit-runner，非 root、
断网）重算为 **410 通过 / 3 失败 / 4 跳过 / 0 错误**；3 项失败全属沙箱边界（无
`/dev/kvm` 致跨内核预检如实报 `ABSENT_TCG_REQUIRED`、容器 glibc 2.41 ≠ 宿主快照
记录值），非源码缺陷。正式发布信任链（KMS/硬件密钥，当前 `DEMO_SELF_SIGNED`）、
L5 法律意见（`NOT_RENDERED`）、跨真实物理机字节级复现、正式 L6 性能结论、
AST 节点级 provenance（当前做到 token 级 + 规则级）仍未验证。
详见 `docs/第四十六轮_A类集成收口与冻结决定.md`、
`docs/第四十七轮_不成熟代码盘点与GitHub成熟方案替换清单.md` 与
`docs/大创申报材料框架.md`。

## 第 48 轮：解冻换规则 + 一条命令重建活证据（2026-12-12）

> 依据第二轮独立评审，最高优先级「干净克隆能跑通」，并把「诚实」变成可重复执行的命令。

- **`rebuild_evidence.py` 一条命令重建活证据**：环境预检 → ruff → pytest（JUnit 权威计数）→
  声明树指纹 → 诚实边界 → 写 `claims.json` → `claim_gate --claims` 自校验。
  本机实测 `REBUILT` + `self_check PASS`；版本低于 lock 目标时如实标注 `WARN` 不阻断证据计算。
  声明由脚本从原始事实重算，RED 不粉饰。
- **干净克隆 skip-with-reason**：11 个依赖 git-ignored 制品的测试改为带理由跳过，
  诚实语义断言（UNVERIFIED 不转正、私钥不入库、排除规则）永远跑，不靠制品存在才成立。
- **6 个 bug 行为级修复**（egraph 恒假守卫 / scheduler 空资源误判 / fuzz 按值删重复 /
  clingo 异常误映射 / verify_bundle 坏 JSON 崩溃 / rpc.compare 缺门禁），
  9 个回归测试锁死，见 `tests/test_defect_fixes_48.py`。
- **冻结源码树指纹**：L0 门禁 / 回归 marker / 验收声明三处随本轮 `.py` 改动重建，
  用真实全绿日志经 `mark_regression.py` + `claim_gate --build` 绑定。修复门禁自身 4 个真实
  缺陷（mismatch 结构、日志路径绑定、JUnit 状态键冲突、派生声明自指扫描）。
- **口径澄清**：`mypy_1.18.2_final.txt` 是第 18 轮弱口径历史快照（24 文件）保留原值，
  当前严格口径 47 文件由 `round36/mypy_strict.txt` 承担；EXE002 环境伪告警两种环境都登记。
  第 54 轮：严格口径证据改由审查器在锁定版本环境真跑生成并登记 `mypy_version`（第 53 轮
  曾用本机 2.4.1 代跑，评审指出后已按锁定口径重绑）。

本轮实测 **427 收集 / 391 通过 / 36 跳过（带理由）/ 0 失败**，ruff 0 findings，
`claim_gate` / `verify_claims` / `check_regression_marker` 全 PASS，源码树指纹四处一致。
详见 `docs/第四十八轮_解冻换规则与证据重建.md`。

## 第 49 轮：UNSAT 机检证书 G3 最小 spike（2026-12-12）

> 去玩具化第一步。验证「求解器出 DRAT 证明 + 独立检查器验证」替代穷举的可行性。

- **链路跑通**：DIMACS 真实图 DSJC125.5（125 节点/3891 边）k=3 UNSAT，CaDiCaL 1.7.3
  输出 1416 字节 DRAT，drat-trim 独立验证 `s VERIFIED`（core 仅 28/11798 子句）；
  DSJC125.1 k=12 SAT，witness 经项目 `verify_solution` 逐边 PASS。
  3^125 ≈ 10^59 赋值穷举不可行，证书 0.041 秒验完。
- **反例守卫**：删证明前 5 行 lemma → `s NOT VERIFIED`（rc=1），证明检查器有判别力。
- **来源可信**：CaDiCaL 来自 Ubuntu noble deb（MIT）；drat-trim 来自 DRAT 提出者
  `marijnheule/drat-trim` tag v05.22.2023（MIT，源码 tarball 哈希固定）；
  实例来自 CMU COLOR 数据集镜像。二进制/数据集逐项 SHA-256 见
  `third_party/SHA256SUMS.cadical_drat.txt`，重建配方见 `third_party/BUILD_cadical_drat.md`。
- **诚实边界**：两张 Evidence Card（`cadical.yaml` / `drat_trim.yaml`）标 G1/G2/G3 PASS；
  上游 tag/commit SHA 未核验项、L5 原生二进制内嵌组件审计仍 UNVERIFIED 如实登记；
  不发布性能结论；**本轮仅 G3 spike，未接入 G4 Adapter / G5 差分 / G6 锁文件，
  契约 `not_in_scope` 未改**，不把 spike 写成已集成能力。

详见 `docs/第四十九轮_UNSAT机检证书G3 spike.md` 与 `spikes/drat_certificate_spike_result.json`。

## 第 55 轮：证据链诚实性修复 + 一条命令重建账本（2026-12-14）

> 承接第 54 轮评审的 7 处修复清单。前两处优先：一处会把干净克隆弄红，一处会把下一次重跑弄红。本轮不改任何已发布的机检结论（k=3..10 UNSAT 已证、k=11/12 TIMEOUT 如实记）。

**1. 跳过条件收紧（共享守卫）**：新增 `tests/binary_guards.py` 的 `require_cadical_binary()`，只认 health_check 返回 `BINARY_MISSING*`（文件不存在）为干净克隆边界并带原因 skip；二进制存在但哈希不符 / 不可读 / 跑不起来一律 `assert ok` 失败，CI 上看得见。原先在两个 RPC 测试里各自实现的宽跳过已删除并统一引用此守卫。`health_check` 的 `SHA256_MISMATCH` / `BINARY_UNREADABLE` / `BINARY_EXEC_FAIL` 三种非缺失原因均走失败分支（见 ` CadicalAdapter._check_bin` 与 `health_check`）。

**2. 11/12 色测试按结论分支断言**：`tests/test_round54_k11_k12_probe.py` 删除写死的 `timeout_limit_seconds == 1800` 与「当前结论是超时」前提，改为 `_assert_honest_probe()` 按五种结论（TIMEOUT / PROOF_GENERATED / CHECK_TIMEOUT / UNSAT_CERTIFIED_TAMPER_OK / CHECK_FAILED）分别断言：求解超时不得有检查 / 守卫记录，已证明必须检查通过与守卫拒绝两样齐全。结论日后变化不破坏本文件。

**3. 互引字段核对哈希**：`annotate_cross_ref()` 拷贝加长检查结论前先比对 `instance_sha256` 与工具哈希，不符记 `STALE_MISMATCH` 且不拷结论；旧记录无工具哈希时如实记 `UNAVAILABLE_IN_LONGCHECK_RECORD`，不假装核对过。三个新测试覆盖实例不符 / 工具不符 / 工具字段缺失三种情形。

**4. 11/12 色结果补两字段**：`drat_k11_k12_result.json` 顶层加 `execution`（两路重叠 60.9s、`OVERLAPPED` 模式），每级加 `partial_proof_disposition`（约 7.8/8.9GB 截断证明记 `DELETED_FROM_WORKDIR`，只留字节数）；新增 `stage_cleanup` 从时间戳反推重叠、删仓外截断证明。

**5. 溯源措辞与守卫副作用**：`dsjc125_5_provenance.json` 把「DSJC125.9 官方原件同口径」改为「下载比对时观察到」并登记哈希与文件头；把「头按有向弧计数」标为未查证解释，事实只写「头声明边数是 e 行数的两倍」；守卫放行口径记 `DECLARED_TWICE_PARSED` / `DECLARED_EQUALS_PARSED` 并显式登记副作用（已知实例靠哈希守卫，未知文件需自行溯源）。解析函数改名 `parse_dimacs_col_with_header()` 返回 `(n, edges, admission)`。

**6. 静态检查口径**：`l0_static_check.json` 的 `current.mypy_1_18_2`（24 文件、无 `--check-untyped-defs`）标 `WEAK_SCOPE_HISTORICAL_SNAPSHOT_ROUND18`；严格口径 `current.strict_mypy_current` 指向 `spikes/round36/mypy_strict.txt`（47 文件 0 项，锁定 mypy 1.18.2，`round36_code_rigor.json` 登记版本）。README 首屏不再以 24 文件作「当前」。

**7. 一条命令重建账本**：新增 `tools/rebuild_ledger.py`，把第 53 轮文档的 6 步固化为一条命令——锁定 mypy 真跑 → 从原始事实重算 L0 树指纹 → 临时 deselect 3 个账本自指测试引导全绿日志（临时文件 + 原子替换）→ `mark_regression` → `claim_gate --build` → `rebuild_evidence` → 全量确认。四份账本树指纹统一到实测值（旧链 `619f9ced…`/129 文件，新链声明树 `d9ac9962…`/135 文件），不再手改。

**实测门禁（第 55 轮）**：pytest `502 tests / 472 passed / 30 skipped / 0 failures / 0 errors`（JUnit 权威计数，30 项跳过全部带理由）；ruff 0.17.6 全量 0 项；严格 mypy 47 文件 0 错（mypy 1.18.2）；`claim_gate --claims` PASS、`check_l0_gate` PASS、四份账本树指纹一致。（第 56 轮对回归日志解析与测试数有新修正，见文末第 56 轮节；本段保留第 55 轮当时实测值，按只追加不改写。）

**诚实边界**：本轮在 ruff 修复中定位并修正了两处第 55 轮引入的真实缺陷——`drat_k10_longcheck.py` 与 `drat_k11_k12_probe.py` 的 check 阶段仍引用旧函数名 `parse_dimacs_col`（改名后漏改，会 NameError），此前因 k10 已证、k11/12 TIMEOUT 未进该分支而未被测试覆盖，ruff 静态检查抓出；已改为 `parse_dimacs_col_with_header` 并取三元组前两项。skip 由 31→30 是实测口径变化，非把某项跳过改判为通过。**11 色以上未重新设计编码**：两级均跑满 1800s、被打断时进度统计几乎相同，只加预算能否跑完无依据。若利用颜色互换加对称性约束，检查的是加了约束的公式，从「加约束后无解」到「原图不能如此着色」多一步对称性论证且检查器不验证，届时不再是纯机检，证据须如实写明、编码核对函数须扩展并在小图重新核对；本轮未做此事。解析函数实现与实例文件本轮未重读，官方哈希比对沿用第 54 轮记录。

## 第 56 轮：重建脚本与证据口径的最后一轮诚实性修复（2026-12-14）

> 承接第 55 轮评审的「仍然待修清单」。本轮不改任何已发布的机检结论（k=3..10 UNSAT 已证、k=11/12 TIMEOUT 如实记），只修证据链自身的口径与可复现性。上一轮我曾据「已提交清单是 3.11.1」推出「正确跑法是 3.11」——这个推理是反的，它只说明以前都在 3.11 上跑。本轮据锁文件与代码事实纠正。

**1. 重建脚本去写死、绑定完整日志**：`tools/rebuild_ledger.py` 移除写死的 mypy 版本串与文件数（一律从 `code_rigor_audit.py` 真跑产物 `round36_code_rigor.json` 读回）、移除写死的自指测试名单（改用 pytest marker `ledger_selfref`，由 3 个测试自己声明、`--collect-only` 动态发现，新增/移除无需改脚本）。根治 `regression_passed=244`：引导阶段 deselect 自指测试只为打破鸡生蛋，账本 settle 后再跑**完整日志**原子写回并重新 `mark_regression` + `claim_gate --build` + `rebuild_evidence`。回归日志解析从「只数行首连续点、遇 skip 的 `s` 即断」改为按 pytest 进度行逐字符数 `.sFE`，得权威计数。

**2. 11/12 色测试的最后一处写死**：`test_probes_present_for_11_and_12` 原断言 `stage=="solve"`，改为按结论分支核对——求解期结论（TIMEOUT/SAT/PROOF_GENERATED）要求 solve，检查期结论（CHECK_TIMEOUT/UNSAT_*/CHECK_FAILED）要求 check。任一级日后推进到 check 阶段不再被误判失败。

**3. 互引缺实例哈希分支**：`annotate_cross_ref()` 此前在加长检查记录连 `instance_sha256` 都没登记时，既不比对也不标注就落进 AVAILABLE 照抄结论。现如实记 `UNAVAILABLE_IN_LONGCHECK_RECORD` 并在 note 限定效力（不得据此断言换实例后仍成立），`compared_fields` 不含 `instance_sha256`；新增测试覆盖该分支。

**4. bootstrap 解释器可注入**：`tools/bootstrap_env.sh` 的自检与三处 pip 重装原写死 `python3`——用 3.12 解释器起 pytest、但 PATH 里 `python3` 仍指向系统 3.11 时，脚本按 cp312 锁重装失败。现改为 `PYTHON_BIN="${POLYGLOTLAB_PYTHON:-python3}"`（默认兼容），`tests/test_round39.py` 的 `_sh` 前置当前解释器目录并注入绝对路径；新增守卫测试断言运行命令都引用变量、无裸 `python3 -c/-m pip`。

**5. manifest 口径（两份都存并标明来源）**：`l6_env_manifest.py` 原把 `sys.version` 直接写进 `python` 字段，导致 3.12 下重跑字节变化、确定性测试红，且「合锁」名不副实。现 `software_versions.python` 改为从 `requirements.lock.txt` 头部读目标版本 `3.12.12`（稳定、可核对、满足 ≥3.12），实际运行解释器 `3.11.1` 剥离到仓外快照 `runtime.interpreter_python` 并标明来源；新增测试钉住「python==锁目标、与锁文件一致、≥3.12、运行解释器不混入权威清单」。README 的「合锁环境」措辞改为如实口径：施工机 3.11.1 不满足锁目标 3.12.12，mypy 1.18.2 单独真跑但整体非按锁重建的 3.12 环境。

**6. 两处过期标注**：`l0_static_check.json` 的 `strict_mypy_current.generated_by` 去掉「第 54 轮重绑」轮次标注（第 55 轮又重跑过，改为轮次无关表述）；`round48_retest.strict_mypy_current=46` 与「本机 2.4.1」是第 48 轮历史值，按只追加不改写保留，由 `round55_ledger_rebuild.authoritative_strict_scope`（47 文件、1.18.2）作权威更正。

**实测门禁（第 56 轮，一条命令 `POLYGLOTLAB_MYPY=<锁定 site-packages> python3 tools/rebuild_ledger.py` 重建并确认）**：pytest `505 tests / 475 passed / 30 skipped / 0 failures / 0 errors`（JUnit 权威计数；较第 55 轮 +3 项）；ruff 0.17.6 全量 0 项；严格 mypy 47 文件 0 错（1.18.2）；`claim_gate --claims`、`check_l0_gate` PASS；四份账本树指纹一致（旧链 `622febbf…`/129 文件，新链声明树 `24abfacd…`/135 文件）；`regression_passed` 权威值 475（不再是退化的 244）。

**诚实边界**：30 项 skip 全部带理由（制品缺失、无 KVM、bun/duckdb 缺、lock 目标 3.12 而本机 3.11 等），非源码缺陷；skip 31→30 已用两提交独立 worktree 在同条件下逐条比对定位为环境/测试集合演化，非改判。本轮未重跑任何求解器证明，k=3..10 UNSAT 已证与 k=11/12 TIMEOUT 沿用既有证据；11 色以上仍不建议只加预算，若加对称性约束不再是纯机检、须另记。仓外宿主快照与截断证明属持久层生成物，不进制品。
