"""scripts/release_gate.py: release.yml's gate. A final release is built only when every test of the commit passed;
a release candidate is built whatever they say, with the table in its draft.

Each test runs the script as release.yml does, with the results of the jobs the gate needs and this run's jobs as the
API lists them.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "release_gate.py"

TESTS = "ci=CI (PR)\ndevenv=devenv\nsubmodules=Submodule pins\ngaas=Realms GaaS E2E\n"
SKIP_ALLOWED = "Realms GaaS E2E / issue\n"
BLOCKING = "submodules\n"  # as release.yml names it
URL = "https://github.com/o/r/actions/runs/1/job/"


def green_needs() -> dict:
    return {key: {"result": "success", "outputs": {}} for key in ("tag", "ci", "devenv", "submodules", "gaas")}


def green_jobs() -> list:
    names = ["The tag is the version on main", "CI (PR) / lint", "CI (PR) / backend", "CI (PR) / realm-wasm",
             "CI (PR) / e2e / realms-local-e2e", "devenv / vm", "Submodule pins", "Realms GaaS E2E / realms-gaas-e2e",
             "Every test of the commit passed"]
    jobs = [{"name": n, "status": "completed", "conclusion": "success", "html_url": f"{URL}{i}"}
            for i, n in enumerate(names)]
    jobs[-1].update(status="in_progress", conclusion=None)  # the gate itself
    jobs.append({"name": "Realms GaaS E2E / issue", "status": "completed", "conclusion": "skipped",
                 "html_url": f"{URL}99"})
    return jobs


def gate(tmp_path, *, final="true", needs=None, jobs=None, tests=TESTS, skip_allowed=SKIP_ALLOWED,
         jobs_text=None, blocking=BLOCKING):
    """The script's (exit status, stdout, GITHUB_OUTPUT text)."""
    jobs_file = tmp_path / "jobs.jsonl"
    if jobs_text is not None:
        jobs_file.write_text(jobs_text)
    elif jobs is not False:
        jobs_file.write_text("".join(json.dumps(j) + "\n" for j in (green_jobs() if jobs is None else jobs)))
    output, summary = tmp_path / "output", tmp_path / "summary"
    output.unlink(missing_ok=True)
    summary.unlink(missing_ok=True)
    env = {**os.environ, "FINAL": final, "NEEDS": json.dumps(green_needs() if needs is None else needs),
           "TESTS": tests, "SKIP_ALLOWED": skip_allowed, "BLOCKING": blocking, "JOBS_FILE": str(jobs_file),
           "SHA": "0123456789abcdef",
           "GITHUB_OUTPUT": str(output), "GITHUB_STEP_SUMMARY": str(summary)}
    if needs == "unreadable":
        env["NEEDS"] = "not json"
    run = subprocess.run([sys.executable, str(SCRIPT)], env=env, capture_output=True, text=True, check=False)
    assert not run.stderr, run.stderr
    assert summary.read_text() in run.stdout
    return run.returncode, run.stdout, output.read_text()


def with_conclusion(name: str, conclusion: str | None, status: str = "completed") -> list:
    jobs = green_jobs()
    for job in jobs:
        if job["name"] == name:
            job.update(conclusion=conclusion, status=status)
    return jobs


def test_a_final_whose_tests_all_passed_is_built(tmp_path):
    status, out, output = gate(tmp_path)
    assert status == 0, out
    assert "passed=true" in output
    assert "Final release: every test passed." in out
    assert f"| CI (PR) | [e2e / realms-local-e2e]({URL}4) | ✅ success |" in out
    assert "| Realms GaaS E2E | [issue](" in out and "skipped (not run in a release)" in out


@pytest.mark.parametrize("result", ["failure", "cancelled", "skipped"])
def test_a_final_is_refused_when_a_test_job_did_not_succeed(tmp_path, result):
    needs = green_needs()
    needs["devenv"]["result"] = result
    status, out, output = gate(tmp_path, needs=needs)
    assert status == 1
    assert "passed=false" in output
    assert f"- devenv: {result}" in out
    assert f"::error::devenv: {result}" in out


@pytest.mark.parametrize("conclusion", ["failure", "cancelled", "skipped", "timed_out", None])
def test_a_final_is_refused_when_a_job_inside_a_test_did_not_succeed(tmp_path, conclusion):
    # The call of a workflow says success when a job of it was skipped: the job itself is read too.
    status, out, _ = gate(tmp_path, jobs=with_conclusion("CI (PR) / e2e / realms-local-e2e", conclusion))
    assert status == 1
    assert f"- CI (PR) / e2e / realms-local-e2e: {conclusion or 'completed'}" in out


def test_a_skip_is_allowed_only_for_the_job_named(tmp_path):
    status, out, _ = gate(tmp_path, skip_allowed="")
    assert status == 1
    assert "- Realms GaaS E2E / issue: skipped" in out
    # Allowed to be skipped, not to fail.
    status, out, _ = gate(tmp_path, jobs=with_conclusion("Realms GaaS E2E / issue", "failure"))
    assert status == 1
    assert "- Realms GaaS E2E / issue: failure" in out


def test_a_test_that_is_a_single_job_is_reported_once(tmp_path):
    needs = green_needs()
    needs["submodules"]["result"] = "failure"
    status, out, _ = gate(tmp_path, needs=needs, jobs=with_conclusion("Submodule pins", "failure"))
    assert status == 1
    assert out.count("- Submodule pins: failure") == 1
    assert "1 problem(s)" in out


def test_a_test_with_no_job_in_the_run_is_refused(tmp_path):
    jobs = [j for j in green_jobs() if not j["name"].startswith("devenv")]
    status, out, _ = gate(tmp_path, jobs=jobs)
    assert status == 1
    assert "- devenv: no job of it in this run" in out


def test_a_test_whose_name_only_starts_alike_is_not_counted(tmp_path):
    # "devenv-extra / vm" is not a job of devenv.
    jobs = [j for j in green_jobs() if not j["name"].startswith("devenv")]
    jobs.append({"name": "devenv-extra / vm", "status": "completed", "conclusion": "success", "html_url": URL})
    status, out, _ = gate(tmp_path, jobs=jobs)
    assert status == 1
    assert "- devenv: no job of it in this run" in out


@pytest.mark.parametrize("jobs_text", [None, "", "not json\n", '"a string"\n', '{"no": "name"}\n'])
def test_a_final_is_refused_when_the_jobs_cannot_be_read(tmp_path, jobs_text):
    status, out, _ = gate(tmp_path, jobs=False if jobs_text is None else None, jobs_text=jobs_text)
    assert status == 1
    assert "- the gate cannot read this run's jobs" in out


def test_a_final_is_refused_when_the_results_cannot_be_read(tmp_path):
    status, out, _ = gate(tmp_path, needs="unreadable")
    assert status == 1
    assert "cannot read the results of the jobs it needs" in out


def test_a_test_the_gate_does_not_need_or_does_not_check_is_refused(tmp_path):
    needs = green_needs()
    del needs["submodules"]
    status, out, _ = gate(tmp_path, needs=needs)
    assert status == 1
    assert "Submodule pins: the gate does not need `submodules`" in out
    needs = {**green_needs(), "pypi": {"result": "failure", "outputs": {}}}
    status, out, _ = gate(tmp_path, needs=needs)
    assert status == 1
    assert "the gate needs `pypi` but does not check it" in out
    status, out, _ = gate(tmp_path, tests="")
    assert status == 1
    assert "the gate names no test" in out


@pytest.mark.parametrize("final", ["", "yes", "False"])
def test_anything_but_false_is_judged_as_a_final(tmp_path, final):
    needs = green_needs()
    needs["ci"]["result"] = "failure"
    status, out, _ = gate(tmp_path, final=final, needs=needs)
    assert status == 1
    assert "neither true nor false: judged as a final release" in out


def test_a_release_candidate_is_built_whatever_the_tests_say_and_its_table_says_how_they_did(tmp_path):
    needs = green_needs()
    needs["ci"]["result"] = "failure"
    needs["gaas"]["result"] = "cancelled"
    jobs = with_conclusion("CI (PR) / backend", "failure")
    status, out, output = gate(tmp_path, final="false", needs=needs, jobs=jobs)
    assert status == 0, out
    assert "passed=false" in output
    assert "Release candidate: 3 problem(s). The tests do not hold a release candidate back." in out
    assert f"| CI (PR) | [backend]({URL}2) | ❌ failure |" in out
    assert "::warning::CI (PR) / backend: failure" in out and "::error::" not in out
    # The whole table, between its delimiters, is the output the draft's text is made from.
    delimiter = output.split("table<<", 1)[1].split("\n", 1)[0]
    table = output.split(f"table<<{delimiter}\n", 1)[1].split(f"{delimiter}\n", 1)[0]
    assert table.startswith("## The tests of `0123456789ab`")
    assert "- Realms GaaS E2E: cancelled" in table


def test_a_green_release_candidate(tmp_path):
    status, out, output = gate(tmp_path, final="false")
    assert status == 0
    assert "passed=true" in output and "Release candidate: every test passed." in out


def test_a_release_candidate_with_a_pin_off_its_default_branch_is_not_built(tmp_path):
    needs = green_needs()
    needs["submodules"]["result"] = "failure"
    status, out, output = gate(tmp_path, final="false", needs=needs, jobs=with_conclusion("Submodule pins", "failure"))
    assert status == 1, out
    assert "passed=false" in output
    assert "hold every release back, so nothing is built and no draft is made" in out
    assert "::error::Submodule pins: failure" in out


def test_a_release_candidate_whose_pin_check_cannot_be_read_is_not_built(tmp_path):
    status, out, _ = gate(tmp_path, final="false", jobs_text="not json")
    assert status == 1 and "::error::the gate cannot read this run's jobs" in out
    status, out, _ = gate(tmp_path, final="false", needs="unreadable")
    assert status == 1


def test_a_blocking_test_the_gate_does_not_check_holds_every_release_back(tmp_path):
    status, out, _ = gate(tmp_path, final="false", blocking="submodules\nlicences\n")
    assert status == 1 and "the gate names no test `licences`, which holds every release back" in out


def test_other_tests_still_do_not_hold_a_release_candidate_back(tmp_path):
    needs = green_needs()
    needs["devenv"]["result"] = "failure"
    status, out, _ = gate(tmp_path, final="false", needs=needs, jobs=with_conclusion("devenv / vm", "failure"))
    assert status == 0 and "::error::" not in out


def test_release_yml_names_the_submodule_pins_as_holding_every_release_back():
    workflow = (SCRIPT.parents[1] / ".github" / "workflows" / "release.yml").read_text()
    gate_step = workflow.split("run: python3 scripts/release_gate.py", 1)[0].rsplit("- name:", 1)[1]
    assert "BLOCKING: |\n            submodules\n" in gate_step
