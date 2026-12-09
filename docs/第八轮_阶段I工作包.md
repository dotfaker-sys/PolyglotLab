# PolyglotLab 第八轮 · 阶段 I 工作包落地

> 2026-12-08 · 这轮是**写工程代码**：新增 Worker 协议层、进程生命周期、
> 资源观测、Artifact 管理，并把 Soufflé 执行通道切到统一 Worker Runner。

## 一句话结论

按施工流程第 8 节推进到阶段 I：四件套全部落地并跑通真实跨进程 JSONL 往返，
Soufflé Adapter 改走 Worker 层后**双路径差分没有回退**（SAT/UNSAT 样例仍
`True / True / 双路径`），超时经进程组 SIGTERM→SIGKILL 收割且**绝不推断为 UNSAT**。

## 1. 做了什么

| 模块 | 内容 |
| --- | --- |
| `worker/protocol.py` | `worker-protocol/1.0`：6 种帧、强制信封 `v/type/worker_id/seq/ts`、严格校验；坏行/乱序/缺 `done` 全部显式报错 |
| `worker/runner.py` | `Popen(start_new_session=True)` → `communicate` 超时 → `os.killpg` 整组 SIGTERM→宽限期→SIGKILL；5 种终态 `COMPLETED/TIMEOUT/KILLED/SPAWN_ERROR/PROTOCOL_ERROR` |
| `_Sampler` | psutil 每 20 ms 采峰值 RSS / CPU user+system / 最大线程数 / 墙钟，写进 `result.metrics["worker"]["resources"]` |
| `worker/task.py` | 独立 Worker 进程（`python -m polyglotlab.worker.task`），stdin 读 request、stdout **只**写 JSONL；支持 `echo` / `souffle` / `sleep` 三个 op |
| `worker/artifacts.py` | 运行期快照原子提交（`os.replace`）+ `checksums.sha256` + 篡改/缺失/未登记文件检测；已存在 run_id 拒绝覆盖 |
| `adapters/souffle_adapter.py` | 执行段从自写 `subprocess.run` 切到 `WorkerRunner`；求解语义、S013–S018 诊断码、`witness_source` 标注全部不变 |
| `cli.py` | 新增 `worker-run`：一个 Worker 连发 echo + souffle 两条请求，验 seq/done/结果帧，并当场提交 + 校验 Artifact |

## 2. 关键裁定

- **超时不造结论**：`TIMEOUT` / `KILLED` 都不产生 `result` 帧，Adapter 映射为
  `ResultStatus.TIMEOUT` / `ERROR`，绝不落到 UNSAT。
- **协议坏行不静默丢**：逐条记录行号与原因，Runner 返回 `PROTOCOL_ERROR`。
- **stdout 只放 JSONL**：Soufflé 的原始 TSV（含换行）塞进 `result.stdout` 由
  `json.dumps` 转义，不会把一行一消息打散。
- **观测可以降级但不能编造**：psutil 缺失时 `observation_mode` 标
  `DEGRADED_WALLTIME_ONLY` 且 `sample_count=0`，不填假 CPU/RSS。
- **Artifact 与 Experiment Bundle 分层**：前者是 Worker 运行期快照，
  后者是正式实验证据，都原子提交、都不可变，互不覆盖。

## 3. 没破坏什么（回归结果）

- `reach-compare` SAT 与 UNSAT 两个样例：`comparable=true / agreement=true / single_path=false`
- `doctor`：5 个后端 health 全 True
- Soufflé 仍只输出可达关系集合；`path` 仍由平台侧 BFS 重建并标 `witness_source`
- 独立验证器仍走 Floyd–Warshall + 逐边检查，与 lowering、见证重建不同源
- 全量回归：**93 个唯一用例全部通过（分两次观测）**：全量收集 93 个，`91 passed`；G6 两项因文档改动后 SHA256SUMS 未重签一度 FAIL，重签复测后 `8 passed`、`verify_release.py` PASS；新增 `tests/test_worker.py` **17 passed**
- 确定性制品两次生成字节一致、SHA256SUMS 重签、`verify_release.py` PASS

## 4. 故障注入实测

空行 / 非法 JSON / 缺 payload / 版本错 / 未知 type / seq 回退 / done 不在末尾 /
done 两条 → 全部显式报错；`sleep 5s` + 400ms 预算 → `TIMEOUT` 且记录
SIGTERM/SIGKILL、无 result 帧；不存在的二进制 → `SPAWN_ERROR`；
Worker 写非 JSON → `PROTOCOL_ERROR`；Artifact 篡改 → `verify()` 报出具体文件；
重复 run_id / `../` 路径 → 拒绝。

## 5. 诚实边界

- **psutil 是可选观测依赖**（第八轮时未进主锁；第 12 轮已写入锁文件「环境重建辅助」段，仍非运行期硬依赖）；若升为运行期硬依赖须重跑 G2–G6 并同步 SBOM。
  降级路径已实现，但本轮**未单独做故障注入验证**（下一轮补）。
- **资源观测只覆盖 Worker 进程本身**，不含它再 fork 出的 Soufflé 求解子进程；
  `peak_rss_bytes` 不是整次求解的峰值内存，未做进程组聚合。
- Worker **不解释求解语义**，不替代独立验证器。
- 所有 `wall_time_ms` 只是观测字段，**L6 性能/扩展性未开展，不发布性能结论**。
- 仍未开工：TUI（OpenTUI Core）、Lark DSL / Token 溯源、插件 SDK、六层缓存、
  NUMA、多机调度、容器强隔离、跨机器字节级可复现构建、正式发布信任链；
  实验索引仍按故障矩阵用 JSONL 降级，未改 SQLite。
- 2.5 官方 `sha512sum.txt` 仍 UNVERIFIED（第七轮已查到底，需外部网络条件）。

## 6. 下一步

施工流程第 8 节剩下的只有第 4 项：TUI 与 DSL/Token 溯源，各自独立做版本核验与 spike；
以及两条需外部条件的 G6 收尾。按基线「每阶段只设一个主攻」，下一轮只推 TUI 的版本核验 + 最小 spike，不一次铺开。

## 交付物

- `src/polyglotlab/worker/`（4 个模块 + 入口）、`tests/test_worker.py`
- `docs/阶段I_Worker协议与Artifact管理.md`
- `PolyglotLab_release.zip`（含全部新增代码与文档，签名已重签）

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
