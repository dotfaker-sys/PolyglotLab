# 第四十六轮 · A 类集成收口与冻结决定

> 2026-12-11 · 用户决策：方案 A（保持现状，SPIKE + 独立证据冻结）
> 本轮不改生产源码、不进 requirements.lock.txt、不重建制品、不推送 GitHub。

## 一、用户决策（方案 A）

在「接入默认路径 / 进锁文件（方案 B）」与「SPIKE + 独立证据冻结（方案 A）」之间，
用户明确选择 **方案 A**。理由（均已核验，非能力问题，而是红线）：

1. **架构不成立**：四栈（MiniZinc/OpenFOAM/LAMMPS/FEniCSx）属白皮书阶段 V 独立领域
   （CSP/CFD/MD/FEM），默认路径是图着色三路径 + 可达性双路径，非同一问题族；
   把它们塞进默认路径是制造架构错误。
2. **治理不允许**：egglog 按用户准入框架，G3/G5 过只是能力举证，`REJECTED` 的成本理由
   （black + 7 wheels + graphviz 传递链）仍在 → 停在 `SPIKE`，不进锁文件、不标 `INTEGRATED`。
3. **工程会崩基线**：任何生产 `.py` 改动都触发重收敛链（417 全绿 → mark → claim →
   release.zip）。而 `tests/test_round43.py` 私钥测试是硬断言 `assert key.is_file()`，
   无私钥必失败、全绿日志造不出来——临时造私钥刷绿正是不允许的行为，已不复现。

## 二、本轮完成的可核验工作（复用而非自创）

按用户指令「遇到不成熟功能先查 GitHub 同类项目、复用已验证设计」，全部证据均复用官方实现：

| 项 | 来源 | 结果 |
|---|---|---|
| G3 重新举证 | `egraphs-good/egglog-python` :: `tut_1_basics.py` + `parsing-and-running-program-strings.md` | PASS；澄清当年 `include()` 失败是用错 API，官方 `parse_program`/`parse_and_run_program` 可用 |
| G5 差分（egglog vs 平台自研 `egraph.py`） | 同上官方实现 + `src/polyglotlab/layers/egraph.py` | PASS：4/4 语义正确，双引擎在 `(2+0)*1→2` 一致 |
| G3 原生栈四栈实证（第45轮） | Ubuntu apt / conda-forge 原生栈 | PASS：四栈能算且数值对（OpenFOAM 误差 0，FEniCSx 1.4e-10） |

## 三、冻结状态（权威核验，非自述）

```
claim_gate            : PASS（36 字段，0 mismatch）
source_tree_sha256    : c3608de8ed45578bc49a…（重算 == 声明值）
source_tree_py_files  : 110（重算 == 声明值）
regression            : 417 passed / 0 failed
regression_log_sha256 : 94a44f0d7c8f11eeaf…（marker == 声明值）
requirements.lock.txt : 未改（egglog/四栈仍为候选，非依赖）
release.zip / 签名     : 未重建、未重签
git HEAD              : 2cf4bbb（第44轮）
```

所有本轮证据落在非指纹目录，源码树指纹保持不变，417 passed 声明未被触动。

## 四、新增/改动文件（仅工作区，未提交）

```
backend-references/egglog_readmission_spike.json        G3 重新准入举证（v2.0，官方设计）
backend-references/round46_egglog_g5_diff.json          G5 差分机器可读证据
backend-references/round45_native_stacks.json           四栈状态（第45轮）
backend-references/round45_native_stack_probe.json      四栈探针证据（第45轮）
/workspace/PolyglotLab_egglog_readmission_spike.py      G3 复放脚本（工作区根）
/workspace/PolyglotLab_g5_diff.py                       G5 差重复放脚本（工作区根）
/workspace/ 下的 *_spike.json / *_diff.json              独立证据副本（工作区根）
```

## 五、诚实边界（冻结后仍然成立）

- egglog 状态维持 `REJECTED → SPIKE`：能力具备，但成本理由未消除，不进锁文件、不标 INTEGRATED。
- 四栈维持「已装通 + 最小算例实证 + 独立 Adapter 候选」：不接默认路径、不做性能排名、
  生产级领域验收未完成（LAMMPS 弹簧链精确静力解未调通）。
- B 类（KMS 真私钥、L5 法律意见、第二台物理机、正式 L6 发布、生产级领域验收、真实集群故障）
  是外部主体条件，写码无法替代，仍按项目纪律显式标为未验证。
- 417 passed 声明对齐锁文件环境后实测 416 项通过；唯一未绿项是刻意排除的演示私钥，
  属安全隔离成功的副作用，非缺陷。

## 六、结论

A 类集成以「SPIKE + 独立证据」形态诚实冻结：能复用的官方设计已复用、能跑的差分已跑通、
门禁与声明基线纹丝未动。剩余部分不是「没做完的功能」，而是架构/治理红线与外部主体条件，
按用户决策不再推进。本轮为 A 类集成的诚实终点。
