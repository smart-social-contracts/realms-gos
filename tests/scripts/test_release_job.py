"""release.yml's release job, the one that may write the repository: its checkout keeps no token, it asks for no
permission it does not use, and it builds and installs nothing. The build job can only read, and installs its tools at
fixed versions. The files are installed in a virtual machine before the gate lets a draft be made."""

import re
from pathlib import Path

import pytest

RELEASE = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "release.yml"


def job(name):
    """The lines of job ``name``, up to the next job."""
    lines = RELEASE.read_text().splitlines()
    start = lines.index(f"  {name}:")
    end = next((i for i in range(start + 1, len(lines)) if re.fullmatch(r"  [\w-]+:\s*", lines[i])), len(lines))
    return lines[start:end]


def steps(lines):
    """Each step of a job as its text, from one ``      - `` to the next."""
    found, current = [], None
    for line in lines:
        if line.startswith("      - "):
            current = [line]
            found.append(current)
        elif current is not None and (line.startswith("        ") or not line.strip()):
            current.append(line)
    return ["\n".join(step) for step in found]


@pytest.mark.parametrize("name", ["build", "release"])
def test_the_checkout_keeps_no_token(name):
    checkouts = [s for s in steps(job(name)) if "actions/checkout@" in s]
    assert checkouts
    assert all(re.search(r"^\s+persist-credentials: false\s*$", s, re.M) for s in checkouts), checkouts


@pytest.mark.parametrize("name, permission", [("build", "contents: read"), ("release", "contents: write")])
def test_the_job_asks_for_one_permission(name, permission):
    lines = job(name)
    start = lines.index("    permissions:")
    granted = [line.strip() for line in lines[start + 1:] if line.startswith("      ")]
    granted = granted[:next((i for i, g in enumerate(granted) if not re.fullmatch(r"[\w-]+: \w+", g)), len(granted))]
    assert granted == [permission]


def test_the_build_job_installs_pip_build_and_twine_at_fixed_versions():
    installs = [line for line in job("build") if re.search(r"\bpip install\b", line)]
    wanted = [word for line in installs for word in re.split(r"\bpip install\b", line, maxsplit=1)[1].split()]
    named = {word.split("==")[0]: word for word in wanted if word.split("==")[0] in ("pip", "build", "twine")}
    assert set(named) == {"pip", "build", "twine"}, installs
    assert all("==" in word for word in named.values()), named
    assert not any("--upgrade" in line for line in installs), installs


def test_the_build_job_takes_the_bundler_at_a_commit():
    script = "\n".join(job("build"))
    assert re.search(r"git clone --quiet \S+/Casals (\S+)\n +git -C \1 checkout --quiet [0-9a-f]{40}\n", script)
    assert script.count("git clone") == 1


def test_the_live_site_smoke_test_keeps_no_token():
    live = (RELEASE.parent / "live.yml").read_text()
    assert "persist-credentials: false" in live[live.index("\n  smoke:"):live.index("\n  install:")]


def test_the_release_job_builds_nothing():
    assert not re.search(r"\b(pip|npm|npx|python3? -m)\b", "\n".join(job("release")))


@pytest.mark.parametrize("name, use", [("install", "uses: ./.github/actions/onboarding"),
                                       ("release", "- name: Create GitHub Release")])
def test_the_files_are_checked_against_what_the_build_job_said_before_they_are_used(name, use):
    text = "\n".join(job(name))
    assert "BUILT: ${{ needs.build.outputs.sha256 }}" in text
    assert text.index('echo "$BUILT  checksums-') < text.index('--strict "$RUNNER_TEMP/listed"') < text.index(use)
    assert "sha256: ${{ steps.files.outputs.sha256 }}" in "\n".join(job("build"))


def test_the_built_files_are_installed_before_the_gate():
    install, gate = "\n".join(job("install")), "\n".join(job("gate"))
    assert "needs: [tag, build]" in install and "name: release-files" in install
    assert "uses: ./.github/actions/onboarding" in install and "realm-files: " in install
    assert re.search(r"needs: \[.*\binstall\b.*\]", gate) and "install=Install the built files" in gate


@pytest.mark.parametrize("name, command", [
    ("tag", 'python3 scripts/check_release_tag.py "$RELEASE_TAG"'),
    ("gate", 'python3 scripts/check_release_tag.py --issues "$RELEASE_TAG"'),
])
def test_the_issues_are_read_before_and_after_the_tests(name, command):
    lines = job(name)
    assert "      issues: read" in lines
    assert [s for s in steps(lines) if command in s and "continue-on-error" not in s]
