"""第 71 轮：来源审计真实案例证据（2026-12-17 本机实测；含自查更正）。

三组公开对照（可复跑；快照 commit 已记录，命令见 how_to_reproduce）：
  A. pypa/pip 整仓 vs psf/requests 语料 —— vendored 且有声明 → DECLARED_UPSTREAM；
  B. attrs 13 个 .py 中 9 个（≈69%，贴近"70%"口径）原样拷入、无声明合成样本
     —— UNDECLARED_SIMILAR 红旗（阈值 0.8）；
  C. openeuler-mirror/python-tinydb（打包镜像仓）—— compared=0（仅清单文件），
     **不构成有效阴性对照**；有效对照是案例 A 中"声明根外 0 红旗（401 文件比对）"。

自查更正（复核问题"一点错误没有？"后逐条核对）：
  1) 初版把案例 B 写成"70% 源文件"，实际当时只拷了 7/13 个 .py（≈54%）——已重测为 9/13（≈69%）；
  2) 初版快照只写"HEAD tarball"、未记 commit —— 现补 5 个仓库快照 commit；
  3) 初版把案例 C 当阴性对照，但 compared=0 属真空 PASS —— 现如实标注并指向案例 A 的有效对照；
  4) 初版 README 的"0 红旗"未注明 400/1102 截断 —— 现注明。
纪律：这是**相似度测量事实**（阈值/语料/逐文件数值），不构成侵权判定。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "spikes" / "round71_provenance_cases.json"

CASES = [
    {
        "id": "A",
        "repo": "pypa/pip（tarball 快照）",
        "repo_url": "https://github.com/pypa/pip",
        "snapshot_commit": "4a58567566995695d5b3ca5c7699316cc92a30c0",
        "corpus": "psf/requests @ src/requests（tarball 快照）",
        "corpus_url": "https://github.com/psf/requests",
        "corpus_snapshot_commit": "76dfda3dbbe33933fa68700320ad889a3b97aa6a",
        "declaration_evidence": {
            "vendor_txt_line": "requests==2.34.2",
            "license_in_vendored_dir": True,
            "declared_root_detected": "src/pip/_vendor/requests",
        },
        "result": {
            "verdict": "INCOMPLETE(截断) / 0 红旗",
            "files_compared": 401, "truncated_at": 400, "repo_files_total": 1102,
            "counts": {"DECLARED_UPSTREAM": 16, "BELOW_THRESHOLD": 1},
            "max_similarity": 1.0,
            "flags_outside_declared_roots": 0,
        },
        "conclusion": "声明齐全的 vendored 复用不被误报——判定是『声明是否存在』，不是『有无相似』；"
                      "这也是本证据集中的有效阴性对照（401 文件比对、声明根外 0 红旗）",
    },
    {
        "id": "B",
        "repo": "合成样本：attrs 13 个 .py 中取 9 个（≈69%）原样拷入、无 LICENSE/NOTICE/声明",
        "repo_url": "本机合成（构造方法见 how_to_reproduce.demo_B）",
        "corpus": "attrs 26.1.0（本机 wheel 解包目录，13 个 .py）",
        "corpus_url": "https://github.com/python-attrs/attrs",
        "corpus_snapshot_commit": "89350d09c3756e115917cf5c472cdb1313a239fd",
        "result": {
            "verdict": "FLAGS_FOUND",
            "files_compared": 9,
            "counts": {"UNDECLARED_SIMILAR": 9},
            "max_similarity": 1.0,
            "example_flags": ["projlib/_make.py=1.0", "projlib/converters.py=1.0",
                              "projlib/__init__.py=1.0"],
        },
        "conclusion": "无声明的大比例复用逐文件命中（9/9，相似度 1.0），红旗带语料路径可复核",
    },
    {
        "id": "C",
        "repo": "openeuler-mirror/python-tinydb（发行版源码镜像/打包仓）",
        "repo_url": "https://github.com/openeuler-mirror/python-tinydb",
        "snapshot_commit": "fc9609d7eb5a2850c72b662c0d94889223c8861f",
        "corpus": "msiemens/tinydb（tarball 快照）",
        "corpus_url": "https://github.com/msiemens/tinydb",
        "corpus_snapshot_commit": "8acf76cc753a0a2d9d7e607de0a921f905800453",
        "result": {"verdict": "PASS(真空)", "files_compared": 0,
                   "counts": {}, "flags_outside_declared_roots": 0},
        "conclusion": "该仓仅 2 个打包清单文件、无可比代码（compared=0）——**不构成有效阴性对照**；"
                      "有效对照见案例 A（401 文件比对、声明根外 0 红旗）。保留此条是为如实记录局限。",
    },
]

payload = {
    "schema": "polyglotlab-provenance-cases/1.0",
    "generated_at": "2026-12-17",
    "self_audit": {
        "trigger": "复核问题『一点错误没有？』",
        "corrected": [
            "案例 B 比例：初版 7/13(≈54%) 被表述为 70% → 重测为 9/13(≈69%)",
            "快照可复现性：补 5 个仓库 snapshot_commit",
            "案例 C：真空 PASS 不构成阴性对照 → 改为如实标注，指向案例 A 的有效对照",
            "README 截断披露：400/1102 已注明",
        ],
    },
    "tooling": {
        "engine": "polyglotlab.layers.similarity（difflib 规范化行序列，阈值 0.8，min_lines 15）",
        "declared_roots": "路径分段 ∈ VENDOR_DIR_NAMES 且目录内含 LICENSE/NOTICE 等证据",
        "round71_fix": "VENDOR_DIR_NAMES 增补 _vendor/_vendored 等 pip 约定；"
                       "similarity/scanoss 复查 has_evidence（修复声明齐全仍被误报的真 bug）",
    },
    "how_to_reproduce": {
        "fetch": "curl -L https://codeload.github.com/<owner>/<repo>/tar.gz/<commit> | tar xz"
                 "（commit 见各案例 snapshot_commit）",
        "scan": "python -c 'from polyglotlab.layers import similarity; "
                "print(similarity.scan_similarity(repo, [corpus], threshold=0.8))'",
        "demo_B": "cp attr/*.py 前 9 个到无声明目录 → scan_similarity(样本, [attr 目录], 0.8)",
    },
    "cases": CASES,
    "limitations": [
        "判定是相似度测量事实，不构成法律/侵权结论；红旗需人工复核",
        "仅对给定本地语料可见；语料未收录的项目不可见（覆盖=corpus.files）",
        "小文件（<15 规范化行）不判；仓库文件数超上限如实标 INCOMPLETE(截断)",
        "跨语言翻译/纯 API 设计复用检不出——限制与边界",
        "案例 C 为真空 PASS（compared=0），不应当作阴性对照引用",
    ],
}

OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
               encoding="utf-8")
print("wrote", OUT)
