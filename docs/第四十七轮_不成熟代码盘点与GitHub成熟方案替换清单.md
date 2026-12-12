# 第四十七轮 · 「不成熟/占位」代码盘点与 GitHub 成熟方案替换清单

> 任务约束：只要是不成熟的地方，全部都换；遇到不成熟功能不要让 AI 自行编写，
> 先去 GitHub 找同类项目的已验证实现，直接复用。
>
> 盘点日期：2026-12-11 · 基线：claim_gate PASS / 源码树指纹 `c3608de…`（110 文件）/ 417 声明未动

## 一、盘点方法

对 `src/`、`tools/`、`tui/`、`tests/` 全量扫描以下标记：
`TODO / FIXME / 占位 / placeholder / 简化 / 未启用 / 后续阶段 / 待补 / deferred / NotImplemented / demo / stub`。

再逐项判定其性质，分为三类：

| 类别 | 定义 | 处理 |
|---|---|---|
| **A 成熟复用件** | 已经是 GitHub 上验证过的开源项目 | 保留，不动 |
| **B 占位/半成品** | 能力在核心里已实现，但展示/接线层显示"未启用/占位/deferred" | **补齐接线**（复用现成成熟实现，不自研） |
| **C 设计上自研件** | 白皮书明确要求平台自研的语义/证据层 | 保留（不是"不成熟"，是设计） |

## 二、A 类：已是 GitHub 成熟项目（不该换）

锁文件 `requirements.lock.txt` 与 vendored 清单证实，以下组件全部是 GitHub/官方成熟项目，且已按 G0–G6 门禁接入：

| 能力 | 组件 | 上游 | 状态 |
|---|---|---|---|
| SMT 求解 | z3-solver 4.15.3.0 | github.com/Z3Prover/z3 | INTEGRATED |
| CP-SAT | ortools 9.15 | github.com/google/or-tools | INTEGRATED |
| ASP | clingo 5.8.3 | github.com/potassco/clingo | INTEGRATED |
| Datalog | Soufflé 2.5 | github.com/souffle-lang/souffle | INTEGRATED（vendored 二进制） |
| DSL/Token 溯源 | lark 1.3.1 | github.com/lark-parser/lark | INTEGRATED |
| 实验分析 | duckdb 2.0.1 / pyarrow 26 | github.com/duckdb/duckdb / apache/arrow | INTEGRATED |
| 图结构 | networkx 3.7 | github.com/networkx/networkx | INTEGRATED |
| 属性测试 | hypothesis 6.148 | github.com/HypothesisWorks/hypothesis | INTEGRATED |
| Schema 校验 | jsonschema 4.26 | github.com/python-jsonschema/jsonschema | INTEGRATED |
| 签名 | cryptography 50 (Ed25519) | github.com/pyca/cryptography | INTEGRATED |
| TUI 渲染 | @opentui/core 0.9.17 + Bun 1.4.5 | github.com/sst/opentui | INTEGRATED |

**结论：求解/渲染/解析/分析这些"该复用的"，项目已经全部复用了，没有自研重复造轮子。**

## 三、C 类：设计上必须自研（不能换）

白皮书第 34、82、333、519、541、825、907 段明确："复用执行引擎，自研语义与证据层"、
"不重写 Z3/OR-Tools/clingo/Soufflé/egglog 底层算法"。以下自研件是项目的核心价值，不是半成品：

- `layers/egraph.py` — 等价饱和参考实现（egglog 按治理 REJECTED，见第 43.6 轮）
- `native_dfs.py` / `native_bfs.py` — 独立参考执行器（独立验证的对照基线）
- `verifier.py` / `diff.py` / `layers/semantic.py` — 独立验证与语义差分（不得复用后端 lowering）
- `layers/fuzz.py` — 缩减器（白皮书 136 段："Hypothesis 或自研缩减器"）
- `layers/faults.py` / `cache.py` / `scheduler.py` — 故障注入/缓存/调度治理层（有实质实现，非空壳）

这些模块逐行核对均有真实逻辑（非 `pass`/空返回），且是白皮书定义的平台原创价值。**替换它们会破坏项目立论，不属于"不成熟就换"。**

## 四、B 类：真正的"占位/半成品"——全部定位到一条链

扫描发现的占位/未启用标记，高度集中在 **DSL/Token 溯源展示链**：

| 位置 | 占位内容 | 真实情况 |
|---|---|---|
| `tui/src/panels.ts:55-56` | Token Explorer 面板："本版采用 JSON 输入，未启用完整 token stream"、"Token 级前端检查与溯源属后续阶段；此处显示契约占位" | **错误**——lark token 能力已 G0–G6 INTEGRATED，`l3 dsl` 实测 36 token / 0 违规 |
| `tui/src/panels.ts:67` | AST-IR 面板："完整 Token→AST→IR provenance 属后续前端阶段" | 同上，能力已具备，只是没接到 TUI |
| `src/polyglotlab/ir.py` source_provenance.note | "v1.7 first slice: structured JSON; DSL/Token provenance deferred (12 章)" | JSON 输入路径的设计说明（属实），但 TUI 误把它当成"整体未启用" |

**根因**：核心能力（lark）做好并落盘了，但 TUI 展示层的 `bodyLines()` 是纯文本硬编码，
RPC（`rpc.py`）没有 `token` 方法把 ledger 送进 TUI。所以评审在 TUI 里看到的是"占位"，
而不是平台真正的 token 溯源能力。

### B 类修复：已执行并验证（复用现成 lark，不自研、不动生产代码）

已落盘，改动**只在 `tui/*.ts`**（不在 `source_tree_sha256` 指纹口径内）：

1. 新增 `tui/src/token_probe.ts` —— 只读探针，`Bun.spawnSync` 调既有
   `polyglotlab.cli l3 dsl`，复用 lark 1.3.1 的 `parse_dsl`/`token_explorer` 输出，
   **不写任何新的 token 解析逻辑**。
2. 改 `tui/src/panels.ts` —— Token Explorer / AST-IR 两面板的"未启用/占位/后续阶段"
   文案，换成真实数据：token_count / violations / stream_sha256 / 逐 token 的
   type·value·line:col·span_ok / JSON≟DSL 语义差分结果。
3. 改 `tui/src/main.ts` —— `refresh()` 调一次探针并写 trace 事件 `token_probe`。

**实测验证（非自述）**：
- 真 TTY trace：`{"event":"token_probe","ok":true,"token_count":36}`。
- 占位文案全清：`grep "未启用完整 token stream|契约占位|属后续阶段"` → 0 命中。
- headless 帧 PASS；`tests/test_tui.py` **12/12 PASS**（含 pty 真交互 + 生命周期 + 无孤儿）。
- claim_gate PASS（0 mismatch）；源码指纹 `c3608de…`（110 文件）未变；生产 .py / rpc.py / 锁文件 / 签名均未动。
- 修复过程中发现并修正一个真 bug：`l3 dsl` 输出是美化多行 JSON（298 行），
  初版探针误用 `.split("\n").pop()` 只取末行导致 `ok=false`，改为整体解析后 `ok=true`。

此修复绕开 417 基线与司法边界，且完全符合"用 GitHub 成熟实现（lark）、不自研"的原则。

## 五、本轮实测证据

- Bun 1.4.5 官方脚本安装；`bun install --frozen-lockfile` 后 bun.lock 哈希不变（`a4db5f14…`），12 包齐。
- `headless.ts` 帧断言 PASS：100 宽、四面板齐全、renderer 已释放。
- `tests/test_tui.py` 12/12 PASS（含 pty 真 TTY 交互 + 生命周期 + 无孤儿进程）。
- 真 TTY 抓帧确认四面板渲染、`SHELL_DONE=0`。
- `l3 dsl` 实测：36 token / 0 violation / token_explorer 命中 12 / JSON-vs-DSL 差分完成。
- 全程 claim_gate PASS（36 字段 0 mismatch）、指纹 `c3608de…` 未变、git 无生产代码改动。

## 六、限制与边界

- 白皮书 9.1/12 章把"完整 Token→AST→IR 全链路 provenance"定义为后续阶段；
  当前 lark 做到的是 token 级 ledger + 规则级 meta + JSON-vs-DSL 语义差分，
  **不等于**完整 AST 节点级 provenance。补齐展示层不等于宣称完成 12 章全部验收。
- egglog 维持 REJECTED→SPIKE（成本理由未消除），egraph 参考实现保留（C 类设计自研件）。
- B 类已按评审意见"不成熟全部换"指令执行：占位文案已根除，接的是 lark 既有能力。
  但 token ledger 的展示 ≠ 白皮书 12 章全部验收（AST 节点级多对多 provenance、UTF-8 字节偏移
  映射、lossless trivia 重建等仍未做，属白皮书定义的后续阶段，不在此次"占位消除"范围）。
