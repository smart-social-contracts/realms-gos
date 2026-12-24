"""scripts/up.sh and the marketplace reviewer: another key than --identity reviews what it publishes.

The script runs here with the tools it calls replaced by stubs that record their calls, in a sandbox of its own (the
sheets copied, the sibling checkouts empty), so nothing is built, deployed or signed. Its reviewer checks come before
the build: a run that stops on one has called nothing. The marketplace itself compares principals and refuses a review
by a listing's own developer; up.sh compares names and the sheet's text."""

import json
import pathlib
import shutil
import subprocess

import pytest

REPO = pathlib.Path(__file__).resolve().parents[2]
UP = REPO / "scripts" / "up.sh"
REVIEWER = "rrkah-fqaaa-aaaaa-aaaaq-cai"  # any well-formed principal


def sandbox(tmp_path, reviewer=REVIEWER, node=False):
    """A REALMS_DIR with the two sheets (production's principals.reviewer set to ``reviewer``, or left out when None),
    empty Casals and file-registry checkouts, and a bin of stub tools. ``node`` adds a stub node, else the preflight
    stops at it, right after the reviewer checks."""
    realms = tmp_path / "realms"
    realms.mkdir()
    for name in ("casals.json", "casals.local.json"):
        shutil.copy(REPO / name, realms / name)
    sheet = json.loads((realms / "casals.json").read_text())
    principals = sheet["environments"]["production"].setdefault("principals", {})
    if reviewer is None:
        principals.pop("reviewer", None)
    else:
        principals["reviewer"] = reviewer
    (realms / "casals.json").write_text(json.dumps(sheet))
    (tmp_path / "Casals" / "casals_cli").mkdir(parents=True)
    (tmp_path / "Casals" / "casals_cli" / "main.py").write_text("")
    (tmp_path / "file-registry").mkdir()
    (tmp_path / "file-registry" / "Makefile").write_text("")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls = tmp_path / "calls.log"
    for tool in ("icp",) + (("node",) if node else ()):
        stub = bin_dir / tool
        stub.write_text(f'#!/bin/sh\necho "{tool} $*" >> "{calls}"\nexit 0\n')
        stub.chmod(0o755)
    for tool in ("bash", "python3", "sed", "mkdir", "dirname", "cat", "printf"):
        found = shutil.which(tool)
        if found:
            (bin_dir / tool).symlink_to(found)
    return realms, bin_dir, calls


def up(tmp_path, *args, env=None, **kw):
    realms, bin_dir, calls = sandbox(tmp_path, **kw)
    run_env = {"PATH": str(bin_dir), "HOME": str(tmp_path / "home"), "REALMS_DIR": str(realms),
               "CASALS_DIR": str(tmp_path / "Casals"), "FILE_REGISTRY_DIR": str(tmp_path / "file-registry"),
               "CASALS_HOME": str(tmp_path / "casals-home"), **(env or {})}
    proc = subprocess.run(["bash", str(UP), *args], capture_output=True, text=True, env=run_env, timeout=60)
    called = calls.read_text().splitlines() if calls.exists() else []
    return proc, called


PRODUCTION = ("-e", "production", "--identity", "operator-key")


def test_production_needs_a_reviewer_and_stops_before_anything_runs(tmp_path):
    proc, called = up(tmp_path, *PRODUCTION)
    assert proc.returncode == 1
    assert "--reviewer-identity (or REVIEWER_IDENTITY) is required for -e production" in proc.stderr
    assert "Nothing was built or published" in proc.stderr
    assert called == []


def test_the_local_replicas_reviewer_is_refused_outside_local(tmp_path):
    proc, called = up(tmp_path, *PRODUCTION, "--reviewer-identity", "local-reviewer")
    assert proc.returncode == 1 and "never on -e production" in proc.stderr
    assert called == []


def test_the_reviewer_is_another_key_than_the_publisher(tmp_path):
    proc, called = up(tmp_path, *PRODUCTION, "--reviewer-identity", "operator-key")
    assert proc.returncode == 1 and "nobody reviews a listing of their own" in proc.stderr
    assert called == []


@pytest.mark.parametrize("reviewer", [None, "<the reviewer's principal>", "REPLACE-ME"])
def test_a_sheet_without_the_reviewers_principal_is_refused(tmp_path, reviewer):
    proc, called = up(tmp_path, *PRODUCTION, "--reviewer-identity", "reviewer-key", reviewer=reviewer)
    assert proc.returncode == 1 and "principals.reviewer of production" in proc.stderr
    assert "is not a principal" in proc.stderr and "fill in the reviewer's" in proc.stderr
    assert called == []


def test_the_variable_names_the_reviewer_too(tmp_path):
    proc, called = up(tmp_path, *PRODUCTION, env={"REVIEWER_IDENTITY": "operator-key"})
    assert proc.returncode == 1 and "nobody reviews a listing of their own" in proc.stderr


def test_a_packages_lock_that_is_not_there_is_refused(tmp_path):
    proc, called = up(tmp_path, *PRODUCTION, "--reviewer-identity", "reviewer-key", "--packages-lock",
                      str(tmp_path / "missing.json"))
    assert proc.returncode == 1 and "--packages-lock" in proc.stderr and "no such file" in proc.stderr


def test_a_production_run_with_its_reviewer_goes_on_to_the_preflight(tmp_path):
    proc, called = up(tmp_path, *PRODUCTION, "--reviewer-identity", "reviewer-key")
    assert proc.returncode == 1 and "missing tool: node" in proc.stderr  # the first tool the stubs leave out
    assert "reviewer" not in proc.stderr


def test_a_local_run_needs_no_reviewer(tmp_path):
    """Without one its listings end published, waiting for a review: the script says so at the end."""
    proc, called = up(tmp_path, "-e", "local")
    assert proc.returncode == 1 and "missing tool: node" in proc.stderr
    assert "reviewer" not in proc.stderr
    text = UP.read_text()
    assert 'note "marketplace: listings published, waiting for a review (no --reviewer-identity)"' in text


def test_the_reviewer_and_the_list_reach_the_marketplace_publish(tmp_path):
    text = UP.read_text()
    assert '[ -n "$REVIEWER_IDENTITY" ] && review_args+=(--reviewer-identity "$REVIEWER_IDENTITY")' in text
    assert '[ -n "$PACKAGES_LOCK" ] && review_args+=(--packages-lock "$PACKAGES_LOCK")' in text
    assert '${review_args[@]+"${review_args[@]}"}' in text
