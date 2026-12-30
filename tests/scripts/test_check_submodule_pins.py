"""scripts/check_submodule_pins.py reads the pins only from our three repositories: a .gitmodules that points a
submodule at another URL, adds one or leaves one out fails the check before anything is fetched."""

import importlib.util
import pathlib
import subprocess
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parents[2]
SCRIPTS = REPO / "scripts"


@pytest.fixture
def pins():
    sys.path.insert(0, str(SCRIPTS))
    try:
        spec = importlib.util.spec_from_file_location("check_submodule_pins_under_test", SCRIPTS / "check_submodule_pins.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(SCRIPTS))
    return module


def test_the_expected_repositories_are_those_of_this_checkout(pins):
    found = [(p, u, b) for p, u, b in _gitmodules(REPO)]
    assert pins.unexpected(found) == []


@pytest.mark.parametrize("change,message", [
    (("ggg", "https://github.com/someone-else/ggg.git"), ".gitmodules names https://github.com/someone-else/ggg.git"),
    (("evil", "https://github.com/smart-social-contracts/evil.git"), "is not one of the submodules a release packs"),
], ids=["a fork's URL", "a submodule added"])
def test_another_url_or_submodule_is_refused(pins, change, message):
    found = [(p, u, "main") for p, u in pins.EXPECTED.items() if p != change[0]] + [(change[0], change[1], "main")]
    assert any(message in line for line in pins.unexpected(found))


def test_a_submodule_left_out_is_refused(pins):
    found = [(p, u, "main") for p, u in pins.EXPECTED.items() if p != "codices"]
    assert pins.unexpected(found) == ["- **`codices` is missing from .gitmodules**"]


def test_a_superproject_pointing_ggg_at_a_fork_fails_without_fetching(tmp_path):
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "init.defaultBranch=main"]
    subprocess.run([*git, "init", "-q", str(tmp_path)], check=True)
    for path, url in (("ggg", "https://github.com/someone-else/ggg.git"),):
        subprocess.run(["git", "config", "--file", ".gitmodules", f"submodule.{path}.path", path], cwd=tmp_path, check=True)
        subprocess.run(["git", "config", "--file", ".gitmodules", f"submodule.{path}.url", url], cwd=tmp_path, check=True)
        subprocess.run(["git", "update-index", "--add", "--cacheinfo", f"160000,{'1' * 40},{path}"], cwd=tmp_path,
                       check=True)
    subprocess.run(["git", "add", ".gitmodules"], cwd=tmp_path, check=True)
    subprocess.run([*git, "commit", "-q", "-m", "fork"], cwd=tmp_path, check=True)
    proc = subprocess.run([sys.executable, str(SCRIPTS / "check_submodule_pins.py")], cwd=tmp_path, capture_output=True,
                          text=True, timeout=60, env={"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1",
                                                      "GIT_TERMINAL_PROMPT": "0"})
    assert proc.returncode == 1
    assert "names https://github.com/someone-else/ggg.git" in proc.stdout
    assert "on main of" not in proc.stdout  # nothing was read from the fork


def _gitmodules(root):
    out = subprocess.run(["git", "config", "--file", ".gitmodules", "--get-regexp", r"^submodule\..*\.(path|url)$"],
                         cwd=root, capture_output=True, text=True, check=True).stdout
    values = {}
    for line in out.splitlines():
        key, value = line.split(" ", 1)
        name, field = key[len("submodule."):].rsplit(".", 1)
        values.setdefault(name, {})[field] = value
    return [(v["path"], v["url"], "main") for v in values.values()]
