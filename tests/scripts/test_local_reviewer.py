"""The local replica's marketplace reviewer: a key from a public seed (scripts/local_reviewer_key.py), named in
casals.local.json and in no other sheet, so it counts on a local replica only."""

import importlib.util
import json
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
LOCAL = json.loads((REPO / "casals.local.json").read_text())
REVIEWER = LOCAL["environments"]["local"]["principals"]["reviewer"]


def test_no_other_sheet_names_the_local_reviewer():
    others = [p for p in sorted(REPO.glob("casals*.json")) if p.name != "casals.local.json"]
    assert others  # casals.json, casals.test.json, …
    for sheet in others:
        assert REVIEWER not in sheet.read_text(), sheet.name


def test_the_local_sheet_names_the_key_from_the_seed():
    pytest.importorskip("ic.identity", reason="ic-py (up.sh's preflight requires it) derives the key")
    spec = importlib.util.spec_from_file_location("local_reviewer_key", REPO / "scripts" / "local_reviewer_key.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.identity().sender().to_str() == REVIEWER


def _rows(sheet):
    found = []

    def walk(o):
        if isinstance(o, dict):
            if "method" in o:
                found.append(o)
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(sheet)
    return found


def test_on_the_local_sheet_the_operator_publishes_and_the_reviewer_reviews():
    rows = {r["method"]: r for r in _rows(LOCAL)}
    grant = rows["admin_grant_publisher"]
    assert grant["args"]["principal"] == "$principal:operator" and grant["args"]["reviewer"] is False
    assert "reviewers" not in grant["converged_when"]["contains"]
    reviewer = rows["admin_add_reviewer"]
    assert reviewer["args"] == {"principal": "$principal:reviewer"}
    assert reviewer["converged_when"]["contains"] == {"reviewers": ["$principal:reviewer"]}
