"""Our codices on the way into beta (realm_stage_set): the realm votes the stage in and the vote concludes. Agora 2.0.0
and Syntropia 1.3.1 bill each member the membership fee once, a page a run of the function their on_stage_change hook
schedules (bill_beta), and run the payroll; Dominion 1.1.0 has no such hook and bills nobody."""
import json

import pytest

from ggg import Invoice, Member, Realm, Token, User
from kit import fire_schedules, ok
from test_codex import CODICES, build, package, vote_through

VERSIONS = {"agora": "2.0.0", "dominion": "1.1.0", "syntropia": "1.3.1"}
BILLS_ON_BETA = {"agora": True, "dominion": False, "syntropia": True}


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
    Token(id="DOM", ledger="dom-ledger", decimals=8)  # Dominion bills in its own token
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
    if BILLS_ON_BETA[name]:
        assert sorted(payers) == sorted(billed_members()) and len(payers) == len(set(payers))
    else:
        assert payers == []
