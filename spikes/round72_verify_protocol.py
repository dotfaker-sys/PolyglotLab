"""第 72 轮：把来源审计核对规程公式化并自动执行（docs/来源审计核对规程.md 第 8 节）。

自动完成规程中可机器化的部分：输入固定（commit）→ 检测 → 双跑一致 →
对照真相算 TP/FP/FN → 对抗测试（加声明→flag 消失）。
人工四步（打开对照/查声明/查文件性质/查许可链）不在本脚本范围内，红旗仍需人工复核。

输出：spikes/round72_verify_protocol_result.json
"""
from __future__ import annotations

import hashlib
import io
import json
import shutil
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = Path("/home/administrator/projects/.pv_cache")
RUN = Path("/tmp/pv_protocol")
OUT = ROOT / "spikes" / "round72_verify_protocol_result.json"
THETA = 0.8

PIP = ("pypa", "pip", "4a58567566995695d5b3ca5c7699316cc92a30c0")
REQUESTS = ("psf", "requests", "76dfda3dbbe33933fa68700320ad889a3b97aa6a")
ATTRS = ("python-attrs", "attrs", "89350d09c3756e115917cf5c472cdb1313a239fd")


def fetch(owner: str, repo: str, commit: str) -> Path:
    """按 commit 拉 tarball 并缓存；返回源码根目录。"""
    dest = CACHE / f"{owner}__{repo}__{commit[:12]}"
    if dest.is_dir():
        roots = [p for p in dest.iterdir() if p.is_dir()]
        if len(roots) == 1:
            return roots[0]
        return dest
    url = f"https://codeload.github.com/{owner}/{repo}/tar.gz/{commit}"
    with urllib.request.urlopen(url, timeout=180) as r:
        data = r.read()
    dest.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        tf.extractall(dest, filter="data")
    roots = [p for p in dest.iterdir() if p.is_dir()]
    assert len(roots) == 1, f"tarball 根异常: {roots}"
    return roots[0]


def scan(repo: Path, corpus: Path):
    from polyglotlab.layers import similarity
    return similarity.scan_similarity(str(repo), [str(corpus)], threshold=THETA)


def _fingerprint(ledger: dict) -> str:
    keep = {"verdict": ledger["verdict"], "files_compared": ledger["files_compared"],
            "counts": ledger["counts"],
            "entries": [{k: e[k] for k in ("path", "verdict", "similarity")}
                        for e in ledger["entries"]]}
    return hashlib.sha256(json.dumps(keep, sort_keys=True).encode()).hexdigest()


def case_b_attrs() -> dict:
    src = fetch(*ATTRS)
    pys = sorted((src / "src" / "attr").glob("*.py"))[:9]
    assert len(pys) == 9
    sample = RUN / "attrs_sample" / "projlib"
    sample.mkdir(parents=True)
    truth = set()
    for p in pys:
        shutil.copy(p, sample / p.name)
        truth.add(f"projlib/{p.name}")
    corpus = src / "src" / "attr"

    r1 = scan(RUN / "attrs_sample", corpus)
    r2 = scan(RUN / "attrs_sample", corpus)
    flags = {e["path"] for e in r1["flags"]}
    tp = len(flags & truth)
    fp = len(flags - truth)
    fn = len(truth - flags)

    # 对抗：搬进声明结构 third_party/attrslib + LICENSE → flag 应消失
    adv_root = RUN / "attrs_declared" / "third_party" / "attrslib"
    adv_root.mkdir(parents=True)
    for p in pys:
        shutil.copy(p, adv_root / p.name)
    (adv_root.parent / "LICENSE").write_text("MIT License (attrs)\n", encoding="utf-8")
    r3 = scan(RUN / "attrs_declared", corpus)
    adv_flags = len(r3["flags"])

    return {
        "case": "B-attrs",
        "snapshot": ATTRS[2],
        "ground_truth_files": sorted(truth),
        "detected_flags": sorted(flags),
        "TP": tp, "FP": fp, "FN": fn,
        "precision": round(tp / (tp + fp), 3) if tp + fp else None,
        "recall": round(tp / (tp + fn), 3) if tp + fn else None,
        "two_runs_identical": _fingerprint(r1) == _fingerprint(r2),
        "adversarial_declared_flags": adv_flags,
        "adversarial_pass": adv_flags == 0,
    }


def case_a_pip() -> dict:
    pip_root = fetch(*PIP)
    req_root = fetch(*REQUESTS)
    corpus = req_root / "src" / "requests"
    r1 = scan(pip_root, corpus)
    r2 = scan(pip_root, corpus)
    hollow = len(r1["flags"])
    declared = sum(1 for e in r1["entries"] if e["verdict"] == "DECLARED_UPSTREAM")
    return {
        "case": "A-pip",
        "snapshot": {"pip": PIP[2], "requests": REQUESTS[2]},
        "files_compared": r1["files_compared"],
        "truncated_at": r1["truncated_at"],
        "declared_hits": declared,
        "hollow_flags_outside_declared_roots": hollow,
        "two_runs_identical": _fingerprint(r1) == _fingerprint(r2),
    }


def main() -> int:
    CACHE.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(RUN, ignore_errors=True)
    RUN.mkdir(parents=True)

    import sys
    sys.path.insert(0, str(ROOT / "src"))

    a = case_a_pip()
    b = case_b_attrs()
    result = {
        "schema": "polyglotlab-verify-protocol/1.0",
        "protocol": "docs/来源审计核对规程.md",
        "theta": THETA,
        "cases": [a, b],
        "manual_checks_required": [
            "打开对照 diff 复核（红旗文件 vs 语料文件）",
            "查声明是否存在（LICENSE/NOTICE/vendor.txt）",
            "查命中文件是否 boilerplate（许可证/README/生成物）",
            "许可链法律判断（平台不出法律结论）",
        ],
        "honest_notes": [
            "本脚本只自动完成规程第 1/2/3/5/6 节；第 4 节人工四步仍需执行后才可用『红旗』措辞",
            "pip 案例受 max_files=400 截断（如实记录 truncated_at）",
            "SCANOSS 引擎分支尚无独立对抗测试（已知缺口）",
        ],
    }
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    print(json.dumps({"A": {k: a[k] for k in ("declared_hits",
                                             "hollow_flags_outside_declared_roots",
                                             "two_runs_identical", "truncated_at")},
                      "B": {k: b[k] for k in ("TP", "FP", "FN", "precision", "recall",
                                             "two_runs_identical",
                                             "adversarial_declared_flags")}},
                     ensure_ascii=False))
    ok = (a["two_runs_identical"] and a["hollow_flags_outside_declared_roots"] == 0
          and b["TP"] == 9 and b["FP"] == 0 and b["FN"] == 0
          and b["two_runs_identical"] and b["adversarial_pass"])
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
