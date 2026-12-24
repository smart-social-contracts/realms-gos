"""realms files build installs each page only from its package-lock.json, with no install script."""

import json
import subprocess
from unittest.mock import patch

import pytest
import typer

from realms.cli.commands import files


def page(root, name, lock=True):
    rt = root / "extensions" / "extensions" / name / "frontend-rt"
    rt.mkdir(parents=True)
    (rt / "package.json").write_text(json.dumps({"name": name, "scripts": {"build": "vite build"}}))
    if lock:
        (rt / "package-lock.json").write_text(json.dumps({"name": name, "lockfileVersion": 3}))
    return rt


def npm(refuse_ci=False):
    calls = []

    def run(cmd, cwd=None, **kw):
        calls.append((cmd, cwd.name if cwd else None))
        if cmd[:2] == ["npm", "ci"] and refuse_ci:
            return subprocess.CompletedProcess(cmd, 1, "", "npm ERR! `npm ci` can only install packages when your "
                                                          "package.json and package-lock.json are in sync")
        if cmd[:3] == ["npm", "run", "build"]:
            (cwd / "dist").mkdir()
            (cwd / "dist" / "index.js").write_text("export {}")
        return subprocess.CompletedProcess(cmd, 0, "", "")
    return calls, run


def build(root, run):
    with patch.object(files, "_find_project_root", return_value=root), patch.object(files.subprocess, "run", run):
        files.files_build_command()


def test_a_page_is_installed_from_its_lockfile_without_install_scripts(tmp_path):
    page(tmp_path, "voting")
    calls, run = npm()
    build(tmp_path, run)
    assert [c for c, _ in calls] == [["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"], ["npm", "run", "build"]]


def test_a_page_without_a_lockfile_is_not_built(tmp_path, capsys):
    page(tmp_path, "voting", lock=False)
    calls, run = npm()
    with pytest.raises(typer.Exit):
        build(tmp_path, run)
    assert calls == []
    assert files.install_page(tmp_path / "extensions/extensions/voting/frontend-rt").startswith("it has no package-lock.json")


def test_a_lockfile_npm_ci_refuses_stops_the_page(tmp_path):
    page(tmp_path, "voting")
    calls, run = npm(refuse_ci=True)
    with pytest.raises(typer.Exit):
        build(tmp_path, run)
    assert [c[:2] for c, _ in calls] == [["npm", "ci"]], "no build after a refused install"
    with patch.object(files.subprocess, "run", run):
        why = files.install_page(tmp_path / "extensions/extensions/voting/frontend-rt")
    assert why.startswith("npm ci refused its package-lock.json") and "in sync" in why
