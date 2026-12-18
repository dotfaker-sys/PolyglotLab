# 部署与 MCP 接入指南

> 面向三种人：想在本机跑起来的使用者、想把本仓库接进 AI 客户端的用户、需要复现验证的评审。
> 一句话架构：**本产品 = 一个 pip 装出来的 Python 包（CLI + 证据链 + MCP server）**；
> MCP server 是**由 AI 客户端拉起的 stdio 子进程**（`python -m polyglotlab.mcp_server`），
> 没有常驻服务、没有端口、**不是 Docker**。WSL 只是我们在 Windows 上的启动方式之一。

## 0. 平台能力矩阵（如实）

| 环境 | Python 层（CLI/证据链/复现分析/来源审计） | 7 后端求解 | vendored 二进制（souffle/cadical/drat-trim） | 沙箱复现执行（bwrap） | DRAT 机检 |
|---|---|---|---|---|---|
| Linux x86_64（含 WSL2） | ✅ 完整 | ✅ | ✅（随仓库分发，Linux ELF） | ✅（需 `apt install bubblewrap`） | ✅ |
| macOS（arm64/x86_64） | ✅ 已在 macOS runner 原生验证 | z3/ortools/clingo 可用 | ❌ Linux ELF 不可执行（如实报 UNAVAILABLE） | ❌ 无 bwrap（复现执行如实记 INCONCLUSIVE） | ❌ |
| Windows（无 WSL） | ✅ 已在 windows runner 原生验证 | z3/ortools/clingo 可用 | ❌ | ❌ | ❌ |
| Docker（Linux 容器） | ✅ 完整 | ✅ | ✅ | ⚠️ 需放开 user namespace（见 §6） | ✅ |

**说明**：macOS/Windows 的"原生验证"指全量测试在这两个平台上真跑通过；其中
断言 Linux 专属事实的用例按 `tests/conftest.py` 理由表显式跳过（不是静默放过）。
跨平台 job 使用解析安装（哈希锁按构建平台生成，不在别的 OS 复用）。

**降级原则**：缺失能力一律如实报 `UNAVAILABLE / NOT_INSTALLED / INCONCLUSIVE_*`，绝不冒充可用。

## 1. 先读：为什么没有一个"照抄就行"的安装命令

**结论先行：依赖锁定只对"同一环境"有效，它不能、也不该被当成万能安装配方。**

事实与原因：

1. **哈希锁绑定的是"一次具体解析"**。`requirements.lock.hashes.txt` 里 32 个组件
   逐个写着 wheel 的 SHA-256，而每个 wheel 又天然绑定（Python 3.12 的 ABI、CPU 架构、
   操作系统标签、精确版本）。换到 macOS / Windows / ARM 机器、换 Python 小版本，
   pip 会直接拒绝（`No matching distribution` / 哈希不符）——**这是设计，不是 bug**：
   锁的用途是"字节级复核证据"，不是"到处都能装"。
2. **时间也在变**。即使同一台机器，上游发版、撤 wheel、manylinux 标签迁移、
   Python 小版本升级，都可能让"上周能装的锁"这周装不上。依赖世界没有静止的配方。
3. 所以本仓库把安装分成**两条路**，由 `tools/install.sh` 自动判断：
   - **严格模式**（哈希锁可用）：你的环境与作者同平台同 Python 型号 → 逐 wheel 校验，
     证据可做跨机字节级对照；
   - **解析模式**（哈希锁不适用，属正常情况）：为你的平台重新解析、重新下载依赖 →
     装出来的是"你的环境"，不是作者的；从此证据以**你自己机器上重新机检**为准。

### 1.1 按使用场景选路（照这个表做，不要互相照抄）

| 你的场景 | 你真正要的东西 | 怎么装 |
|---|---|---|
| 同平台同 Python 版本复核证据 | 逐字节一致 | `bash tools/install.sh`（自动走哈希锁；想强制失败：`POLYGLOTLAB_STRICT_LOCK=1`） |
| 新机器 / 新系统 / 新 Python 小版本 | 能跑就行 | 同上，install.sh 会**自动降级**为解析安装；装完冻结你自己的锁（见 1.2） |
| 国内网络 | 快 | 加镜像：`PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple bash tools/install.sh`（哈希锁仍逐 wheel 校验） |
| 离线 / 内网 | 无外网 | 找一台联网且**同平台**的机器 `pip download -d wheelhouse -r <清单>`，拷过去 `pip install --no-index --find-links wheelhouse ...` |
| 无 WSL 的 Windows | Python 侧能力即可 | 同"新机器"；souffle/cadical 等 Linux ELF 会如实报 UNAVAILABLE |
| 完全不想装环境 | 隔离运行 | Docker（见 §6；镜像属另一条信任链，digest 另行登记） |

### 1.2 新机器解析安装（手动版，等价于 install.sh 降级路径）

```bash
git clone https://github.com/dotfaker-sys/PolyglotLab.git && cd PolyglotLab
python3.12 -m venv .venv            # 必须 3.12：运行时依赖均按 cp312 设计
.venv/bin/pip install -e .          # 不带 --require-hashes：让 pip 为你的平台重新解析下载
.venv/bin/polyglot doctor > my-env-fingerprint.json           # 记录你自己的环境事实（doctor 默认输出 JSON）
.venv/bin/pip freeze > requirements.my-env.lock.txt          # 冻结你自己的锁，下次可复装
```

**诚实说明（与证据等级的关系）**：解析装出来的环境与作者环境不逐字节一致。
这**不影响** SAT 类结论（着色/见证一律逐边现场验证）；但 **UNSAT 类结论不继承任何
"别人已验证"的字样**——DRAT 证明必须在你自己的机器上重新过 drat-trim。
`polyglot doctor` 会输出环境指纹，跨机对比时以此为据，而不是比对版本号字符串。

### 1.3 三种分发形态（选一种即可）

| 形态 | 适合谁 | 怎么用 |
|---|---|---|
| **uvx 一行拉取（推荐给 MCP 用户）** | 已装 [uv](https://docs.astral.sh/uv/) 的人 | MCP 配置里 command 直接用 `uvx`（见下方 JSON），首次启动自动从 GitHub 拉取并缓存环境，无需 clone/建 venv |
| **Release 安装器** | 没有 uv、不想手工 | `curl -fsSL https://raw.githubusercontent.com/dotfaker-sys/PolyglotLab/v0.1-submission/tools/one_line_install.sh \| bash`（只下载 tag 源码包，不 clone 全仓；Windows 用 `tools\\install.ps1`） |
| **Docker（可选）** | 完全不想装环境 | 见 §6；镜像属另一条信任链 |

uvx 形态的 MCP 配置（把 tag 换成你想锁的版本）：

```jsonc
{"mcpServers": {"polyglotlab": {
  "command": "uvx",
  "args": ["--from", "git+https://github.com/dotfaker-sys/PolyglotLab@v0.1-submission",
           "polyglot", "mcp"]}}}
```

首次启动会下载依赖（ortools/clingo 等数百 MB），之后走 uv 缓存。Windows 装 uv：
`winget install astral-sh.uv`（或 `powershell -c "irm https://astral.sh/uv/install.ps1 | iex"`），其余相同。

### 1.4 对照：不用 uvx 时的手动安装

```bash
# 方式 A：一键脚本（建 venv + 依赖 + 可编辑安装 + 打印配置）
bash tools/install.sh
# 方式 B：Release 安装器（等价于 clone + install.sh，但不拉全仓历史）
curl -fsSL .../tools/one_line_install.sh | bash
```

## 2. 标准部署（Linux / WSL / macOS）

```bash
git clone https://github.com/dotfaker-sys/PolyglotLab.git
cd PolyglotLab
# 要求 Python 3.12（锁定 wheel 均为 cp312）；推荐 uv：uv python install 3.12
bash tools/install.sh          # 一键：建 venv → 哈希锁安装（不适用则自动降级解析安装）→ 可编辑安装 → 打印 MCP 片段
# 等价手动版（哈希锁可用时）：
#   python3.12 -m venv .venv
#   .venv/bin/pip install --require-hashes -r requirements.lock.hashes.txt
#   .venv/bin/pip install -e . --no-deps
# 哈希锁不适用时（换平台/换 Python 小版本，属正常），见 §1.2 解析安装。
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

## 3. 接进 AI 客户端（任何支持 stdio MCP 的客户端）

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

## 4. 不需要 AI 的纯终端用法

```bash
polyglot doctor
polyglot compare examples/map-coloring-001.json --text     # 多后端差分 + 证据等级
polyglot repro <本地路径或 git URL>                        # 复现报告（三级结论）
polyglot provenance . --corpus /path/to/oss              # 来源审计（离线兜底）
polyglot provenance . --engine scanoss                    # 成熟引擎（需 pip install scanoss，联网限流）
polyglot mcp                                              # 直接跑 MCP server（排障用）
```

## 5. 凭据与环境变量（全部可选；一律走环境变量，不入库）

| 变量 | 用途 |
|---|---|
| `POLYGLOTLAB_LLM_BASE_URL /_API_KEY /_MODEL` | 仅 `polyglot ask`（无 AI 客户端时的外挂）需要 |
| `SCANOSS_API_KEY` | 来源审计 SCANOSS 引擎提高配额（匿名有限流） |
| `POLYGLOTLAB_DEPS / _DEVTOOLS / _MYPY` | 仅开发/账本重建需要（维护者） |

## 6. Docker（给"不想装任何环境"的场景；可选、尚未随仓提供）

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

## 7. 常见问题

- **`polyglot` 找不到 / 模块不导入**：用 `.venv/bin/python -m polyglotlab.cli ...`；或确认 `pip install -e . --no-deps` 已跑。
- **哈希锁安装失败（No matching distribution / 哈希不符）**：你的平台或 Python 小版本
  与作者环境不同，锁天然不适用——属正常。`install.sh` 会自动改走解析安装；
  手动版见 §1.2。装完请跑 `polyglot doctor` 记录环境指纹，并冻结你自己的锁。
- **Python 版本**：运行时依赖按 3.12（cp312）设计；其他版本可能能装但不在支持范围。
- **缺 souffle/cadical**：`polyglot doctor` 如实报 UNAVAILABLE（macOS/Windows 预期如此）。
- **复现执行报 INCONCLUSIVE_EXECUTION**：没装 bwrap 或沙箱不可用——这是设计（不裸跑陌生代码）。
- **MCP 只看到 5 个旧工具**：客户端缓存了旧 server 进程，重启客户端/会话即可。
