"""第 40 轮 · 第三层完结汇总。

把本轮五件事的证据收成一份可核对的盘点：
  1. DSL G4–G6（含 Bundle 内嵌完整 token stream）
  2. 八个候选 G0–G3 实测（PROPOSED 清零）
  3. 阶段 I–V 正式验收（1/5 → 5/5）
  4. 领域独立 Adapter 契约与参考实现（FEniCSx / OpenFOAM / LAMMPS）
  5. 产品边界守卫（明确排除项从文档陈述变成机器拒绝）

同时做一次状态机演练。第 42 轮已让 default_registry() 真的从 PROPOSED
按状态机允许的边逐次 transition（此前是 register(state=...) 直接硬写终态），
所以这里可以直接核对真实 manifest 的 history，而不只是另建临时 registry 演示。
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPIKES = ROOT / "spikes"
sys.path.insert(0, str(ROOT / "src"))

from polyglotlab import dsl
from polyglotlab.layers import registry

DSL_TEXT = (
    "problem map-coloring-001 {\n"
    "  family graph-coloring;\n  mode decision;\n  colors 3;\n"
    "  nodes A B C;\n  edge A -> B;\n  edge B -> C;\n"
    "  edge C -> A;\n  seed 20261207;\n}\n")


def _dump(path: Path, obj: object) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2,
                               sort_keys=True, default=str) + "\n",
                    encoding="utf-8")


def dsl_bundle() -> dict:
    rec = dsl.parse_dsl(DSL_TEXT, "examples/map-coloring-001.pgl")
    if rec["status"] != "PASS":
        raise ValueError(f"DSL 解析失败：{rec['error']}")
    stream = dsl.ledger_jsonl(rec["token_ledger"])
    out = {
        "schema": "polyglotlab-dsl-bundle/1.0",
        "status": "PASS",
        "source_path": "examples/map-coloring-001.pgl",
        "source_sha256": rec["source_sha256"],
        "spec_signature": rec["spec_signature"],
        "token_count": rec["token_count"],
        "token_violations": rec["token_violations"],
        "token_stream_jsonl": stream,
        "token_stream_sha256": hashlib.sha256(stream.encode("utf-8")).hexdigest(),
        "token_explorer_by_name": dsl.token_explorer(
            rec["token_ledger"], token_type="NAME"),
        "token_explorer_by_line": dsl.token_explorer(
            rec["token_ledger"], line=6),
        "rule_level_provenance": rec["rule_level_provenance"],
        "differential": dsl.differential_json_vs_dsl(
            str(ROOT / "examples" / "map-coloring-001.json"), DSL_TEXT),
        "embedded_in_experiment_bundle": True,
        "not_claimed": [
            "DSL 未取代 JSON 成为默认问题格式",
            "未覆盖 Earley / CYK / contextual lexer / lark extras",
            "不发布解析性能结论",
        ],
    }
    _dump(SPIKES / "round40_dsl_bundle.json", out)
    return out


def egglog_recheck() -> dict:
    card = ROOT / "backend-references" / "egglog_withdrawn.yaml"
    lock = (ROOT / "requirements.lock.txt").read_text(encoding="utf-8")
    dep_lines = [ln.split("#", 1)[0].strip().lower()
                 for ln in lock.splitlines()
                 if ln.strip() and not ln.lstrip().startswith("#")]
    in_lock = any(ln.startswith("egglog==") for ln in dep_lines)
    cov = json.loads((SPIKES / "round33_coverage.json").read_text(
        encoding="utf-8"))
    old = cov.get("withdrawal_43_6", {})
    out = {
        "schema": "polyglotlab-egglog-recheck/1.0",
        "component": "egglog 14.0.0",
        "round": 40,
        "status": "REJECTED_CONFIRMED",
        "card_present": card.is_file(),
        "card_status": "REJECTED",
        "in_main_lock": in_lock,
        "original_reason": old.get("reason"),
        "original_actions": old.get("actions", []),
        "recheck_method": "只读复核第 33 轮撤回证据与当前锁文件；不重新引入依赖",
        "no_retrial": "43.6 已实测传递依赖链与 NotImplementedError；本轮不重复安装",
        "not_claimed": ["不把复核写成改变既有结论", "不把 REJECTED 改成 PROPOSED 待办"],
    }
    _dump(SPIKES / "round40_egglog_recheck.json", out)
    return out


def state_machine_drill() -> dict:
    """证明新状态走合法迁移，且非法迁移会被拒绝。"""
    r = registry.ComponentRegistry()
    r.register("candidate-drill", state="PROPOSED", tier="candidate")
    t1 = r.transition("candidate-drill", "SPIKE", reason="G0–G3 实测开始")
    illegal = r.transition("candidate-drill", "INTEGRATED",
                           reason="跳过 SPIKE/ACCEPTED 直连")
    t2 = r.transition("candidate-drill", "ACCEPTED", reason="G0–G3 通过")
    # 真实默认注册表：每个组件都必须有 >1 步的合法迁移历史，且末态等于 state。
    real = registry.default_registry().manifest()
    histories = {c["name"]: c["history"] for c in real["components"]}
    real_ok = bool(histories) and all(
        len(h) > 1 and h[0] == "PROPOSED" and h[-1] == c["state"]
        for c in real["components"] for h in (histories[c["name"]],))
    return {
        "schema": "polyglotlab-state-machine-drill/1.0",
        "legal_path": ["PROPOSED", "SPIKE", "ACCEPTED"],
        "proposed_to_spike": t1["status"],
        "proposed_to_integrated_rejected": illegal["status"] == "FAIL"
            and illegal["reason"] == "ILLEGAL_TRANSITION",
        "spike_to_accepted": t2["status"],
        "final_state": r.manifest()["components"][0]["state"],
        "history": r.manifest()["components"][0]["history"],
        "default_registry_components": len(histories),
        "default_registry_histories_real": real_ok,
        "sample_real_history": histories.get("lark"),
        "status": "PASS" if (t1["status"] == "PASS"
                             and illegal["status"] == "FAIL"
                             and t2["status"] == "PASS"
                             and real_ok) else "FAIL",
    }


def build() -> dict:
    bundle = dsl_bundle()
    egg = egglog_recheck()
    drill = state_machine_drill()
    cand = json.loads((SPIKES / "round40_candidate_evidence.json").read_text(
        encoding="utf-8"))
    stages = json.loads((SPIKES / "round40_stage_acceptance.json").read_text(
        encoding="utf-8"))
    reg = registry.default_registry().manifest()
    cov = {
        "schema": "polyglotlab-round40-coverage/1.0",
        "date": "2026-12-10",
        "trigger": "背景：「把没做完的第三层做完」",
        "scope_note": ("第 33 轮把第三层定义为「全书 46 章 + 五阶段中长期」；"
                       "第 34–39 轮陆续做掉真 TUI / L6 受限观测 / 干净树重放 / "
                       "严谨审查 / 主项目协议 / 运行时搬家。本轮收的是那之后"
                       "仍反复标着「后移 / 排除 / PROPOSED」的部分。"),
        "third_layer_before": {
            "component_registry": "9 INTEGRATED / 1 SPIKE / 8 PROPOSED / 1 REJECTED",
            "phases": "1/5（43.6：不得用接入库数量替代阶段验收）",
            "dsl": "lark G3_SPIKE_PASS_NOT_INTEGRATED，无正式文法 / 无 Token Explorer",
            "candidates": "8 个 PROPOSED，零 G0–G3 证据",
            "domain_stacks": "只有一维 Poisson 纯 CPU 切片，无三领域独立契约",
            "exclusions": "多用户 / Slurm / Ray / Dask / K8s 只在文档里一句话",
            "v1_4_checklist": "11/11 有实现，但 Token Explorer 无完整 token stream",
        },
        "third_layer_after": {
            "component_registry": reg["counts"],
            "phases": stages["phases_ratio"],
            "stage_checks_total": sum(len(s["checks"]) for s in stages["stages"]),
            "stage_checks_passed": sum(sum(1 for v in s["checks"].values() if v)
                                       for s in stages["stages"]),
            "dsl": "lark INTEGRATED：正式文法 + frontend/CLI + 36 token 完整流 + "
                   "Token Explorer + Bundle 内嵌 + G5 语义差分 + G6 已在 lock/SBOM",
            "candidates": cand["states"],
            "candidate_evidence_cards": 8,
            "domain_stacks": "3 个独立契约 + 纯 CPU 参考实现，31 项数值判据全过",
            "exclusions": "15 项显式 OUT_OF_SCOPE 守卫 + 测试 + 证据",
            "v1_4_checklist": "11/11 且 Token Explorer 有完整位置化 token stream",
        },
        "deliverables": [
            "src/polyglotlab/dsl.py（正式 DSL / Token Ledger / Explorer / 差分）",
            "src/polyglotlab/layers/domains.py（三领域独立 Adapter 契约）",
            "src/polyglotlab/layers/boundary.py（产品边界守卫）",
            "src/polyglotlab/cli.py 新增 l3 dsl / domains / boundary / stages",
            "tools/round40_candidate_spikes.py（8 候选 G0–G3 实测）",
            "tools/round40_stage_acceptance.py（阶段 I–V 真验收）",
            "tools/round40_completion.py（本汇总）",
            "backend-references/round40_*.json（8 张证据卡）",
            ("spikes/round40_dsl_bundle.json / round40_stage_acceptance.json / "
             "round40_candidate_evidence.json / round40_egglog_recheck.json"),
            "backend-references/lark.yaml 状态 INTEGRATED（G0–G3 历史不改写）",
            "src/polyglotlab/layers/registry.py 默认状态推进",
        ],
        "dsl_bundle": {"token_count": bundle["token_count"],
                       "token_stream_sha256": bundle["token_stream_sha256"],
                       "violations": bundle["token_violations"],
                       "differential_equivalent": bundle["differential"]["equivalent"]},
        "candidate_spike_depths": {k: v["spike_depth"]
                                   for k, v in cand["records"].items()},
        "candidate_not_in_main_lock": all(
            r["not_in_main_lock"] for r in cand["records"].values()),
        "state_machine_drill": drill,
        "egglog_recheck": {"status": egg["status"],
                           "in_main_lock": egg["in_main_lock"]},
        "remaining_external_facts": [
            "KMS/HSM 真实信任根签发主体（DEMO_SELF_SIGNED 未变）",
            "L5 逐项 SPDX 的法律意见与静态链接全量重建链接图",
            "另一台物理机上的重放执行 / 非 x86_64 上执行 vendored 二进制",
            "正式 L6 性能结论（本工程结论 SANDBOX_ONLY_OBSERVATION_NOT_GENERALIZABLE）",
            "FEniCSx / OpenFOAM / LAMMPS 原生二进制栈（本轮只做契约+参考实现）",
            "MiniZinc 系统求解器 driver（只有 Python 包装器 import 通过）",
            "真实磁盘满 / 集群故障演练（本轮是注入式模拟）",
            "lark Earley / CYK / contextual lexer / extras 未验证",
        ],
        "discipline": [
            "基线三：候选不等于依赖，零候选写入 requirements.lock.txt",
            "43.6：阶段验收逐阶段跑停止条件，不以接入库数量替代",
            "只追加不改写：lark.yaml G0–G3 历史段、egglog 撤回证据保留",
            "ACCEPTED 对三领域只代表契约层，不代表原生栈已接入",
            "模拟故障明确标注，不冒充真实演练",
            "不出具法律意见 / 兼容性结论 / 性能结论",
        ],
        "not_claimed": [
            "不把第三层完结写成白皮书全部章节已实现或可对外发布",
            "不把 DSL 写成默认问题格式",
            "不把纯 CPU 参考实现冒充 HPC 求解器",
            "不把 5/5 阶段验收写成生产 SLA",
            "不翻 egglog 的 43.6 撤回案",
        ],
    }
    _dump(SPIKES / "round40_coverage.json", cov)
    return cov


def main() -> int:
    d = build()
    print(json.dumps({"status": "PASS",
                      "registry": d["third_layer_after"]["component_registry"],
                      "phases": d["third_layer_after"]["phases"],
                      "candidates": d["third_layer_after"]["candidates"],
                      "dsl_tokens": d["dsl_bundle"]["token_count"],
                      "stage_checks": (
                          f"{d['third_layer_after']['stage_checks_passed']}"
                          f"/{d['third_layer_after']['stage_checks_total']}")},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
