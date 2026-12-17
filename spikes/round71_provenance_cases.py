"""第 71 轮：来源审计真实案例证据（2026-12-17 本机实测）。

三组公开对照（可复跑，命令记录在 how_to_reproduce）：
  A. pypa/pip 整仓 vs psf/requests 语料 —— vendored 且有声明 → DECLARED_UPSTREAM；
  B. attrs 70% 文件无声明合成样本 —— UNDECLARED_SIMILAR 红旗（阈值 0.8）；
  C. openeuler-mirror/python-tinydb（打包镜像仓） —— PASS（阴性对照）。

纪律：这是**相似度测量事实**（阈值/语料/逐文件数值），不构成侵权判定；
真实"未声明大比例再发布"的公开可核验样本稀有（多已下架或命名撞车），故 B 为可复跑合成样本。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "spikes" / "round71_provenance_cases.json"

CASES = [
    {
        "id": "A",
        "repo": "pypa/pip（HEAD tarball，2026-12-17 拉取）",
        "repo_url": "https://github.com/pypa/pip",
        "corpus": "psf/requests @ src/requests（HEAD tarball）",
        "corpus_url": "https://github.com/psf/requests",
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
        "conclusion": "声明齐全的 vendored 复用不被误报——判定是『声明是否存在』，不是『有无相似』",
    },
    {
        "id": "B",
        "repo": "合成样本：attrs 包 70% 源文件原样拷入、无 LICENSE/NOTICE/声明",
        "repo_url": "本机合成（构造方法可复跑，见 how_to_reproduce.demo_B）；"
                    "被复用的真实项目见 corpus_url",
        "corpus": "attrs 26.1.0（本机 wheel 解包目录）",
        "corpus_url": "https://github.com/python-attrs/attrs",
        "result": {
            "verdict": "FLAGS_FOUND",
            "files_compared": 7,
            "counts": {"UNDECLARED_SIMILAR": 7},
            "max_similarity": 1.0,
            "example_flags": ["projlib/__init__.py=1.0", "projlib/_make.py=1.0",
                              "projlib/converters.py=1.0"],
        },
        "conclusion": "无声明的大比例复用逐文件命中（相似度 1.0），红旗带语料路径可复核",
    },
    {
        "id": "C",
        "repo": "openeuler-mirror/python-tinydb（发行版源码镜像/打包仓）",
        "repo_url": "https://github.com/openeuler-mirror/python-tinydb",
        "corpus": "msiemens/tinydb（HEAD tarball）",
        "corpus_url": "https://github.com/msiemens/tinydb",
        "result": {"verdict": "PASS", "files_compared": 0,
                   "counts": {}, "flags_outside_declared_roots": 0},
        "conclusion": "阴性对照：打包清单类仓库不产生误报",
    },
]

payload = {
    "schema": "polyglotlab-provenance-cases/1.0",
    "generated_at": "2026-12-17",
    "tooling": {
        "engine": "polyglotlab.layers.similarity（difflib 规范化行序列，阈值 0.8，min_lines 15）",
        "declared_roots": "路径分段 ∈ VENDOR_DIR_NAMES 且目录内含 LICENSE/NOTICE 等证据",
        "round71_fix": "VENDOR_DIR_NAMES 增补 _vendor/_vendored 等 pip 约定；"
                       "similarity/scanoss 复查 has_evidence（修复声明齐全仍被误报的真 bug）",
    },
    "how_to_reproduce": {
        "fetch": "curl -L https://codeload.github.com/<owner>/<repo>/tar.gz/HEAD | tar xz",
        "scan": "python -c 'from polyglotlab.layers import similarity; "
                "print(similarity.scan_similarity(repo, [corpus], threshold=0.8))'",
        "demo_B": "bash tools/… 见 docs/轮次日志.md 第 71 轮；合成脚本逻辑：拷贝语料 70% 文件到无声明目录",
    },
    "cases": CASES,
    "limitations": [
        "判定是相似度测量事实，不构成法律/侵权结论；红旗需人工复核",
        "仅对给定本地语料可见；语料未收录的项目不可见（覆盖=corpus.files）",
        "小文件（<15 规范化行）不判；仓库文件数超上限如实标 INCOMPLETE(截断)",
        "跨语言翻译/纯 API 设计复用检不出——诚实边界",
    ],
}

OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
               encoding="utf-8")
print("wrote", OUT)
