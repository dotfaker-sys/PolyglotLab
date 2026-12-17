# 部署与 MCP 接入指南

> 面向三种人：想在本机跑起来的使用者、想把本仓库接进 AI 客户端的用户、需要复现验证的评审。
> 一句话架构：**本产品 = 一个 pip 装出来的 Python 包（CLI + 证据链 + MCP server）**；
> MCP server 是**由 AI 客户端拉起的 stdio 子进程**（`python -m polyglotlab.mcp_server`），
> 没有常驻服务、没有端口、**不是 Docker**。WSL 只是我们在 Windows 上的启动方式之一。

## 0. 平台能力矩阵（如实）

| 环境 | Python 层（CLI/证据链/复现分析/来源审计） | 7 后端求解 | vendored 二进制（souffle/cadical/drat-trim） | 沙箱复现执行（bwrap） | DRAT 机检 |
|---|---|---|---|---|---|
| Linux x86_64（含 WSL2） | ✅ 完整 | ✅ | ✅（随仓库分发，Linux ELF） | ✅（需 `apt install bubblewrap`） | ✅ |
| macOS（arm64/x86_64） | ✅ | z3/ortools/clingo 可用 | ❌ Linux ELF 不可执行（如实报 UNAVAILABLE） | ❌ 无 bwrap（复现执行如实记 INCONCLUSIVE） | ❌ |
| Windows（无 WSL） | ✅（Python 侧） | z3/ortools/clingo 可用 | ❌ | ❌ | ❌ |
| Docker（Linux 容器） | ✅ 完整 | ✅ | ✅ | ⚠️ 需放开 user namespace（见 §5） | ✅ |

**降级原则**：缺失能力一律如实报 `UNAVAILABLE / NOT_INSTALLED / INCONCLUSIVE_*`，绝不冒充可用。

## 1. 标准部署（Linux / WSL / macOS）

```bash
git clone https://github.com/dotfaker-sys/PolyglotLab.git
cd PolyglotLab
# 要求 Python 3.12（锁定 wheel 均为 cp312）；推荐 uv：uv python install 3.12
bash tools/install.sh          # 一键：建 venv + 哈希锁安装 + 可编辑安装 + 打印 MCP 配置片段
# 等价手动版：
#   python3.12 -m venv .venv
#   .venv/bin/pip install --require-hashes -r requirements.lock.hashes.txt
#   .venv/bin/pip install -e . --no-deps
# 复现线沙箱（可选）：
#   sudo apt install -y bubblewrap     # Debian/Ubuntu；Fedora: dnf install bubblewrap
```

冒烟：
```bash
.venv/bin/polyglot doctor            # 7 个后端健康检查
.venv/bin/polyglot compare examples/map-coloring-001.json --text
```

Windows（无 WSL，Python 侧）：
```powershell
# Python 3.12（winget 或 https://www.python.org/downloads/；或用 uv: uv python install 3.12）
py -3.12 -m venv .venv
.venv\Scripts\pip install --require-hashes -r requirements.lock.hashes.txt
.venv\Scripts\pip install -e . --no-deps
.venv\Scripts\polyglot doctor        # souffle/cadical 会如实报 UNAVAILABLE（Linux ELF）
```

## 2. 接进 AI 客户端（任何支持 stdio MCP 的客户端）

本质只有三件事：**command 指向 python、args 指向 `-m polyglotlab.mcp_server`、env 带上 PYTHONPATH（用 venv 时通常不需要）**。

启动器脚本（Linux/macOS，保存任意路径）：
```bash
#!/bin/bash
exec /绝对路径/PolyglotLab/.venv/bin/python -m polyglotlab.mcp_server
```

各客户端配置位置（格式细节以客户端当前文档为准；核心永远是 command+args）：

| AI 应用 | 配置位置 | 片段键名 |
|---|---|---|
| **Qoder** | 设置 → MCP（用户级） | `command` + `args` |
| **Claude Desktop** | `claude_desktop_config.json`（Windows: `%APPDATA%\Claude\`） | `"mcpServers"` |
| **Claude Code** | `claude mcp add polyglotlab -- <command> <args>` | 命令式 |
| **Cursor** | 项目 `.cursor/mcp.json` 或全局设置 | `"mcpServers"` |
| **Cline / Roo（VS Code）** | 扩展设置 → MCP Servers | `"mcpServers"` |
| **Continue** | `config.yaml` → `mcpServers` | YAML 列表 |
| **Zed** | 设置 → `context_servers` | `"context_servers"` |
| **Gemini CLI / Codex CLI** | `settings.json` → `mcpServers` | `"mcpServers"` |
| **任意自研 Agent** | spawn 子进程说 JSON-RPC（newline-delimited） | 协议即 `initialize/tools.list/tools.call` |

通用 JSON 片段（把路径换成你的 `.venv/bin/python`）：
```jsonc
{
  "mcpServers": {
    "polyglotlab": {
      "command": "/绝对路径/PolyglotLab/.venv/bin/python",
      "args": ["-m", "polyglotlab.mcp_server"]
      // macOS/Linux 用 venv 时无需 env；若用系统 python，再加:
      // "env": {"PYTHONPATH": "/绝对路径/PolyglotLab/src:/path/to/deps"}
    }
  }
}
```

接入成功的判定：客户端工具列表出现 **8 个工具**（doctor / validate_problem / compare /
verify_bundle / refs / provenance_scan / repro_audit / repro_env）；让 AI 调 `doctor`，
7 个后端逐项报健康即通。

Windows 无 WSL 的 command 写法：
```jsonc
{"command": "C:\\绝对路径\\PolyglotLab\\.venv\\Scripts\\python.exe",
 "args": ["-m", "polyglotlab.mcp_server"]}
```

WSL 环境（我们本机的用法）：
```jsonc
{"command": "wsl.exe",
 "args": ["-d", "Ubuntu", "--", "bash", "/绝对路径/polyglotlab-mcp.sh"]}
```

## 3. 不需要 AI 的纯终端用法

```bash
polyglot doctor
polyglot compare examples/map-coloring-001.json --text     # 多后端差分 + 证据等级
polyglot repro <本地路径或 git URL>                        # 复现报告（三级结论）
polyglot provenance . --corpus /path/to/oss              # 来源审计（离线兜底）
polyglot provenance . --engine scanoss                    # 成熟引擎（需 pip install scanoss，联网限流）
polyglot mcp                                              # 直接跑 MCP server（排障用）
```

## 4. 凭据与环境变量（全部可选；一律走环境变量，不入库）

| 变量 | 用途 |
|---|---|
| `POLYGLOTLAB_LLM_BASE_URL /_API_KEY /_MODEL` | 仅 `polyglot ask`（无 AI 客户端时的外挂）需要 |
| `SCANOSS_API_KEY` | 来源审计 SCANOSS 引擎提高配额（匿名有限流） |
| `POLYGLOTLAB_DEPS / _DEVTOOLS / _MYPY` | 仅开发/账本重建需要（维护者） |

## 5. Docker（给"不想装任何环境"的场景；可选、尚未随仓提供）

```dockerfile
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends bubblewrap git \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.lock.hashes.txt ./
RUN pip install --no-cache-dir --require-hashes -r requirements.lock.hashes.txt
COPY . .
RUN pip install --no-cache-dir -e . --no-deps
ENTRYPOINT ["python", "-m", "polyglotlab.mcp_server"]
```

```bash
docker build -t polyglotlab .
# MCP stdio 直接穿过容器：
# {"command": "docker", "args": ["run","-i","--rm","polyglotlab"]}
# 若要容器内跑 bwrap 沙箱：加 --privileged（或配置允许非特权 userns 的 seccomp）
```
注意：镜像属另一条信任链（digest 另行登记）；不用 Docker 时本仓库完全自洽。

## 6. 常见问题

- **`polyglot` 找不到 / 模块不导入**：用 `.venv/bin/python -m polyglotlab.cli ...`；或确认 `pip install -e . --no-deps` 已跑。
- **Python 版本**：必须 3.12（锁定的 ortools/clingo/pyarrow 均为 cp312 wheel）。
- **缺 souffle/cadical**：`polyglot doctor` 如实报 UNAVAILABLE（macOS/Windows 预期如此）。
- **复现执行报 INCONCLUSIVE_EXECUTION**：没装 bwrap 或沙箱不可用——这是设计（不在无隔离条件下执行陌生代码）。
- **MCP 只看到 5 个旧工具**：客户端缓存了旧 server 进程，重启客户端/会话即可。
