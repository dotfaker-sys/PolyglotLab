"""复现线（第 61 轮）：外部论文仓库的「环境重建 → 声明抽取 → 沙箱执行 → 三级结论」。

三个部件：
  envbuild.analyze(repo)       环境还原度评估（多锁格式、哈希核验、UNPINNED 如实标）
  claims.load_claims(repo)     声明清单（repro.claims.json 或 README 确定性抽取）
  pipeline.reproduce(target)   编排 + 报告（report.json / report.md）

纪律（延续平台口径）：
- 三级结论：REPRODUCED / NOT_REPRODUCIBLE_UNDER_PINNED_ENV（环境已还原仍不符）
  / INCONCLUSIVE_*（环境未还原则不归因于被审实验）；
- 执行一律走 bubblewrap 沙箱（默认无网络）；沙箱不可用 → 拒绝执行，不无隔离执行；
- 声明抽取与对照全确定性（不用 LLM 判决）；AI 只能产出候选，不进结论。
"""
from .pipeline import reproduce

__all__ = ["reproduce"]
