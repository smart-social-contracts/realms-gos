#!/usr/bin/env python3
"""Whether every submodule pin is a commit on its repository's default branch: part of release.yml's gate.

A release packs only work that is on the default branch of every repository it packs. How far a pin is behind does
not matter here (that is pin_lag.py's daily report); a pin on a branch that was never merged, or on a commit that
was pushed away, does. The default branch is the one the repository's HEAD names, whatever .gitmodules says. A
submodule whose repository or default branch cannot be read fails: a check that cannot see the branch must not say
the pin is on it. Only the three repositories of EXPECTED are read: a .gitmodules that names another URL fails.

Prints one Markdown line per submodule and exits 1 when any pin is not on its default branch.

    python3 scripts/check_submodule_pins.py          # from the repository root
"""

import os
import subprocess
import sys
import tempfile

from pin_lag import git, submodules

# The repositories the submodules are. A pin is read from these only, whatever .gitmodules names: a URL changed to a
# fork, a submodule added or one left out fails the check before anything is fetched.
EXPECTED = {
    "extensions": "https://github.com/smart-social-contracts/realms-extensions.git",
    "codices": "https://github.com/smart-social-contracts/realms-codices.git",
    "ggg": "https://github.com/smart-social-contracts/ggg.git",
}


def unexpected(found: list) -> list:
    """The Markdown lines of each submodule of ``found`` ((path, url, branch) rows) that is not one of EXPECTED with
    its URL, and of each one of EXPECTED that is missing."""
    lines = []
    for path, url, _ in found:
        want = EXPECTED.get(path)
        if want is None:
            lines.append(f"- **`{path}` ({url}) is not one of the submodules a release packs**")
        elif url != want:
            lines.append(f"- **`{path}`: .gitmodules names {url}, not {want}**")
    for path in sorted(set(EXPECTED) - {p for p, _, _ in found}):
        lines.append(f"- **`{path}` is missing from .gitmodules**")
    return lines


def default_branch(url: str, cwd: str) -> str:
    """The branch the HEAD of the repository at ``url`` names."""
    for line in git("ls-remote", "--symref", url, "HEAD", cwd=cwd).splitlines():
        ref, _, name = line.partition("\t")
        if name == "HEAD" and ref.startswith("ref: refs/heads/"):
            return ref[len("ref: refs/heads/"):]
    raise ValueError(f"the HEAD of {url} names no branch")


def on_default_branch(path: str, url: str, scratch: str) -> tuple:
    """(on it, the Markdown line that says so) for the submodule at ``path``, read into a bare repository in
    ``scratch``."""
    pin = git("rev-parse", f"HEAD:{path}")
    where = f"`{path}` (pinned at `{pin[:8]}`)"
    repo = os.path.join(scratch, path.replace("/", "_"))
    git("init", "--quiet", "--bare", repo)
    try:
        branch = default_branch(url, repo)
        # No auto gc or maintenance: one left running in the background writes into the repository while the
        # scratch directory is deleted (rc4's release run: "Directory not empty: .../ggg/objects").
        git("-c", "gc.auto=0", "-c", "maintenance.auto=false", "fetch", "--quiet", url,
            f"+refs/heads/{branch}:refs/heads/{branch}", cwd=repo)
    except subprocess.CalledProcessError as e:
        reason = (e.stderr.strip().splitlines() or ["no message"])[-1]
        return False, f"- **{where}: cannot read the default branch of {url}**: {reason}"
    except ValueError as e:
        return False, f"- **{where}: cannot read the default branch of {url}**: {e}"
    # Exit 1 when the pin is not an ancestor of the branch, 128 when the fetch did not bring the commit at all.
    if subprocess.run(["git", "merge-base", "--is-ancestor", pin, branch], cwd=repo, capture_output=True,
                      check=False).returncode:
        return False, f"- **{where} is not on {branch} of {url}**, the repository's default branch"
    return True, f"- {where}: on {branch} of {url}"


def main() -> int:
    found = submodules()
    wrong = unexpected(found)
    if wrong:
        print("\n".join(wrong))
        return 1
    all_on = True
    # The answer is printed before the cleanup: a scratch directory that cannot be deleted must not fail the check.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        for path, _url, _ in found:
            on, line = on_default_branch(path, EXPECTED[path], scratch)
            print(line)
            all_on = all_on and on
    return 0 if all_on else 1


if __name__ == "__main__":
    sys.exit(main())
