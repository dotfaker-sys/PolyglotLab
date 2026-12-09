# 第十五轮 · 归因修正、独立 userland 验证与 SBOM 输入补齐

> 2026-12-08 · 按外部技术建议逐条实测。原则全收，归因按数据改，边界不松。

## 0. 三条结论

1. **解包慢不是 proot 的锅**：上一轮和本轮 A/B/C 都是宿主侧纯 tar，
   真因是 virtiofs 不支持 hard link；同一条命令换 overlay2 从 150 s 超时变 1.2 s。
   用户「宿主侧纯 tar 秒级」的预测成立，工程原则照收。
2. **第 14 轮最后一个 userland open question 收口**：官方 ubuntu-2404 deb 的
   soufflé 二进制在独立 Ubuntu 24.04 userland 内 G3 四项全 PASS，
   与 vendored 构建、官方 2204 deb **三方行为逐行一致**。仍共享宿主内核。
3. **SBOM 输入补齐，但 L5 仍 UNVERIFIED**：OR-Tools `Dependencies.txt`
   + 13 份上游 LICENSE 原文；OpenTUI 16 份内嵌许可原文 + `FFMPEG-SOURCE.md`
   + `bun.lock` / `Cargo.lock` 定位。自动 SPDX 判定实测不可靠，一律降级为人工复核。

## 1. 归因修正（详见 `docs/环境规范_批量IO与跨内核分工.md`）

| 组 | 命令 | FS | proot | 结果 |
| --- | --- | --- | --- | --- |
| A | `tar -xzmf` → `/data/workspace` | virtiofs | 否 | 150.2 s 超时，584 文件，`Cannot hard link ... Function not implemented` |
| B | `tar -xzmf` → `/tmp` | overlay2 | 否 | **1.2 s**，2554 文件，rc=0 |
| C | `bsdtar -xzf` → `/tmp` | overlay2 | 否 | **0.6 s**，2554 文件，rc=0 |

proot 5.1.0 补 `libtalloc2` 后 `--version` OK，但 exec 客户程序一律
`terminated with signal 31 (SIGSYS)`（宿主 seccomp 拦 ptrace），`-r <rootfs>` 同样失败。
本沙盒用 `bwrap --unshare-user --uid 0` 承载等价语义，实测通过。
用户给的 `-0 / -r / -b /proc -b /sys -b /dev / -b out:/out` 语义已写入规范；
并补一条本沙盒特有坑：**bwrap 不自动绑 resolv.conf**，guest 内 `apt-get update`
曾因 DNS 失败，改走宿主侧下载 deb 再解包解决。

## 2. 独立 Ubuntu 24.04 userland 验证

宿主侧：1.2 s 解出 rootfs（`PRETTY_NAME="Ubuntu 24.04 LTS"`），
从 noble 软件池取 3 个 deb 补齐最小镜像缺的库：

| deb | 字节 | 补的库 |
| --- | --- | --- |
| `libgomp1_14-20240412-0ubuntu1` | 147,370 | `libgomp.so.1` |
| `libncurses6_6.4+20240113-1ubuntu2` | 111,902 | `libncurses.so.6` |
| `libsqlite3-0_3.45.1-1ubuntu2` | 700,866 | `libsqlite3.so.0` |

`ldd` 11/11 全部 `=> /lib/x86_64-linux-gnu/...`，无 `not found`。
bwrap 进入后（`/pl_bin` + `/pl_lib` 提供 mcpp 与 `libmcpp.so.0`）：

| 项 | 结果 |
| --- | --- |
| `--version` | **`Version: 2.5 (2.5)`**，rc=0 |
| SAT | exit 0，6 行可达关系 |
| UNSAT | exit 0，3 行可达关系 |
| 错误态 | exit 1 + `Error: Undefined type in attribute x:NoSuchType` |
| 三方差分 | vendored / 官方 2204 / 官方 2404 **逐行一致** |

证据 `third_party/souffle_official_release/official_2404_userland.json`。
**首轮失败如实留着**：用了 `-D-`（输出到 stdout）没生成 `reachable.csv`，
改 `-D <绝对目录>` 后通过，是脚本参数问题不是二进制缺陷。

边界：只收口 userland 维度，**仍共享宿主内核 6.6.69**；
`regen_cross_kernel = NOT_EXECUTED`。

## 3. 跨内核那一半：镜像可行，qemu 前置全缺

`mkfs.ext4 -d` 路线本轮实测可用：先 `truncate -s 512M`（直接 `mkfs.ext4 -d DIR -F FILE`
会报「file does not exist and no size was specified」），再灌目录
**0.7 s** 生成 512 MB 镜像，`debugfs -R "ls -l /etc"` 不 mount 即可校验；
属主 1000/1000、setuid 位已丢，当测试盘用。

四项前置实测：

| 前置 | 状态 |
| --- | --- |
| `/dev/kvm` | MISSING（只能 TCG） |
| `/boot/vmlinuz-*` | MISSING（容器没有宿主 `/boot`，用户说的「现成第一个跨内核数据点」在此不成立） |
| `/boot/initrd.img-*` | MISSING |
| `qemu-system-x86_64` | MISSING |

结论：镜像制备半段可行且留痕；**qemu 启动内核半段四项全缺，跨内核仍是外部条件**。
分工写死：proot/bwrap 管 userland，qemu 管内核；两头共用宿主侧带 SHA-256
留痕的金目录，每次 reflink 出一份、输出落 `/out` 并附 manifest。

## 4. OR-Tools：按 `Dependencies.txt` 补上游许可输入

`https://raw.githubusercontent.com/google/or-tools/v9.15/Dependencies.txt`
（348 B）给出 **19 个** C++ 依赖的精确版本（ZLIB 1.3.1、abseil-cpp 20250814.1、
Protobuf v33.1、Eigen 3.4.0、Re2、COIN-OR 五件套、HiGHS、SCIP、Soplex、
pybind11 系列、googletest、benchmark）。

`tools/fetch_upstream_licenses.py` 逐项映射到上游仓库 tag 取 LICENSE 原文，
**13/19 取回**，落盘 `third_party/ortools_upstream/LICENSES/`，
逐项记录 URL / HTTP / 字节 / SHA-256 / 文本特征于
`upstream_license_inventory.json`。未取回 6 项如实标
`NO_MATCHING_LICENSE_AT_REF` / `NO_UPSTREAM_MAPPING`（含 SCIP、Soplex、Eigen、GLPK）。

**自动 SPDX 判定已废弃**：实测纯文本规则把 zlib LICENSE 误标成
`PROPRIETARY-OR-ACADEMIC`。所有条目标 `REQUIRES_MANUAL_REVIEW`，
`text_features` 仅作人工复核索引。这正是用户说的「自建 SPDX/CycloneDX」
里**必须人工**的那一步。

工具可得性：`syft` / `trivy` / `grype` 全 MISSING，PyPI `cyclonedx-bom 9.0.2`
可查但未装（本机已有自研 CycloneDX 1.6 导出）。
**关键边界**：Syft/Trivy 扫 ELF 也只能给 NEEDED 动态依赖与包元数据，
静态链接进 `.so` 的 abseil/protobuf/re2/COIN-OR 没有独立文件可枚举——
L2 已实测 116 个 NEEDED，**L5 仍 UNVERIFIED**。

## 5. OpenTUI：16 份许可原文 + lock 文件定位

从腾讯 npm 镜像重取 `@opentui/core-linux-x64@0.9.17` tarball，
SHA-256 `88e8027c…` 与第九轮记录**逐字一致**；
`tools/extract_opentui_licenses.py` 抽出 **16/16** 份内嵌许可/归属文本，
字节与 SHA-256 全部匹配第九轮清单，落盘 `third_party/opentui_licenses/`：

- `FFMPEG-SOURCE.md`（FFmpeg 源码获取方式，LGPL 合规要用）
- `PATENTS-LIBWEBP`（专利授权文本，非许可证）
- `LICENSE-FFMPEG` 26.5 KB、`LICENSE-LLVM` 16.7 KB、`LICENSE-ZLIB`、
  `LICENSE-MINGW-W64`、`LICENSE-WUFFS`、`AUTHORS-LIBWEBP` 等

同样**不做自动 SPDX 推断**（实测会把 `FFMPEG-SOURCE.md` 误标成 Zlib、
`LICENSE-STB` 误标成说明文本），全部 `REQUIRES_MANUAL_REVIEW`。

按建议从上游 tag `v0.9.17` 仓库定位并落盘：
`bun.lock`（196,203 B）、`packages/rust/Cargo.lock`（50,055 B），
见 `third_party/opentui_licenses/locks/LOCKS.json`。
`cargo deny` / `cargo about` 生成 SBOM **未开展**——TUI 仍是
`G3_SPIKE_PASS_NOT_INTEGRATED`，G4–G6 未做，本轮只补证据原文，不改变状态。

## 6. 改了什么

| 文件 | 改动 |
| --- | --- |
| `docs/环境规范_批量IO与跨内核分工.md` | 新增：ptrace 税边界、宿主侧批量 I/O、proot/bwrap 等价参数表、qemu 四项前置、reflink 金目录分工 |
| `docs/第十五轮_归因修正与SBOM输入补齐.md` | 本文件 |
| `third_party/round15_evidence/MEASUREMENTS.json` | 全部实测数据（解包计时、proot SIGSYS、ldd、mkfs、四项前置、SBOM 统计） |
| `tools/fetch_upstream_licenses.py` / `tools/extract_opentui_licenses.py` | 可重放脚本，均带诚实边界声明 |
| `third_party/ortools_upstream/` | `Dependencies.txt`、`README.md`（OR-Tools sat README）、13 份 LICENSE 原文、`upstream_license_inventory.json` |
| `third_party/opentui_licenses/` | 16 份许可原文、`INVENTORY.json`、`locks/{bun.lock,Cargo.lock,LOCKS.json}` |
| `third_party/souffle_official_release/official_2404_userland.json` | 独立 userland 三方差分结果 |
| `backend-references/souffle.yaml` | 收口 2404 open question，新增 `independent_2404_userland` 段 |
| `tests/test_round15.py` | 新增回归（12 例） |
| `tools/g6_release.py` / `RELEASE.md` | 新增 L4 输入补齐与 2404 userland 行；**L5 与跨内核仍 UNVERIFIED** |
| `docs/施工流程.md` | 第 8 节剩余项更新 + 第 20 节 |

## 7. 诚实边界（逐条）

- **跨机器/跨内核字节级可复现构建仍 UNVERIFIED**：本轮收口的是
  userland 维度，proot/bwrap 共享宿主内核，`regen_cross_kernel = NOT_EXECUTED`。
- **L5 静态链接内嵌第三方组件清单与 SPDX 仍 UNVERIFIED**：`Dependencies.txt`
  是上游声明，取到 LICENSE 不证明组件被静态链接进 `libortools.so.9`；
  版本串来自 tag `v9.15`，未与 wheel `9.15.6755` 做二进制级交叉验证。
- **TUI 仍 `G3_SPIKE_PASS_NOT_INTEGRATED`**：`cargo deny/about` 未跑，
  Node ≥26.4.0 路径、真实交互式 TTY、16 份许可逐项法律复核未做。
- 正式发布信任链（KMS/硬件密钥）、L0 Ruff/mypy、L6 性能、Benchmark
  `holdout=0`、SQLite `JSONL_FALLBACK`，全部未变。
- 求解引擎 / CLI / frontend / capability 一行未改，
  `reach-compare` 仍 `True/True/双路径`。

全量（**第 15 轮当时值**）**144 passed**；`verify_release.py` PASS；制品两次生成字节一致。

## 8. 复现

```bash
# 宿主侧解包（避开 virtiofs）
tar -xzmf ubuntu-base-24.04-base-amd64.tar.gz -C /tmp/rfs_overlay   # 1.2 s

# 补 3 个库（宿主侧）→ bwrap 进入 → 跑官方 2404 二进制
# 详见 docs/环境规范_批量IO与跨内核分工.md §3

python3 tools/fetch_upstream_licenses.py
python3 tools/extract_opentui_licenses.py /tmp/opentui_platform.tgz
PYTHONPATH=src:<DEPS_DIR> python -m pytest tests/test_round15.py -q
```

### 补记：上游许可抓取改为缓存重放（确定性）

上游放行域偶发限流：无缓存时同一脚本两次运行分别取回 12/19 与 11/19
（googletest / benchmark / abseil 等轮流失败）；叠上本沙盒
`/usr/local/bin/curl` 自带的 `--retry 3` 后，单个失败项要 200 多秒。

`tools/fetch_upstream_licenses.py` 现默认 **CACHE_REPLAY**：扫描
`LICENSES/` 已落盘的原文、按映射表重建记录，**2.8 秒、每次一致**，
把历史所有成功抓取的原文如实入账 → **13/19**；`--refresh` 才联网重新探测。
CACHE_REPLAY 的 `http=200` 是首次实测观察值，显式标 `evidence_mode`，
不冒充本次联网结果。逐项 SPDX 仍全部 `REQUIRES_MANUAL_REVIEW`，L5 仍 UNVERIFIED。

---

## 第 17 轮补记（2026-12-08 · 结论已更新）

本文写作时的 L0 状态（`BASELINE_ONLY_NOT_GATED` / 213 项 / 未接入门禁）
**在当时成立**，原样保留、不改写。第 17 轮已按本文写明的下一步完成整改：

- ruff 0.17.6 固定口径（408 规则，`--ignore EXE002`）**0 项**，
  mypy 1.18.2 **0 项 / 23 文件**，状态 `GATED_ZERO_FINDINGS`；
- `tools/g6_release.py:check_l0_gate()` 以**离线证据哈希**接入发布门禁，
  不现场调用 L0 工具，不破坏确定性；
- 起点如实取本轮重跑的 216（排除 EXE002 后 169），未对齐历史 213；
- **更正一处归因**：`EXE002` 官方含义是「可执行 .py 缺 shebang」，
  本文误写成 EXE001 的含义。47 个文件权限全为 `0o777`，是 virtiofs
  环境伪告警，显式排除并留证，规则集 408 条未变；
- 26 行 noqa 是逐行附理由的文档化抑制，不是缺陷修复；47 项 EXE002 是排除，不是修复。

详见 `docs/第十七轮_L0整改与门禁接入.md` 与
`supply_chain/l0_static_check.json`（schema 2.0，含历史基线双轨记录）。

> 第 18 轮口径校正：本文个别表格曾写「12 份 LICENSE」，与证据
> `third_party/ortools_upstream/upstream_license_inventory.json`
> （`license_files_fetched: 13`，`LICENSES/` 目录实测 13 个文件）不符，已统一为 **13 份**。
> 「无缓存时两次运行分别取回 12/19 与 11/19」是当时的抓取过程记录，保留不改。

> **第 20 轮补记（2026-12-09）**：本文「qemu 四项前置全缺 / regen_cross_kernel
> 未执行」在**当时成立**，原样保留。第 20 轮已自行下载 qemu 6.2.0 + 6.8 内核 +
> busybox，用 TCG 成功启动跨内核 guest（详见 `docs/第二十轮_自行下载与跨内核启动.md`）。
> 但 `regen_cross_kernel` **仍 NOT_EXECUTED**——guest 内未重生成制品、未比对字节，
> 这一条没有被本轮改写。
