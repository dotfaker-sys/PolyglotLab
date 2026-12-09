# PolyglotLab 第六轮 · 按你说的起 PRoot + 放 Ubuntu，再下载

> 2026-12-08 · 这轮是**照做之后的实测**，不是解释。

## 先给结论

我照做了：真装了 proot、真拉了官方 Ubuntu 22.04 rootfs、真在容器里 uid=0 跑 apt 和 curl 去下载。
**结果没变：`sha512sum.txt` 仍是 403，`UNVERIFIED` 保留。**

但查清了最后一层根因，也拿到一个真增益。

## 1. 真搭起来了什么

- proot 5.1.0：从 Ubuntu universe 的 `proot_5.1.0-1.3_amd64.deb` + `libtalloc2` 解包，`proot --version` 正常
- **官方 Ubuntu 22.04 base rootfs**：腾讯 `ubuntu-cdimage` 的 `ubuntu-base-22.04-base-amd64.tar.gz`，29,824,980 字节，SHA-256 `df6fe77c…b07`，与目录里官方 `SHA256SUMS` **逐字一致**；解包 2,618 个文件，`PRETTY_NAME="Ubuntu 22.04 LTS"`
- 容器：`uid=0(root)`，`apt-get update` 成功拉了 **51.3 MB** 索引，装上容器原生的 `curl 7.81.0`

**一个必须说的障碍**：PRoot 本体在这个沙盒里 exec 客户程序一律 `signal 31`（SIGSYS）——
宿主 seccomp 拦了 proot 依赖的 ptrace。所以我换成**等价的用户态容器**
（`bwrap --unshare-user --uid 0` / `unshare -Urm chroot`），用的是**同一个官方 Ubuntu rootfs**。
你要的「隔离 Ubuntu + root + 自己的 apt」确实有，只是承载方式换了。

## 2. 为什么容器里也一样 403

容器里发现出网统一经 **TLS 中间代理**（curl 报找不到代理 CA bundle，补上才工作）。
于是链路是：

```
任何进程（宿主 / proot / 容器 / apt / curl）
   → 同一套网络栈 → TLS 出网代理（按目标 Host 白名单判定）
   → 放行 200 / 拒绝 403 policy_default_denied
```

**换 rootfs、换 uid=0、换 apt 源、换 curl 版本，都改不了这一层。**
PRoot 解决的是「没 root / 包管理 / 文件系统视图」，不是出网策略。
这也解释了四个 GitHub 域名同 IP、`--resolve` 改 IP 仍同一个 403。

容器内原生 curl 实测：放行域全 200（腾讯镜像 837B、api.github.com 20,210B、
codeload 9,707,629B、raw 1,868B），被拒域全 403（release 403B、pypi 313B、
deb.debian.org 311B、PPA 376B），403 body 与宿主一模一样。
`apt-cache policy souffle` 空、`apt-get install souffle` → `Unable to locate package`（索引已更新完）。

## 3. 真增益：二进制在干净 Ubuntu 里也能跑

把 vendored 的 `souffle` 二进制 bind 进这个独立 Ubuntu rootfs 直接执行：

```
reachable: 0→1  0→2  0→3  1→2  1→3  2→3     exit=0
```

即二进制不只在宿主能跑，在干净官方 Ubuntu 22.04 里也 ABI 兼容、能完整跑 Datalog 递归。
保留项因此**收窄**：「跨机器可复现构建未验证」→「独立 Ubuntu rootfs 内**执行**验证 PASS；
跨机器/跨内核**字节级构建**仍 UNVERIFIED」。措辞不越界：验证的是运行，不是重编出相同字节。

## 4. 没变的东西

- `sha512sum.txt` 1022 字节仍拿不到 → `UNVERIFIED`，**不因试过更多方法就改口**
- 本轮未改求解逻辑；上轮 `76 passed`、G3 PASS、双路径 `True/True` 继续有效
- 本轮子集回归：**可达性用例全通过；G6 两项因文档改动后 SHA256SUMS 未重签一度 FAIL，重签后 `8 passed`、`verify_release.py` PASS**。上轮全量 `76 passed` 仍为有效基线（本轮未改求解逻辑）。
- 确定性制品已重生成、SHA256SUMS 重签、`verify_release.py` PASS

## 5. 要真拿到还缺什么

在能访问 release 资产域的网络取回 `sha512sum.txt` 与 `.deb`，按第五轮的 7 资产清单核对字节数，
用官方 SHA-512 校验后重跑 G3。PRoot、容器、换发行版都替代不了这一步。

> 完整端点、HTTP 码与响应片段：`PolyglotLab_官方制品获取尝试记录.md`；
> 本轮细节：`docs/第六轮_PRroot与Ubuntu容器实测.md`（在 release zip 内）。

---

## 第 14 轮补记（2026-12-08 · 结论已更新）

本文写作时「2.5 官方 `sha512sum.txt` 未取得 / UNVERIFIED」在**当时成立**；
根因判定（L7 透明网关按 Host 白名单拒绝 `release-assets.githubusercontent.com`）
**至今未推翻**，沙盒自身访问该域仍 403，本文记录的尝试路径与结果原样保留。

第 14 轮由用户在能访问该域的环境取回**全套 7 个官方资产**，经
`/data/inputs/Downloads.zip` 交付：`sha512sum -c` **6/6 OK**，
7 资产字节与 `api.github.com` + `expanded_assets` 双源清单逐项一致。
`official_sha512_status` 已转正 **VERIFIED**；官方 ubuntu-2204 deb 解出的二进制
与自编译版 SAT/UNSAT/错误态逐行一致、G3 四项全 PASS。

这是**外部协助**，不是本文所列某条路径突然生效。
详见 `docs/第十四轮_官方release校验链收口.md` 与
`third_party/souffle_official_release/VERIFICATION.json`。

**仍 UNVERIFIED**：跨机器/跨内核字节级可复现构建、L5 静态链接组件清单与 SPDX、
正式发布信任链；官方 deb 与 vendored 产物是不同构建、不同字节，不互相替代。
