# Soufflé 2.5 · 用户态构建记录

> 本目录内的 `bin/souffle` **不是**官方 release `.deb` 解包产物，而是从官方 tag 源码在
> 施工沙盒内编译得到的。原因是出网策略放行 `codeload.github.com` 与腾讯 Ubuntu 镜像，
> 但拒绝 `release-assets.githubusercontent.com`（403 `policy_default_denied`）。

## 1. 源码

- 仓库：`https://github.com/souffle-lang/souffle`
- tag：`2.5`（GitHub Releases API `latest` 返回，published `2025-03-24T14:19:34Z`）
- 下载：`https://codeload.github.com/souffle-lang/souffle/tar.gz/refs/tags/2.5`
- tarball：9,707,629 字节
- SHA-256：`5d009ad6c74ccec10207d865c059716afac625759bff7c8070e529bd80385067`
- 许可证：`LICENSE` 原文 UPL-1.0（Copyright (c) 2016 Oracle and/or its affiliates）
- 语法核验样本：`tests/evaluation/eqrel_reachable/eqrel_reachable.dl`

**双官方域交叉核验（第 5 轮补做）**：`codeload.github.com` tarball 内文件与
`raw.githubusercontent.com` 的 tag 文件逐字节 SHA-256 比对，三个关键文件全一致：

| 文件 | SHA-256 前 20 | 一致 |
| --- | --- | --- |
| `CMakeLists.txt` | `ba49611d92d2f1046bea` | ✅ |
| `LICENSE` | `a8fa2b59b71f4bf1aaf8` | ✅ |
| `debian/control` | `5b75528566c9794530ea` | ✅ |

两个互相独立的官方放行域给出相同字节，确认编译输入是官方 tag `2.5` 源码。

## 2. 构建依赖（全部用户态，无 root/sudo）

从 `https://mirrors.cloud.tencent.com/ubuntu/` 的 jammy `main`/`universe` 池下载 `.deb`，
用 `dpkg-deb --fsys-tarfile X.deb | tar -xm -C <root>` 解包（`-m` 跳过 utime，
因为 `/data/workspace` virtiofs 禁止改时间戳）：

| 包 | 用途 |
| --- | --- |
| `bison 2:3.8.2+dfsg-1build1` | 生成 parser.cc |
| `flex 2.6.4-8build2` | 生成 scanner.cc |
| `m4 1.4.18-5ubuntu2` + `libsigsegv2` | flex/bison 的宏处理器 |
| `mcpp 2.7.2-5` + `libmcpp0` | Soufflé 运行时预处理器 |
| `libffi-dev` `libsqlite3-dev` `zlib1g-dev` `libncurses5-dev` `libtinfo-dev` `libfl-dev` | 头文件（最终配置中大部分特性已关闭） |
| pip `cmake==3.31.6` wheel | CMake 3.31.6（从腾讯 PyPI 镜像取得） |

系统已有：`g++ 11.4.0`、`make 4.3`、`git 2.34.1`。

环境变量：`M4=<tc>/usr/bin/m4`、`BISON_PKGDATADIR=<tc>/usr/share/bison`。

## 3. CMake 配置

```
cmake -S souffle-2.5 -B build -DCMAKE_BUILD_TYPE=Release \
  -DSOUFFLE_USE_CURSES=OFF -DSOUFFLE_USE_SQLITE=OFF -DSOUFFLE_USE_ZLIB=OFF \
  -DSOUFFLE_USE_LIBFFI=OFF -DSOUFFLE_USE_OPENMP=OFF -DSOUFFLE_SWIG=OFF \
  -DSOUFFLE_SWIG_JAVA=OFF -DSOUFFLE_SWIG_PYTHON=OFF \
  -DSOUFFLE_DOMAIN_64BIT=ON -DSOUFFLE_ENABLE_TESTING=OFF
cmake --build build --target souffle -j1
```

`-j4` 曾因内存不足被 OOM killer 终止 `cc1plus`，改 `-j1` 增量续编成功。

## 4. 产物

| 文件 | 说明 |
| --- | --- |
| `bin/souffle` | 17 MB ELF x86-64 PIE，动态链接系统 libstdc++/libc/pthread |
| `bin/mcpp` | 运行时调用的 Datalog 预处理器 |
| `lib/libmcpp.so.0` | mcpp 运行库 |
| `lib/libsigsegv.so.2` | m4 运行库（保留以防预处理链需要） |
| `SHA256SUMS` | 四个文件的真实 SHA-256 |

运行时只需：`LD_LIBRARY_PATH=<本目录>/lib`、`PATH=<本目录>/bin`。

## 5. 验证

- `souffle --version`：`Version: (UNKNOWN)`（非 git 仓库导致版本字段不完整，**如实保留**）
- `spikes/souffle_install_spike.py`：SAT 用例输出传递闭包含 `0→3`；
  UNSAT 用例不含查询对；错误程序返回非零/诊断；G3 = PASS
- 官方 `reachable.dl` 示例实际输出 6 个可达对
- **独立 rootfs 执行验证（第 6 轮）**：官方 `ubuntu-base-22.04-base-amd64.tar.gz`
  （SHA-256 与官方 `SHA256SUMS` 一致）经 `bwrap --unshare-user --uid 0` 起为
  `uid=0` 的 Ubuntu 22.04 环境，把本目录二进制 bind 进去直接运行 `souffle -D-`，
  输出 6 个可达对且 `exit=0`。证明 ABI 兼容、不依赖宿主 user site-packages。
  注意：验证的是**执行**，不是重新编译出相同字节。
- **官方 GPG 签名校验链（第 7 轮）**：从 `souffle-lang/ppa` 官方仓库（经
  `codeload` / `raw.githubusercontent`，均放行）取回 `InRelease`、`Release.gpg`、
  `Release`、`Packages`、公钥与官方 2.4 deb；`gpgv` / `gpg --verify` 均
  **Good signature**，四层哈希逐层一致。证据在 `official_ppa_evidence/`。
  这是**官方 PPA 历史版本（最高 2.4）**；官网明确 PPA 已停止维护，
  **不能等价替代 2.5 release 资产的 sha512sum.txt**。

## 6. 诚实边界

- 未取得官方 release `.deb` 及其 `sha512sum.txt`，因此**无法核对官方制品校验值**；
  第 5 轮又实测 30+ 条路径仍被同一出网策略网关拒绝（详见
  `docs/官方制品获取尝试记录.md`）；完整性依据是官方 tag tarball 的 SHA-256 +
  双官方域交叉核验 + 本文件记录的构建配方 + `SHA256SUMS`。
- `Version: (UNKNOWN)` 不代表版本不确定：tag、tarball 哈希与源码内容一致可查。
- 二进制内嵌第三方组件清单、跨机器字节级可复现构建仍未验证。
- 若换平台/架构必须重新编译，不能复用本目录二进制。
