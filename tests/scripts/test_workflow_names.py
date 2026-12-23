"""The workflows' names: each `github.workflow == '…'` test names its own workflow, and docs/development/ci.md lists
every workflow by its name and file.

A called workflow sees the caller's name in github.workflow, so a workflow that compares it with its own name knows
whether it runs on its own (a pull request, a night) or inside release.yml. Rename the workflow without that string
and the test is false on every run: the concurrency group falls back to the run id, and realms-gaas-e2e.yml's issue
job never runs, without a red run anywhere.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
CI_DOC = ROOT / "docs" / "development" / "ci.md"


def name_of(path: Path) -> str:
    match = re.search(r"^name:\s*(.+?)\s*$", path.read_text(), re.M)
    assert match, f"{path.name} has no top-level name"
    return match.group(1).strip("'\"")


def test_there_are_workflows():
    assert len(WORKFLOWS) >= 10


def test_each_self_test_names_its_own_workflow():
    seen = 0
    for path in WORKFLOWS:
        own = name_of(path)
        for compared in re.findall(r"github\.workflow\s*==\s*'([^']*)'", path.read_text()):
            seen += 1
            assert compared == own, f"{path.name} compares github.workflow with {compared!r}, its name is {own!r}"
    # ci-pr, devenv, marketplace-frontend, realms-e2e and realms-gaas-e2e (twice) compare: a regex that finds none
    # would pass whatever the names.
    assert seen >= 6


def test_ci_doc_lists_every_workflow():
    doc = CI_DOC.read_text()
    for path in WORKFLOWS:
        row = f"| {name_of(path)} | [`{path.name}`](../../.github/workflows/{path.name}) |"
        assert row in doc, f"docs/development/ci.md has no row {row!r}"


def test_ci_doc_links_only_workflows_that_exist():
    linked = re.findall(r"\]\(\.\./\.\./\.github/workflows/([^)]+\.yml)\)", CI_DOC.read_text())
    assert linked, "the regex found no workflow link in docs/development/ci.md"
    names = {path.name for path in WORKFLOWS}
    for name in linked:
        assert name in names, f"docs/development/ci.md links {name}, which is not in .github/workflows"
