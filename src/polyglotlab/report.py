"""Markdown 报告（7.4 / 22 / 44.4）：证据等级、阶段耗时、限制与边界。"""
from __future__ import annotations

from .contracts import REACHABILITY_SEMANTIC_CONTRACT, SEMANTIC_CONTRACT


def render_report(ctx: dict) -> str:
    result = ctx["result"]
    ver = ctx["verification"]
    ir = ctx["ir"]
    timings = ctx["stage_timings"]
    env = ctx["environment"]
    is_reach = ir.get("domain_name") == "reachability"
    contract = REACHABILITY_SEMANTIC_CONTRACT if is_reach else SEMANTIC_CONTRACT
    L = []
    L.append(f"# PolyglotLab 实验报告 · {result['run_id']}")
    L.append("")
    L.append(f"> 白皮书 v1.7 · 问题族：{ir.get('domain_name')}。本报告为**单次运行**记录，"
             "不构成性能结论；任何性能结论必须来自受控重复实验。")
    L.append("")
    L.append("## 1. 结果与证据等级")
    L.append("")
    L.append(f"- 后端：`{result['backend']}`")
    L.append(f"- 状态：**{result['status']}**（不折叠为成功/失败；OPTIMAL 本版不产生）")
    L.append(f"- 独立验证：**{ver['status']}**，证据等级 **{ver['evidence_level']}**，方法：{ver['method']}")
    for lim in ver.get("limitations", []):
        L.append(f"- 限制：{lim}")
    if result["status"] == "UNSAT":
        L.append("- ⚠️ UNSAT 结论必须标明证据等级：单一后端 UNSAT 字符串不等于已独立证明"
                 "（白皮书 6.3 / 19.1）。本报告的 V4 仅对本有限实例成立。")
    if result["status"] == "OPTIMAL":
        L.append("- ⚠️ OPTIMAL 必须附最优性证明；本版未实现，状态不会被升级。")
    L.append("")
    L.append("## 2. 问题契约与 IR")
    L.append("")
    L.append(f"- 数学定义：{contract['statement']}")
    if is_reach:
        L.append(f"- 问题：`{ir['problem_id']}`，节点 {len(ir['nodes'])}，有向边 {len(ir['edges'])}，"
                 f"查询 {ir['source']} → {ir['target']}")
        L.append("- SAT=可达（须有路径见证）；UNSAT=不可达（须独立传递闭包佐证）")
    else:
        L.append(f"- 问题：`{ir['problem_id']}`，顶点 {len(ir['nodes'])}，边 {len(ir['edges'])}，颜色数 k={ir['num_colors']}")
    L.append(f"- problem_hash：`{ir['problem_hash']}`；semantic_contract_hash：`{ir['semantic_contract_hash']}`")
    L.append(f"- IR schema：`{ir['ir_schema_version']}`；DSL/Token provenance 按 v1.7 基线后移")
    L.append("")
    L.append("## 3. 阶段耗时（分项，不把总耗时直接解释为算法性能）")
    L.append("")
    L.append("| 阶段 | 耗时(ms) |")
    L.append("| --- | --- |")
    for k, v in timings.items():
        L.append(f"| {k} | {v} |")
    L.append("")
    L.append("> serialization 在包内记为 0.0：Bundle 写入发生在报告生成之后，回写会破坏校验和一致性；"
             "真实写入耗时由 CLI 单独输出，不回写正式实验包。")
    L.append("")
    L.append("## 4. 验证与差分")
    L.append("")
    L.append("- 验证器独立于后端 lowering；SAT 仅做 V1 见证检查，UNSAT 需 V4 独立佐证"
             "（图着色：默认 CaDiCaL+drat-trim 机检证书，不可用时回退小规模穷举；"
             "可达性：Floyd–Warshall 传递闭包）。")
    if ctx.get("comparison"):
        c = ctx["comparison"]
        L.append(f"- 差分：comparable={c['comparable']}, agreement={c['agreement']}；{c['reason']}")
    L.append("")
    L.append("## 5. 环境与可复现")
    L.append("")
    for k in ("python", "platform", "cpu_count", "memory_total_mb", "z3_package_version",
              "pytest_version", "thread_env", "storage_mode", "storage_note"):
        L.append(f"- {k}: `{env.get(k)}`")
    L.append(f"- seed：`{result['seed']}`；参数：`{result['parameters']}`")
    L.append(f"- 复现命令：`PYTHONPATH=src python -m polyglotlab.cli verify runs/{result['run_id']}`")
    L.append("")
    L.append("## 6. 未实现 / 后移（v1.7 基线裁定）")
    L.append("")
    L.append("图着色已有 Native DFS / Z3 / OR-Tools CP-SAT 三条默认执行路径；"
             "clingo（ASP 稳定模型）已接入并在 `asp` 子命令单独呈现，"
             "不并入默认三路径差分（`ADAPTERS` / `FAMILY_BACKENDS` 可核对）。"
             "第二问题族「关系可达性」已有 Native BFS 与 Soufflé 2.5 双路径"
             "（vendored 用户态编译二进制，G3–G5 通过），差分验收通过。"
             "Soufflé 输出的是可达关系集合；path 由平台侧 BFS 重建并标注 witness_source，"
             "独立验证器仍使用 Floyd–Warshall + 逐边检查。"
             "已接入（登记见 `layers/registry.py`）：DuckDB/Parquet 数据面、"
             "lark 正式文法 DSL、OpenTUI 0.9.17（Bun 1.4.0，需真 TTY；Node 26 FFI 路径 "
             "RUNTIME_UNSUPPORTED 为实测负例）、六层缓存与工作站级调度的参考实现。")
    L.append("")
    L.append("仍未实现 / 后移：最优性证明（V3，本版不产生）；跨内核与跨机器复现"
             "（NOT_EXECUTED）；NUMA 绑定、多用户服务、Slurm/Ray/Dask/Kubernetes 等"
             "集群能力（`layers/boundary.py` 机器拒绝）；科学计算原生栈"
             "（FEniCSx / OpenFOAM / LAMMPS 仅独立契约 + 纯 Python 参考实现）；"
             "egglog（第 40 轮复核维持 43.6 撤回，等价饱和由平台自研 egraph 参考实现承担）。")
    L.append("")
    return "\n".join(L)
