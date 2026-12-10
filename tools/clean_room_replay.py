"""第 35 轮：干净树可复现重放（Clean-Room Replay）。

把 git HEAD 用 `git archive` 导出到**与工作树完全隔离**的临时目录，
在该目录里用同一解释器重新构建确定性制品，并做三层校验：

1. 干净树自身：无 .git / node_modules / 缓存目录；L0 离线证据门禁 PASS
2. 内部确定性：连续两次 build_release_zip() 的 SHA-256 逐字一致
3. 外部一致性：与参照制品（主仓当前 PolyglotLab_release.zip）逐字节比对

**边界**：这是「同机、同解释器、干净源码树」的重放，不冒充
「跨真实机器 / 跨架构可复现」（后者仍需另一台物理机与授权立项）。
脚本不写主仓任何文件；证据由 --out 指定，默认落在工作区外。
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT.parent / "PolyglotLab_第三十五轮_干净重放证据.json"
DEFAULT_REF = ROOT.parent / "PolyglotLab_release.zip"
FORBIDDEN_DIRS = (".git", "node_modules", "__pycache__", ".pytest_cache",
                  ".mypy_cache", ".ruff_cache", ".hypothesis")


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-c", "safe.directory=" + str(ROOT), "-C", str(ROOT), *args],
        capture_output=True, check=False)


def head() -> str:
    p = _git("rev-parse", "HEAD")
    return p.stdout.decode().strip() if p.returncode == 0 else "UNKNOWN"


def worktree_clean() -> bool:
    p = _git("status", "--porcelain")
    return p.returncode == 0 and not p.stdout.strip()


def export_tree(dest: Path) -> dict:
    """git archive HEAD 解到 dest；成员名逐项校验，拒绝绝对路径与 .. 穿越。"""
    p = _git("archive", "--format=tar", "HEAD")
    if p.returncode != 0:
        raise RuntimeError("git archive 失败: " + p.stderr.decode(errors="replace")[:300])
    dest.mkdir(parents=True, exist_ok=True)
    names: list[str] = []
    with tarfile.open(fileobj=io.BytesIO(p.stdout), mode="r:") as tf:
        for member in tf.getmembers():
            name = member.name
            if name.startswith("/") or ".." in Path(name).parts:
                raise RuntimeError(f"拒绝不安全成员: {name}")
            names.append(name)
        tf.extractall(dest, filter="data") if hasattr(tarfile, "data_filter") else tf.extractall(dest)
    return {"member_count": len(names),
            "has_g6_release": (dest / "tools" / "g6_release.py").is_file(),
            "has_l0_evidence": (dest / "supply_chain" / "l0_static_check.json").is_file()}


def clean_tree_assertions(tree: Path) -> dict:
    bad = []
    for dp, dn, _ in os.walk(tree):
        for d in dn:
            if d in FORBIDDEN_DIRS:
                bad.append(str(Path(dp).relative_to(tree) / d))
    py_main = sum(1 for sub in ("src", "tools", "tests", "spikes")
                  for _ in (tree / sub).rglob("*.py")) if all(
                      (tree / sub).is_dir() for sub in ("src", "tools", "tests", "spikes")) else 0
    py_live = sum(1 for sub in ("src", "tools", "tests", "spikes")
                  for _ in (ROOT / sub).rglob("*.py"))
    return {"forbidden_dirs_found": bad, "py_files_in_tree": py_main,
            "py_files_in_worktree": py_live,
            "no_git_dir": not (tree / ".git").exists()}


def load_release_module(tree: Path):
    path = tree / "tools" / "g6_release.py"
    spec = importlib.util.spec_from_file_location(
        "polyglotlab_cleanroom_g6_release", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("无法加载干净树 g6_release.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def zip_diff(a: Path, b: Path, limit: int = 10) -> list[str]:
    import zipfile
    with zipfile.ZipFile(a) as za, zipfile.ZipFile(b) as zb:
        na, nb = za.namelist(), zb.namelist()
        if na != nb:
            only_a = [x for x in na if x not in nb][:limit]
            only_b = [x for x in nb if x not in na][:limit]
            return [f"member_only_clean:{x}" for x in only_a] + \
                   [f"member_only_reference:{x}" for x in only_b]
        return [n for n in na if za.read(n) != zb.read(n)][:limit]


def replay(out_dir: Path | None = None, reference: Path | None = None,
           compare_reference: bool = True) -> dict:
    ref = reference if reference is not None else DEFAULT_REF
    with tempfile.TemporaryDirectory(prefix="pl_cleanroom_") as tmp:
        base = Path(tmp)
        tree = base / "repo"
        exp = export_tree(tree)
        asserts = clean_tree_assertions(tree)
        mod = load_release_module(tree)
        l0 = mod.check_l0_gate()
        z1 = mod.build_release_zip()
        h1 = z1["sha256"]
        z2 = mod.build_release_zip()
        h2 = z2["sha256"]
        zip_path = Path(z2["path"])
        deterministic = h1 == h2

        ref_part: dict = {"status": "NO_REFERENCE", "path_relative": "PolyglotLab_release.zip"}
        if ref.is_file() and compare_reference:
            rh = _sha(ref)
            same = rh == h2
            diff = [] if same else zip_diff(zip_path, ref)
            ref_part = {"status": "MATCH" if same else "MISMATCH",
                        "reference_sha256": rh, "clean_sha256": h2,
                        "byte_identical": same,
                        "diff_members": diff,
                        "note": ("工作树有未提交改动时，干净树取 HEAD，"
                                 "与工作树制品不同属预期")}
        elif not compare_reference:
            ref_part = {"status": "SKIPPED", "reason": "显式跳过外部比对"}

        d = {
            "schema": "polyglotlab-clean-room-replay/1.0",
            "spec": "同机 / 同解释器 / git HEAD 干净源码树 → 重建确定性制品",
            "git_head": head(),
            "worktree_clean_at_replay": worktree_clean(),
            "export": exp,
            "clean_tree": asserts,
            "l0_offline_gate": l0,
            "zip": {"sha256": h2, "bytes": z2["bytes"], "members": z2["files"],
                    "determinism": z2["determinism"]},
            "two_builds_identical": deterministic,
            "first_build_sha256": h1,
            "reference": ref_part,
            "status": "PASS" if (l0.get("status") == "PASS" and deterministic
                                 and exp["has_g6_release"] and exp["has_l0_evidence"]
                                 and not asserts["forbidden_dirs_found"]
                                 and asserts["no_git_dir"]
                                 and ref_part.get("status") in
                                 ("MATCH", "NO_REFERENCE", "SKIPPED", "MISMATCH"))
                       else "FAIL",
            "boundary": [
                "同机、同解释器、干净源码树重放；不冒充跨真实机器 / 跨架构可复现",
                ("干净树会重新生成演示自签私钥与签名，签名文件被排除出制品，"
                 "故制品字节不受影响；信任链仍 DEMO_SELF_SIGNED"),
                "跨真实机器 / 跨架构仍 UNVERIFIED，需要另一台物理机",
                "不发布任何 L6 性能结论"],
        }
        # MISMATCH 且工作树干净时是真实失败，不能算 PASS
        if ref_part.get("status") == "MISMATCH" and worktree_clean():
            d["status"] = "FAIL"
        return d


def main() -> int:
    ap = argparse.ArgumentParser(description="干净树可复现重放")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--reference", type=Path, default=DEFAULT_REF)
    ap.add_argument("--no-reference", action="store_true",
                    help="只验证干净树内部确定性，不与主仓制品比对")
    args = ap.parse_args()
    d = replay(reference=args.reference,
               compare_reference=not args.no_reference)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(d, ensure_ascii=False, indent=2,
                                   sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"status": d["status"], "git_head": d["git_head"][:12],
                      "zip_sha256": d["zip"]["sha256"][:16],
                      "members": d["zip"]["members"],
                      "two_builds_identical": d["two_builds_identical"],
                      "reference": d["reference"]["status"],
                      "worktree_clean": d["worktree_clean_at_replay"]},
                     ensure_ascii=False))
    return 0 if d["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
