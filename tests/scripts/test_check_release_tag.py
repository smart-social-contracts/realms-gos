"""scripts/check_release_tag.py: release.yml's first step refuses a tag that is not
the version on main.

Each test builds a small repository whose origin/main is a local ref: no network.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_release_tag.py"


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


def commit_version(repo: Path, version: str, cli_version: str | None = None) -> None:
    """Commit `version` in every version file; `cli_version` in cli/pyproject.toml."""
    cli = repo / "cli"
    (cli / "realms").mkdir(parents=True, exist_ok=True)
    (repo / "version.txt").write_text(f"{version}\n")
    (cli / "pyproject.toml").write_text(f'version = "{cli_version or version}"\n')
    (cli / "realms" / "__init__.py").write_text(f'__version__ = "{version}"\n')
    git(repo, "add", ".")
    git(repo, "commit", "-m", f"version {version}")


def merge_to_main(repo: Path) -> None:
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")


def check(repo: Path, tag: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), tag], cwd=repo, capture_output=True, text=True
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "config", "user.email", "test@example.com")
    git(tmp_path, "config", "user.name", "Test")
    git(tmp_path, "config", "commit.gpgsign", "false")
    commit_version(tmp_path, "0.8.1")
    merge_to_main(tmp_path)
    return tmp_path


def test_passes_when_every_file_says_the_version_on_main(repo: Path) -> None:
    commit_version(repo, "0.8.2")
    merge_to_main(repo)
    git(repo, "tag", "v0.8.2")

    result = check(repo, "v0.8.2")

    assert result.returncode == 0, result.stderr


def test_names_the_file_that_disagrees(repo: Path) -> None:
    commit_version(repo, "0.8.2", cli_version="0.8.1")
    merge_to_main(repo)
    git(repo, "tag", "v0.8.2")

    result = check(repo, "v0.8.2")

    assert result.returncode != 0
    assert "cli/pyproject.toml says 0.8.1, the tag is v0.8.2" in result.stderr
    assert "version.txt" not in result.stderr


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
