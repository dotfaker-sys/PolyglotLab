# 第三十九轮 · 运行时搬出 /tmp

> 2026-12-10 · 用户：「现在能避免不在那个区装东西就不装，你不会换位置吗？不要在Tep区装」。

## 零、先认错：旧结论把三件事混成了一句

第 22/23 轮写的是「`pip --target` 到持久层直接 `rc=2 [Errno 1]`、散装解包 5 分钟没跑完、配额 187 MB < 散装 444 MB，所以只能放 `/tmp`」。**这个推断是过度概括**——把「持久层不能散装」说成了「不能换位置」。本轮逐项重测：

| 实测 | 结果 |
| --- | --- |
| `/data/workspace` 文件系统 | **fuseblk (virtiofs)** |
| 该层可用空间 | **350 MB** |
| 散装依赖体积 / 文件数 | **608 MB / 9802 文件** |
| `utime` / `hardlink` | **均不支持**（`Errno 1 Operation not permitted`） |
| `pip --target` 直接装持久层 | `rc=2`，`shutil.copytree` 的 `copystat` 在 `.dist-info/*` 上失败 |
| `copytree(copyfile)` 到持久层 | **150 s 只落 118 MB / 608 MB**（超时） |
| `/var/tmp` | **overlayfs、可写、utime+hardlink OK、9.4 GB 可用、不在 `/tmp`** |
| `/usr/local/lib` | 同样 overlayfs / 可写 / 9.4 GB（备选） |
| `/data` | tmpfs / 可写 / 2.2 GB（备选，持久性未证） |

结论：**「持久层放不下散文件」是真的，「不能换位置」是假的**。`/var/tmp` 完全装得下，而且 pip 能直接往里装。

## 一、做了什么

`tools/bootstrap_env.sh` 的运行时根目录从

```sh
RUNTIME_ROOT="${TMPDIR:-/tmp}/polyglotlab_runtime"     # 旧：每轮被清
```

改成

```sh
RUNTIME_BASE="${POLYGLOTLAB_RUNTIME_BASE:-/var/tmp}"
RUNTIME_ROOT="$RUNTIME_BASE/polyglotlab_runtime"        # 新：非 /tmp
```

- **不再读 `TMPDIR`**：平台里它恒为 `/tmp`，正是每轮被清的根因
- 可用 `POLYGLOTLAB_RUNTIME_BASE=/somewhere` 覆盖
- 三级回退：`/var/tmp` 运行时完好 → 持久层归档解包到 `/var/tmp`（离线，不联网）→ 按 `requirements.lock.txt` 联网重装并刷新归档
- 导出新增 `POLYGLOTLAB_RUNTIME_BASE`，便于下游诊断

## 二、顺带挖出并修掉一个更隐蔽的真 bug

**旧归档是第 22 轮打的，不含第 33/38 轮新增的 `duckdb` / `clingo` / `pyarrow`**；而旧 `runtime_ok()` 只自检 `z3 / ortools / pytest / cryptography`，所以归档恢复后「看起来成功」，实际这三个包仍缺——第 38 轮那次 3 个回归失败、要手动 pip 恢复，根因就在这里。

本轮：
- `runtime_ok()` 自检补齐到 7 个包（含 duckdb / clingo / pyarrow）
- `--rebuild` 刷新归档：133 MB → **208 MB**，含全部 32 个锁定包
- 新归档 SHA-256 与 `RUNTIME.sha256` 对齐，测试用流式哈希复核

## 三、实测结果

| 项 | 值 |
| --- | --- |
| `--rebuild` 全量重装 + 打归档 | **36.9 s**，rc=0 |
| 无参数引导（运行时已存在） | **直接命中，0 重装日志** |
| 运行时落点 | `/var/tmp/polyglotlab_runtime`，704 MB |
| `/tmp/polyglotlab_runtime` | **不存在** ✅ |
| 14 个关键包导入 | 全 OK（含 duckdb / clingo / pyarrow） |
| 持久层归档 | 208 MB 单文件，跨会话留存已证实 |

**跨会话铁证**：旧归档 `2026-12-09 09:44` 创建，本会话 `2026-12-10 09:56` 仍在；同期 `/tmp/polyglotlab_runtime` 又被清空。所以「东西能不能留住」和「装在哪」是两件事，之前没拆开。

## 四、诚实边界（不吹）

- **`/var/tmp` 是否跨会话保留，本轮无法自证**：本会话里它是空的，没有历史残留可佐证。已写 `/var/tmp/.polyglotlab_runtime_marker`，**下一轮复核**，不预先写「已保证」。
- **即使 `/var/tmp` 也被清**：持久层 208 MB 归档仍在（跨会话已证实），`restore()` 解包到 `/var/tmp` 实测 ~5.8 s、完全离线、不联网。比旧方案好在：连解包目标也不再是 `/tmp`。
- `/data/workspace` 是 fuseblk，不支持 utime/hardlink、只剩 350 MB，**散装 608 MB 依赖物理放不下** → 持久层只放单个归档，不放散文件。这不是找借口，是上面那张表的实测。
- 归档只是离线缓存，**真相源永远是 `requirements.lock.txt`**。
- 求解引擎 / CLI / frontend / capability 注册表 / AGPL-3.0-only 主项目协议 / B 定位 / 其余外部门槛，一个没动。

## 五、复放

```sh
sh tools/bootstrap_env.sh --verify
sh tools/bootstrap_env.sh --rebuild     # 强制重装并刷新归档
eval "$(sh tools/bootstrap_env.sh)"     # 日常引导
python3 -m pytest -q tests/test_round39.py
cat /var/tmp/.polyglotlab_runtime_marker   # 下轮复核跨会话留存
```
