"""build_runtime_bundles.py installs each page only from its package-lock.json, with no install script."""

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import build_runtime_bundles as brb  # noqa: E402


def page(tmp_path, lock=True):
    rt = tmp_path / "voting" / "frontend-rt"
    rt.mkdir(parents=True)
    (rt / "package.json").write_text(json.dumps({"name": "voting"}))
    if lock:
        (rt / "package-lock.json").write_text("{}")
    return rt


def fake_run(calls, ci_rc=0):
    def run(cmd, cwd):
        calls.append(cmd)
        if cmd[1] == "run":
            (cwd / "dist").mkdir(exist_ok=True)
            (cwd / "dist" / "index.js").write_text("export {}")
        return (ci_rc if cmd[1] == "ci" else 0), "npm ERR! not in sync"
    return run


def build(rt):
    return brb._build_one(rt, npm="npm", skip_install_existing=False, force_install=True)


def test_a_page_is_installed_from_its_lockfile(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(brb, "_run", fake_run(calls))
    _, ok, _ = build(page(tmp_path))
    assert ok and calls == [["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"], ["npm", "run", "build"]]


def test_without_a_lockfile_or_with_one_npm_ci_refuses_it_is_not_built(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(brb, "_run", fake_run(calls))
    _, ok, line = build(page(tmp_path, lock=False))
    assert not ok and "no package-lock.json" in line and calls == []
    monkeypatch.setattr(brb, "_run", fake_run(calls, ci_rc=1))
    _, ok, line = build(page(tmp_path / "again"))
    assert not ok and "npm ci refused its package-lock.json" in line and calls[-1][1] == "ci"
