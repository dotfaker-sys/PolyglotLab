#!/bin/bash
# 一键安装器（Linux/WSL/macOS）：venv + 哈希锁安装 + 可编辑安装 + 打印 MCP 配置片段。
# 用法：bash tools/install.sh
set -eu
cd "$(dirname "$0")/.."

PYBIN="${POLYGLOTLAB_PYTHON:-python3.12}"
if ! command -v "$PYBIN" >/dev/null 2>&1; then
  echo "未找到 $PYBIN。请安装 Python 3.12（或用 uv: uv python install 3.12），"
  echo "然后重跑：POLYGLOTLAB_PYTHON=/path/to/python3.12 bash tools/install.sh"
  exit 2
fi

echo "[1/3] 创建 venv（$PYBIN）"
"$PYBIN" -m venv .venv

echo "[2/3] 哈希锁安装（32 组件逐 wheel SHA-256 强制核对；平台不符会拒绝——这是设计）"
.venv/bin/pip install -q --require-hashes -r requirements.lock.hashes.txt

echo "[3/3] 可编辑安装（提供 polyglot 命令）"
.venv/bin/pip install -q -e . --no-deps

echo ""
echo "=== 冒烟检查 ==="
.venv/bin/polyglot doctor | head -20 || true

echo ""
echo "=== 把下面这段放进 AI 客户端的 MCP 配置（路径已填好） ==="
cat <<EOF
{
  "mcpServers": {
    "polyglotlab": {
      "command": "$PWD/.venv/bin/python",
      "args": ["-m", "polyglotlab.mcp_server"]
    }
  }
}
EOF
echo ""
echo "完整部署矩阵与各客户端接入位置见 docs/部署与MCP接入指南.md"
echo "复现线沙箱（可选）：sudo apt install -y bubblewrap"
