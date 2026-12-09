# 第十四轮 · 官方 2.5 release 校验链收口（用户代下全套资产）

> 2026-12-08 · 第 1–12 轮里唯一真正卡在 403 的挂起项，由用户在能访问
> `release-assets.githubusercontent.com` 的环境取回后交付，本轮完成核验与接入。

## 0. 结论

全套 **7 个官方资产**到手，`sha512sum -c` **6/6 OK**，字节数与第五/七轮
`api.github.com` + `expanded_assets` 双源清单**逐项一致**。
`official_sha512_status` 从挂了多轮的 `UNVERIFIED` 转正为 **VERIFIED**。

沙盒自身访问该域**仍 403**——此前 30+ 条路径、PRoot/容器、换 IP、换发行版的
根因判定**不推翻**；这是外部协助，不是某条路径突然生效。

## 1. 交付载体与资产核对

| 项 | 值 |
| --- | --- |
| 载体 | `/data/inputs/Downloads.zip` |
| 字节 / SHA-256 | 21,821,339 B / `33d5f0103a2392f549c485f5178238c13092f7e72ca363f02de4b5327bb093c5` |
| `unzip -t` | No errors detected |
| 成员 | 7 个，与官方 release 资产同名 |

| 资产 | 字节 | asset id | 核对 |
| --- | --- | --- | --- |
| `sha512sum.txt` | 1,022 | 240325973 | OK |
| `x86_64-ubuntu-2204-souffle-2.5-Linux.deb` | 4,662,682 | 240325974 | OK |
| `x86_64-oraclelinux-9-souffle-2.5-Linux.rpm` | 3,066,712 | 240325975 | OK |
| `x86_64-fedora-39-souffle-2.5-Linux.rpm` | 3,060,271 | 240325976 | OK |
| `x86_64-ubuntu-2404-souffle-2.5-Linux.deb` | 4,759,908 | 240325977 | OK |
| `x86_64-fedora-41-souffle-2.5-Linux.rpm` | 3,144,628 | 240325978 | OK |
| `x86_64-fedora-40-souffle-2.5-Linux.rpm` | 3,126,116 | 240325979 | OK |

`sha512sum.txt` 为 6 行 / 1,022 B，SHA-256 `c0b06f97…`，
SHA-512 `ab7c0818…`。官方 asset API 的 `digest` 是 `None`，
**没有 API 级 SHA-256**，所以这个文件是官方校验值唯一出处。

```
$ sha512sum -c sha512sum.txt
x86_64-fedora-39-souffle-2.5-Linux.rpm: OK
x86_64-fedora-40-souffle-2.5-Linux.rpm: OK
x86_64-fedora-41-souffle-2.5-Linux.rpm: OK
x86_64-oraclelinux-9-souffle-2.5-Linux.rpm: OK
x86_64-ubuntu-2204-souffle-2.5-Linux.deb: OK
x86_64-ubuntu-2404-souffle-2.5-Linux.deb: OK
```

7 个原始文件 + `VERIFICATION.json` + `README.md` + `REPLAY_diff.py` +
`official_binary_differential.json` + deb 控制段 `control`/`copyright`
全部落盘 `third_party/souffle_official_release/`，**随制品分发**（21 MB 固定输入）。

`copyright` 是官方 deb 内的 UPL-1.0 原文（Copyright 2013-16 Oracle / 2016-22
Souffle Developers），`control` 记录 `Version: 2.5` 与依赖清单。

## 2. 官方二进制行为差分

从 ubuntu-2204 deb 解出 `usr/bin/souffle`，与工程内 vendored 构建对比：

| | vendored userland | 官方 ubuntu-2204 deb |
| --- | --- | --- |
| 字节 | 17,465,592 | **18,508,672** |
| SHA-256 | `ae6730cb…` | `50fca2e6…` |
| `--version` | `Version: (UNKNOWN)` | **`Version: 2.5 (2.5)`** |
| SAT 可达关系 | 6 行 | 6 行，逐行相同 |
| UNSAT 可达关系 | 3 行 | 3 行，逐行相同 |
| 错误态 | exit 1 + `Error: Undefined type…` | exit 1 + 同类诊断 |

**G3 四项（安装 / 运行 / 读结果 / 错误态）在两个不同构建上全 PASS，
行为差分 PASS。** 可重放脚本 `REPLAY_diff.py`，结果
`official_binary_differential.json`。

官方 deb 的 `2.5 (2.5)` 正好解释了自编译版 `Version: (UNKNOWN)` 的由来
（非 git 仓库导致版本字段不完整）；**不回填**到 vendored 产物，两者各自如实记录。

### 首轮两个失败，如实保留

1. 官方 2204 首轮 `exit=-6`：`PATH` 里的 `mcpp` 找不到 `libmcpp.so.0`。
   补 `LD_LIBRARY_PATH=third_party/souffle/lib` 后重跑通过——环境配置，不是二进制缺陷。
2. 官方 **ubuntu-2404** deb 的二进制要求 `GLIBC_2.38` / `GLIBCXX_3.4.32`，
   宿主 Ubuntu 22.04 / glibc 2.35 **真实跑不了**。只做文件级核验
   （deb 经 `sha512sum -c` OK、二进制 SHA-256 `e8e4d8bf…` / 18,557,448 B 已记录），
   **不参与运行期 G3 与行为差分，绝不伪装成功**。
   独立 Ubuntu 24.04 rootfs 验证本轮未开展：base 镜像已下载且 SHA-256 与官方
   `SHA256SUMS` 一致，但解包在本文件系统耗时异常，已终止该支线，不阻塞主线。

## 3. 三条独立的官方信任证据

| # | 证据 | 状态 |
| --- | --- | --- |
| ① | 官方 tag tarball SHA-256 + `codeload` / `raw.githubusercontent` 双官方域交叉核验 + 构建配方 + 产物 `SHA256SUMS` | PASS（第三/五轮） |
| ② | `souffle-lang/ppa` 官方 GPG 签名链（`InRelease` / `Release.gpg` Good signature，但历史最高 2.4） | PASS（第七轮） |
| ③ | **官方 2.5 release `sha512sum.txt` 校验链 + 官方二进制行为差分** | **VERIFIED（本轮）** |

三者是**不同制品**，不互相替代：② 是历史 2.4 PPA，③ 才是 2.5 release 本体。

另：第 13 轮已把 `commit_sha` 从误判的 `UNVERIFIED` 转正为
`5682a9f12e2668ecdd26348fe63cc508bc0fcf47`
（`api.github.com` 的 `/git/ref/tags/2.5` 与 `/commits/2.5` 双端点一致），
证据 `spikes/souffle_tag_probe.json`。

## 4. 改了哪些证据

| 文件 | 改动 |
| --- | --- |
| `backend-references/souffle.yaml` | `official_sha512_status` → VERIFIED；`why_not_release_deb` 改写；新增 `official_release_evidence` / `retrieval_attempts.round14_user_provided` / `resolved_in_round13_14`；`version_probe` 补充；PPA 段与 G6 边界表述更新 |
| `tools/g6_release.py` | vendored 清单同步转正；`RELEASE.md` 模板新增「官方 2.5 release 校验链 VERIFIED」行与第 14 轮说明；`SHA256SUMS` 纳入 3 个新证据文件 |
| `requirements.lock.txt` | Soufflé 段去掉「sha512sum.txt UNVERIFIED」，写明用户代下与不替换运行期二进制 |
| `tests/test_official_release.py` | 新增 11 例：校验链现场重跑、7 资产字节/asset id、deb 控制段、行为差分、2404 ABI 诚实标注、证据卡不许退化 |
| `tests/test_reachability.py` | 第 13 轮加的「官方链仍 UNVERIFIED」断言改为 VERIFIED，加 `6/6 OK` 断言 |
| 历史报告 | 追加「第 14 轮补记」，**不改写当时结论** |

## 5. 诚实边界

- **不替换运行期二进制**：平台仍用 `third_party/souffle/bin/souffle`，
  因为 Soufflé Adapter 已通过 G4/G5 双路径差分验收，换二进制会改变已验证基线。
  官方 deb 作为独立校验证据与差分对象。
- **跨机器 / 跨内核字节级可复现构建仍 UNVERIFIED**：官方 deb 与 vendored 产物
  是**不同构建、不同字节**，不因取得 deb 就变一致。
- L5 静态链接内嵌第三方组件清单与 SPDX、正式发布信任链（KMS/硬件密钥）、
  独立 24.04 rootfs 运行验证、TUI/DSL 的 G4–G6、L6 性能结论，全部未变。
- 沙盒访问 `release-assets.githubusercontent.com` 仍 403；
  `retrieval_attempts` 里 30+ 路径与 L7 网关根因判定原样保留。
- 求解引擎 / CLI / frontend / capability registry 一行未改，
  `reach-compare` SAT/UNSAT 仍 `True/True/双路径`。

全量 **132 passed**；`verify_release.py` PASS；制品两次生成字节一致。

## 6. 复现命令

```bash
cd third_party/souffle_official_release
sha512sum -c sha512sum.txt                    # 6/6 OK
python3 -c "import json;d=json.load(open('VERIFICATION.json'));\
print(d['status'],d['sha512sum_txt']['all_six_ok'],d['all_bytes_match_dual_source'])"
python3 REPLAY_diff.py                        # 需 vendored 二进制与已解包官方 deb
cd ../.. && PYTHONPATH=src:<DEPS_DIR> python -m pytest tests/test_official_release.py -q
```
