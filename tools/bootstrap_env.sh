#!/bin/sh
# ---------------------------------------------------------------------------
# PolyglotLab 第 22 轮 · 离线环境引导
#
# 为什么不是「把依赖直接装到持久层」：
#   实测 pip --target 到 virtiofs 直接 rc=2，[Errno 1] Operation not permitted
#   （utime / hard link 不被支持），22.8 s 只落 9 个文件；同命令装到 overlay2
#   22.3 s 完整落 8773 个文件 / 364 MB。且持久层配额 500 MB，散装依赖约 444 MB
#   放不下。故：**持久层只放单个压缩归档（避开散文件），运行时仍在 overlay2**。
#
# 真相源永远是 requirements.lock.txt；归档只是「离线缓存」，不是新真相源。
# 用法（stdout 只输出 export 语句，日志全走 stderr）：
#   eval "$(sh tools/bootstrap_env.sh)"
#   sh tools/bootstrap_env.sh --verify      # 只校验，不写变量
#   sh tools/bootstrap_env.sh --rebuild     # 强制按锁文件重装并刷新归档
# ---------------------------------------------------------------------------
set -eu

log() { printf '%s\n' "$*" >&2; }

REPO_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
WORKSPACE=$(CDPATH= cd -- "$(dirname -- "$REPO_ROOT")" && pwd)
ENV_HOME="$WORKSPACE/.polyglotlab_env"
RUNTIME_ROOT="${TMPDIR:-/tmp}/polyglotlab_runtime"
ARCHIVE="$ENV_HOME/runtime.tar.zst"
SUMS="$ENV_HOME/RUNTIME.sha256"
LOCK="$REPO_ROOT/requirements.lock.txt"

DEPS="$RUNTIME_ROOT/deps"
DEVTOOLS="$RUNTIME_ROOT/devtools"
MYPY="$RUNTIME_ROOT/mypy"

MODE=${1:-}

runtime_ok() {
    [ -x "$DEVTOOLS/bin/ruff" ] || return 1
    [ -d "$MYPY/mypy" ] || return 1
    PYTHONPATH="$DEPS" python3 -c 'import z3, ortools, pytest, cryptography' \
        >/dev/null 2>&1 || return 1
    # 第 23 轮：求解热路径的本地副本也必须就位，否则 health_check 会落回 virtiofs
    [ -x "$RUNTIME_ROOT/third_party/souffle/bin/souffle" ] || return 1
    [ -f "$RUNTIME_ROOT/spikes/souffle_install_result.json" ] || return 1
    return 0
}

sync_solver_assets() {
    # 持久层/工程目录是真相源，本地盘只放执行副本；每次重置后重建一次。
    # 只在副本缺失时复制，避免每轮命令都读一遍 virtiofs 上的 17 MB 二进制。
    [ -x "$RUNTIME_ROOT/third_party/souffle/bin/souffle" ] && \
        [ -f "$RUNTIME_ROOT/spikes/souffle_install_result.json" ] && return 0
    mkdir -p "$RUNTIME_ROOT/third_party" "$RUNTIME_ROOT/spikes" || return 1
    cp -a "$REPO_ROOT/third_party/souffle" "$RUNTIME_ROOT/third_party/" || return 1
    cp -a "$REPO_ROOT/spikes/souffle_install_result.json" \
          "$RUNTIME_ROOT/spikes/" || return 1
    log "[bootstrap] 已同步 Soufflé 二进制与 G3 证据到 overlay2 本地盘"
    return 0
}

archive_ok() {
    [ -f "$ARCHIVE" ] && [ -f "$SUMS" ] || return 1
    expect=$(awk 'NR==1 {print $1}' "$SUMS")
    [ -n "$expect" ] || return 1
    actual=$(sha256sum "$ARCHIVE" | awk '{print $1}')
    [ "$actual" = "$expect" ] || {
        log "[bootstrap] 归档 SHA-256 不符，拒绝解包：$ARCHIVE"; return 1;
    }
    return 0
}

restore() {
    archive_ok || return 1
    log "[bootstrap] 从持久层归档恢复运行时（离线，无需联网）"
    rm -rf "$RUNTIME_ROOT"
    mkdir -p "$RUNTIME_ROOT"
    # -m 不恢复 mtime：virtiofs 的 utime 缺陷在别处也踩过
    tar --zstd -xmf "$ARCHIVE" -C "$RUNTIME_ROOT" || return 1
    sync_solver_assets || return 1
    runtime_ok
}

build_and_pack() {
    log "[bootstrap] 归档缺失/校验失败 → 按锁文件重装并刷新归档"
    [ -f "$LOCK" ] || { log "[bootstrap] 缺锁文件 $LOCK"; return 1; }
    rm -rf "$RUNTIME_ROOT"
    mkdir -p "$DEPS" "$DEVTOOLS" "$MYPY" "$ENV_HOME"
    python3 -m pip install --disable-pip-version-check --no-input \
        --target "$DEPS" -r "$LOCK" >&2 || return 1
    python3 -m pip install --disable-pip-version-check --no-input \
        --target "$DEVTOOLS" ruff==0.17.6 types-PyYAML==6.0.12.20261206 >&2 || return 1
    python3 -m pip install --disable-pip-version-check --no-input \
        --target "$MYPY" mypy==1.18.2 >&2 || return 1
    sync_solver_assets || { log "[bootstrap] 求解器资产同步失败"; return 1; }
    runtime_ok || { log "[bootstrap] 重装后自检失败"; return 1; }
    tar --zstd -cf "$ARCHIVE.tmp" -C "$RUNTIME_ROOT" deps devtools mypy || return 1
    mv "$ARCHIVE.tmp" "$ARCHIVE"
    sha256sum "$ARCHIVE" | awk '{print $1"  runtime.tar.zst"}' > "$SUMS"
    log "[bootstrap] 归档已刷新：$ARCHIVE"
}

# ---- 主流程 ---------------------------------------------------------------
# git 全局配置写在 HOME，不随仓库走；实测第 22 轮收尾时 ~/.gitconfig 又被重置清空，
# 连 git status 都报 dubious ownership。顺手做幂等恢复，让「一条命令」真正全恢复。
restore_git_config() {
    command -v git >/dev/null 2>&1 || return 0
    [ -d "$REPO_ROOT/.git" ] || return 0
    if ! git config --global --get-all safe.directory 2>/dev/null \
            | grep -Fxq "$REPO_ROOT"; then
        git config --global --add safe.directory "$REPO_ROOT" >/dev/null 2>&1 || true
        log "[bootstrap] 已恢复 git safe.directory（HOME 重置会清掉它）"
    fi
    git -C "$REPO_ROOT" config core.filemode false >/dev/null 2>&1 || true
}

case "$MODE" in
    --verify)
        if runtime_ok; then
            log "[bootstrap] 运行时 OK：$RUNTIME_ROOT"; exit 0
        fi
        log "[bootstrap] 运行时缺失，需先执行无参数引导"; exit 1
        ;;
    --rebuild)
        build_and_pack || exit 1
        ;;
    "")
        if ! runtime_ok; then
            if ! restore; then
                log "[bootstrap] 归档不可用 → 回退到按锁文件重装"
                build_and_pack || exit 1
            fi
        fi
        ;;
    *)
        log "[bootstrap] 未知参数：$MODE"; exit 2
        ;;
esac

restore_git_config

# stdout 只给 export 语句，供 eval 使用
printf 'export POLYGLOTLAB_RUNTIME_ROOT=%s\n' "$RUNTIME_ROOT"
printf 'export POLYGLOTLAB_DEPS=%s\n' "$DEPS"
printf 'export POLYGLOTLAB_DEVTOOLS=%s\n' "$DEVTOOLS"
printf 'export POLYGLOTLAB_MYPY=%s\n' "$MYPY"
# devtools 里含 types-PyYAML stub，mypy 固定口径需要它；第 22 轮实测漏掉会报 import-untyped
printf 'export PYTHONPATH=%s:%s\n' "$DEPS" "$DEVTOOLS"
printf 'export PATH=%s/bin:$PATH\n' "$DEVTOOLS"
