# 第四十九轮：UNSAT 机检证书 G3 最小 spike（去玩具化第一步）

> 本轮只做 G0–G3：把“ UNSAT 靠穷举佐证（上限 20 万赋值）”升级为“任意规模机检证书”的
> 可行性验证。**未**接入 G4 Adapter / G5 差分契约 / G6 锁文件；契约 `not_in_scope` 中的
> “SAT 证书导出”本轮不改（按纪律，G3 通过后另开 G4+ 轮次正式移入）。

## 1. 为什么做

评审指出当前内核玩具级：UNSAT 佐证是 `itertools.product` 穷举，
`verifier.py` 的 `MAX_ENUM_ASSIGNMENTS=200000`，3 色约 11 节点封顶，超过即 UNVERIFIED。
本轮验证业界标准路径是否在本项目可行：**求解器出 DRAT 证明 + 独立检查器验证证书**，
无规模上限，且与项目“结论不靠求解器自证”的纪律一致（检查器与求解器是两个独立程序）。

## 2. 实测结果（全部来自 `spikes/drat_certificate_spike_result.json`）

| 实例 | 节点 / 边 | k | CaDiCaL | 独立验证 | 结论 |
| --- | --- | --- | --- | --- | --- |
| DSJC125.5.col | 125 / 3891 | 3 | UNSAT（rc=20），DRAT 1416 B | drat-trim `s VERIFIED`（rc=0，0.041s，core 仅 28/11798 子句） | UNSAT 机检证明成立 |
| DSJC125.1.col | 125 / 736 | 12 | SAT（rc=10），witness 7992 B | 项目 `verify_solution` 逐边 PASS（V1） | SAT 解独立验证成立 |

- 3^125 ≈ 10^59 种赋值，穷举永远不可行；DRAT 证明 1416 字节、检查 0.041 秒。
- 反例守卫：删除证明前 5 行 lemma 破坏消解链 → drat-trim `s NOT VERIFIED`（rc=1），
  证明独立检查器有判别力，不是橡皮图章。
- 翻转非 core 冗余 lemma 仍 PASS——这是 DRAT 语义的正确行为（只校验 core 内消解链），
  不是 bug，已在 BUILD 文档记录避免误判。

## 3. 工具与来源（全部实测）

| 组件 | 来源 | pin | 许可证 | 证据 |
| --- | --- | --- | --- | --- |
| CaDiCaL | Ubuntu noble universe deb 1.7.4-1 | 二进制自报 1.7.3，sha256 `7b73…b33e` | MIT | `backend-references/cadical.yaml` |
| drat-trim | `marijnheule/drat-trim` tag v05.22.2023（作者即 DRAT 提出者） | tarball sha256 `9ca3…f99a6`，二进制 `a48e…f9fbe` | MIT | `backend-references/drat_trim.yaml` |
| DIMACS 实例 | `victorvde/graph-coloring-instances`（CMU COLOR 镜像，HEAD `5f5f869`） | 逐文件 sha256 见清单 | 数据集（无单独许可证声明） | `third_party/BUILD_cadical_drat.md` |

校验和清单：`third_party/SHA256SUMS.cadical_drat.txt`（7 项 `sha256sum -c` 全 OK）。
重建配方：`third_party/BUILD_cadical_drat.md`。
Spike 脚本：`spikes/drat_certificate_spike.py`（ruff 0 findings）。

## 4. 限制与边界（未伪装）

- **L5 原生二进制内嵌第三方组件审计仍 UNVERIFIED**：CaDiCaL / drat-trim 都是原生二进制，
  与 Soufflé 先例相同，静态链接内嵌组件本环境无法枚举；发布前须上游 SBOM / 法务复核。
- 上游 tag / commit SHA（CaDiCaL deb、CMU 数据集）本轮未双端点核验，标 UNVERIFIED。
- 不发布性能结论：wall_seconds 仅供可复现核对，不做速度排名。
- 未用 CaDiCaL 内建 `--checkproof` 自证，独立检查一律交给 drat-trim。
- 本轮是 G3 spike；把它变成平台能力（G4 Adapter、G5 差分、契约移出 not_in_scope、
  G6 锁文件与 SBOM、EvidenceLevel.V4 语义重写）是后续轮次，不在本轮完成态内。

## 5. 下一步（G4+，未做）

1. `contracts.py` 的 `not_in_scope` 正式移除“SAT 证书导出”，新增证书证据字段。
2. 新增 `cadical_adapter.py`（CNF 编码 + 求解 + 证书），接入多路径差分。
3. `verifier.py` 的 V4 语义从“20 万穷举”改为“DRAT/LRAT 机检证明”，保留 V1/V2 层级。
4. G5：真实图上的三路径差分 + 证书一致性测试；G6：锁文件、SBOM、L5 标注。
5. 阶段一（DIMACS 换真实例）与阶段三（最小色数二分、真实网络图）按评审四阶段继续。

本轮结论：**UNSAT 机检证书链路在 125 节点真实图上跑通，去玩具化的“里子”已验证可行；
但它目前仍是 spike，尚未成为平台能力。**
