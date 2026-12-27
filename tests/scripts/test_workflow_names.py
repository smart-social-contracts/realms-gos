"""The workflows call each other, and docs/development/ci.md lists every one by its name and file.

A called workflow sees its caller's name and ref, so pr.yml and nightly.yml take an input that is true whenever they are
called: without it two releases would cancel each other's tests, and a release would write the night's issues.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
CI_DOC = ROOT / "docs" / "development" / "ci.md"


def text(name: str) -> str:
    return (ROOT / ".github" / "workflows" / name).read_text()


def jobs(name: str) -> dict:
    """The text of each job of a workflow, by id."""
    parts = re.split(r"^  ([\w-]+):\n", text(name).split("\njobs:\n", 1)[1], flags=re.M)
    return dict(zip(parts[1::2], parts[2::2]))


def test_a_called_workflow_knows_it_is_called():
    for name in ("pr.yml", "nightly.yml"):
        assert re.search(r"workflow_call:\n    inputs:\n      called:\n(?:        .*\n)*        default: true\n", text(name))
        assert "${{ inputs.called && github.run_id || github.ref }}" in text(name)
        assert "github.workflow ==" not in text(name)


def test_the_required_result_needs_every_other_job_of_a_pull_request():
    found = jobs("pr.yml")
    result = found.pop("result")
    assert "    name: PR\n" in result and "    if: always()\n" in result
    assert set(re.search(r"needs: \[(.*)\]", result).group(1).split(", ")) == set(found)


def test_main_is_tested_after_every_merge_and_the_next_merge_does_not_cancel_it():
    assert "\n  push:\n    branches: [main]\n" in text("pr.yml")
    assert "\n  cancel-in-progress: ${{ github.event_name != 'push' }}\n" in text("pr.yml")


def test_the_nights_issue_needs_every_test_and_only_the_night_writes_issues():
    found = jobs("nightly.yml")
    needed = set(re.search(r"needs: \[(.*)\]", found["issue"]).group(1).split(", "))
    assert needed == set(found) - {"issue", "pins"}
    writes = {name for name, job in found.items() if "issues: write" in job}
    assert writes == {"issue", "pins"}
    assert all("!inputs.called && github.ref == 'refs/heads/main'" in found[name] for name in writes)
    skipped = re.search(r"SKIP_ALLOWED: \|\n((?: {12}\S.*\n)+)", text("release.yml")).group(1).split("\n")
    assert {line.strip() for line in skipped if line.strip()} == {f"Tests / {name}" for name in writes}


def test_ci_doc_lists_every_workflow_and_no_other():
    doc = CI_DOC.read_text()
    for path in WORKFLOWS:
        name = re.search(r"^name:\s*(.+?)\s*$", path.read_text(), re.M).group(1)
        assert f"| {name} | [`{path.name}`](../../.github/workflows/{path.name}) |" in doc, path.name
    linked = set(re.findall(r"\]\(\.\./\.\./\.github/workflows/([^)]+\.yml)\)", doc))
    assert linked == {path.name for path in WORKFLOWS}
