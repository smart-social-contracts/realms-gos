#!/usr/bin/env python3
"""release.yml's gate: whether every test of the commit passed, and the table that says how each one did.

A final release (a tag without -rc) is built only when every test passed: this script exits 1 otherwise, and the
release job, which needs it, does not run. A release candidate runs the same tests and is built whatever they say,
except the BLOCKING ones (the submodule pins): the script exits 0 and the table goes into the draft's text, or exits 1
when a blocking test did not pass.

A test passed when its job in release.yml succeeded and so did every job of it in this run. Both are read, because
GitHub counts a call of a reusable workflow a success when its jobs succeeded or were skipped: a job whose `if:` is
false in a release (as realm-wasm and e2e of ci-pr.yml were on every push) would otherwise pass unseen. Failed,
cancelled, skipped, unfinished and missing all count as not passed, and so does anything this script cannot read.

From the environment:
    FINAL         "true" for a final release, "false" for a release candidate (anything else counts as final)
    NEEDS         ${{ toJSON(needs) }} of the gate job: the tests, and `tag`
    TESTS         one "<job id>=<job name>" line per test: the job's id in release.yml, and the name its jobs carry
                  in this run (the name of the job, or "<name> / ..." for the jobs of a reusable workflow it calls)
    SKIP_ALLOWED  jobs that may be skipped, by full name, one per line (a test's job that does not run in a release)
    BLOCKING      ids of the tests that hold back every release, candidates included, one per line (the submodule
                  pins): a candidate is not built either when one of them did not pass, or cannot be read
    JOBS_FILE     this run's jobs as the API lists them, one JSON object per line: name, status, conclusion, html_url
    SHA           the commit tested
Writes the table to stdout and to GITHUB_STEP_SUMMARY, and `passed` (true/false) and `table` to GITHUB_OUTPUT.
"""

import json
import os
import secrets
import sys

# The one job the gate needs that is not a test.
NOT_A_TEST = "tag"

MARK = {"success": "✅", "failure": "❌", "cancelled": "⛔", "skipped": "⏭️"}


def lines(text: str) -> list:
    return [line.strip() for line in (text or "").splitlines() if line.strip()]


def read_jobs(path: str) -> list | None:
    """This run's jobs, or None when they cannot be read."""
    try:
        with open(path, encoding="utf-8") as f:
            jobs = [json.loads(line) for line in f if line.strip()]
    except (OSError, ValueError, TypeError):
        return None
    if not jobs or not all(isinstance(job, dict) and isinstance(job.get("name"), str) for job in jobs):
        return None
    return jobs


def judge(needs: dict | None, tests: list, skip_allowed: set, jobs: list | None) -> tuple:
    """(rows of the table, problems): each row is (test, job, result, link)."""
    rows, problems = [], []
    if needs is None:
        return rows, ["the gate cannot read the results of the jobs it needs"]
    if not tests:
        problems.append("the gate names no test")
    named = {test_id for test_id, _ in tests}
    for unchecked in sorted(set(needs) - named - {NOT_A_TEST}):
        problems.append(f"the gate needs `{unchecked}` but does not check it: add it to TESTS")
    if jobs is None:
        problems.append("the gate cannot read this run's jobs")
    for test_id, name in tests:
        result = (needs.get(test_id) or {}).get("result") or "not run"
        if test_id not in needs:
            problems.append(f"{name}: the gate does not need `{test_id}`, so its result is unknown")
        elif result != "success":
            problems.append(f"{name}: {result}")
        if jobs is None:
            rows.append((name, "", result, ""))
            continue
        own = [job for job in jobs if job["name"] == name or job["name"].startswith(name + " / ")]
        if not own:
            problems.append(f"{name}: no job of it in this run")
            rows.append((name, "", "no job in this run", ""))
        for job in own:
            conclusion = job.get("conclusion") or job.get("status") or "unknown"
            inner = job["name"][len(name) + 3:] if job["name"] != name else name
            allowed = conclusion == "skipped" and job["name"] in skip_allowed
            if conclusion != "success" and not allowed:
                problems.append(f"{job['name']}: {conclusion}")
            rows.append((name, inner, conclusion + (" (not run in a release)" if allowed else ""),
                         job.get("html_url") or ""))
    return rows, problems


def blocking_problems(problems: list, tests: list, blocking: set, needs: dict | None, jobs: list | None) -> list:
    """The problems that hold back a release candidate too: those of a blocking test, and any doubt about one (its
    result or this run's jobs that cannot be read)."""
    names = [name for test_id, name in tests if test_id in blocking]
    missing = sorted(blocking - {test_id for test_id, _ in tests})
    found = [f"the gate names no test `{test_id}`, which holds every release back" for test_id in missing]
    if needs is None or jobs is None:
        return found + [p for p in problems if p.startswith("the gate cannot read")]
    return found + [p for p in problems if any(p.startswith(name + ":") or p.startswith(name + " / ") for name in names)]


def table(rows: list, problems: list, final: bool, sha: str, blocked: list | None = None) -> str:
    out = [f"## The tests of `{sha[:12]}`", ""]
    if final and problems:
        out.append(f"**Final release: {len(problems)} problem(s), so nothing is built and no draft is made.** "
                   "Re-run the failed jobs to try again.")
    elif final:
        out.append("Final release: every test passed.")
    elif blocked:
        out.append(f"**Release candidate: {len(blocked)} problem(s) that hold every release back, so nothing is built "
                   "and no draft is made.**")
    elif problems:
        out.append(f"Release candidate: {len(problems)} problem(s). The tests do not hold a release candidate back.")
    else:
        out.append("Release candidate: every test passed.")
    out += ["", "| Test | Job | Result |", "|---|---|---|"]
    for test, job, result, link in rows:
        shown = f"[{job}]({link})" if job and link else (job or "–")
        out.append(f"| {test} | {shown} | {MARK.get(result.split(' ')[0], '❌')} {result} |")
    if problems:
        out += ["", "Not passed:"] + [f"- {problem}" for problem in problems]
    return "\n".join(out) + "\n"


def main() -> int:
    kind = os.environ.get("FINAL", "")
    final = kind != "false"
    try:
        needs = json.loads(os.environ.get("NEEDS") or "")
        needs = needs if isinstance(needs, dict) else None
    except ValueError:
        needs = None
    tests = []
    for line in lines(os.environ.get("TESTS", "")):
        test_id, sep, name = line.partition("=")
        if sep and test_id.strip() and name.strip():
            tests.append((test_id.strip(), name.strip()))
    jobs = read_jobs(os.environ.get("JOBS_FILE", ""))
    rows, problems = judge(needs, tests, set(lines(os.environ.get("SKIP_ALLOWED", ""))), jobs)
    if kind not in ("true", "false"):
        problems.insert(0, f"FINAL is {kind!r}, neither true nor false: judged as a final release")
    # A test that is a single job (the submodule check) is both a result and a job: say it once.
    problems = list(dict.fromkeys(problems))
    blocked = blocking_problems(problems, tests, set(lines(os.environ.get("BLOCKING", ""))), needs, jobs)
    problems += [p for p in blocked if p not in problems]
    text = table(rows, problems, final, os.environ.get("SHA", "") or "unknown", blocked)
    print(text)
    for problem in problems:
        print(f"::{'error' if final or problem in blocked else 'warning'}::{problem}")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text)
    if os.environ.get("GITHUB_OUTPUT"):
        delimiter = f"TABLE_{secrets.token_hex(8)}"
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"passed={'false' if problems else 'true'}\n")
            f.write(f"table<<{delimiter}\n{text}{delimiter}\n")
    return 1 if (final and problems) or blocked else 0


if __name__ == "__main__":
    sys.exit(main())
