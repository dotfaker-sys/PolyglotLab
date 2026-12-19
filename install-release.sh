#!/bin/bash
# PolyglotLab release bootstrap for Linux and WSL2.
# It downloads the published archive, verifies its SHA-256 against the
# release manifest, and only then runs the project installer.
#
# SHA256SUMS is published alongside the archive, so this check detects
# transfer corruption and accidental asset mismatches. It is not an
# independent identity signature; review the script and the repository
# before running it.
set -euo pipefail

TAG="${POLYGLOTLAB_TAG:-v0.1.0}"
TARGET="${POLYGLOTLAB_DIR:-PolyglotLab}"
BASE="https://github.com/dotfaker-sys/PolyglotLab/releases/download/${TAG}"
ZIP_NAME="PolyglotLab_release.zip"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

for cmd in curl sha256sum awk unzip; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "缺少命令：$cmd" >&2
    exit 2
  fi
done

echo "[1/4] 下载 SHA256SUMS 与发布包（$TAG）"
SUMS="$TMP/SHA256SUMS"
ZIP="$TMP/$ZIP_NAME"
curl -fsSL "$BASE/SHA256SUMS" -o "$SUMS"
curl -fsSL "$BASE/$ZIP_NAME" -o "$ZIP"

echo "[2/4] 校验 SHA-256"
EXPECTED="$(awk -v name="$ZIP_NAME" '$2 == name {print $1; exit}' "$SUMS")"
test "${#EXPECTED}" -eq 64
ACTUAL="$(sha256sum "$ZIP" | awk '{print $1}')"
test "$ACTUAL" = "$EXPECTED"
echo "      $ACTUAL"

echo "[3/4] 解压到 $TARGET"
if [ -e "$TARGET" ]; then
  echo "目标已存在：$TARGET（请设置 POLYGLOTLAB_DIR 指定新目录）" >&2
  exit 3
fi
mkdir -p "$TARGET"
unzip -q "$ZIP" -d "$TARGET"
test -f "$TARGET/polyglotlab/tools/install.sh"

echo "[4/4] 运行项目安装器"
cd "$TARGET/polyglotlab"
bash tools/install.sh
