# PolyglotLab

![License: LicenseRef-MITNC-1.0](https://img.shields.io/badge/license-LicenseRef--MITNC--1.0-blue.svg)

用多个求解器交叉验证图着色和可达性问题的判定结果，并把输入、见证、证书与验证记录保存为可重放的证据包。

PolyglotLab 不是新的 SAT 求解器，而是一层“问题契约 + 多后端执行 + 独立验证 + 实验归档”的研究原型。当前版本为 `v0.1.0`，聚焦判定问题，不提供优化求解。

## 它解决什么问题

- 单个求解器返回 `UNSAT`，不等于结论已经过独立证明。
- 同一问题交给不同后端时，需要统一的输入语义和可比较的结果。
- 研究结论需要可复查：保留问题哈希、后端版本、运行参数、SAT 见证或 UNSAT 证书，并能够重新验证。

## 快速开始

### 安装发行版

支持 Linux 与 Windows WSL2 环境，需要 Python 3.12。

```bash
curl -fsSL https://github.com/dotfaker-sys/PolyglotLab/releases/download/v0.1.0/install-release.sh -o install-release.sh
bash install-release.sh
cd PolyglotLab
source .venv/bin/activate
```

安装器会先核对发布包与 `SHA256SUMS`，再解压并运行仓库中的安装脚本。该检查只覆盖传输完整性和资产匹配，不验证签名；`v0.1.0` 使用的 `DEMO_SELF_SIGNED` 演示签名不构成发布者身份认证。执行前请先阅读脚本。

### 从源码安装

```bash
git clone https://github.com/dotfaker-sys/PolyglotLab.git
cd PolyglotLab
bash tools/install.sh
source .venv/bin/activate
```

### 运行最小例子

```bash
polyglot doctor
polyglot compare examples/map-coloring-001.json --text
```

在健康环境中，第二个命令会让三条执行路径检查同一个三节点三角形问题：

```text
差分: comparable=True agreement=True
  - native-dfs   status=SAT        evidence=V1
  - z3           status=SAT        evidence=V1
  - ortools      status=SAT        evidence=V1
```

`compare` 会为每条执行路径生成实验包，其中包含结果、后端信息和验证记录。命令输出会给出包路径，可用 `polyglot verify 路径/到/实验包` 重放检查。

第二个问题族使用有向图可达性：

```bash
polyglot reach-compare examples/reach-chain-001.json --text
```

```text
差分: comparable=True agreement=True
  - native-bfs   status=SAT        evidence=V1
  - souffle      status=SAT        evidence=V1
```

## 工作方式

1. **校验输入**：问题 JSON 先经过版本化 schema 和语义检查，再转换为规范化 IR。
2. **多后端执行**：后端在同一问题契约下求解，输出 `SAT`、`UNSAT`、`TIMEOUT`、`UNKNOWN` 等明确状态。
3. **独立验证**：SAT 结果检查解见证；小规模 UNSAT 使用独立穷举佐证；长证明使用 DRAT 证书与 `drat-trim` 检查。
4. **保存证据**：每次求解运行写入带哈希的实验包，避免只留下一个无法追溯的终端结论。

## 支持范围

| 问题族 | 当前执行路径 | 独立验证 |
|---|---|---|
| 图着色（判定） | `native-dfs`、Z3、OR-Tools | SAT 逐边见证；小规模 UNSAT 独立穷举 |
| 图着色（UNSAT 证书） | CaDiCaL + DRAT（当前适配器）；Kissat（历史长跑记录） | `drat-trim` 机检与伪造证明守卫 |
| 有向图可达性（判定） | `native-bfs`、Soufflé 2.5 | Floyd–Warshall 传递闭包与路径逐边检查 |

## 代表性结果

- **DSJC125.5，`k=13`（历史长跑实验）**：Kissat 生成 DRAT，`drat-trim` 返回 `s VERIFIED`，伪造空子句被拒绝；复现了文献中登记的 UNSAT 结果。记录的 `k=14` 运行仍为超时，未证明。见[边界报告](docs/第六十六轮_边界验证报告.md)与[机器记录](spikes/round66_frontier_k13_kissat.json)。
- **DSJC125.1**：`k=4` UNSAT 证书与 `k=5` 着色见证均已回读验证。见[复现结果](spikes/round68_known_repro_result.json)。
- **R(4,4)=18 与 Schur S(4)=45**：SAT/UNSAT 证书对分别通过独立检查。见 [R(4,4)](spikes/round70_ramsey44_result.json) 与 [Schur S(4)](spikes/round70_schur_result.json)。

这些记录是当前原型在特定机器、版本和预算下的实测结果，不是对求解器或现实系统的一般性能承诺。

## 复现与来源审计

除求解外，工具链还提供两类可追溯流程：

```bash
polyglot repro <本地仓库或 Git URL>
polyglot provenance <仓库路径>
polyglot provenance <仓库路径> --engine scanoss
```

- `repro`：评估仓库环境，抽取可执行声明，在 `bubblewrap` 沙箱中运行，并给出 `REPRODUCED`、`NOT_REPRODUCIBLE` 或 `INCONCLUSIVE`。
- `provenance`：逐文件比对代码来源，记录精确匹配、相似度与许可证线索。使用 `scanoss` 前需执行 `pip install -e '.[provenance-scanoss]'`，并准备网络环境。

## 在 AI 客户端中使用

同一组能力通过 MCP over stdio 暴露，共 8 个工具。CLI 是主要入口，MCP 只是可选接口。

```json
{
  "mcpServers": {
    "polyglotlab": {
      "command": "/绝对路径/PolyglotLab/.venv/bin/python",
      "args": ["-m", "polyglotlab.mcp_server"]
    }
  }
}
```

接入后调用一次 `doctor`，能够返回后端健康清单即表示连接正常。各客户端配置位置见[部署与 MCP 接入指南](docs/部署与MCP接入指南.md)。

## 已知限制

- 当前只支持 Linux 与 Windows WSL2；macOS 和无 WSL 的原生 Windows 不在支持范围。
- `repro` 依赖 `bubblewrap`；缺失时会拒绝在无隔离条件下执行。
- 当前只处理图着色和可达性的判定问题，不提供最短路径或最少颜色数等优化能力。
- 目前的 `family` 只有 `graph-coloring` 和 `reachability`，尚未提供通用 CNF/DIMACS 问题入口。
- 跨真实机器、跨架构的字节级可复现构建尚未验证。
- `v0.1.0` 的发布签名使用 `DEMO_SELF_SIGNED` 演示密钥，不能作为正式发布者身份根；仓库不保存私钥。

## 文档与许可

- [部署与 MCP 接入](docs/部署与MCP接入指南.md)
- [图着色问题契约](docs/问题契约.md)与[可达性问题契约](docs/问题契约_关系可达性.md)
- [来源审计规程](docs/来源审计核对规程.md)
- [开发记录（自第 41 轮）](docs/轮次日志.md)与 [v0.1.0 Release](https://github.com/dotfaker-sys/PolyglotLab/releases/tag/v0.1.0)

项目以 [`LicenseRef-MITNC-1.0`](https://github.com/the-shop/mitnc) 发布，见 [LICENSE](LICENSE)。该许可证保留 MIT 式授权，同时按原文明确不授予 Anthropic, PBC 及其关联方权利。第三方许可清单由 `tools/sbom.py` 生成到 `supply_chain/NOTICE.md`，该生成物不纳入版本库。
