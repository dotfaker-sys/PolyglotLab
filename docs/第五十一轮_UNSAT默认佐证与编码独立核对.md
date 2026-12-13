# 第五十一轮：UNSAT 默认佐证升级 + 编码独立核对 + 计数口径修正

> 承接第 49/50 轮（G3 spike → G4/G5/G6 平台化）。本轮完成三项明确要求：
> ① DSJC125.5 把 k 提到 4/5 实测求解/证明/检查耗时；② 小图上「证书路径结论」与
> 「穷举结论」独立对照；③ 把机检证书设为 UNSAT 默认佐证方式、穷举降为后备，
> 并把 `passed` 口径改成 406、31 项跳过单独计数。全部实测、不编造。

## 1. 本轮结论（as-of 2026-12-13）

| 项 | 结果 | 证据 |
|---|---|---|
| DSJC125.5 k=4 | UNSAT 机检通过（solve 0.058s / 证明 2362B / check 0.049s） | `spikes/drat_extended_validation_result.json` |
| DSJC125.5 k=5 | UNSAT 机检通过（solve 0.007s / 证明 7180B / check 0.053s） | 同上 |
| 编码独立核对 | 4/4 小图：穷举结论 == 证书路径结论（SAT 与 UNSAT 均覆盖） | 同上 |
| UNSAT 默认佐证 | 机检证书（注入 runner）优先，穷举后备；无证书仍诚实 UNVERIFIED | `src/polyglotlab/verifier.py`、`cli.py` |
| JUnit 计数口径 | `passed=tests−failures−errors−skipped=415`，skipped=31 单列，415+31=446 | `supply_chain/claims.json`、`tools/claim_gate.py` |

## 2. 任务 1：DSJC125.5 k=4/5 实测

脚本 `spikes/drat_extended_validation.py`，实际执行 CaDiCaL + drat-trim，硬超时
`SOLVE_TIMEOUT_S=240` / `CHECK_TIMEOUT_S=120`；超时一律写 `TIMEOUT`，不推断 UNSAT。
实例 125 节点 / 3891 边，二进制 sha256 与第 49/50 轮锁定清单一致。

| k | CNF(变量/子句) | 结论 | 求解耗时 | 证明大小 | 独立检查耗时 | 反例守卫 |
|---|---|---|---|---|---|---|
| 4 | 500 / 15689 | UNSAT_CERTIFIED_TAMPER_OK | 0.058s | 2362 B (307 lemmas) | 0.049s | 裸空子句被拒 (rc=1) |
| 5 | 625 / 19580 | UNSAT_CERTIFIED_TAMPER_OK | 0.007s | 7180 B (560 lemmas) | 0.053s | 裸空子句被拒 (rc=1) |

- k=4 core：100/15689 子句、29/307 lemmas、389 消解步；k=5 core：273/19580 子句、
  158/560 lemmas、2970 消解步（均来自 drat-trim stdout 原文）。
- **两个 k 都未超时**；脚本的超时分支已写好并在小图/未来更大规模上生效，本轮没有触发。
- 限制与边界：耗时**仅记录供复现核对**，不做后端速度排名、不发布性能结论；
  证明的是「给定 k 下无解」，不是 min_colors 最优性（V3 仍未实现）。

## 3. 任务 2：编码的独立核对

编码正确性风险：one-hot 编码 `x[v,c]=(v-1)*k+c+1` 若有 off-by-one 或漏约束，
会让「证书路径结论」系统性偏离真实图着色语义。核对方法让两条路径**不共享 lowering**：

- 路径 A（ground truth）：`verifier.enumerate_all_solutions` 用 `itertools.product`
  独立穷举所有 k^|V| 赋值，逐边检查。
- 路径 B（证书路径）：同一 IR → one-hot CNF → CaDiCaL → SAT witness 由
  `verify_solution` 逐边验证 / UNSAT 由 drat-trim 独立机检 + 反例守卫。

| 算例 | k | 搜索空间 | 穷举结论 | 证书路径结论 | 一致 |
|---|---|---|---|---|---|
| triangle-k2-unsat | 2 | 8 | UNSAT | UNSAT（DRAT 机检） | ✓ |
| map-coloring-001 | 3 | 27 | SAT（6 解） | SAT（witness 逐边验证） | ✓ |
| path4 | 2 | 16 | SAT | SAT | ✓ |
| isolated | 2 | 8 | SAT | SAT | ✓ |

`all_crosscheck_agree=true`。这只证明**在这 4 个小实例上**编码与穷举语义一致，
不外推到所有规模；大图靠机检证书本身（drat-trim 验证的是 CNF，CNF 由编码产生，
所以编码仍是最底层信任基）——这是诚实的信任链说明，不伪装成「编码已被形式化证明」。

## 4. 任务 3a：机检证书设为 UNSAT 默认佐证

实现采用**依赖注入**，避免把 verifier 变成会起子进程的非纯函数：

- `verifier.corroborate_unsat(ir, *, certificate_runner=None)`：若注入 runner 且返回
  合法机检证书 → V4 机检；runner 缺失 / 返回 None / 抛异常 → 回退穷举；穷举超上限 →
  UNVERIFIED。直接调用（无 runner）行为与第 50 轮完全一致。
- `verifier.verify_result(ir, result, *, certificate_runner=None)`：UNSAT 分派时，
  结果自带 V4 证书优先用之（不重复跑），否则走 `corroborate_unsat` 的默认佐证链。
- `cli.cadical_certificate_runner(ir)`：现场跑 CaDiCaL+drat-trim，返回机检证书摘要；
  缺二进制 / 超时 / 非 UNSAT → None（自动回退穷举）。
- `cli._graph_verifier` 作为 `execute()` 的默认 verifier 注入该 runner —— **默认执行路径
  的 UNSAT 现在以机检证书佐证、穷举为后备**；`execute_reach`（可达性）不受影响。

诚实纪律全部保持：证书不合法绝不回退伪装成 PASS；big 图无证书时仍 UNVERIFIED；
TIMEOUT/UNKNOWN 不推断 UNSAT。9 项第 51 轮测试覆盖：合法证书→V4、runner None→穷举、
runner 异常→穷举、无 runner 零回退、大图无证书 UNVERIFIED、假证书不接受、
默认入口注入、计数口径、扩展证据一致性。

## 5. 任务 3b：`passed` 计数口径修正

旧口径 `passed = tests − failures − errors` 把 skipped 混进通过数（曾显示 437=406+31，
误导为「437 全过」）。第 51 轮在 `tools/claim_gate.py::parse_junit_xml` 改为：

```
passed = tests − failures − errors − skipped = 446 − 0 − 0 − 31 = 415
```

`skipped=31` 仍单独成字段，`415 + 31 = 446` 严格自洽。`status` 仅由 failures/errors
决定，跳过不影响 GREEN 判定。`README.md` 顶部口径同步更新。

## 6. 证据链收敛与门禁（全部实际执行）

- `spikes/drat_extended_validation.py` → `spikes/drat_extended_validation_result.json`（本轮实测产物）
- `tests/test_round51_default_corroboration.py`（+9 项）
- mypy strict 47 文件 0 错；ruff 全量 0 findings
- JUnit `446 tests / 415 passed / 31 skipped / 0 failures / 0 errors`
- honest 扫描 83 文件 / 18 pending 标记（新增扩展验证证据被纳入扫描，PASS）
- `claim_gate` 全门禁 PASS；`claim_gate --claims` PASS（0 mismatches）；
  `rebuild_evidence.py` 输出 `REBUILT + self_check PASS`

## 7. 限制与边界（未变）

L5 法律意见/逐项 SPDX 仍 `NOT_RENDERED`/`UNVERIFIED`；V3 最优性证明未实现；
不发布性能结论；解算器不自证（不用 CaDiCaL `--checkproof`）；跨物理机字节级复现、
正式 KMS 信任链、AST 节点级 provenance 均未完成。第 51 轮的「默认佐证」是工程编排层
的优先级调整，不是把 UNSAT 说成已形式化证明——无证书、超上限、超时一律保守降级。
