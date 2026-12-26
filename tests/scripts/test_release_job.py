"""release.yml's release job, the one that may write the repository: its checkout keeps no token, it asks for no
permission it does not use, and it installs its release tools at fixed versions."""

import re
from pathlib import Path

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


def test_the_release_job_keeps_no_token_in_its_checkout():
    checkouts = [s for s in steps(job("release")) if "actions/checkout@" in s]
    assert checkouts
    assert all(re.search(r"^\s+persist-credentials: false\s*$", s, re.M) for s in checkouts), checkouts


def test_the_release_job_asks_to_write_the_repository_and_nothing_else():
    lines = job("release")
    start = lines.index("    permissions:")
    granted = [line.strip() for line in lines[start + 1:] if line.startswith("      ")]
    granted = granted[:next((i for i, g in enumerate(granted) if not re.fullmatch(r"[\w-]+: \w+", g)), len(granted))]
    assert granted == ["contents: write"]


def test_the_release_job_installs_pip_build_and_twine_at_fixed_versions():
    installs = [line for line in job("release") if re.search(r"\bpip install\b", line)]
    wanted = [word for line in installs for word in re.split(r"\bpip install\b", line, maxsplit=1)[1].split()]
    named = {word.split("==")[0]: word for word in wanted if word.split("==")[0] in ("pip", "build", "twine")}
    assert set(named) == {"pip", "build", "twine"}, installs
    assert all("==" in word for word in named.values()), named
    assert not any("--upgrade" in line for line in installs), installs
