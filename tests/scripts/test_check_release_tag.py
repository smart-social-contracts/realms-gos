"""scripts/check_release_tag.py: release.yml's first step refuses a tag that is not
the version on main, and a final one whose milestone has a high-priority issue open.

Each test builds a small repository whose origin/main is a local ref, and `gh` is a stand-in
that answers each API path from gh.json: no network.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_release_tag.py"

# Every file that holds the version, as it holds it. Written out here, not imported
# from the script, so a file dropped from the script's list fails a test.
VERSION_FILES = {
    "version.txt": "{}\n",
    "cli/pyproject.toml": 'version = "{}"\n',
    "cli/realms/__init__.py": '__version__ = "{}"\n',
}


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


def commit_version(
    repo: Path, version: str, other: dict[str, str] | None = None
) -> None:
    """Commit `version` in every version file but those `other` gives a version."""
    for path, text in VERSION_FILES.items():
        file = repo / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text.format((other or {}).get(path, version)))
    git(repo, "add", ".")
    git(repo, "commit", "-m", f"version {version}")


def merge_to_main(repo: Path) -> None:
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")


GH = f"""#!{sys.executable}
import json, pathlib, sys
path = sys.argv[3].removeprefix("repos/{{owner}}/{{repo}}/")
answers = json.loads(pathlib.Path(__file__).with_name("gh.json").read_text())
if path not in answers:
    sys.exit("gh: Not Found (HTTP 404)")
for value in answers[path]:
    print(json.dumps(value))
"""
MILESTONES = "milestones?state=all&per_page=100"
LABEL = "labels/priority%3A%20high"
ISSUES = "issues?milestone=7&state=open&labels=priority%3A%20high&per_page=100"


def answer(repo: Path, answers: dict[str, list]) -> None:
    (repo / "bin" / "gh.json").write_text(json.dumps(answers))


def check(repo: Path, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "PATH": f"{repo / 'bin'}{os.pathsep}{os.environ['PATH']}"}
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], cwd=repo, capture_output=True, text=True, env=env
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "config", "user.email", "test@example.com")
    git(tmp_path, "config", "user.name", "Test")
    git(tmp_path, "config", "commit.gpgsign", "false")
    commit_version(tmp_path, "0.8.1")
    merge_to_main(tmp_path)
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "gh").write_text(GH)
    (tmp_path / "bin" / "gh").chmod(0o755)
    answer(tmp_path, {MILESTONES: []})
    return tmp_path


def test_passes_when_every_file_says_the_version_on_main(repo: Path) -> None:
    commit_version(repo, "0.8.2")
    merge_to_main(repo)
    git(repo, "tag", "v0.8.2")

    result = check(repo, "v0.8.2")

    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("path", VERSION_FILES)
def test_names_the_file_that_disagrees(repo: Path, path: str) -> None:
    commit_version(repo, "0.8.2", {path: "0.8.1"})
    merge_to_main(repo)
    git(repo, "tag", "v0.8.2")

    result = check(repo, "v0.8.2")

    assert result.returncode != 0
    assert f"{path} says 0.8.1, the tag is v0.8.2" in result.stderr
    assert result.stderr.count(" says ") == 1


@pytest.mark.parametrize("tag", ["vv0.8.2", "0.8.2"])
def test_the_tag_is_v_then_the_version(repo: Path, tag: str) -> None:
    commit_version(repo, "0.8.2")
    merge_to_main(repo)
    git(repo, "tag", tag)

    result = check(repo, tag)

    assert result.returncode != 0
    assert f"version.txt says 0.8.2, the tag is {tag}" in result.stderr


def test_refuses_a_commit_off_main(repo: Path) -> None:
    git(repo, "checkout", "-q", "-b", "version-pr")
    commit_version(repo, "0.8.2")
    git(repo, "tag", "v0.8.2")

    result = check(repo, "v0.8.2")

    assert result.returncode != 0
    assert "not on origin/main" in result.stderr


def test_refuses_a_tag_that_does_not_exist(repo: Path) -> None:
    result = check(repo, "v0.8.2")

    assert result.returncode != 0
    assert "there is no tag v0.8.2" in result.stderr


def release(repo: Path, tag: str, answers: dict[str, list]) -> subprocess.CompletedProcess:
    commit_version(repo, tag.removeprefix("v"))
    merge_to_main(repo)
    git(repo, "tag", tag)
    answer(repo, answers)
    return check(repo, tag)


@pytest.mark.parametrize(
    "tag, title",
    [("v0.9.0", "0.9.0"), ("v0.9.0", "v0.9.0"), ("v0.9.0-1", "0.9.0"), ("v0.9.0-rc.1", "0.9.0"), ("v0.9.0-beta1", "0.9.0")],
)
def test_an_open_high_priority_issue_holds_a_final_release(repo: Path, tag: str, title: str) -> None:
    milestones = [{"number": 3, "title": "0.9.1"}, {"number": 7, "title": title}]
    issues = [{"number": 951, "title": "Explicit values"}, {"number": 952, "title": "A PR", "pull_request": {}}]

    result = release(repo, tag, {MILESTONES: milestones, LABEL: [{}], ISSUES: issues})

    assert result.returncode != 0
    assert "priority: high issue #951 is open in milestone 0.9.0: Explicit values" in result.stderr
    assert "#952" not in result.stderr
    assert check(repo, "--issues", tag).stderr == result.stderr


def test_a_final_release_passes_once_they_are_closed(repo: Path) -> None:
    answers = {MILESTONES: [{"number": 7, "title": "0.9.0"}], LABEL: [{}], ISSUES: []}

    result = release(repo, "v0.9.0", answers)

    assert result.returncode == 0, result.stderr
    assert check(repo, "--issues", "v0.9.0").returncode == 0


def test_a_version_without_a_milestone_passes_and_says_so(repo: Path) -> None:
    result = release(repo, "v0.8.3", {MILESTONES: [{"number": 7, "title": "0.9.0"}]})

    assert result.returncode == 0, result.stderr
    assert "::warning::there is no milestone 0.8.3" in result.stdout


def test_no_issue_holds_a_release_candidate(repo: Path) -> None:
    result = release(repo, "v0.9.0-rc1", {})

    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("missing", [MILESTONES, LABEL, ISSUES])
def test_a_final_release_is_refused_when_github_cannot_be_read(repo: Path, missing: str) -> None:
    answers = {MILESTONES: [{"number": 7, "title": "0.9.0"}], LABEL: [{}], ISSUES: []}
    del answers[missing]

    result = release(repo, "v0.9.0", answers)

    assert result.returncode != 0
    assert f"cannot read {missing} from GitHub: gh: Not Found (HTTP 404)" in result.stderr
