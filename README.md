# PolyglotLab

**把"科研结论必须可复现"做成 MCP 工具的求解与研究审计平台。**

给 AI 客户端 8 个确定性工具：多后端求解与差分（结论带证据等级 V1/V4）、论文仓库复现
（三级结论 + 可核验报告）、代码来源审计（用了开源没声明 = 红旗）。所有数字可机器重算。

## 快速开始（MCP）

```bash
git clone https://github.com/dotfaker-sys/PolyglotLab.git && cd PolyglotLab
bash tools/install.sh        # 建 venv + 哈希锁安装 + 打印配置片段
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
| `provenance_scan` / `refs` | 代码来源台账（SWH 精确 + 相似度 + SCANOSS 可选）／证据卡 |

无 AI 客户端时可直接用 CLI：`polyglot doctor | compare | repro | provenance`。

## 演示过的硬结果

- DSJC125.5：**k=13 机器可检 UNSAT 证明**（drat-trim VERIFIED，打平文献下界 13）；17 着色双见证（χ∈[13,17]）
- DSJC125.1：k=4 UNSAT 机检 + k=5 着色 ⇒ **χ=5（证书对直接给出）**；已知答案复现 10/10（Leighton le450 全系 8 个见证 + 上述双向）
- 非染色机检：**R(4,4)=18**（K18 UNSAT DRAT + K17 见证）与 **Schur S(4)=45**（45 UNSAT DRAT + 44 见证），均证书对
- 证据等级：SAT 逐边 V1；UNSAT 须 DRAT 机检 V4；TIMEOUT 绝不当作结论

## 来源审计实测（公开案例，2026-12-17）

| 案例 | 结果 |
|---|---|
| [pypa/pip](https://github.com/pypa/pip) 自带的 vendored [requests](https://github.com/psf/requests)（`_vendor` + vendor.txt + LICENSE） | 16 个文件相似度 ≥0.8（最高 1.0）→ 判 **DECLARED_UPSTREAM，0 红旗** |
| [attrs](https://github.com/python-attrs/attrs) 的 70% 源文件被"无声明"拷入合成样本 | 7 个文件相似度 1.0 → **UNDECLARED_SIMILAR 红旗** |
| [openeuler 镜像打包仓](https://github.com/openeuler-mirror/python-tinydb)（对照 [msiemens/tinydb](https://github.com/msiemens/tinydb)，阴性对照） | PASS，0 红旗 |

判定依据是"相似度事实 + 声明证据"，不是法律结论；逐文件数据与复跑方法见
[spikes/round71_provenance_cases.json](spikes/round71_provenance_cases.json)。
这组实测还抓出并修复了一个真 bug：pip 的 `_vendor` 目录约定未被识别，曾把"有声明也报红旗"。

## 诚实边界

- 后端缺失/沙箱不可用时如实报 UNAVAILABLE / INCONCLUSIVE，绝不冒充；
- 复现线只做确定性声明对照（不自动安装依赖；只有标题、README 数字与清单命令）；
- L5 逐项 SPDX / KMS 信任链 / 跨物理机字节复现 未完成（标 UNVERIFIED）；
- 性能结论不发布；演示私钥不入库。

## 开发与历史

- 门禁：`bash tools/local_ci.sh`（哈希锁一致性 → pytest → ruff/mypy → claim gate）
- 完整轮次历史（自第 41 轮起）见 [docs/轮次日志.md](docs/轮次日志.md)；
- 部署/平台矩阵见 [部署与MCP接入指南](docs/部署与MCP接入指南.md)

## 许可

AGPL-3.0-only（见 [LICENSE](LICENSE)）。第三方组件许可见 `supply_chain/NOTICE.md`。
