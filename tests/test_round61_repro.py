"""第 61 轮：复现线（envbuild / claims / pipeline / 三级结论 / 来源集成）。

测试用微型 fixture 仓库；沙箱相关用例在无 bwrap 的机器上按设计 skip。
纪律断言：沙箱不可用时结论必须是 INCONCLUSIVE_EXECUTION（不归因任何一方），
且绝不无隔离执行。
"""
from __future__ import annotations

import json

import pytest

from polyglotlab.repro import claims as claims_mod
from polyglotlab.repro import envbuild, pipeline
from polyglotlab.worker import sandbox as sbx

AVAILABLE = sbx.sandbox_available()[0]
SHA = "a" * 64


def mk_repo(tmp_path, name="repo", *, readme=None, files=None):
    d = tmp_path / name
    d.mkdir()
    if readme is not None:
        (d / "README.md").write_text(readme, encoding="utf-8")
    for rel, content in (files or {}).items():
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    return d


TWO_PASSING_TESTS = """
def test_a():
    assert 1 + 1 == 2

def test_b():
    assert "x".upper() == "X"
"""


# ---------- envbuild ----------
def test_env_requirements_hashes(tmp_path):
    repo = mk_repo(tmp_path, files={"requirements.txt":
                                    f"foo==1.0 --hash=sha256:{SHA}\nbar==2.0 --hash=sha256:{SHA}\n"})
    d = envbuild.analyze(repo)
    assert d["pin_status"] == "FULLY_PINNED_HASHED"
    assert d["deps"]["total"] == 2 and d["deps"]["hashed"] == 2


def test_env_pyproject_ranges_unpinned(tmp_path):
    repo = mk_repo(tmp_path, files={"pyproject.toml":
                                    '[project]\nname="x"\ndependencies=["foo>=1.0", "bar~=2.1"]\n'})
    d = envbuild.analyze(repo)
    assert d["pin_status"] == "UNPINNED"
    assert d["deps"]["unpinned"] == 2


def test_env_poetry_lock(tmp_path):
    repo = mk_repo(tmp_path, files={"poetry.lock":
                                    '[[package]]\nname = "foo"\nversion = "1.2.3"\n'
                                    f'files = [{{file = "foo.whl", hash = "sha256:{SHA}"}}]\n'})
    d = envbuild.analyze(repo)
    assert d["lock"]["format"] == "poetry.lock"
    assert d["pin_status"] == "FULLY_PINNED_HASHED"


def test_env_uv_lock(tmp_path):
    repo = mk_repo(tmp_path, files={"uv.lock":
                                    '[[package]]\nname = "foo"\nversion = "1.0"\n'
                                    f'wheels = [{{url = "u", hash = "sha256:{SHA}"}}]\n'
                                    '\n[[package]]\nname = "rootproj"\nversion = "0.1"\n'
                                    'source = { editable = "." }\n'})
    d = envbuild.analyze(repo)
    assert d["lock"]["format"] == "uv.lock"
    # editable 根包不计入哈希分母
    assert d["pin_status"] == "FULLY_PINNED_HASHED"
    assert d["deps"]["total"] == 1


def test_env_pipfile_lock(tmp_path):
    repo = mk_repo(tmp_path, files={"Pipfile.lock": json.dumps(
        {"default": {"foo": {"version": "==1.0", "hashes": [f"sha256:{SHA}"]}}})})
    d = envbuild.analyze(repo)
    assert d["pin_status"] == "FULLY_PINNED_HASHED"


def test_env_conda_unsupported(tmp_path):
    repo = mk_repo(tmp_path, files={"environment.yml": "dependencies:\n  - numpy\n"})
    assert envbuild.analyze(repo)["pin_status"] == "UNSUPPORTED_FORMAT"


def test_env_no_declaration(tmp_path):
    assert envbuild.analyze(mk_repo(tmp_path))["pin_status"] == "NO_DECLARATION"


# ---------- claims ----------
def test_claims_readme_extract(tmp_path):
    repo = mk_repo(tmp_path, readme="运行测试：2 passed, 0 failed。")
    cs, meta = claims_mod.load_claims(repo)
    assert meta["source"] == "readme"
    assert cs and cs[0]["expected"]["passed"] == 2


def test_claims_readme_ambiguous(tmp_path):
    repo = mk_repo(tmp_path, readme="旧版 3 passed；新版 5 passed。")
    cs, meta = claims_mod.load_claims(repo)
    assert cs == [] and meta.get("ambiguous") is True


def test_claims_manifest_priority(tmp_path):
    repo = mk_repo(tmp_path, readme="9 passed", files={
        "repro.claims.json": json.dumps({"schema": "x", "claims": [
            {"id": "exit0", "kind": "command_exit",
             "command": ["/bin/sh", "-c", "exit 0"], "expected": {"exit_code": 0}}]})})
    cs, meta = claims_mod.load_claims(repo)
    assert meta["source"] == "manifest" and cs[0]["id"] == "exit0"


# ---------- pipeline ----------
def _pinned_req():
    return {"requirements.txt": f"foo==1.0 --hash=sha256:{SHA}\n"}


def test_pipeline_no_claims(tmp_path):
    rep = pipeline.reproduce(str(mk_repo(tmp_path)), out_root=str(tmp_path / "out"))
    assert rep["conclusion"] == "UNEXECUTED_NO_CLAIMS"
    assert rep["report_json_sha256"]
    md = (tmp_path / "out").glob("repro-*/report.md")
    assert md and "复现报告" in next(md).read_text(encoding="utf-8")


@pytest.mark.skipif(not AVAILABLE, reason="bwrap 不可用，执行类用例按设计 skip")
def test_pipeline_reproduced(tmp_path):
    repo = mk_repo(tmp_path, readme="2 passed, 0 failed",
                   files={**_pinned_req(), "tests/test_ok.py": TWO_PASSING_TESTS})
    rep = pipeline.reproduce(str(repo), out_root=str(tmp_path / "out"))
    assert rep["env"]["pin_status"] == "FULLY_PINNED_HASHED"
    claim = rep["claims"][0]
    assert claim["verdict"] == "MATCH", claim
    assert claim["actual"]["passed"] == 2
    assert rep["conclusion"] == "REPRODUCED"


@pytest.mark.skipif(not AVAILABLE, reason="bwrap 不可用")
def test_pipeline_not_reproducible_when_pinned(tmp_path):
    repo = mk_repo(tmp_path, readme="9 passed",
                   files={**_pinned_req(), "tests/test_ok.py": TWO_PASSING_TESTS})
    rep = pipeline.reproduce(str(repo), out_root=str(tmp_path / "out"))
    assert rep["claims"][0]["verdict"] == "MISMATCH"
    assert rep["conclusion"] == "NOT_REPRODUCIBLE_UNDER_PINNED_ENV"


@pytest.mark.skipif(not AVAILABLE, reason="bwrap 不可用")
def test_pipeline_inconclusive_when_unpinned(tmp_path):
    repo = mk_repo(tmp_path, readme="9 passed", files={
        "pyproject.toml": '[project]\nname="x"\ndependencies=["foo>=1.0"]\n',
        "tests/test_ok.py": TWO_PASSING_TESTS})
    rep = pipeline.reproduce(str(repo), out_root=str(tmp_path / "out"))
    assert rep["claims"][0]["verdict"] == "MISMATCH"
    assert rep["conclusion"] == "INCONCLUSIVE_ENV"


@pytest.mark.skipif(not AVAILABLE, reason="bwrap 不可用")
def test_pipeline_command_exit_claim(tmp_path):
    repo = mk_repo(tmp_path, files={"repro.claims.json": json.dumps({"claims": [
        {"id": "exit0", "kind": "command_exit",
         "command": ["/bin/sh", "-c", "exit 0"], "expected": {"exit_code": 0}}]})})
    rep = pipeline.reproduce(str(repo), out_root=str(tmp_path / "out"))
    assert rep["claims"][0]["verdict"] == "MATCH"
    assert rep["conclusion"] == "REPRODUCED"


def test_pipeline_sandbox_unavailable_is_inconclusive(tmp_path, monkeypatch):
    repo = mk_repo(tmp_path, readme="2 passed",
                   files={**_pinned_req(), "tests/test_ok.py": TWO_PASSING_TESTS})
    monkeypatch.setattr(sbx.shutil, "which", lambda _n: None)
    rep = pipeline.reproduce(str(repo), out_root=str(tmp_path / "out"))
    assert rep["claims"][0]["verdict"] == "UNEXECUTED"
    assert "拒绝无隔离执行" in rep["claims"][0]["reason"]
    assert rep["conclusion"] == "INCONCLUSIVE_EXECUTION"


def test_pipeline_provenance_integration(tmp_path, monkeypatch):
    from polyglotlab.layers import provenance

    fake_ledger = {"verdict": "FLAGS_FOUND",
                   "entries": [{"path": "a.py", "verdict": "UNDECLARED_MATCH"},
                               {"path": "b.py", "verdict": "SELF_WRITTEN"}],
                   "corpus": {"queried_at": "T"}}
    monkeypatch.setattr(provenance, "scan", lambda *a, **k: fake_ledger)
    repo = mk_repo(tmp_path, files={"a.py": "print(1)\n"})
    rep = pipeline.reproduce(str(repo), out_root=str(tmp_path / "out"),
                             do_provenance=True)
    pv = rep["provenance"]
    assert pv["status"] == "OK"
    assert pv["counts"]["UNDECLARED_MATCH"] == 1
    assert pv["undeclared_matches"] == ["a.py"]


# ---------- 第 65 轮：标准元数据/徽章/锁覆盖 ----------
def test_env_reads_codemeta_and_citation(tmp_path):
    repo = mk_repo(tmp_path, files={
        "codemeta.json": json.dumps({"name": "x", "version": "1.0", "license": "MIT"}),
        "CITATION.cff": "cff-version: 1.2.0\ntitle: X\nversion: 1.0\n",
        "requirements.txt": f"foo==1.0 --hash=sha256:{SHA}\n"})
    d = envbuild.analyze(repo)
    assert d["metadata"]["codemeta"]["name"] == "x"
    assert d["metadata"]["citation_cff"]["title"] == "X"


def test_env_lock_declared_coverage(tmp_path):
    repo = mk_repo(tmp_path, files={
        "pyproject.toml": '[project]\nname="x"\ndependencies=["foo==1.0", "bar==2.0"]\n',
        "requirements.txt": f"foo==1.0 --hash=sha256:{SHA}\n"})
    d = envbuild.analyze(repo)
    cov = d["lock_declared_coverage"]
    assert cov["status"] == "INCOMPLETE_LOCK" and cov["missing"] == ["bar"]


def test_claims_badge_extraction(tmp_path):
    readme = ('<img src="https://img.shields.io/badge/tests-12%20passed-green">\n'
              "说明文字。\n")
    repo = mk_repo(tmp_path, readme=readme)
    cs, meta = claims_mod.load_claims(repo)
    assert cs and cs[0]["expected"]["passed"] == 12
    assert meta["candidates"]["badge_passed"] == [12]
