# 阶段 I 工作包 · JSONL Worker 协议 / 进程生命周期 / 资源观测 / Artifact 管理

> 2026-12-08 · 对应《PolyglotLab 白皮书 v1.7》施工流程第 8 节第 3 项。
> 本轮是**写工程代码**，不是补证据文档：新增 `src/polyglotlab/worker/` 四个模块，
> 并把 Soufflé Adapter 的执行通道切到统一的 Worker Runner 上。

## 1. 为什么先做这个

前七轮把「能不能拿到官方制品」这件事查到底了：G3 转正、双路径差分通过、
官方 PPA GPG 签名链验签通过；剩下两条（2.5 的 `sha512sum.txt`、正式发布信任链）
需要外部网络/密钥条件，按基线四「门槛未过就延长周期」挂起，不阻塞阶段 I。

阶段 I 要解决的是另一类问题：之前各 Adapter 自己写 `subprocess.run`，
超时、进程收割、资源数据、原始输出散落在各处。白皮书把它定义为
「JSONL Worker 协议 + 进程生命周期 + 资源观测 + Artifact 管理」。

## 2. 四件套

| 模块 | 职责 | 文件 |
| --- | --- | --- |
| 协议层 | `worker-protocol/1.0`，一行一 JSON 对象，强制信封字段与严格校验 | `worker/protocol.py` |
| 生命周期 | 起独立 Worker 进程、进程组收割、超时、退出码映射 | `worker/runner.py` |
| 资源观测 | psutil 采样峰值 RSS / CPU 时间 / 线程数 / 墙钟 | `worker/runner.py` (`_Sampler`) |
| Artifact | 运行期产物原子提交 + SHA-256 清单 + 篡改检测 | `worker/artifacts.py` |
| Worker 入口 | 真实独立进程，stdin/stdout 跑 JSONL，执行 `echo` / `souffle` / `sleep` | `worker/task.py` |

### 2.1 协议帧

| type | 方向 | 必填 payload |
| --- | --- | --- |
| `request` | 平台 → Worker | `op` |
| `started` | Worker → 平台 | — |
| `log` | Worker → 平台 | `message` |
| `result` | Worker → 平台 | `op`, `exit_code`, `stdout`, `stderr` |
| `error` | Worker → 平台 | `message` |
| `done` | Worker → 平台 | `final_status`（唯一且必须是最后一帧） |

信封字段 `v / type / worker_id / seq / ts` 全部强制，缺一即 `WorkerProtocolError`。
`parse_stream` 额外检查：seq 严格递增、worker_id 不漂移、`done` 恰好一条且在末尾。
**坏行不静默丢弃**，逐条记录行号与原因，并让 Runner 返回 `PROTOCOL_ERROR`。

`stdout` 只允许 JSONL：Soufflé 的原始 TSV 输出（含换行）塞进 `result.stdout`，
由 `json.dumps` 转义，因此永远不会破坏「一行一消息」。

### 2.2 进程生命周期状态机

```
Popen(start_new_session=True)
   ├─ 正常退出 + 协议合规          → COMPLETED
   ├─ 超出 timeout_ms              → TIMEOUT
   │    SIGTERM → 宽限期 → SIGKILL（os.killpg 整组）
   │    记录 signal_used，绝不推断为 UNSAT
   ├─ 被信号终止 (returncode < 0)  → KILLED
   ├─ 启动失败                     → SPAWN_ERROR
   └─ 协议违规 / 无 result 帧      → PROTOCOL_ERROR
```

`TIMEOUT` 与 `KILLED` 都**不产生 result 帧**，Adapter 据此映射为
`ResultStatus.TIMEOUT` / `ERROR`，绝不落到 UNSAT。

### 2.3 资源观测

`_Sampler` 后台线程每 20 ms 采一次：峰值 RSS、CPU user/system、最大线程数、
采样次数，外加墙钟时间。写入 `result.metrics["worker"]["resources"]`，
最终随 Experiment Bundle 持久化。

**降级纪律**：`psutil` 缺失或采样不到时 `observation_mode` 标
`DEGRADED_WALLTIME_ONLY` / `DEGRADED_NO_SAMPLES` 且 `sample_count=0`，
不填假数值。见第 6 节依赖边界。

### 2.4 Artifact 与 Bundle 分层

| 层 | 内容 | 可变性 |
| --- | --- | --- |
| `ArtifactStore` (`worker_artifacts/<run_id>/`) | Worker 事件流、outcome、原始 stdout/stderr、请求清单 | 原子提交后不可变 |
| `Experiment Bundle` (`runs/<run_id>/`) | 正式实验证据：IR / lowering / result / verification / report | 永不原地覆盖 |

两者都用「临时目录写全 → 生成 checksums.sha256 → `os.replace` 原子提交」，
但互不覆盖。Artifact 的 `verify()` 检查：哈希逐项一致、无缺失、无未登记文件；
已存在的 `run_id` 提交抛 `FileExistsError`；路径含 `..` 抛 `ValueError`。

## 3. 接入方式（语义不变是硬约束）

`adapters/souffle_adapter.py` 的 `run()` 不再自己 `subprocess.run`，改为：

```
Adapter.lower() → 构造 request{op:souffle, program, exe, env_patch}
   → WorkerRunner.run()（独立 Python Worker → 真实 souffle 二进制）
   → 解析 result 帧的 stdout/stderr/exit_code
   → 原有 parse_pairs / _reconstruct_path / 独立 Floyd–Warshall 验证器
```

**不改变任何求解语义**：
- Soufflé 仍只输出可达关系集合；`path` 仍由平台侧 BFS 重建并标 `witness_source`
- `TIMEOUT` / `ERROR` / `UNSUPPORTED` 诊断码 S013–S018 不变
- 独立验证器仍与 lowering、见证重建不同源
- `reach-compare` 四个样例仍 `comparable=true / agreement=true / 双路径`

新增能力挂在 `result.metrics["worker"]`：`status`、`protocol_version`、
`event_count` / `event_types`、`resources`、`signal_used`、`protocol_errors`。

CLI 新增 `worker-run <problem_file>`：一个 Worker 里连发两条 request
（`echo` 协议自测 + `souffle` 真实求解），验证 seq 递增、done 终帧、结果帧解析，
并把事件流与原始输出提交为 Artifact 快照后当场 `verify()`。

## 4. 故障注入矩阵（本轮实测）

| 注入 | 期望 | 实测 |
| --- | --- | --- |
| 空行 / 非法 JSON / 缺 payload / 版本错 / 未知 type | `WorkerProtocolError` | PASS |
| seq 回退 / done 不在末尾 / done 两条 | `parse_stream` 显式报错 | PASS |
| `op=sleep 5s` + `timeout_ms=400` | `TIMEOUT` + 进程组 SIGTERM/SIGKILL + 无 result 帧 | PASS |
| 不存在的可执行文件 | `SPAWN_ERROR` | PASS |
| Worker stdout 写非 JSON | `PROTOCOL_ERROR`，不静默丢 | PASS |
| Artifact 提交后篡改文件内容 | `verify()` FAIL 且报出具体文件 | PASS |
| 重复提交同一 run_id / `../` 路径 | `FileExistsError` / `ValueError` | PASS |

## 5. 测试

`tests/test_worker.py`：协议单元/契约、真实跨进程往返、多请求 seq、
超时收割、spawn 失败、协议违规、真实 Soufflé 执行、Artifact 提交/验签/篡改、
`worker-run` CLI 集成、Adapter 接入后仍 SAT 且带 Worker 观测。

全量与子集结果见 `PolyglotLab_第八轮_阶段I工作包.md`。

## 6. 限制与边界（没有越界宣称）

- **psutil 是可选观测依赖**（第八轮时未进主锁；第 12 轮已写入锁文件「环境重建辅助」段，仍非运行期硬依赖）：
  缺失时 Runner 降级为墙钟时间 + `sample_count=0`，不伪造 CPU/RSS 数值。
  若将来把它升为运行期硬依赖，必须重跑 G2–G6 并同步 SBOM/wheel 哈希。
  **降级路径本轮实现了但未单独做故障注入验证**（下一轮补 `monkeypatch psutil=None` 用例）。
- **资源观测只覆盖 Worker 进程本身**：`_Sampler` 绑的是 `Popen.pid`，
  不含 Worker 再 fork 出的 Soufflé 求解子进程，未做整组 RSS/CPU 聚合。
  因此 `peak_rss_bytes` 是 Worker 的峰值，**不是整次求解的峰值内存**。
- **Worker 不解释求解语义**：不判 SAT/UNSAT，不替代独立验证器，只搬原始输出。
- **L6 性能/扩展性未开展**：本轮所有 `wall_time_ms` 只是观测字段，
  **不发布任何性能结论**（白皮书 44.4）。
- **未开工**：多机调度、NUMA、容器/沙箱强隔离、插件 SDK、
  六层缓存、TUI（OpenTUI Core）、Lark DSL 与 Token 溯源、
  跨机器字节级可复现构建、正式发布信任链、SQLite 索引（仍按故障矩阵用 JSONL 降级）。
- 实验索引仍为 JSONL 降级，未在本轮改成 SQLite。
