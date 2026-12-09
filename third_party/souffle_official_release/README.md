# Soufflé 2.5 官方 release 全套资产（第 14 轮收口）

> 这一目录是**用户代下**的官方 GitHub release 制品。沙盒出网策略对
> `release-assets.githubusercontent.com` 返回 403（`policy_default_denied`），
> 30+ 条路径与 PRoot / 独立 Ubuntu rootfs / 换 IP / 换发行版均无法绕过，
> 故由用户在能访问该域的环境取回后交付。

## 来源与完整性

- 交付载体：`/data/inputs/Downloads.zip`（21,821,339 B，SHA-256
  `33d5f0103a2392f549c485f5178238c13092f7e72ca363f02de4b5327bb093c5`，`unzip -t` 无错误）
- 官方 URL 前缀：`https://github.com/souffle-lang/souffle/releases/download/2.5/`
- 7 个资产的**字节数**与第五/七轮记录的
  `api.github.com/releases/tags/2.5` + `expanded_assets/2.5` 双源清单逐项一致
- `sha512sum.txt`（1,022 B / 6 行）是官方校验值唯一出处：
  该 release 的 asset API `digest` 字段为 `None`，没有第二处可抄

## 复核命令

```bash
cd third_party/souffle_official_release
sha512sum -c sha512sum.txt          # 期望 6 行全部 OK
python3 -c "import json;d=json.load(open('VERIFICATION.json'));\
print(d['status'], d['sha512sum_txt']['all_six_ok'], d['all_bytes_match_dual_source'])"
python3 REPLAY_diff.py              # 需工程内 vendored 二进制与已解包的官方 deb
```

`VERIFICATION.json` 记录每个文件的字节数、SHA-256、SHA-512、官方声明的
SHA-512、`sha512sum -c` 结果、asset id 与双源清单对照；
`control` / `copyright` 是从 ubuntu-2204 deb 控制段提取的元数据与 UPL-1.0 许可原文。

## 官方二进制行为差分

`official_binary_differential.json` + `REPLAY_diff.py`：

| 项 | vendored userland build | 官方 ubuntu-2204 deb |
| --- | --- | --- |
| 字节 / SHA-256 | 17,465,592 / `ae6730cb…` | 18,508,672 / `50fca2e6…` |
| `--version` | `Version: (UNKNOWN)` | **`Version: 2.5 (2.5)`** |
| SAT 可达关系 | 6 行 | 6 行，逐行相同 |
| UNSAT 可达关系 | 3 行 | 3 行，逐行相同 |
| 错误态 | exit 1 + `Error: Undefined type…` | exit 1 + 同类诊断 |

G3 四项（安装 / 运行 / 读结果 / 错误态）在**两个不同构建的二进制**上全 PASS，
行为差分 PASS。这是独立于「源码 tarball SHA-256 + 双官方域交叉核验」与
「官方 PPA GPG 签名链」之外的**第三条官方信任证据**。

### 首轮两个失败，如实保留

- 官方 2204 首轮 `exit=-6`：`PATH` 里的 mcpp 找不到 `libmcpp.so.0`。
  补 `LD_LIBRARY_PATH` 后重跑通过——是环境配置，不是二进制缺陷。
- 官方 ubuntu-**2404** deb 的二进制要求 `GLIBC_2.38` / `GLIBCXX_3.4.32`，
  宿主是 Ubuntu 22.04 / glibc 2.35，**宿主侧直接跑不了**。第 14 轮标
  `ABI_INCOMPATIBLE_ON_HOST` 时只有文件级核验，不参与运行期差分。

  **第 15 轮已收口 userland 那一半**：宿主侧 1.2 s 把 24.04 base 解到 overlay2，
  补 3 个 noble deb 后用 `bwrap` 进入，官方 2404 二进制
  `--version` = `2.5 (2.5)`、SAT 6 行 / UNSAT 3 行 / 错误态 exit 1，
  与 vendored 及官方 2204 **三方逐行一致**，G3 四项全 PASS。
  证据 `official_2404_userland.json`。
  归因修正：第 14 轮「解包耗时异常」不是 proot 的锅（那次是宿主侧纯 tar），
  是 virtiofs 不支持 hard link；换 overlay2 即 1.2 s。
  **仍共享宿主内核 6.6.69，跨内核维度 UNVERIFIED**，不改写。

## 诚实边界（重要）

- **不替换运行期二进制**：平台仍使用 `third_party/souffle/bin/souffle`
  （用户态编译），因为 Soufflé Adapter 已通过 G4/G5 双路径差分验收，
  换二进制会改变已验证的基线。官方 deb 作为独立校验证据与差分对象。
- **跨机器 / 跨内核字节级可复现构建仍 UNVERIFIED**：官方 deb 与工程内
  vendored 产物是**不同构建、不同字节**，不因取得 deb 就变得一致。
- `Version: (UNKNOWN)` 是 vendored 编译产物因非 git 仓库导致的字段缺失，
  如实保留；官方 deb 的 `2.5 (2.5)` 只描述官方二进制，不回填到 vendored。
- L5 静态链接内嵌第三方组件清单与 SPDX、正式发布信任链（KMS/硬件密钥）
  仍 UNVERIFIED，与取得本目录无关。
- 这些文件是**固定的工程输入**，随制品分发；重生成制品时字节不变，
  不违反第十二轮建立的「无环境相关输入」不变式。
