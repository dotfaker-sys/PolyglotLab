# CaDiCaL + drat-trim 重建配方（第 49 轮）

本文件记录 `third_party/cadical/bin/cadical` 与 `third_party/drat-trim/bin/drat-trim`
的来源、获取与重建步骤。所有哈希为本环境实测，不推测上游 provenance。

## 1. CaDiCaL（求解器 / 证书发生器）

- 来源：Ubuntu noble universe 二进制包 `cadical 1.7.4-1`（`apt-get install -y cadical`）。
- 实际二进制自报版本：`1.7.3`（`cadical --version` 实测；deb 版本号 1.7.4-1 与二进制自报
  1.7.3 的差异如实记录，不强行对齐）。
- 上游仓库：https://github.com/arminbiere/cadical （Evidence Card 记录；本轮**未**核验上游
  tag / commit SHA，标 UNVERIFIED）。
- 二进制 SHA-256：`7b73...b33e`（见 `third_party/SHA256SUMS.cadical_drat.txt`）。
- 许可证：MIT；Debian 版权文件 `third_party/cadical/doc/copyright`（原文复制）。
- 重建：
  ```bash
  sudo apt-get install -y cadical        # 本环境得到 1.7.4-1
  sha256sum /usr/bin/cadical             # 应与清单一致；版本漂移须重跑 Evidence Card
  cp /usr/bin/cadical third_party/cadical/bin/cadical
  ```
- 证书能力实测：`cadical --no-binary <cnf> <proof>` 输出文本 DRAT；退出码 10=SAT、20=UNSAT；
  SAT 时 proof 为空，UNSAT 时含 DRAT 证明。
- **不使用** CaDiCaL 内建 `--checkproof` / `--checkprooflrat` 自证，独立检查一律交给 drat-trim。

## 2. drat-trim（独立 DRAT 证明检查器）

- 权威来源：`marijnheule/drat-trim`（DRAT 证明系统提出者 Marijn Heule 的仓库，74 stars，
  MIT；GitHub API 元数据实测），tag `v05.22.2023`。
- 源码 tarball：`https://codeload.github.com/marijnheule/drat-trim/tar.gz/refs/tags/v05.22.2023`
  - bytes = 7290581
  - SHA-256 = `9ca38a8a95ac047bb71f232f8ef1a30a6eaf157b2b87a098719018eff17c99a6`
- 编译：`tar xzf` 后 `make -j2`，取 `drat-trim-05.22.2023/drat-trim`
  - 二进制 SHA-256：`a48e...f9fbe`
  - 编译有若干 `getc_unlocked` 隐式声明 warning（C99 环境常规告警，不影响功能）。
- 许可证：MIT；原文 `third_party/drat-trim/doc/LICENSE`
  （Copyright 2014 Marijn Heule and Nathan Wetzler, UT Austin; 2015-2016 Marijn Heule）。
- 检查语义实测：
  - 合法 DRAT → `s VERIFIED`（rc=0）
  - 删除前 5 行 lemma 破坏消解链 → `s NOT VERIFIED`（rc=1，仅对 DSJC125.5 的 217 行长证明可靠）
  - 翻转非 core 的冗余 lemma → 仍 PASS（DRAT 语义允许冗余，属正确行为，非 bug）
  - **通用反例守卫（第 50 轮 adapter 采用）**：把整份证明替换为单行裸空子句 `0`
    （等于声称「空子句立刻 RUP」），drat-trim 必须 `s NOT VERIFIED`。实测对三角形
    7 行证明与 DSJC125.5 的 217 行证明均被拒，短证明不受冗余度影响；比「删前 N 行」
    稳健，故 `cadical_adapter._verify_unsat()` 用它。
  - 验证时**不修改**原 CNF；只读 CNF + proof。

## 3. DIMACS 图着色实例

- 来源：`victorvde/graph-coloring-instances`，README 声明为 CMU 官方
  `https://mat.tepper.cmu.edu/COLOR/instances.html` 的便于使用镜像（`*.col.b` 解压为 `*.col`）。
- 镜像仓库 HEAD commit（实测）：`5f5f8694f989b9d05286e9eb2111a5d477b3ddde`（2022-07-08）。
- 本轮只取两个实例，逐文件哈希见 `third_party/SHA256SUMS.cadical_drat.txt`：
  - `benchmarks/instances/DSJC125.5.col`（125 节点 / 3891 边）
  - `benchmarks/instances/DSJC125.1.col`（125 节点 / 736 边）
- CMU 官方页对实例的原始出处声明见每个 `.col` 的 `c SOURCE:` 注释（David Johnson 等）。

## 4. 限制与边界（本轮不伪装）

- **L5 原生二进制内嵌第三方组件审计仍 UNVERIFIED**：CaDiCaL / drat-trim 都是原生二进制，
  与 Soufflé 先例相同，静态链接内嵌组件清单本环境无法枚举；发布前须上游 SBOM / 法务逐项复核。
- 上游 tag / commit SHA（CaDiCaL、CMU 官方数据集）本轮未双端点核验，标 UNVERIFIED。
- 不发布性能结论：spike 记录的 wall_seconds 仅供可复现核对，不做后端速度排名。
- G3 spike（第 49 轮）完整链路证据：`spikes/drat_certificate_spike.py` +
  `spikes/drat_certificate_spike_result.json`。
- **第 50 轮已接入 G4/G5/G6**：`src/polyglotlab/adapters/cadical_adapter.py`（正式
  Adapter，sha256 双二进制门禁）、`tests/test_round50_drat.py`（含 DSJC125.5 大图机检、
  四路差分、SAT witness 独立逐边验证）、`backend-references/{cadical,drat_trim}.yaml` 状态
  升为 INTEGRATED、`contracts.py` 的 `not_in_scope` 已移除「SAT 证书导出」。CADICAL/DRAT
  二进制与实例哈希的 SHA256SUMS 清单及本配方即 G6 锁文件证据。L5 仍未解除（不变）。
