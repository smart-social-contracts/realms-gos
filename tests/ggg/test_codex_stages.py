"""Our codices on the way into beta (realm_stage_set): the realm votes the stage in and the vote concludes. Each bills
every member the membership fee once, a page a run of the function its on_stage_change hook schedules (bill_beta), and
runs the payroll."""
import json

import pytest

from ggg import Invoice, Member, Realm, User
from kit import fire_schedules, ok
from test_codex import CODICES, build, package, vote_through

VERSIONS = {"agora": "2.0.2", "dominion": "2.0.0", "syntropia": "2.0.1"}


def membership():
    return [i for i in Invoice.load_some(1, 1000) if i.reason == "membership"]


def billed_members():
    """The users a codex bills on beta: every active member who is not an admin (core/sdk.py bill_members)."""
    return {f"User:{u.id}" for u in User.load_some(1, 1000)
            if "admin" not in [p.id for p in u.profiles] and Member[u.id] is not None
            and Member[u.id].status == "active"}


@pytest.mark.parametrize("name", sorted(VERSIONS))
def test_entering_beta_by_a_vote_bills_each_member_once_through_our_codices(name):
    assert json.loads((CODICES / name / "manifest.json").read_text())["version"] == VERSIONS[name]
    build()
    ok("codex_install", "ctl", **package(name))
    Realm["1"].status = "alpha"
    before = {i.id for i in membership()}
    filed = ok("realm_stage_set", "ctl", stage="beta")
    if filed.get("requires_vote"):
        vote_through(filed["proposal"])  # the vote concludes, executed
    assert Realm["1"].status == "beta" and "beta" in Realm["1"].manifest_data["stages"]
    for _ in range(3):  # the billing it scheduled, a page a run, each in a message of its own
        fire_schedules()
    payers = [i.payer for i in membership() if i.id not in before]
    assert payers and sorted(payers) == sorted(billed_members())
