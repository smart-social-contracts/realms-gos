"""scripts/check_package_tag.py: publish-extension-packages.yml refuses a package tag
that is not that package's version on main, before it builds a stable version.

Each test builds a small repository whose origin/main is a local ref: no network.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_package_tag.py"


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


def commit_package(
    repo: Path, package: str, version: str, name: str | None = None
) -> None:
    """Commit packages/<package>/package.json, named @realmsgos/<package> unless `name`."""
    manifest = repo / "packages" / package / "package.json"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(
        json.dumps({"name": name or f"@realmsgos/{package}", "version": version})
    )
    git(repo, "add", ".")
    git(repo, "commit", "-m", f"{package} {version}")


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
    commit_package(tmp_path, "extension-bridge", "0.2.0")
    merge_to_main(tmp_path)
    return tmp_path


def test_passes_when_the_package_says_the_version_on_main(repo: Path) -> None:
    commit_package(repo, "extension-bridge", "0.3.0")
    merge_to_main(repo)
    git(repo, "tag", "extension-bridge-v0.3.0")

    result = check(repo, "extension-bridge-v0.3.0")

    assert result.returncode == 0, result.stderr


def test_reads_the_tagged_commit_not_the_latest(repo: Path) -> None:
    commit_package(repo, "extension-bridge", "0.3.0")
    git(repo, "tag", "extension-bridge-v0.3.0")
    commit_package(repo, "extension-bridge", "0.3.1")
    merge_to_main(repo)

    result = check(repo, "extension-bridge-v0.3.0")

    assert result.returncode == 0, result.stderr


def test_refuses_a_version_the_package_does_not_say(repo: Path) -> None:
    git(repo, "tag", "extension-bridge-v0.3.0")

    result = check(repo, "extension-bridge-v0.3.0")

    assert result.returncode != 0
    assert (
        "packages/extension-bridge/package.json says 0.2.0, "
        "the tag is extension-bridge-v0.3.0"
    ) in result.stderr


def test_reads_the_package_the_tag_names(repo: Path) -> None:
    commit_package(repo, "extension-ui", "0.3.0")
    merge_to_main(repo)
    git(repo, "tag", "extension-bridge-v0.3.0")

    result = check(repo, "extension-bridge-v0.3.0")

    assert result.returncode != 0
    assert "extension-bridge/package.json says 0.2.0" in result.stderr


def test_refuses_a_package_outside_the_scope(repo: Path) -> None:
    commit_package(repo, "extension-bridge", "0.3.0", name="extension-bridge")
    merge_to_main(repo)
    git(repo, "tag", "extension-bridge-v0.3.0")

    result = check(repo, "extension-bridge-v0.3.0")

    assert result.returncode != 0
    assert "names extension-bridge, not @realmsgos/extension-bridge" in result.stderr


def test_refuses_a_package_that_does_not_exist(repo: Path) -> None:
    git(repo, "tag", "extension-widgets-v0.2.0")

    result = check(repo, "extension-widgets-v0.2.0")

    assert result.returncode != 0
    assert "there is no packages/extension-widgets/package.json" in result.stderr


@pytest.mark.parametrize(
    "tag",
    [
        "v0.3.0",  # a realms-gos release tag, not a package's
        "extension-bridge-0.3.0",
        "extension-bridge-v0.3.0-next.1",  # pre-releases go to @next, not @latest
    ],
)
def test_the_tag_is_the_package_then_v_then_a_stable_version(
    repo: Path, tag: str
) -> None:
    git(repo, "tag", tag)

    result = check(repo, tag)

    assert result.returncode != 0
    assert f"{tag} is not <package>-vX.Y.Z" in result.stderr


def test_refuses_a_commit_off_main(repo: Path) -> None:
    git(repo, "checkout", "-q", "-b", "version-pr")
    commit_package(repo, "extension-bridge", "0.3.0")
    git(repo, "tag", "extension-bridge-v0.3.0")

    result = check(repo, "extension-bridge-v0.3.0")

    assert result.returncode != 0
    assert "not on origin/main" in result.stderr


def test_refuses_a_tag_that_does_not_exist(repo: Path) -> None:
    result = check(repo, "extension-bridge-v0.3.0")

    assert result.returncode != 0
    assert "there is no tag extension-bridge-v0.3.0" in result.stderr
