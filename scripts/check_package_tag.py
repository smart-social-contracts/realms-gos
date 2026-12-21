#!/usr/bin/env python3
"""Refuse an npm package tag that is not that package's version on main.

    python3 scripts/check_package_tag.py extension-bridge-v0.3.0

publish-extension-packages.yml runs this before it builds a stable version. The tag
is <package>-vX.Y.Z, for packages/<package>. It passes only when, at the tagged
commit, packages/<package>/package.json is @realmsgos/<package> at version X.Y.Z,
and that commit is on origin/main: a version PR merged on green, then tagged. Run
`git fetch origin` first when you run it by hand, or it compares with the
origin/main you last fetched.
"""

import json
import re
import subprocess
import sys

SCOPE = "@realmsgos"
# A stable version becomes npm's `latest`, so it is X.Y.Z with no pre-release part.
PACKAGE_TAG = re.compile(r"\A(?P<package>[a-z0-9-]+)-v(?P<version>\d+\.\d+\.\d+)\Z")


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], capture_output=True, text=True)


def tagged_commit(tag: str) -> str | None:
    result = git("rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}")
    return result.stdout.strip() if result.returncode == 0 else None


def package_json(commit: str, path: str) -> dict | None:
    result = git("show", f"{commit}:{path}")
    return json.loads(result.stdout) if result.returncode == 0 else None


def is_on_main(commit: str) -> bool:
    result = git("merge-base", "--is-ancestor", commit, "origin/main")
    # 1 is "not an ancestor"; above that git failed, e.g. there is no origin/main.
    if result.returncode > 1:
        sys.exit(f"cannot compare with origin/main: {result.stderr.strip()}")
    return result.returncode == 0


def problems(tag: str) -> list[str]:
    match = PACKAGE_TAG.match(tag)
    if match is None:
        return [f"{tag} is not <package>-vX.Y.Z, such as extension-bridge-v0.3.0"]
    package, version = match["package"], match["version"]
    commit = tagged_commit(tag)
    if commit is None:
        return [f"there is no tag {tag}"]
    path = f"packages/{package}/package.json"
    manifest = package_json(commit, path)
    if manifest is None:
        return [f"there is no {path} at {tag}"]
    found = []
    if manifest.get("name") != f"{SCOPE}/{package}":
        found.append(f"{path} names {manifest.get('name')}, not {SCOPE}/{package}")
    if manifest.get("version") != version:
        found.append(f"{path} says {manifest.get('version')}, the tag is {tag}")
    if not is_on_main(commit):
        found.append(
            f"{tag} is at {commit[:12]}, which is not on origin/main: "
            "tag the merge commit of the version PR"
        )
    return found


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    tag = sys.argv[1]
    found = problems(tag)
    if found:
        sys.exit("\n".join(f"{tag} cannot be published: {p}" for p in found))
    package = PACKAGE_TAG.match(tag)["package"]
    print(f"{tag} is the version in packages/{package}/package.json, on origin/main")


if __name__ == "__main__":
    main()
