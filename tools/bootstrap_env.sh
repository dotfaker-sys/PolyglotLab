#!/bin/sh
# ---------------------------------------------------------------------------
# PolyglotLab 第 39 轮 · 离线环境引导（运行时搬出 /tmp）
#
# 第 22 轮旧结论「不能换位置」是**过度概括**，逐项实测拆开后是三件事：
#   1. /data/workspace 是 fuseblk（virtiofs），**不支持 utime / hardlink**，
#      pip --target 直接 rc=2 [Errno 1]；9802 个小文件逐个写 150 s 只落 118 MB。
#   2. 该持久层只剩 350 MB，而散装依赖实测 **608 MB / 9802 文件** → 物理放不下。
#   3. 但 `/var/tmp` 是 overlayfs、可写、支持 utime+hardlink、9.4 GB 可用，
#      **且不在 /tmp**。把运行时目录换到这里即可：pip 能直接装、无需归档中转，
#      也不再随 /tmp 的会话清理一起消失。
#
# 持久层 /data/workspace/.polyglotlab_env/ 仍放**单个**压缩归档作离线兜底
# （实测 2026-12-09 09:44 创建、2026-12-10 09:56 仍在，跨会话留存已证实）。
# 三级回退：/var/tmp 运行时完好 → 从持久层归档解包到 /var/tmp → 按锁文件联网重装。
# 第 39 轮顺带修：旧归档是第 22 轮打的，不含第 33/38 轮新增的
# duckdb / clingo / pyarrow，故 `--rebuild` 刷新为全部 32 个锁定包。
#
# 真相源永远是 requirements.lock.txt；归档只是「离线缓存」，不是新真相源。
# 用法（stdout 只输出 export 语句，日志全走 stderr）：
#   eval "$(sh tools/bootstrap_env.sh)"
#   sh tools/bootstrap_env.sh --verify      # 只校验，不写变量
#   sh tools/bootstrap_env.sh --rebuild     # 强制按锁文件重装并刷新归档
# 覆盖：POLYGLOTLAB_RUNTIME_BASE=/somewhere sh tools/bootstrap_env.sh
# 跨会话标记：/var/tmp/.polyglotlab_runtime_marker（下一轮复核）
# ---------------------------------------------------------------------------
set -eu

log() { printf '%s\n' "$*" >&2; }

REPO_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
WORKSPACE=$(CDPATH= cd -- "$(dirname -- "$REPO_ROOT")" && pwd)
ENV_HOME="$WORKSPACE/.polyglotlab_env"

# 第 39 轮：默认运行时落在 /var/tmp（overlay2、非 /tmp、支持 utime/hardlink）。
# 不再读 TMPDIR —— 平台里它恒为 /tmp，正是每轮被清的根因。
# 第 56 轮： interpreter 可注入。原实现自检与三处 pip install 都写死 `python3`，
# 用 3.12 解释器启动 pytest 但 PATH 里 python3 仍指向系统 3.11 时，脚本按 3.11
# 重装，锁文件 wheel 多为 cp312 → 安装失败。默认仍是 `python3`（向后兼容），
# 但调用方可经 POLYGLOTLAB_PYTHON 指定绝对路径，确保脚本与调用者同一解释器。
PYTHON_BIN="${POLYGLOTLAB_PYTHON:-python3}"
RUNTIME_BASE="${POLYGLOTLAB_RUNTIME_BASE:-/var/tmp}"
RUNTIME_ROOT="$RUNTIME_BASE/polyglotlab_runtime"
MARKER="$RUNTIME_BASE/.polyglotlab_runtime_marker"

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
    # 第 39 轮：自检必须覆盖全部新增依赖，否则旧归档会「看起来恢复成功」，
    # 实际 duckdb / clingo / pyarrow 仍缺失（第 38 轮就踩过）。
    PYTHONPATH="$DEPS" "$PYTHON_BIN" -c \
        'import z3, ortools, pytest, cryptography, duckdb, clingo, pyarrow' \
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
    log "[bootstrap] 已同步 Soufflé 二进制与 G3 证据到 $RUNTIME_BASE"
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
    log "[bootstrap] 从持久层归档恢复运行时到 $RUNTIME_BASE（离线，无需联网）"
    rm -rf "$RUNTIME_ROOT"
    mkdir -p "$RUNTIME_ROOT"
    # -m 不恢复 mtime：virtiofs 的 utime 缺陷在别处也踩过
    tar --zstd -xmf "$ARCHIVE" -C "$RUNTIME_ROOT" || return 1
    sync_solver_assets || return 1
    runtime_ok
}

build_and_pack() {
    log "[bootstrap] 归档缺失/校验失败 → 按锁文件重装到 $RUNTIME_BASE 并刷新归档"
    [ -f "$LOCK" ] || { log "[bootstrap] 缺锁文件 $LOCK"; return 1; }
    rm -rf "$RUNTIME_ROOT"
    mkdir -p "$DEPS" "$DEVTOOLS" "$MYPY" "$ENV_HOME"
    "$PYTHON_BIN" -m pip install --disable-pip-version-check --no-input \
        --target "$DEPS" -r "$LOCK" >&2 || return 1
    "$PYTHON_BIN" -m pip install --disable-pip-version-check --no-input \
        --target "$DEVTOOLS" ruff==0.17.6 types-PyYAML==6.0.12.20261206 >&2 || return 1
    "$PYTHON_BIN" -m pip install --disable-pip-version-check --no-input \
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

write_marker() {
    # 供下一轮/下一会话复核「/var/tmp 是否真的跨会话保留」；只写一次，不覆盖。
    [ -f "$MARKER" ] && return 0
    printf 'created=%s\nbase=%s\nnote=第 39 轮：运行时搬出 /tmp，跨会话留存待复核\n' \
        "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$RUNTIME_BASE" > "$MARKER" 2>/dev/null || true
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
write_marker

# stdout 只给 export 语句，供 eval 使用
printf 'export POLYGLOTLAB_RUNTIME_BASE=%s\n' "$RUNTIME_BASE"
printf 'export POLYGLOTLAB_RUNTIME_ROOT=%s\n' "$RUNTIME_ROOT"
printf 'export POLYGLOTLAB_DEPS=%s\n' "$DEPS"
printf 'export POLYGLOTLAB_DEVTOOLS=%s\n' "$DEVTOOLS"
printf 'export POLYGLOTLAB_MYPY=%s\n' "$MYPY"
# devtools 里含 types-PyYAML stub，mypy 固定口径需要它；第 22 轮实测漏掉会报 import-untyped
printf 'export PYTHONPATH=%s:%s\n' "$DEPS" "$DEVTOOLS"
printf 'export PATH=%s/bin:$PATH\n' "$DEVTOOLS"
