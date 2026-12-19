# PolyglotLab

**面向 AI 客户端的 MCP 服务器：提供问题求解、论文复现和代码来源审计，结论均附带机器可核验的证据。**

所有结论均以可复核文件为依据。提供 8 个工具，通过 stdio 接入，无需端口或常驻服务。

## 运行逻辑

```mermaid
flowchart LR
    U["AI 客户端 / 终端"] -->|MCP over stdio / CLI| S["PolyglotLab<br/>8 个工具"]

    S --> P1["validate_problem<br/>契约校验"]
    S --> P2["compare<br/>多后端求解"]
    S --> P3["verify_bundle<br/>重放实验包"]
    S --> P4["repro_env / repro_audit<br/>仓库复现"]
    S --> P5["provenance_scan<br/>代码来源审计"]
    S --> P6["doctor / refs<br/>环境与证据卡"]

    P1 --> IR["问题 IR"]
    P2 --> IR
    IR --> B["多后端求解<br/>native-dfs · z3 · ortools<br/>native-bfs · souffle"]
    B --> V["独立验证 + 差分<br/>SAT：逐边解见证（V1）<br/>UNSAT：CaDiCaL → DRAT → drat-trim（V4）"]
    V --> E["Experiment Bundle<br/>不可变证据包 + SHA-256"]

    P4 --> R1["环境评估 → 声明抽取"]
    R1 --> R2["bubblewrap 沙箱执行<br/>默认断网 · 缺失即拒绝"]
    R2 --> R3["三级结论<br/>REPRODUCED / NOT_REPRODUCIBLE / INCONCLUSIVE"]

    P5 --> Q["逐文件比对<br/>Software Heritage / 行序列相似度 / SCANOSS"]
    Q --> QV["来源台账 + 红旗"]

    E -.-> OUT["可复核结果<br/>哈希 · 证据等级 · 报告"]
    R3 -.-> OUT
    QV -.-> OUT
    OUT -.-> U
```

## 主要能力

- **问题求解与证据**：同一问题交由多个求解后端并做差分；SAT 类结论逐边验证，UNSAT 类必须 DRAT 机检；
- **论文与仓库复现**：环境评估 → 声明抽取 → 沙箱执行 → 三级结论（复现成功 / 环境已还原仍不符 / 无法判定）；
- **代码来源审计**：逐文件比对本仓库代码与开源语料/知识库，识别未声明复用并附相似度与声明证据；
- **证据自查**：任何实验包可以重放校验；工件哈希、源码树指纹与账本全部可查。

## 快速开始

### 发布包安装（推荐）

```bash
curl -fsSL https://github.com/dotfaker-sys/PolyglotLab/releases/download/v0.1.0/install-release.sh -o install-release.sh
bash install-release.sh
```

安装器会先核对 `SHA256SUMS` 中的 SHA-256，再解压并运行 `tools/install.sh`。`SHA256SUMS` 与发布包同源，只保证传输完整性，不构成独立的发布者身份认证；执行前请先查看脚本。

### 源码安装

```bash
git clone https://github.com/dotfaker-sys/PolyglotLab.git && cd PolyglotLab
bash tools/install.sh      # 建 venv + 依赖安装（哈希锁不适用时自动重新解析）+ 打印配置
```

把打印出的片段放进任一 MCP 客户端（Qoder / Claude Desktop / Claude Code / Cursor / Cline /
Continue / Zed / Gemini CLI……位置见[部署指南](docs/部署与MCP接入指南.md)）：

```json
{"mcpServers": {"polyglotlab": {
  "command": "/绝对路径/PolyglotLab/.venv/bin/python",
  "args": ["-m", "polyglotlab.mcp_server"]}}}
```

接入后调用一次 `doctor`，返回后端健康清单即表示连接正常。

## 工具（8 个）

| 工具 | 用途 | 关键参数 |
|---|---|---|
| `doctor` | 环境指纹 + 后端/GPU/容器健康 | — |
| `validate_problem` | 校验问题 JSON | `problem` |
| `compare` | 多后端求解 + 差分 + 独立验证 | `problem`、`seed`、`timeout_ms` |
| `verify_bundle` | 实验包重放校验 | `bundle_dir` |
| `repro_audit` | 论文仓库复现（三级结论 + 报告） | `target`、`timeout_ms` |
| `repro_env` | 仓库环境还原度评估 | `repo` |
| `provenance_scan` | 代码来源审计（精确/相似度/SCANOSS） | `path`、`corpus`、`engine` |
| `refs` | 读取后端证据卡 | `backend` |

## 典型用法

- "在全部后端上运行该问题（着色/可达性），确认结论一致并提供证据。"
- "复现该仓库：https://github.com/xxx/yyy；若环境无法还原，请明确报告。"
- "检查该代码是否使用了未声明的开源代码，并给出相似度与出处。"

## 已验证结果（可独立复核）

- DSJC125.5：k=13 机器可检 UNSAT（drat-trim VERIFIED，独立复现文献记录的边界）；17 着色双见证；
- DSJC125.1：**χ=5 证书对**；Leighton 8 实例 5/15 着色见证；R(4,4)=18、Schur S(4)=45 证书对；
- 真实来源审计：在 pip/setuptools/pex 的 61 个打包包中发现 1 个缺少许可证文本的包（pex/ansicolors）；
- 论文复现：BBP 1997 π 位提取双路径一致；micrograd 测试套件在沙箱中通过 2 项测试；
- GPU：沙箱与 OCI 容器内算子与宿主**逐位一致**；三个领域模板（材料/生信/金融）全部通过。

发行版与历史：[v0.1.0](https://github.com/dotfaker-sys/PolyglotLab/releases/tag/v0.1.0) ·
[轮次日志](docs/轮次日志.md)（自第 41 轮起可查） · [核对规程](docs/来源审计核对规程.md)

## 系统要求与限制

支持 Linux 与 Windows（通过 WSL2 使用）；macOS 与无 WSL 的原生 Windows 不在支持范围。
复现执行需要 `bubblewrap`（`apt install bubblewrap`），缺失时拒绝执行，不会在无隔离条件下运行。
详细能力矩阵、审计边界与未验证项见文档。

## 许可

AGPL-3.0-only（见 [LICENSE](LICENSE)）。第三方组件许可清单由 `tools/sbom.py` 生成到 `supply_chain/NOTICE.md`；该生成物不纳入版本库。
演示私钥不纳入版本库（签名链见 `tools/g6_release.py`，无私钥时自动生成一次性演示密钥）。
