#!/usr/bin/env python3
"""Whether release.yml made this release, past its gate: release-verify.yml's first job, before anything goes to PyPI.

    python3 scripts/check_release_run.py v0.8.3        # GITHUB_REPOSITORY and GH_TOKEN from the environment

A release whose draft was made by hand, or by a run that skipped the tests, must not reach PyPI, however well it is
signed. This passes only when a run of release.yml for the tag, on the commit the tag names now, made the draft
(its "Create GitHub Release" step succeeded) after its gate job succeeded, and, for a final release (a tag without
-rc<N>), when that whole run succeeded: every test and the installation of the built files included. A release candidate's tests do not hold it back, so its
run may have failed tests; its gate and its draft must still have succeeded.

A release made before the gate existed has no run with a gate job, and is refused. Anything this cannot read fails.
"""

import json
import os
import re
import subprocess
import sys

WORKFLOW = "release.yml"
GATE = "Every test of the commit passed"
RELEASE_JOB = "release"
CREATE_STEP = "Create GitHub Release"
INSTALL_JOB = "Install the built files"


def gh(path: str, jq: str) -> list:
    """The JSON values ``jq`` picks from every page of the API's ``path``."""
    out = subprocess.run(["gh", "api", "--paginate", path, "--jq", jq], capture_output=True, text=True, check=True)
    return [json.loads(line) for line in out.stdout.splitlines() if line.strip()]


def is_final(tag: str) -> bool:
    return re.search(r"-rc[0-9]+$", tag) is None


def judge_run(run: dict, jobs: list, final: bool) -> list:
    """Why ``run`` did not make this release past its gate: empty when it did."""
    by_name = {job.get("name"): job for job in jobs}
    why = []
    gate = by_name.get(GATE)
    if gate is None:
        why.append(f"no job '{GATE}' (a run from before the gate)")
    elif gate.get("conclusion") != "success":
        why.append(f"the gate: {gate.get('conclusion') or gate.get('status')}")
    release = by_name.get(RELEASE_JOB)
    steps = {step.get("name"): step.get("conclusion") for step in (release or {}).get("steps") or []}
    if release is None or release.get("conclusion") != "success":
        why.append(f"the release job: {(release or {}).get('conclusion') or 'not in the run'}")
    if steps.get(CREATE_STEP) != "success":
        why.append(f"'{CREATE_STEP}': {steps.get(CREATE_STEP) or 'not run'} (a dry run makes no draft)")
    if final and run.get("conclusion") != "success":
        why.append(f"the run: {run.get('conclusion') or run.get('status')}, and a final release needs every test")
    installed = (by_name.get(INSTALL_JOB) or {}).get("conclusion")
    if final and installed != "success":
        why.append(f"'{INSTALL_JOB}': {installed or 'not in the run'} (a tag from before that job: run release-verify.yml on it)")
    return why


def main() -> int:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    tag, repo = sys.argv[1], os.environ.get("GITHUB_REPOSITORY", "")
    final = is_final(tag)
    print(f"{tag} is a {'final release' if final else 'release candidate'}")
    try:
        sha = gh(f"repos/{repo}/commits/{tag}", "{sha}")[0]["sha"]
        runs = gh(f"repos/{repo}/actions/workflows/{WORKFLOW}/runs?head_sha={sha}&per_page=100",
                  ".workflow_runs[] | {id, head_branch, event, status, conclusion, html_url}")
    except (subprocess.CalledProcessError, IndexError, ValueError) as e:
        print(f"::error::Cannot read the runs of {WORKFLOW} for {tag}: {getattr(e, 'stderr', '') or e}")
        return 1
    for run in runs:
        where = run.get("html_url") or run.get("id")
        if run.get("head_branch") != tag:
            print(f"- {where}: on {run.get('head_branch')}, not {tag}")
            continue
        try:
            jobs = gh(f"repos/{repo}/actions/runs/{run['id']}/jobs?filter=latest&per_page=100",
                      ".jobs[] | {name, status, conclusion, steps: [.steps[]? | {name, conclusion}]}")
        except (subprocess.CalledProcessError, ValueError) as e:
            print(f"- {where}: cannot read its jobs: {getattr(e, 'stderr', '') or e}")
            continue
        why = judge_run(run, jobs, final)
        if not why:
            print(f"✅ {where} made the draft of {tag} ({sha[:12]}) past its gate")
            return 0
        print(f"- {where}: " + "; ".join(why))
    print(f"::error::No run of {WORKFLOW} made the draft of {tag} ({sha[:12]}) past its gate: it does not go to PyPI")
    return 1


if __name__ == "__main__":
    sys.exit(main())
