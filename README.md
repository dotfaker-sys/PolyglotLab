# PolyglotLab · 多后端可复现求解与独立验证研究原型

PolyglotLab 是一个把「科研结论必须可复现」当作软件工程问题来解的研究原型：
同一问题交给多个独立求解后端执行，对结果做差分与独立验证，并让**每一个对外声明
（测试数、许可证、制品、耗时）都能被第三方从原始事实重算校验**——算不出来的，如实标
`UNVERIFIED`，不猜、不编、不把推断写成结论。

当前覆盖两个问题族：**图着色**（判定）与**关系可达性**（判定）。

## 当前状态（as-of 2026-12-16，第 61 轮）

| 指标 | 实测值 | 依据 |
|---|---|---|
| 测试 | **590 tests / 569 passed / 21 skipped / 0 failures / 0 errors** | JUnit 权威计数；21 项跳过全部带理由（制品缺失/环境边界，非源码缺陷） |
| 类型 | mypy 1.18.2 严格口径 **57 文件 0 错** | `spikes/round36/mypy_strict.txt`（真跑证据） |
| 静态检查 | ruff 0.17.6 **0 项**（`--ignore EXE002`） | `spikes/round36/ruff_*` |
| 声明门禁 | `check_claim_gate = PASS` | `tools/claim_gate.py` |
| 后端 | 7 个：native-dfs / z3 4.15.3.0 / ortools 9.15.6755 / native-bfs / souffle 2.5 / cadical 1.7.3+drat-trim / clingo 5.8.3 | `polyglot doctor` |
| 中等规模基准 | DSJC125.1 k=2 三路径全 UNSAT（V4 机检）；planted-k5-n100 双路径 SAT（V1） | `benchmarks/results/medium_bench_result.json` |
| CI | GitHub Actions + 本地 `tools/local_ci.sh`（四步全 PASS） | `.github/workflows/ci.yml` |
| 代码来源台账 | 精确层（整文件 SWH 字节匹配）+ **相似度层**（本地语料规范化行序列相似度 ≥ 阈值且无声明 = 红旗，抓"改过的"）；`UNDECLARED_MATCH`/`UNDECLARED_SIMILAR` 即红旗 | `docs/第六十轮_代码来源台账.md`、`spikes/round60_provenance_scan.json`、`tests/test_round62_similarity.py` |
| **复现线** | v1：环境还原度评估 + 声明抽取 + **bubblewrap 沙箱执行** + 三级结论 + 可核验报告 | `polyglot repro`、`src/polyglotlab/repro/`、`tests/test_round61_repro.py` |

UNSAT 机检能力曲线（第 66 轮更新）：DSJC125.5（125 节点/3891 边）——**k=3..13 全部机检通过**
（k=11/12 双编码双求解器互证；**k=13 = 打平文献下界 13**：kissat 求解 1717.8s、3.6GB 证明、
drat-trim 核验 4447.7s `s VERIFIED`；全部经反例守卫）；
**k=14/16 在 45–48 分钟预算内 TIMEOUT（如实入档，不作结论）**；
17 着色 双见证闭环（自家 TABUCOL 确定性见证 + 颜色置换严格版）。
文献基准：下界 13（Van Gelder 2008）/ 上界 17（2025 表），全部登记于
`benchmarks/known_bounds.json`（`tools/known_bounds.py` 自动把任何 (实例,k,结果) 定位为
REPRODUCES_KNOWN / IMPROVES_LOWER/UPPER_BOUND）。战役全景见
`docs/第六十六轮_下界战役报告.md`。

## 快速开始

环境要求：**Linux x86_64 + Python 3.12**（锁定 wheel 均为 cp312）；git。
TUI 额外需要 [Bun](https://bun.sh) 1.4.x（可选）。

```bash
git clone https://github.com/dotfaker-sys/PolyglotLab.git && cd PolyglotLab
python3 -m venv .venv && . .venv/bin/activate

# 全闭包哈希锁安装（32 组件逐 wheel SHA-256 强制核对；平台不符会拒绝安装——这是设计）
pip install --require-hashes -r requirements.lock.hashes.txt
pip install -e . --no-deps          # 提供 polyglot 命令

polyglot doctor                      # 环境与 7 后端健康检查
polyglot compare examples/map-coloring-001.json --text   # 三路径差分，人话摘要
polyglot reach-compare examples/reach-chain-001.json --text
polyglot repro path/or/url/to/paper-repo    # 复现一个论文仓库（三级结论 + 报告）
python -m pytest -q                  # 全量测试（约 40 秒）
```

> **口径说明（干净克隆 vs 施工机）**：仓外持久层的回归日志与发布制品刻意不入库。
> 干净克隆上 `pytest` 会如实 **skip** 一批依赖制品的测试、并跳过"声明↔实测"比对
> （不跳过会被迫伪造证据）；本仓 CI 跑的就是干净克隆口径，全绿。施工机完整口径见下。
> 要在干净克隆复现完整账本：准备锁定 mypy 1.18.2 环境
> （见 `tools/bootstrap_env.sh`）后运行 `tools/rebuild_ledger.py`，它会生成仓外回归日志并
> 重绑全部证据。计数建议用 `pytest --junitxml=…`（pytest 9 的 `-q` 无摘要行）。
> 第 63 轮起施工机完整口径为 **590 / 569 passed / 21 skipped**。

自然语言入口——**只在"没有 AI 客户端的纯 CLI 批处理"场景需要**。在 MCP 客户端
（Qoder/Claude/Cursor 等）里不要用它：**AI 客户端本身就是翻译层**，它直接把你的话
组织成 validate_problem/compare 的 arguments（本仓已如此实测）。`polyglot ask` 作为
无 AI 环境的外挂保留（LLM 只做翻译，求解与证据全部本机真实执行）：

```bash
export POLYGLOTLAB_LLM_BASE_URL=https://api.deepseek.com/v1   # 任意 OpenAI 兼容端点
export POLYGLOTLAB_LLM_API_KEY=sk-...    # 只从环境变量读，不入库、不入日志
export POLYGLOTLAB_LLM_MODEL=deepseek-chat
polyglot ask "三角形图用三种颜色能着色吗"        # 自动检测问题族→全后端→差分→摘要
polyglot ask "s 能到达 t 吗" --dry-run          # 只生成问题 JSON 不执行
```

真交互式 TUI（OpenTUI + Bun）——**第 61 轮起降级为 DEPRECATED_DEMO**：
MCP 已是交互交付面，TUI 保留为历史演示资产（代码/测试不删、从 CI 解耦，
无 bun 时测试按设计 skip）：

```bash
cd tui && bun install --frozen-lockfile && cd ..
polyglot ui                          # 需真 TTY；Tab 切面板，jk 选后端，Enter 执行
```

作为 **MCP server** 接入 AI 助手（Qoder / Claude 等任意 stdio MCP 客户端；
零第三方依赖的 JSON-RPC over stdio 实现）：

```bash
polyglot mcp                         # 或 python -m polyglotlab.mcp_server
# 暴露 8 个确定性工具：
#   doctor / validate_problem / compare / verify_bundle / refs（求解与证据）
#   provenance_scan（来源线）/ repro_audit / repro_env（复现线）
```

复现线（第 61 轮）——给一个论文仓库（路径或 git URL），机器给出三级结论：

```bash
polyglot repro https://github.com/some/paper-repo         # 复现报告（report.md/json）
polyglot repro ./repo --provenance                        # 附带来源台账红旗扫描（联网限流）
```

来源审计的"改过的代码"判定（第 62 轮，相似度层；第 63 轮起可换用成熟引擎）：

```bash
polyglot provenance ./repo --corpus /path/to/oss-corpus \
  --similarity-threshold 0.8          # 离线兜底：规范化行序列相似度 ≥0.8 且无声明 = 红旗
polyglot provenance ./repo --engine scanoss   # 成熟引擎：SCANOSS 官方扫描器（片段级；
                                              # 需 pip install scanoss==1.54.3，联网/可配 key；
                                              # 无 key 或限流时如实 NOT_QUERIED）
```

复现支持数字型论文声明（`repro.claims.json` 的 `numeric` 种类）：命令输出按确定性
regex 抽数值、按容差对照（MATCH/MISMATCH），这是"论文数字→机检"的通道。

- `REPRODUCED`：声明全部对上且执行真实发生；
- `NOT_REPRODUCIBLE_UNDER_PINNED_ENV`：环境为全量精确+哈希锁定仍有不符——**实验声明不可复现的机器证据**；
- `INCONCLUSIVE_ENV` / `INCONCLUSIVE_EXECUTION`：环境未完整锁定 / 无真实执行——不归因实验方。
- 执行一律在 bubblewrap 沙箱内（默认无网络）；沙箱不可用即拒绝执行，绝不裸跑。

代码来源台账（来源线 v1）见下文「代码来源审计」一节——审计任意仓库的
"未声明开源代码"，查询失败如实记 `NOT_QUERIED`，绝不因"没查成"给 PASS。

一键安装（Linux/WSL/macOS）：`bash tools/install.sh`（建 venv+哈希锁安装+打印 MCP 配置片段）。
**完整部署矩阵与各 AI 客户端接入**（Claude Desktop / Claude Code / Cursor / Cline / Continue /
Zed / Gemini CLI / 无 WSL 的 Windows / Docker）见 [docs/部署与MCP接入指南.md](docs/部署与MCP接入指南.md)。

在 Qoder 中的注册示例（用户级 MCP 配置）：

```json
{"command": "wsl.exe",
 "args": ["-d", "Ubuntu", "--", "bash", "/home/administrator/projects/polyglotlab-mcp.sh"]}
```

## 代码来源审计（第 60 轮 · 来源线 v1）

对**任意仓库目录**审计「用了公开代码却没声明」——每个文件要么自己写、
要么带声明证据，否则是机器可核验的红旗：

```bash
polyglot provenance .                                  # 扫描当前仓库（SWH 公共内容端点）
polyglot provenance path/to/repo --out ledger.json     # 输出全量台账
polyglot provenance . --offline ledger.json            # 按台账离线重放（不联网）
```

口径：`SELF_WRITTEN`（档案库未知该内容）/ `DECLARED_UPSTREAM`（vendored 目录带
LICENSE/SHA256SUMS 证据）/ `UNDECLARED_MATCH`（红旗）/ 待复核；查询失败一律记
`NOT_QUERIED`，verdict 不会是 PASS。v1 只做整文件级精确匹配，不做相似度猜测；
匿名限流 120 次/小时（`POLYGLOTLAB_SWH_TOKEN` 可升 1200），台账如实记录查询窗口
并支持离线重放。详见 `docs/第六十轮_代码来源台账.md`。

MCP 场景下外层 AI 就是前端的翻译层，服务端只提供确定性的执行与证据工具——
AI 组织参数，证据永远来自本机真实执行。

## 工作方式

```
输入（JSON / 自然语言）
   │ validate：schema + 图规则契约校验
   ▼
统一 IR（graph-ir/1.0）
   │ 能力路由：每个后端先声明"我能解什么"（capability.py）
   ▼
多后端执行（native-dfs / z3 / ortools / clingo / cadical / native-bfs / souffle）
   │ 差分（diff.py）：同一契约下两两语义一致，不做速度排名
   │ 独立验证（verifier.py）：SAT 逐边见证 V1；UNSAT 须 DRAT 机检 V4
   ▼
Experiment Bundle（原子提交 + SHA-256）+ 报告
```

证据等级：`V1` 解见证验证 / `V2` 小规模完备对照 / `V4` UNSAT 机检
（DRAT/LRAT 优先，有限域穷举回退）/ `UNVERIFIED` 算不出来。两种状态语义写死在代码里：
CP-SAT 的 `OPTIMAL` 只映射为 `SAT`（不冒充色数最优性证明）；Soufflé 可达集合经确定性
BFS 补成路径见证并标 `witness_source`（不伪装成后端原生输出）。

## 证据链与门禁（本项目的核心机制）

| 机制 | 命令 | 说明 |
|---|---|---|
| 声明门禁 | `polyglot` 配套 `tools/claim_gate.py` | 发布前从原始证据重算全部可核对字段逐项比对；篡改任一声明当场 FAIL |
| 一键重建账本 | `tools/rebuild_ledger.py` | 7 步：锁定 mypy 真跑 → L0 树指纹 → 引导日志（动态 deselect 自指测试）→ settle → 完整日志绑定 → junit 全量确认 → **VCS 提交绑定** |
| 本地 CI | `bash tools/local_ci.sh` | 哈希锁一致性 → 全量 pytest → ruff/mypy → 活账本 claim gate |
| 云端 CI | `.github/workflows/ci.yml` | 哈希锁安装 + pytest；锁定版本 ruff/mypy |
| 哈希锁 | `tools/gen_hash_lock.py` → `requirements.lock.hashes.txt` | 全闭包 32 组件 `--hash=sha256:`，供 `pip --require-hashes` |
| 提交绑定 | `tools/vcs_binding.py` | 账本重建时落 commit/tree/dirty 戳，回答"证据来自哪个提交" |
| 供应链 | `tools/sbom.py` / `native_audit.py` / `g6_release.py` | SBOM（含 CycloneDX）、五层二进制审计、确定性 release.zip + 演示签名 |

上游组件准入规则见 [AGENTS.md](AGENTS.md)：任何新后端/新依赖必须过
**G2 证据卡**（`backend-references/*.yaml`：仓库、精确版本、API 符号与源码行号、许可证）
→ **G3 最小 spike** → 才允许进 `requirements.lock.txt` → **G6** 制品。
未过 spike 的组件不进锁文件；升级任何锁定版本都要重跑全部门禁。

## 仓库结构

```
src/polyglotlab/        求解本体：frontend→ir→adapters(7 后端)→diff→verifier→report
  cli.py                polyglot 入口（doctor/validate/compile/run/compare/ask/rpc/mcp/ui/l3…）
  nl.py                 无 AI 客户端时的自然语言外挂（MCP 场景下由 AI 客户端直接充当翻译层）
  mcp_server.py         MCP server（AI 助手直接调用证据链工具，纯标准库 stdio 协议）
  rpc.py                JSONL Compute Core（供 TUI 调用）
tui/                    OpenTUI 工作台（Bun + TypeScript）
tools/                  证据链与供应链工具（claim_gate / rebuild_ledger / sbom / vcs_binding…）
tests/                  522 项测试（行为测试 + 证据一致性断言 + pty 真交互）
backend-references/     各组件 G2 证据卡（YAML）
supply_chain/           账本、SBOM、许可证据、L0/L5/L6 留痕（验收证据入库）
spikes/                 G3 最小 spike 与能力曲线原始结果
benchmarks/             官方实例（DSJC125.x）+ 中等规模已知真值基准
third_party/            vendored 二进制（souffle / cadical / drat-trim）与许可原文
docs/                   轮次日志（见下）、施工记录、规范文档
```

## 安全与凭据

- 演示用 Ed25519 **私钥绝不入库**（`.gitignore` 首条；制品排除清单同步排除）；
- LLM API key 只从环境变量读取，不写入任何产物与日志（provenance 只记 endpoint host）；
- 篡改检测工具本身能安全处理被篡改的清单（畸形行/绝对路径/`..` 一律明确 FAIL）。

## 诚实边界（当前版本明确未做）

- 正式 KMS/硬件密钥信任链（当前 `DEMO_SELF_SIGNED` 演示签名）；
- L5 静态链接组件逐项 SPDX 与法律意见（`UNVERIFIED`，需外部主体）；
- 跨真实物理机/跨架构的字节级可复现构建；
- 正式 L6 性能结论（框架与字段清单已就绪，结论不发布）；
- 上游 commit SHA 多数未核验（证据卡如实标 `UNVERIFIED`）；
- 图着色只做判定不做优化（min_colors 未实现，不冒充分析最优性）。

法律与供应链结论需外部主体签名，本仓库不伪造。

## 轮次索引（完整的 append-only 历史见 [docs/轮次日志.md](docs/轮次日志.md)）

| 轮次 | 主题 |
|---|---|
| 第 33 轮 | 白皮书第三层补全（六范式、22 个工作包） |
| 第 34 轮 | 真交互式 TUI（OpenTUI Core / Bun） |
| 第 35 轮 | 干净树可复现重放 + L6 字段清单 |
| 第 36 轮 | 严谨代码审查 + 开源依赖三层溯源（真跑 mypy 修 15 错） |
| 第 37 轮 | 解决全部问题（L5 逐项判定、符号级二进制实读、外部签名链路） |
| 第 38 轮 | 主项目协议 AGPL-3.0-only |
| 第 40 轮 | 第三层完结（后移/排除/PROPOSED 收口） |
| 第 41 轮 | 剩余 8 类事实推到本机极限 |
| 第 42–47 轮 | 对抗审查、冻结决定、不成熟代码盘点（含 Docker 隔离重放） |
| 第 48 轮 | 解冻换规则 + 一条命令重建活证据 |
| 第 49 轮 | UNSAT 机检证书 G3 最小 spike |
| 第 50–54 轮 | DRAT 默认佐证、k 能力曲线、k=10 查完、k=11/12 探针、RPC 预算约束 |
| 第 55 轮 | 证据链诚实性修复 + 一条命令重建账本 |
| 第 56 轮 | 重建脚本去写死、回归计数口径修正 |
| 第 57 轮 | 自然语言入口 + 人类可读摘要（`polyglot ask`） |
| 第 58 轮 | CI 门禁 + 中等规模已知真值基准 + 提交绑定/哈希锁 |
| 第 59 轮 | MCP server（`polyglot mcp`，5 个确定性工具，零依赖 stdio 协议） |
| 第 60 轮 | 审计修复（干净克隆全绿）+ 代码来源台账（来源线 v1，MCP 第 6 个工具） |
| 第 61 轮 | 复现线 v1（`polyglot repro`：环境评估/声明对照/沙箱执行/三级结论/报告）+ MCP 8 工具 + TUI 降级 |
| 第 62 轮 | 来源线相似度层（抓改过的代码，阈值可配）+ 论文数字复现（numeric 声明） |
| 第 63 轮 | 不成熟盘点与开源替换：片段匹配改接 **SCANOSS 官方扫描器**（MIT，可选 extra），未换项列明触发条件 |
| 第 64 轮 | 文献已知界对照表（known_bounds）+ 结果自动定位 + 下界线冲锋 v1（团对称固定，可证引理） |
| 第 65 轮 | 文献驱动复现线增强（CodeMeta/CITATION.cff、锁覆盖、徽章抽取、ACM 徽章自评） |
| 第 66 轮 | DSJC125.5「做到 17」战役首夜：k≤12 双编码机检、17 着色双见证闭环、13–16 TIMEOUT 如实入档（详见 docs/第六十六轮_下界战役报告.md） |

## 许可

AGPL-3.0-only（见 [LICENSE](LICENSE)）。第三方组件许可见 `supply_chain/NOTICE.md`
与 `supply_chain/license_evidence.json`。
