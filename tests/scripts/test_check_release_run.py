"""scripts/check_release_run.py: release-verify.yml sends a release to PyPI only when release.yml made its draft past
the gate. A final release needs that whole run green; a release candidate its gate and its draft.

`gh` is a stand-in here that answers each API path from a table, as the API would after --jq: text without quotes.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_release_run.py"
REPO = "o/r"
SHA = "1a6ad1e1eab9d86f62b328e57eff20168f80e9ea"

FAKE_GH = """#!{python}
import json, os, sys
answers = json.load(open(os.environ["FAKE_GH_ANSWERS"]))
path = sys.argv[3]
if path not in answers:
    sys.exit("gh: HTTP 404: Not Found (" + path + ")")
for value in answers[path]:
    print(value if isinstance(value, str) else json.dumps(value))
"""


def run_of(run_id: int, tag: str, conclusion: str = "success") -> dict:
    return {"id": run_id, "head_branch": tag, "event": "push", "status": "completed", "conclusion": conclusion,
            "html_url": f"https://github.com/{REPO}/actions/runs/{run_id}"}


def jobs_of(gate: str | None = "success", release: str = "success", create: str | None = "success",
            install: str | None = "success") -> list:
    jobs = [{"name": "The tag is the version on main", "conclusion": "success", "steps": []},
            {"name": "Tests / PR / lint", "conclusion": "success", "steps": []}]
    if gate is not None:
        jobs.append({"name": "Every test of the commit passed", "status": "completed", "conclusion": gate,
                     "steps": []})
    if install is not None:
        jobs.append({"name": "Install the built files", "conclusion": install, "steps": []})
    steps = [{"name": "Checkout code", "conclusion": "success"}]
    if create is not None:
        steps.append({"name": "Create GitHub Release", "conclusion": create})
    jobs.append({"name": "release", "status": "completed", "conclusion": release, "steps": steps})
    return jobs


def check(tmp_path, tag: str, runs: list | None, jobs: dict) -> tuple:
    """(exit status, output) of the script, with `runs` of release.yml on SHA and `jobs` by run."""
    answers = {f"repos/{REPO}/commits/{tag}": [{"sha": SHA}]}
    if runs is not None:
        answers[f"repos/{REPO}/actions/workflows/release.yml/runs?head_sha={SHA}&per_page=100"] = runs
    for run_id, run_jobs in jobs.items():
        answers[f"repos/{REPO}/actions/runs/{run_id}/jobs?filter=latest&per_page=100"] = run_jobs
    (tmp_path / "answers.json").write_text(json.dumps(answers))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    fake = bin_dir / "gh"
    fake.write_text(FAKE_GH.format(python=sys.executable))
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "GITHUB_REPOSITORY": REPO,
           "FAKE_GH_ANSWERS": str(tmp_path / "answers.json")}
    run = subprocess.run([sys.executable, str(SCRIPT), tag], env=env, capture_output=True, text=True, check=False)
    assert not run.stderr, run.stderr
    return run.returncode, run.stdout


def test_a_final_made_by_a_green_run_goes_on(tmp_path):
    status, out = check(tmp_path, "v0.8.3", [run_of(7, "v0.8.3")], {7: jobs_of()})
    assert status == 0, out
    assert "runs/7 made the draft of v0.8.3 (1a6ad1e1eab9) past its gate" in out


def test_a_final_whose_run_failed_a_test_is_refused(tmp_path):
    # The gate refuses a final with a failed test, so its draft never exists; a run that is red anyway is refused.
    status, out = check(tmp_path, "v0.8.3", [run_of(7, "v0.8.3", "failure")], {7: jobs_of()})
    assert status == 1
    assert "the run: failure, and a final release needs every test" in out
    assert "::error::No run of release.yml made the draft of v0.8.3" in out


@pytest.mark.parametrize("gate", ["failure", "cancelled", "skipped", None])
def test_a_run_whose_gate_did_not_succeed_is_refused(tmp_path, gate):
    for tag in ("v0.8.3", "v0.8.3-rc1"):
        status, out = check(tmp_path, tag, [run_of(7, tag)], {7: jobs_of(gate=gate)})
        assert status == 1, (tag, out)
        assert ("a run from before the gate" if gate is None else f"the gate: {gate}") in out


@pytest.mark.parametrize("create", ["skipped", None])
def test_a_run_that_made_no_draft_is_refused(tmp_path, create):
    # A dry run on the tag is green but makes no draft: the draft came from somewhere else.
    status, out = check(tmp_path, "v0.8.3", [run_of(7, "v0.8.3")], {7: jobs_of(create=create)})
    assert status == 1
    assert "'Create GitHub Release': " + (create or "not run") in out


def test_a_release_made_by_hand_has_no_run_and_is_refused(tmp_path):
    status, out = check(tmp_path, "v0.8.3", [], {})
    assert status == 1
    assert "::error::No run of release.yml made the draft of v0.8.3" in out


def test_a_run_of_the_same_commit_for_another_ref_does_not_count(tmp_path):
    status, out = check(tmp_path, "v0.8.3", [run_of(7, "main")], {7: jobs_of()})
    assert status == 1
    assert "on main, not v0.8.3" in out


def test_a_release_candidate_with_failed_tests_goes_on_when_its_gate_and_draft_succeeded(tmp_path):
    status, out = check(tmp_path, "v0.8.3-rc1", [run_of(7, "v0.8.3-rc1", "failure")], {7: jobs_of()})
    assert status == 0, out


@pytest.mark.parametrize("install", ["failure", "skipped", None])
def test_only_a_final_needs_its_files_installed_in_the_run_that_made_the_draft(tmp_path, install):
    status, out = check(tmp_path, "v0.8.3", [run_of(7, "v0.8.3")], {7: jobs_of(install=install)})
    assert status == 1 and "'Install the built files': " + (install or "not in the run") in out
    status, out = check(tmp_path, "v0.8.3-rc1", [run_of(7, "v0.8.3-rc1", "failure")], {7: jobs_of(install=install)})
    assert status == 0, out


def test_any_run_that_made_the_draft_counts(tmp_path):
    # The tag's own run failed a test; a later run on the tag (by hand, after the fix of a flaky job) made the draft.
    runs = [run_of(8, "v0.8.3"), run_of(7, "v0.8.3", "failure")]
    status, out = check(tmp_path, "v0.8.3", runs[::-1], {7: jobs_of(release="skipped", create=None), 8: jobs_of()})
    assert status == 0, out
    assert "runs/8 made the draft" in out


def test_what_it_cannot_read_fails(tmp_path):
    status, out = check(tmp_path, "v0.8.3", None, {})
    assert status == 1
    assert "Cannot read the runs of release.yml for v0.8.3" in out
    status, out = check(tmp_path, "v0.8.3", [run_of(7, "v0.8.3")], {})
    assert status == 1
    assert "cannot read its jobs" in out
