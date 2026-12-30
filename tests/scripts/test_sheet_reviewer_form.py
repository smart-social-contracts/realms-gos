"""Every sheet but the local one is in the release's reviewer form (docs/deployment/README.md, "Content"): the operator
publishes, nobody holds a reviewer seat, and the conductor, which controls the marketplace, reviews for a commander."""

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SHEETS = ("casals.json", "casals.staging.json", "casals.test.json", "casals.demo.json")


def rows(node):
    if isinstance(node, dict):
        if "method" in node:
            yield node
        for value in node.values():
            yield from rows(value)
    elif isinstance(node, list):
        for value in node:
            yield from rows(value)


def canisters(doc):
    return [c for section in doc["sections"] for stand in section["stands"] for c in stand["canisters"]]


@pytest.mark.parametrize("sheet", SHEETS)
def test_the_operator_publishes_and_the_conductor_can_review(sheet):
    doc = json.loads((ROOT / sheet).read_text())
    (env,) = doc["environments"].values()
    assert "reviewer" not in env["principals"]
    found = list(rows(doc))
    (grant,) = [r for r in found if r["method"] == "admin_grant_publisher"]
    assert grant["args"]["principal"] == "$principal:operator" and grant["args"]["reviewer"] is False
    assert "reviewers" not in grant["converged_when"]["contains"]
    (marketplace,) = [c for c in canisters(doc) if c.get("name") == "marketplace-backend"]
    assert "$self" in marketplace["controllers"]
    assert not [r for r in found if r["method"] in ("admin_add_reviewer", "add_reviewer")]
