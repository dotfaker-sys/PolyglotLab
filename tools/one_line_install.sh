#!/bin/bash
# PolyglotLab 兼容安装入口（Linux / WSL2）。
#
# 旧版 one_line_install.sh 直接下载 tag 源码 zip 后安装，没有校验发布包哈希。
# 该路径已弃用；本脚本只负责引导到 Release 资产 install-release.sh，
# 后者会先核对 SHA256SUMS 再解压安装。
#
# 用法：
#   curl -fsSL https://raw.githubusercontent.com/dotfaker-sys/PolyglotLab/v0.1.0/tools/one_line_install.sh | bash
set -euo pipefail

TAG="${POLYGLOTLAB_TAG:-v0.1.0}"
URL="https://github.com/dotfaker-sys/PolyglotLab/releases/download/${TAG}/install-release.sh"

command -v curl >/dev/null 2>&1 || { echo "缺少命令：curl" >&2; exit 2; }

TMP="$(mktemp)"
trap 'rm -f "$TMP"' EXIT

echo "注意：one_line_install.sh 已弃用；改用 Release 安装器并校验 SHA-256。" >&2
curl -fsSL "$URL" -o "$TMP"
POLYGLOTLAB_TAG="$TAG" bash "$TMP" < /dev/null
