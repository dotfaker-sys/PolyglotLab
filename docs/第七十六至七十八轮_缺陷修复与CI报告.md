# 第七十六至七十八轮：缺陷修复与 CI 门禁报告

日期：2026-12-18　范围：76（沙箱/审计补洞）→ 77（外部审计 7 缺陷）→ 78（CI 首跑红灯链修复）

## 一、为什么这三轮放在一起

第 76 轮把"沙箱实跑"从口号变成 CI 门禁；第 77 轮把仓库交给外部审计逐行拷问；
第 78 轮是这套新门禁第一次实际执行——它发现了既有实现没跑本地门禁就提交的真实问题。
三轮合起来回答一个问题：**新增的门禁本身可不可信。**

## 二、第 76 轮：三处"看不见的假干净"

| 缺陷 | 后果 | 修复 |
|---|---|---|
| `repro/pipeline._runtime_binds` 未绑定 `sys.executable` 目录 | bwrap 里 execvp 找不到解释器 shim，**所有 claim 记 UNEXECUTED**（看着干净，其实没跑） | 追加绑定解释器目录 |
| `provenance` 空目录/全排除/全跳过仍判 PASS | "没发现问题"与"什么都没比"混淆 | 改判 `INCOMPLETE` + 两条回归 |
| `mcp_server` 不校验参数名 | `path` 误写成 `root` 时静默扫描项目根目录 | 白名单校验，返回 `INVALID_INPUT` |

同时新增 CI `sandbox` job：装 bwrap + 功能探针 + 沙箱/复现用例 **0 skip**。

## 三、第 77 轮：外部全量审计 7 缺陷（最严重 = "不确定被写成确定"）

- **clingo**：`satisfiable=False` 一律判 UNSAT——预算内没搜完也判"不可满足"。
  改为仅 `exhausted` 才 UNSAT（ASP001 边界）、未穷尽 UNKNOWN（ASP002）、
  SAT 无模型 ERROR（ASP003）、超预算抛 BudgetExceeded；
- **native_bfs**：预算耗尽以异常冒出 → 对齐 `native_dfs` 的 TIMEOUT(T001)；
- **egraph.rewrite**：迭代中扩容（`mul_zero` 追加节点）→ 先快照节点数；
- **cli**：裸 `except Exception: pass` → `_cleanup_warning()`（C002 诊断可见）；
- **experiment**：`git_commit` 曾硬编码"本沙盒无 git 仓库"（实际仓库里也是假话）→ 实际执行
  `git rev-parse/status`，区分 sha / sha-dirty / UNVERIFIED(原因)；
- **workbench**：自述与 G0–G6 证据卡、registry 矛盾 → 改为实况；
- **report §6**：能力清单拆"已集成 / 真缺口"；
- 工具链：审批表随吞异常删除/平移；`rebuild_ledger` 的 mkstemp 改同盘（修 tmpfs EXDEV）。

审计**没修掉、如实留着**的：头条结果（k=13、R(4,4)、Schur）只活在 `spikes/`，
`compare` bundle 未收录；下一步做成可重跑 bundle。

## 四、第 78 轮：新门禁第一次实际执行，发现四类问题

1. **rigor**：全规则 ruff 发现 `experiment.py` 两处 `subprocess.run` 缺 `check=`
   （PLW1510）——本地门禁同款命令，但上一会话未跑就提交；
2. **CI sandbox（环境）**：ubuntu-24.04 限制非特权 userns，bwrap 回环失败
   （`RTM_NEWADDR: Operation not permitted`）→ CI 前置放宽
   `kernel.apparmor_restrict_unprivileged_userns`；
3. **sandbox（真 bug，合跑才现形）**：`prlimit --nproc` 只按**进程数**估，
   内核按 uid **线程数**计数 → 全量 pytest 时线程顶到上限，bwrap 建命名空间
   `Resource temporarily unavailable`。修复 `_uid_process_count()` 累加线程数，
   回归 `tests/test_round78_sandbox_nproc.py`（40 线程下命令必须成功）；
4. **TUI 假红**：已降级演示测试改为显式 opt-in（`POLYGLOTLAB_TUI_DEMO=1`），
   本机有 bun 不再把降级演示跑成门禁红；**网卡名**写死 `eth0` 的 skip 改为
   "任一非回环接口"。

## 五、验证数据（本机，账本重建）

- tests **641 / passed 616 / skipped 25 / failed 0**（第 78 轮账本）
- mypy strict 1.18.2：57 文件 0 错；`code_rigor_audit` PASS（ast_unapproved 0）
- claim gate PASS；local_ci PASS；GitHub Actions：rigor ✅、pytest ✅、sandbox（本轮修复后待验）

## 六、限制与边界

- 本报告依据三次账本重建与 CI 日志整理，数字随机器状态（skip 数）小幅波动；
- 第 77 轮"外部审计"为一次性全仓通读，未覆盖性能与法规层面；
- CI userns 放宽仅在 job 内生效，不改变默认安全姿态的声明——runner 属一次性环境。
