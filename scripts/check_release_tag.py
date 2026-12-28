#!/usr/bin/env python3
"""Refuse a release tag that is not the version on main, or a final one with high-priority issues open.

    python3 scripts/check_release_tag.py v0.8.2

release.yml runs this before it builds anything. It passes only when every version
file at the tagged commit says the tag's version, and that commit is on origin/main:
a version PR merged on green, then tagged. Run `git fetch origin` first when you run
it by hand, or it compares with the origin/main you last fetched.

A final release (a tag without -rc<N>) also needs every issue labelled "priority: high"
in its milestone, named after the version (0.9.0), closed. A version without a milestone passes.
With --issues it checks only that: release.yml asks again once the tests have passed.
"""

import json
import re
import subprocess
import sys
from urllib.parse import quote

HIGH = "priority: high"

# Each file that holds the version, and the pattern that finds it there.
VERSION_FILES = {
    "version.txt": r"\A(\S+)\s*\Z",
    "cli/pyproject.toml": r'^version = "([^"]*)"',
    "cli/realms/__init__.py": r'^__version__ = "([^"]*)"',
}


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], capture_output=True, text=True)


def tagged_commit(tag: str) -> str | None:
    result = git("rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}")
    return result.stdout.strip() if result.returncode == 0 else None


def version_in(commit: str, path: str, pattern: str) -> str | None:
    result = git("show", f"{commit}:{path}")
    if result.returncode != 0:
        return None
    match = re.search(pattern, result.stdout, re.MULTILINE)
    return match.group(1) if match else None


def is_on_main(commit: str) -> bool:
    result = git("merge-base", "--is-ancestor", commit, "origin/main")
    # 1 is "not an ancestor"; above that git failed, e.g. there is no origin/main.
    if result.returncode > 1:
        sys.exit(f"cannot compare with origin/main: {result.stderr.strip()}")
    return result.returncode == 0


def github(path: str, jq: str = ".[]") -> list[dict]:
    result = subprocess.run(
        ["gh", "api", "--paginate", f"repos/{{owner}}/{{repo}}/{path}", "--jq", jq],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        sys.exit(f"cannot read {path} from GitHub: {result.stderr.strip()}")
    return [json.loads(line) for line in result.stdout.splitlines()]


def open_issues(tag: str) -> list[str]:
    if re.search(r"-rc[0-9]+$", tag):
        return []
    version = re.sub(r"^v?(\d+\.\d+\.\d+|.*).*", r"\1", tag)
    milestones = github("milestones?state=all&per_page=100")
    named = [m["number"] for m in milestones if m["title"].removeprefix("v") == version]
    if not named:
        print(f"::warning::there is no milestone {version}: no issue holds {tag}")
        return []
    label = quote(HIGH)
    github(f"labels/{label}", ".")  # without the label no issue would be found, and any release would pass
    return [
        f"{HIGH} issue #{issue['number']} is open in milestone {version}: {issue['title']}"
        for number in named
        for issue in github(f"issues?milestone={number}&state=open&labels={label}&per_page=100")
        if "pull_request" not in issue
    ]


def problems(tag: str) -> list[str]:
    commit = tagged_commit(tag)
    if commit is None:
        return [f"there is no tag {tag}"]
    found = []
    for path, pattern in VERSION_FILES.items():
        version = version_in(commit, path, pattern)
        if f"v{version}" != tag:
            found.append(f"{path} says {version or 'no version'}, the tag is {tag}")
    if not is_on_main(commit):
        found.append(
            f"{tag} is at {commit[:12]}, which is not on origin/main: "
            "tag the merge commit of the version PR"
        )
    return found or open_issues(tag)


def main() -> None:
    only_issues = sys.argv[1:2] == ["--issues"]
    if len(sys.argv) != 2 + only_issues:
        sys.exit(__doc__)
    tag = sys.argv[-1]
    found = open_issues(tag) if only_issues else problems(tag)
    if found:
        sys.exit("\n".join(f"{tag} cannot be released: {p}" for p in found))
    if only_issues:
        return
    files = ", ".join(VERSION_FILES)
    print(f"{tag} is the version in {files}, at a commit on origin/main")


if __name__ == "__main__":
    main()
