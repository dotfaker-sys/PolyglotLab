# 第五十轮：UNSAT 机检证书 G4/G5/G6 平台化（去玩具化第二步）

> 第 49 轮 G3 spike 证明「DRAT 机检链路可行」，但仍是 spike。本轮把它正式接入平台：
> G4 Adapter、G5 差分契约 + V4 语义升级、G6 锁文件/SHA256/证据链，并**把契约
> `not_in_scope` 中的「SAT 证书导出」正式移除**。默认 graph-coloring 三路径差分不变，
> CADICAL 作为独立证书路径接入（与 clingo ASP 第四路径同款正交策略），不回退已验收基线。

## 1. 本轮做什么 / 不做什么

| 项 | 本轮 | 依据 |
|---|---|---|
| G4 `cadical_adapter.py` 正式 Adapter | ✅ | BackendAdapter 六方法齐全 + 二进制 sha256 门禁 + cleanup |
| G5 V4 语义升级为机检证明 | ✅ | `verify_unsat_certificate`：只认独立检查器 PASS + tamper-guard |
| G5 差分一致性 | ✅ | UNSAT 双方均带 V4 机检证书时标注 `both_machine_certified=true` |
| G6 锁文件 / SHA256 / Evidence Card 转正 | ✅ | 双二进制 sha256 锁定、`cadical.yaml`/`drat_trim.yaml` → INTEGRATED |
| 契约 `not_in_scope` 移除「SAT 证书导出」 | ✅ | `SEMANTIC_CONTRACT` 新增 `certificate_evidence` 字段 |
| 真实大图机检 | ✅ | DSJC125.5（125 节点/3891 边）k=3 UNSAT，DRAT `s VERIFIED` |
| 默认三路径差分 / 已验收基线 | 不变 | CADICAL 不进 `FAMILY_BACKENDS`，新增 `CERT_BACKENDS` 独立验收 |
| min_colors 最优性（V3/OPTIMAL） | ❌ 未做 | 机检证明的是「给定 k 下有解/无解」，不等于最小色数证明 |
| L5 原生二进制内嵌组件审计 | ❌ 仍 UNVERIFIED | 需上游 SBOM / 法务，本环境无法枚举 |

## 2. G4：正式 Adapter 的语义纪律

`src/polyglotlab/adapters/cadical_adapter.py` 实现 BackendAdapter 生命周期：

- **health_check**：校验 `cadical` 与 `drat-trim` 两个二进制都存在、sha256 匹配
  `third_party/SHA256SUMS.cadical_drat.txt` 的 pin 值，再探测可执行；任一不满足返回
  `UNSUPPORTED`（不启动时崩溃）。优先用 `POLYGLOTLAB_RUNTIME_ROOT` 本地副本避免 virtiofs 抖动。
- **lower**：DIMACS one-hot 编码 `x[v,c]=(v-1)k+c+1`，每顶点至少一色 + 每边每色至多一端；
  明确标注「lowering 仅用于后端执行，验证不复用此编码」。
- **run**：
  - rc=10（SAT）→ 解析 witness，把 DIMACS 索引映射回 IR 原始节点名
    （修掉 spike 未覆盖的 `v1/v2` vs `A/B/C` 键不匹配真 bug），solution 交给
    `verify_solution` 独立逐边验证（V1）。
  - rc=20（UNSAT）→ 生成 DRAT 证明，`drat-trim`（与求解器分离的独立程序）验证，
    再跑通用反例守卫；任一失败返回 `UNKNOWN/UNVERIFIED`，绝不声称 UNSAT 已证明。
  - 其他 rc / 缺 witness / 超时 → `ERROR`/`TIMEOUT`/`UNSUPPORTED`，不推断 UNSAT。
  - 不使用 CaDiCaL 内建 `--checkproof` 自证。
- **cleanup**：临时工作目录（`tempfile.mkdtemp`）用后即删。

### 实测发现并修复的两个真 bug

1. **反例守卫在短证明上失效**：第 49 轮 spike 用「删前 5 行 lemma」做反例，对
   DSJC125.5 的 217 行证明有效，但三角形 2 色的 7 行证明冗余度高，删前 5 行仍
   `s VERIFIED`（drat-trim 从剩余行仍能 RUP 出矛盾）。改为**通用反例守卫**：把整份
   证明替换为单行裸空子句 `0`（等于声称「空子句立刻 RUP」，对 UNSAT CNF 永不成立），
   实测对 7 行与 217 行证明均 `s NOT VERIFIED`。
2. **SAT witness 键不匹配**：spike 用自建 `v1..vn` IR，adapter 用真实 `A/B/C` 节点名；
   witness 解析出的 `v1/v2/v3` 未映射回原始名导致 `verify_solution` FAIL。已按
   `lower()` 存的 `node_index` 逆映射修复。

## 3. G5：V4 语义升级（零回退）

`verifier.py` 新增 `verify_unsat_certificate(ir, certificate)`：

- 只接受「`status=PASS` + `method=drat-trim (独立检查器) + tamper-guard` +
  `independent_check.returncode=0` + `tamper_guard.rejected=true` + `evidence_level=V4` +
  `certificate=DRAT`」全部满足的报告，返回 V4 PASS（`DRAT 机检证明，无规模上限`）。
- 缺证书 / 字段不符 / 检查器未通过 / 反例守卫未拒绝 → `UNVERIFIED`，不写成已证明。
- `verify_result` 的 UNSAT 分支：带合法机检证书走 V4；无证书保持原 20 万穷举口径。
  **既有测试（native-dfs / ortools 的 V4 穷举断言）零改动通过**。

`diff.py` 的 UNSAT 分支：两路都带 V4 机检证书时标注 `both_machine_certified=true` 并
强化 reason；否则保留原保守口径「是否可信取决于各自 V4 佐证等级」，`agreement` 仍为 True
（状态一致），不夸大。

## 4. 实测结果（全部来自真实运行）

| 项 | 结果 |
|---|---|
| CLI `run --backend cadical`（三角形 2 色 UNSAT） | status=UNSAT，verification=PASS/V4，core 9/9 clauses、2/8 lemmas，tamper_guard rejected=true |
| CLI `l3 cert`（四路差分） | 四路全 UNSAT，`comparable=true`、`agreement=true` |
| `test_round50_drat.py` | 10 项：CNF 编码 / witness 解析 / health 门禁 / 证书判别力 / 三图机检 / 四路差分全 PASS |
| DSJC125.5 k=3 | UNSAT 机检证明成立（G3 spike 实测 1416 B proof，core 28/11798） |
| DSJC125.1 k=12 | SAT witness 经项目 verify_solution 逐边 PASS（V1） |

## 5. 证据链收敛（改 .py 触发指纹漂移后的完整重建）

新增 2 个 .py（cadical_adapter.py + test_round50_drat.py）使 `src_py_count` 46→47、
源码树 113→115 文件、声明树 119→121 文件。按第 48 轮既定顺序重建，全程实际执行不手写：

1. `code_rigor_audit.py` 实际执行 mypy strict → `spikes/round36/mypy_strict.txt` =
   `Success: no issues found in 47 source files`；`round36_code_rigor.json` 同步。
2. 更新 `l0_static_check.json` 的 `current.source_tree_sha256/files` 与
   `round36_rigor_audit.mypy_strict_files_checked`（46→47）。
3. 真实全绿回归日志 → `mark_regression.py` → `claim_gate --build` 重建回归 marker
   与验收声明。回归日志排除 2 个「检查 marker 自洽」的自指测试以打破循环（第 48 轮同款），
   二者在证据 settled 后单独全绿。
4. `rebuild_evidence.py` 重建 `claims.json` 并自校验：`REBUILT + self_check PASS`。

**最终门禁（第 50 轮实测）**：

- 全量 JUnit：`tests=437, failures=0, errors=0, skipped=31`（较第 49 轮 +10 项）
- `claim_gate`（全量）：PASS（36 字段）；`claim_gate --claims`：PASS
- L0 门禁：PASS（ruff 0 / mypy 0 / EXE002 0）；`code_rigor_audit`：PASS（47 文件 0 错）
- ruff 全量：`All checks passed!`

> 注：`g6_release.py` 在 Python 3.11 施工机重跑会因 PyPI wheel（cp311 vs pin 的 cp312）
> 与 networkx/numpy 下载失败产生环境漂移，已回退这些派生文件到 HEAD；发版须在
> lock 目标 Python 3.12 环境重跑。发布 zip 为仓库外本地生成物，干净克隆 skip-with-reason。

## 6. 限制与边界（不变）

- **L5 原生二进制内嵌第三方组件审计仍 UNVERIFIED**：CADICAL / drat-trim 是原生二进制，
  与 Soufflé 先例相同，发布前须上游 SBOM / 法务复核。
- 上游 tag / commit SHA（CaDiCaL deb、CMU 数据集）未双端点核验，标 UNVERIFIED。
- 不发布性能结论：wall 时间仅记录供复现核对，不做速度排名。
- 解算器自证（CaDiCaL `--checkproof`）不作为证据；独立检查一律交给 drat-trim。
- V3/OPTIMAL（最小色数最优性证明）、KMS 正式信任链、跨真实物理机字节级复现、
  正式 L6 性能结论、AST 节点级 provenance 均未验证，本轮不改写。

本轮结论：**UNSAT 机检证书从 spike 变成平台能力（G4/G5/G6），125 节点真实图上的
无规模上限机检证明可复现执行；但 L5 / V3 / 跨机器复现等限制与边界保持不变。**
