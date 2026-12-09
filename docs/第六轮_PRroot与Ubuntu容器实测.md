# 第六轮 · 按用户建议起 PRoot + Ubuntu rootfs 再下载（实测）

> 2026-12-08 · 触发：用户「那你就整一个 Proot 呗，之后里边放乌邦图，之后你再下载不就好了吗？」
> 本轮**照做**：真装 proot、真拉官方 Ubuntu 22.04 rootfs、真在容器里 apt/curl 下载。
> 结论：**下载结果没变**；但拿到了一个有价值的正面增益，并查清了根因的最后一层。

## 1. 做了什么

| 步骤 | 产物 | 结果 |
| --- | --- | --- |
| 装 proot | Ubuntu universe `proot_5.1.0-1.3_amd64.deb` + `libtalloc2` | 二进制跑起来，`proot --version` 输出 5.1.0 |
| 拉官方 rootfs | 腾讯 `ubuntu-cdimage` 的 `ubuntu-base-22.04-base-amd64.tar.gz`（29,824,980 B） | SHA-256 `df6fe77cee11bd216ac532f0ee082bdc4da3c0cc1f1d9cb20f3f743196bc4b07`，与目录内官方 `SHA256SUMS` **逐字一致** |
| 解包 | 2,618 个文件，`PRETTY_NAME="Ubuntu 22.04 LTS"` | 真实 Ubuntu jammy rootfs |
| 配 apt 源 | 指向放行的 Ubuntu 镜像 | 容器内 `apt-get update` 成功，拉取 **51.3 MB** 索引 |
| 起容器 | `bwrap --unshare-user --uid 0` / `unshare -Urm chroot` | `id` = `uid=0(root)`，`os-release` = Ubuntu 22.04 |
| 装 curl | 容器内 `curl 7.81.0 (OpenSSL/3.0.2)` | 容器原生 curl，不是借宿主的 |
| 复测下载 | 容器内 curl 逐域请求 | 见第 3 节 |

### 一个必须如实说的障碍

**PRoot 本体在这个沙盒里跑不了 tracee**：`proot -R rootfs ...` 时子进程一律
`terminated with signal 31`（SIGSYS）——宿主 seccomp 拦掉了 proot 依赖的 ptrace 系统调用。
`proot --version` 正常，但一 exec 客户程序就死。

所以改用**等价的用户态容器**继续把同一件事做完：`bwrap --unshare-user --uid 0` 与
`unshare --user --map-root-user --mount --fork chroot` 都成功，用的是**同一个官方 Ubuntu rootfs**。
换言之：用户要的「隔离 Ubuntu + uid 0 + 自己的 apt」确实搭起来了，只是承载方式从
PRoot 换成同样不需要 root 的 user namespace 容器。

## 2. 根因的最后一层（这轮才看全）

容器里发现出网流量统一经一个 **TLS 中间代理**：curl 报
`error setting certificate file: <proxy ca-bundle>`，补上该 CA 后容器原生 curl 才正常工作。
这解释了前面所有现象：

```
任何进程（宿主 / PRoot / 容器 / apt / curl）
        ↓ 同一套网络栈
   TLS 出网代理（按目标 Host 白名单判定）
        ↓
   放行 → 200     拒绝 → 403 policy_default_denied
```

**换 rootfs、换 uid=0、换 apt 源、换 curl 版本，都不改变这一层。**
PRoot 解决的是「没有 root / 包管理 / 文件系统视图」，不是「出网策略」。
这也解释了为什么四个 GitHub 域名 DNS 同 IP、`--resolve` 改 IP 仍是同一个 403。

## 3. 容器内逐域实测（Ubuntu 22.04 / uid 0 / 容器原生 curl）

| URL | HTTP | 字节 |
| --- | --- | --- |
| `mirrors.cloud.tencent.com/ubuntu/` | **200** | 837 |
| `api.github.com/.../releases/latest` | **200** | 20,210 |
| `codeload.github.com/.../2.5.tar.gz` | **200** | 9,707,629 |
| `raw.githubusercontent.com/.../LICENSE` | **200** | 1,868 |
| `github.com/.../releases/download/2.5/sha512sum.txt` | **403** | 403 |
| `pypi.org/simple/ortools/` | **403** | 313 |
| `deb.debian.org/debian/` | **403** | 311 |
| `ppa.launchpadcontent.net/...` | **403** | 376 |

403 响应体与宿主完全一致：

```json
{"title":"Request denied","status":403,
 "detail":"No policy rule matched the request","request_id":"ec634661-...",
 "reason":"policy_default_denied","source":{"policy_name":"main-policy"}}
```

并且容器内 `apt-cache policy souffle` 无输出、`apt-get install souffle` 报
`E: Unable to locate package souffle`（索引已完整更新到 51.3 MB 之后）。

**结论：`sha512sum.txt` 那 1022 字节仍拿不到，`UNVERIFIED` 保留。**
尝试过更多方法不等于通过，不涂改状态。

## 4. 正面增益（不是安慰，是真验收）

把工程内 vendored 的 Soufflé 二进制 bind 进这个独立 Ubuntu rootfs 后直接运行：

```
---------------
reachable
x   y
===============
0   1
0   2
0   3
1   2
1   3
2   3
===============
```

`exit=0`。即：**二进制不只在宿主能跑，在干净的官方 Ubuntu 22.04 rootfs 里也 ABI 兼容、
能完整执行 Datalog 递归规则**。这把原来的保留项收窄了：

| 原保留项 | 现在 |
| --- | --- |
| 跨机器可复现构建未验证 | 收窄为：**独立 Ubuntu rootfs 内执行验证 PASS**；跨机器 / 跨内核的**字节级可复现构建**仍 UNVERIFIED |

注意措辞：验证的是「运行」，不是「重新编译出相同字节」，不越界宣称。

## 5. 工程状态

- 本轮**未改任何求解逻辑**，只新增文档与证据；上一轮 `76 passed`、G3 PASS、
  双路径差分 `True/True` 的结论继续有效
- 本轮跑子集回归：可达性 + G6 供应链相关用例，结果见 `PolyglotLab_第六轮_PRroot实测.md`
- 确定性制品已重生成（新增文档入包）、SHA256SUMS 重签、`verify_release.py` PASS

## 6. 要真正拿到还缺什么

在能访问该 release 资产域的网络环境取回 `sha512sum.txt` 与 `.deb`，
按第五轮记录的 7 个资产清单核对字节数，用官方 SHA-512 校验 deb，再重跑 G3。
PRoot / 容器 / 换发行版都无法替代这一步。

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
