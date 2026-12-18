# PolyglotLab

**把"科研结论必须可复现"做成 MCP 工具的求解与研究审计平台。**

给 AI 客户端 8 个确定性工具：多后端求解与差分（结论带证据等级 V1/V4）、论文仓库复现
（三级结论 + 可核验报告）、代码来源审计（用了开源没声明 = 红旗）。所有数字可机器重算。

## 快速开始（MCP）

```bash
git clone https://github.com/dotfaker-sys/PolyglotLab.git && cd PolyglotLab
bash tools/install.sh        # 建 venv → 依赖安装（哈希锁只对同平台有效，不适用时自动改走重新解析安装）→ 打印配置片段
```

把打印出的片段放进任一 MCP 客户端（Qoder / Claude Desktop / Cursor / Cline / Continue /
Zed / Gemini CLI … 配置位置见 [部署指南](docs/部署与MCP接入指南.md)）：

```jsonc
{"mcpServers": {"polyglotlab": {
  "command": "/绝对路径/PolyglotLab/.venv/bin/python",
  "args": ["-m", "polyglotlab.mcp_server"]}}}
```

验证：工具列表出现 8 个工具，调 `doctor` 看后端健康。

| 工具 | 作用 |
|---|---|
| `doctor` | 环境指纹 + 后端健康 |
| `validate_problem` / `compare` | 问题校验；全后端求解 + 差分 + 独立验证（V1 解见证 / V4 DRAT 机检） |
| `verify_bundle` | 实验包重放校验 |
| `repro_audit` / `repro_env` | 论文仓库复现（REPRODUCED / NOT_REPRODUCIBLE_UNDER_PINNED_ENV / INCONCLUSIVE_*）与环境评估 |
| `provenance_scan` / `refs` | 代码来源台账（精确匹配 + 相似度 + 许可证据核对 + SCANOSS 可选）／证据卡 |

无 AI 客户端时可直接用 CLI：`polyglot doctor | compare | repro | provenance`。

## 演示过的已验证结果

- DSJC125.5：**k=13 机器可检 UNSAT 证明**（drat-trim VERIFIED，独立复现文献记录的 k=13 UNSAT 边界）；17 着色双见证（χ∈[13,17]）
  —— 证据 [round66_frontier_k13_kissat.json](spikes/round66_frontier_k13_kissat.json)
- DSJC125.1：k=4 UNSAT 机检 + k=5 着色 ⇒ **χ=5（证书对直接给出）**；已知答案核对 10/10
  —— 但这 10 条里 **9 条是把已存见证文件回读复检**（见证原件由 kissat 4.0.5 / TABUCOL 产出，本机 0.0s），
  **1 条（DSJC125.1 k=4）是现场 kissat 求解 + DRAT 机检**；也就是说这是 10 次"核对"，
  不是 10 次"重跑求解"，证据 [round68_known_repro_result.json](spikes/round68_known_repro_result.json)
- 非染色机检：**R(4,4)=18**（K18 UNSAT DRAT + K17 见证）与 **Schur S(4)=45**（45 UNSAT DRAT + 44 见证），均证书对
  —— 证据 [round70_ramsey44_result.json](spikes/round70_ramsey44_result.json)、
  [round70_schur_result.json](spikes/round70_schur_result.json)
- 真实声明审计：对 pip/setuptools/pex 共 61 个打包的第三方包逐包核对许可证据，**发现 1 个缺许可证文本**（pex 里的 ansicolors）
- 证据等级：SAT 逐边 V1；UNSAT 须 DRAT 机检 V4；TIMEOUT 绝不当作结论

**怎么复核这些数字**：它们由 `spikes/` 下的脚本跑出并留下证据文件（上面已逐条给出链接）。
8 个 MCP 工具目前**不直接重跑**这三条头条结果（`compare` 的 bundle 还没收录这些实例）；
复核方式是按对应的 `spikes/round*.py` 重跑，或直接对证据文件做见证重检 / drat-trim 机检。

## 来源审计实测（真实公开项目，2026-12-17）

拿三个真实场景试了"用了别人的开源代码，有没有老实说"：

1. **写了声明 → 不算问题**：pip 里自带一份改过的 [requests](https://github.com/psf/requests)，但它带着许可证和版本清单（`vendor.txt` 里写着 `requests==2.34.2`）。检测出 16 个文件高度相似（最高一字不差），因为有署名声明，判为"借用已署名"，不报问题。
   （pip 仓库共 1102 个文件，本次只比对了前 400 个，如实说明没扫完。）
2. **没写声明 → 抓住**：把 [attrs](https://github.com/python-attrs/attrs) 的 13 个源文件拿走 9 个（约七成）、不写任何来源说明。检测出 **9 个文件全部与 attrs 一字不差**，判为"用了别人的代码但没署名"。
3. **没有代码可比 → 不算数**：[openeuler 的 tinydb 镜像仓](https://github.com/openeuler-mirror/python-tinydb)里只有 2 个打包清单文件、没有源码，所以"没发现问题"其实是因为什么都没比对——这条不能当反例，如实写出来。

一句话：**平台分得清"用了别人的代码但写明了"和"用了但不写"**。判定依据是可复算的逐文件相似度，不是法律结论；
每个案例的快照版本号、逐文件数据和复跑方法都在 [证据文件](spikes/round71_provenance_cases.json) 里。
"核对"本身也落成了规程：[来源审计核对规程](docs/来源审计核对规程.md)——固定快照、相似度公式、
对照真相算准确率/召回率（已知样本 1.0/1.0）、双跑一致、加声明后红旗必须消失；扣分的人工四步也写明。

### 真实审计发现的一条（2026-12-17）

拿 [pip](https://github.com/pypa/pip)、[setuptools](https://github.com/pypa/setuptools)、
[pex](https://github.com/pex-tool/pex) 三个真实项目（都 pin 到 commit）逐个核对它们打包的第三方代码
有没有附许可证文本，共 **61 个包**：

- 60 个都有（有的把许可证放在 `LICENSE` 文件里，有的放在 `*.dist-info` 目录里，两种真实布局都认）；
- **1 个缺**：pex 里打包的 [ansicolors](https://pypi.org/project/ansicolors/) 只有元数据里写了
  `License: ISC`，没有附许可证文本文件（ISC/MIT 这类条款要求随分发附带许可声明）；
- 另有 19 个缺口是 pex 打包的**旧版 pip/setuptools** 里沿袭下来的嵌套包——那是"包里的包"，如实分开算。

数据与逐包清单：[spikes/round73_real_audit_result.json](spikes/round73_real_audit_result.json)。
缺文本是测量事实；是否构成违约、责任在谁，平台不下结论，交人工与法务。

## 正在做（未完成，如实标注）

- 跨域复现引擎：**首个真实数值实验已跑通**——一维热方程（Snakemake 9.27 编排），两次独立运行
  误差指标一致（同机校验和逐位相同），故意改坏算法一版被容差比较器当场发现；
  证据 [round74_engine_pilot_result.json](spikes/round74_engine_pilot_result.json)。
- GPU 试点：RTX 5060（8GB）上 f32 矩阵乘 A/B **位级一致**，伪造输入指纹的一版被比较器判 MISMATCH；
  证据 [round75_engine_gpu_pilot_result.json](spikes/round75_engine_gpu_pilot_result.json)。
- **GPU 沙箱已通**：平台自己的隔离沙箱里可见显卡，同一算子"沙箱内跑 vs 宿主跑"结果**逐位一致**
  （[round79_gpu_sandbox_result.json](spikes/round79_gpu_sandbox_result.json)）；原子加/多流这类
  非确定算子实测**位级不一致**（只承诺容差级，[round79_gpu_nondet_result.json](spikes/round79_gpu_nondet_result.json)）。
- **容器内 GPU（OCI）已通**：钉版本镜像（[Dockerfile](spikes/round80_oci_gpu/Dockerfile)）里跑同一算子，
  与宿主结果**逐位一致**（[round80_oci_gpu_result.json](spikes/round80_oci_gpu_result.json)）。
- **三个领域模板已跑通**（Snakemake 编排、各 A/B 两次 + 阴性对照）：
  材料（Lennard-Jones 能量守恒）、生信（k-mer/GC 公式核对）、金融（蒙特卡洛对 Black–Scholes 4σ 检验）
  ——[round81_domain_templates_result.json](spikes/round81_domain_templates_result.json)。
- **GPU 边界已实测**：设备选择可用（含沙箱内 `CUDA_VISIBLE_DEVICES`）；显存/算力配额在当前
  NVIDIA 运行时不可用，如实标 UNSUPPORTED（[round82 证据](spikes/round82_gpu_quota_and_paper_result.json)）。
- 论文仓库已在两个真实目标上端到端跑过复现线；两份 README 都没有可对照的测试数字，
  结论按设计为"没有可比数字"——论文端到端验证的**执行面**仍待有数字声明的目标仓库。
  未达：多卡、跨驱动一致。
- 论文仓库复现线尚未拿真实论文做过一次完整端到端验证。

## 限制与边界

- 后端缺失/沙箱不可用时如实报 UNAVAILABLE / INCONCLUSIVE，绝不冒充；
- **"没找到解"不等于 UNSAT**：native DFS/BFS 预算耗尽报 TIMEOUT（诊断 T001）；clingo/ASP 的
  "无稳定模型"只有在搜索**穷尽**时才算 UNSAT（诊断 ASP001 提示须平台侧佐证），未穷尽一律 UNKNOWN；
- 来源审计需要本地语料或联网知识库，不是"全网查重"；跨语言翻译、纯改写思路检不出；
- 复现线只做确定性声明对照（不自动安装依赖；只有标题、README 数字与清单命令）；
- L5 逐项 SPDX / KMS 信任链 / 跨物理机字节复现 未完成（标 UNVERIFIED）；
- 性能结论不发布；演示私钥不纳入版本库。

## 开发与历史

- 门禁：`bash tools/local_ci.sh`（哈希锁一致性 → pytest → ruff/mypy → claim gate）
- 改了 `src/` `tests/` `tools/` `spikes/` 下任何 `.py` 后，证据账本（L0 树指纹 / 回归数 /
  验收声明）会自检为不一致，需跑一次 `tools/rebuild_ledger.py` 重算并重新绑定
  （需 `POLYGLOTLAB_MYPY` 指向含 `mypy/` 的目录，用锁定版 1.18.2）
- 完整轮次历史（自第 41 轮起）见 [docs/轮次日志.md](docs/轮次日志.md)；
- 部署/平台矩阵见 [部署与MCP接入指南](docs/部署与MCP接入指南.md)

## 许可

AGPL-3.0-only（见 [LICENSE](LICENSE)）。第三方组件许可清单由 `tools/sbom.py` 生成到 `supply_chain/NOTICE.md`；该生成物不纳入版本库。
