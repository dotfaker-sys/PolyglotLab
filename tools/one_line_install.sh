#!/bin/bash
# PolyglotLab 一行安装器（从 GitHub Release 标签拉取源码包，不 clone 全仓）
# 用法（Linux/macOS/WSL）：
#   curl -fsSL https://raw.githubusercontent.com/dotfaker-sys/PolyglotLab/v0.1-submission/tools/one_line_install.sh | bash
# 行为：下载 tag 的源码 zip → 解压到 ~/.polyglotlab/src → 运行 tools/install.sh
set -eu
TAG="${POLYGLOTLAB_TAG:-v0.1-submission}"
DEST="${POLYGLOTLAB_HOME:-$HOME/.polyglotlab}"
SRC="$DEST/src"
ZIP="$DEST/src.zip"
URL="https://github.com/dotfaker-sys/PolyglotLab/archive/refs/tags/${TAG}.zip"

command -v curl >/dev/null || { echo "需要 curl"; exit 2; }
command -v unzip >/dev/null || { echo "需要 unzip（apt install unzip）"; exit 2; }

mkdir -p "$DEST"
echo "[1/2] 下载 $TAG 源码包…"
curl -fsSL "$URL" -o "$ZIP"
rm -rf "$SRC" && mkdir -p "$SRC"
unzip -q "$ZIP" -d "$SRC"
ROOT_DIR=$(find "$SRC" -maxdepth 1 -mindepth 1 -type d | head -1)
echo "[2/2] 安装到 $ROOT_DIR/.venv（锁不适用会自动改为解析安装）"
cd "$ROOT_DIR" && bash tools/install.sh
echo ""
echo "安装完成。MCP 配置的 command 用：$ROOT_DIR/.venv/bin/python"
echo "（若用 uvx，可完全跳过本脚本：见 docs/部署与MCP接入指南.md §1.3）"
