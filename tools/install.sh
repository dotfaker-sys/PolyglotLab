#!/bin/bash
# 一键安装器（Linux/WSL/macOS）：venv + 依赖安装 + 可编辑安装 + 打印 MCP 配置片段。
# 安装策略（详见 docs/部署与MCP接入指南.md §1）：
#   1) 优先哈希锁安装：环境与作者同平台同 Python 型号时逐 wheel 校验，证据可跨机对照；
#   2) 锁不适用（换平台/Python 小版本，属正常）：自动降级为解析安装，为你的平台重新下载；
#      装出来的是"当前环境"，后续 UNSAT 类证据须本机重新机检。
# 强制严格模式：POLYGLOTLAB_STRICT_LOCK=1 bash tools/install.sh（锁装不上就失败）
set -u
cd "$(dirname "$0")/.." || exit 1

PYBIN="${POLYGLOTLAB_PYTHON:-python3.12}"
if ! command -v "$PYBIN" >/dev/null 2>&1; then
  echo "未找到 $PYBIN。请安装 Python 3.12（或用 uv: uv python install 3.12），"
  echo "然后重跑：POLYGLOTLAB_PYTHON=/path/to/python3.12 bash tools/install.sh"
  exit 2
fi

echo "[1/3] 创建 venv（$PYBIN）"
"$PYBIN" -m venv .venv || exit 1

echo "[2/3] 依赖安装"
STRICT="${POLYGLOTLAB_STRICT_LOCK:-0}"
if .venv/bin/pip install -q --require-hashes -r requirements.lock.hashes.txt; then
  echo "      哈希锁安装成功：当前环境与作者环境同平台同 Python 型号（wheel 逐字节校验通过）"
  LOCK_OK=1
elif [ "$STRICT" = "1" ]; then
  echo "      严格模式：哈希锁不适用于本机，按 POLYGLOTLAB_STRICT_LOCK=1 退出。" >&2
  exit 3
else
  echo "      哈希锁不适用于本机（平台或 Python 小版本不同，属正常现象）。"
  echo "      自动降级为解析安装：为你的平台重新解析并下载依赖。"
  echo "      注意：装出来的是「当前环境」，不是作者的；UNSAT 类证据请在本机重新机检。"
  LOCK_OK=0
fi

echo "[3/3] 可编辑安装（提供 polyglot 命令）"
if [ "$LOCK_OK" = "1" ]; then
  .venv/bin/pip install -q -e . --no-deps || exit 1
else
  .venv/bin/pip install -q -e . || exit 1
  echo "      建议记录环境并冻结当前环境的锁："
  echo "        .venv/bin/polyglot doctor > my-env-fingerprint.json"
  echo "        .venv/bin/pip freeze > requirements.my-env.lock.txt"
fi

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
echo "完整部署矩阵与各客户端接入位置见 docs/部署与MCP接入指南.md（§1 讲清为什么安装配方随环境变）"
echo "复现线沙箱（可选）：sudo apt install -y bubblewrap"
