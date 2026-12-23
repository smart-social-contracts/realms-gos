"""scripts/check_submodule_pins.py, release.yml's submodule check, on repositories built here."""

import subprocess
import sys
from pathlib import Path

from test_pin_lag import DAY, commit, git, realms, upstream

SCRIPT = Path(__file__).parent.parent.parent / "scripts" / "check_submodule_pins.py"


def check(repo):
    """check_submodule_pins.py run in ``repo``: (exit status, output)."""
    run = subprocess.run([sys.executable, str(SCRIPT)], cwd=repo, capture_output=True, text=True, check=False)
    assert not run.stderr, run.stderr
    return run.returncode, run.stdout


def test_a_pin_far_behind_the_default_branch_passes(tmp_path):
    # Behind does not matter to a release: 40 commits and a month, which pin_lag.py reports, is still on main.
    sub, shas = upstream(tmp_path, "sub", *[(40 - i) * DAY for i in range(40)])
    status, out = check(realms(tmp_path, ("sub", sub, shas[0])))
    assert status == 0, out
    assert f"`sub` (pinned at `{shas[0][:8]}`): on main of {sub}" in out


def test_a_pin_on_a_branch_never_merged_fails(tmp_path):
    sub, _ = upstream(tmp_path, "sub", 3 * DAY)
    git(sub, "checkout", "--quiet", "-b", "feature")
    unmerged = commit(sub, DAY)
    git(sub, "checkout", "--quiet", "main")
    status, out = check(realms(tmp_path, ("sub", sub, unmerged)))
    assert status == 1
    assert f"`sub` (pinned at `{unmerged[:8]}`) is not on main of {sub}**" in out


def test_the_default_branch_is_the_repositorys_not_gitmodules(tmp_path):
    # .gitmodules says main; the repository's HEAD names trunk, and the pin is on trunk only.
    sub, _ = upstream(tmp_path, "sub", 3 * DAY)
    git(sub, "checkout", "--quiet", "-b", "trunk")
    pin = commit(sub, DAY)
    assert check(realms(tmp_path, ("sub", sub, pin, "main")))[0] == 0
    # The same pin, once HEAD names main again, is not on the default branch.
    git(sub, "checkout", "--quiet", "main")
    status, out = check(tmp_path / "realms")
    assert status == 1 and "is not on main" in out


def test_a_repository_it_cannot_read_fails(tmp_path):
    sub, shas = upstream(tmp_path, "sub", DAY)
    status, out = check(realms(tmp_path, ("sub", tmp_path / "gone", shas[0])))
    assert status == 1
    assert "cannot read the default branch of" in out


def test_one_pin_off_the_branch_fails_the_others_are_listed(tmp_path):
    good, good_shas = upstream(tmp_path, "good", DAY)
    bad, _ = upstream(tmp_path, "bad", 2 * DAY)
    git(bad, "checkout", "--quiet", "-b", "wip")
    stray = commit(bad, DAY)
    git(bad, "checkout", "--quiet", "main")
    status, out = check(realms(tmp_path, ("good", good, good_shas[0]), ("bad", bad, stray)))
    assert status == 1
    assert "`good`" in out and "on main of" in out and "`bad`" in out and "is not on main" in out
