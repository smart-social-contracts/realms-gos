"""Every sheet but the local one is in the release's reviewer form (docs/deployment/README.md, "Content"): the operator
publishes and holds no reviewer seat, and another key, ``principals.reviewer``, reviews."""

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


@pytest.mark.parametrize("sheet", SHEETS)
def test_the_operator_publishes_and_another_key_reviews(sheet):
    doc = json.loads((ROOT / sheet).read_text())
    (env,) = doc["environments"].values()
    reviewer = env["principals"].get("reviewer")
    assert reviewer and reviewer != env["principals"]["operator"], "principals.reviewer: another key than the operator's"
    found = list(rows(doc))
    (grant,) = [r for r in found if r["method"] == "admin_grant_publisher"]
    assert grant["args"]["principal"] == "$principal:operator" and grant["args"]["reviewer"] is False
    assert "reviewers" not in grant["converged_when"]["contains"]
    (seat,) = [r for r in found if r["method"] == "admin_add_reviewer"]
    assert seat["args"] == {"principal": "$principal:reviewer"}
    assert seat["converged_when"]["contains"] == {"reviewers": ["$principal:reviewer"]}
