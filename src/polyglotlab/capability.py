"""Capability Registry（3.1 / 21 / 38）：只做能力过滤与规则推荐（R0）。

能力信息来自版本化声明与已通过 spike 的证据状态，不由文档摘要推断。
"""
from __future__ import annotations

from .contracts import IR_SCHEMA_VERSION, REACHABILITY_IR_VERSION

REGISTRY: dict[str, dict] = {
    "native-dfs": {
        "backend_id": "native-dfs",
        "adapter_version": "1.0.0",
        "supported_ir_versions": [IR_SCHEMA_VERSION],
        "supported_problem_kinds": ["graph-coloring/decision"],
        "semantic_features": ["finite_domain", "boolean_logic", "complete_enumeration_small_graphs"],
        "objective_support": False,
        "proof_support": "exhaustive-enumeration-as-corroboration",
        "evidence_status": "ACCEPTED",
        "known_limitations": ["指数复杂度；仅小规模实例"],
    },
    "z3": {
        "backend_id": "z3",
        "adapter_version": "1.0.0",
        "supported_ir_versions": [IR_SCHEMA_VERSION],
        "supported_problem_kinds": ["graph-coloring/decision"],
        "semantic_features": ["integer_domain", "disequality", "smt_check"],
        "objective_support": False,
        "proof_support": "NOT_AVAILABLE",
        "evidence_status": "SPIKE_PASS",  # backend-references/z3.yaml
        "known_limitations": ["单一后端 UNSAT 不能自动视为已独立证明（6.3 / 19.1）"],
    },
    "ortools": {
        "backend_id": "ortools",
        "adapter_version": "1.0.0",
        "supported_ir_versions": [IR_SCHEMA_VERSION],
        "supported_problem_kinds": ["graph-coloring/decision"],
        "semantic_features": ["finite_domain", "disequality", "cp_sat_search"],
        "objective_support": False,
        "proof_support": "NOT_AVAILABLE",
        "evidence_status": "SPIKE_PASS",  # backend-references/ortools.yaml
        "known_limitations": [
            "CP-SAT OPTIMAL 只表示模型求解完成，不是 min_colors 最优性证明；映射为项目 SAT",
            "单一后端 INFEASIBLE 需独立穷举佐证；CP-SAT 内部统计不与 Z3/DFS 直接比较",
            "仅 Linux x86_64 / CPython 3.12 wheel 通过验证",
        ],
    },
    # ── 第二个问题族：关系可达性 ──────────────────────────────────
    "native-bfs": {
        "backend_id": "native-bfs",
        "adapter_version": "1.0.0",
        "supported_ir_versions": [REACHABILITY_IR_VERSION],
        "supported_problem_kinds": ["reachability/decision"],
        "semantic_features": ["directed_graph", "forward_bfs", "path_witness"],
        "objective_support": False,
        "proof_support": "independent-transitive-closure-as-corroboration",
        "evidence_status": "ACCEPTED",  # 纯标准库，契约测试通过
        "known_limitations": ["单路径；不构成差分验收", "最短路径优化不在契约内"],
    },
    "souffle": {
        "backend_id": "souffle",
        "adapter_version": "1.0.0",
        "supported_ir_versions": [REACHABILITY_IR_VERSION],
        "supported_problem_kinds": ["reachability/decision"],
        "semantic_features": ["datalog", "recursive_relation", "reachable-relation-output"],
        "objective_support": False,
        "proof_support": "NOT_AVAILABLE",
        "evidence_status": "INTEGRATED",  # G3 spike PASS + G4/G5 见 backend-references/souffle.yaml
        "known_limitations": [
            "二进制为官方 2.5 tag 源码用户态编译，不是官方 release .deb；官方 sha512sum 未取得",
            "输出为可达关系集合，不含路径见证；path 由平台侧 BFS 重建并标注 witness_source",
            "Datalog symbol 不支持含引号/反斜杠/制表符的节点名 → UNSUPPORTED",
            "最短路径优化、全可达对导出、增量维护与证明证书不在契约内",
        ],
    },
    # ── 第三批按验收接入：SAT/DRAT 机检证书路径（第 49–50 轮） ──
    # cadical 用 CNF 编码 + DRAT 机检证明，能提供另外三条路径都没有的 UNSAT
    # 证书（V4）。第 51 轮起：它作为 UNSAT 的默认佐证方式（verifier 注入的
    # certificate_runner），穷举退为后备；但 cadical 本身仍不并入默认三路差分，
    # 差分基线保持不变，证书路径另由 l3 cert / 显式 --backend 单独验收。
    "cadical": {
        "backend_id": "cadical",
        "adapter_version": "1.0.0",
        "supported_ir_versions": [IR_SCHEMA_VERSION],
        "supported_problem_kinds": ["graph-coloring/decision"],
        "semantic_features": ["one-hot-cnf", "sat-witness", "drat-unsat-certificate"],
        "objective_support": False,
        "proof_support": "drat-machine-checkable-certificate",
        "evidence_status": "INTEGRATED",  # G3 spike PASS + G4/G5 见 backend-references/cadical.yaml
        "known_limitations": [
            "UNSAT 由 drat-trim 独立检查器验证（非 CaDiCaL --checkproof 自证）；缺二进制/检查失败一律 UNVERIFIED",
            "SAT witness 用项目 verify_solution 逐边检查，不复用 CNF 编码逻辑",
            "原生二进制内嵌组件（L5）本环境无法枚举，发布前须上游 SBOM/法务复核",
            "deb 包版本 1.7.4-1 与二进制自报 1.7.3 的差异如实记录",
            "不并入默认 graph-coloring 三路径差分；作为独立证书路径验收",
        ],
    },
      # ── 第二批按验收接入：ASP（第 33 轮 G3–G5 PASS） ────────────
      "clingo": {
          "backend_id": "clingo",
          "adapter_version": "1.0.0",
          "supported_ir_versions": [IR_SCHEMA_VERSION],
          "supported_problem_kinds": ["graph-coloring/decision"],
          "semantic_features": ["stable_model", "choice_rule", "integrity_constraint"],
          "objective_support": False,
          "proof_support": "NOT_AVAILABLE",
          "evidence_status": "ACCEPTED",
          "known_limitations": [
              "ASP 无稳定模型不等于独立 UNSAT 证明；须平台侧穷举佐证（6.3 / 19.1）",
              "节点名映射为整数索引，避免 ASP 符号注入",
              "clingo 5.8.3 不支持 --time-limit 命令行选项，改用 configuration 或平台侧软预算",
              "未并入默认三路径差分；由 l3 asp 单独做四路径验收",
          ],
      },
  }

ALLOWED_EVIDENCE = ("ACCEPTED", "SPIKE_PASS", "INTEGRATED")


def check(backend_id: str, ir) -> tuple[bool, str]:
    if backend_id not in REGISTRY:
        return False, f"UNKNOWN_BACKEND: {backend_id} 未注册；已注册 {sorted(REGISTRY)}"
    cap = REGISTRY[backend_id]
    if ir.ir_schema_version not in cap["supported_ir_versions"]:
        return False, f"IR_VERSION_UNSUPPORTED: {ir.ir_schema_version}"
    kind = f"{ir.domain_name}/{ir.mode}"
    if kind not in cap["supported_problem_kinds"]:
        return False, f"PROBLEM_KIND_UNSUPPORTED: {kind}"
    if cap["evidence_status"] not in ALLOWED_EVIDENCE:
        return False, (f"EVIDENCE_GATE: {backend_id} 证据状态={cap['evidence_status']}，"
                       "未通过 G3 不得执行（v1.7 基线三）")
    return True, "OK"


def manifest(backend_id: str) -> dict:
    return dict(REGISTRY.get(backend_id, {}))
