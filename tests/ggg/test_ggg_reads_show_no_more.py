"""A GGG read gives no caller more than the realm's own reply to the same operation: every value in the GGG reply is in
the operation's reply (mirror.unshown), for a stranger, a member, an officer and a banned member.

The realm holds one record or more of most kinds: proposals with votes, a tender with sealed and opened bids, funds,
invoices and ledger entries, a dispute, a document, a grant, notifications and lands. Every GGG read method runs as
each caller, through the mirror, which refuses a reply that holds a value the operation's reply does not.
"""
import pytest

import fake_chain
import ggg_methods
import mirror
import world
from api.procurement import seal
from core import op
from ggg import Contract, Dispute, Document, Member, Proposal
from kit import ok
from test_treasury import receive, setup_finance

DAY = 86400
CALLERS = {"stranger": "stranger-1", "member": "alice", "officer": "bob", "banned": "mallory"}
READS = sorted(name for name, spec in op.ops().items() if spec["read"] and hasattr(ggg_methods, f"ggg_{name}"))


def realm_with_one_of_most_kinds():
    """Agora with Bob as Finance treasurer and BuildCo's admin, and a record of most kinds; Mallory is banned."""
    depts = setup_finance()
    receive(1_000)
    p = ok("proposal_create", "alice", title="Plant trees", description="In the square")["proposal"]
    ok("proposal_vote", "bob", proposal=p, choice="yes")
    now = fake_chain.now()
    world.seat("infrastructure.procurer", "carla", depts["Infrastructure"], "tender.manage", "bid.evaluate")
    t = ok("tender_create", "carla", title="Benches", requester="Infrastructure", opens_at=now, closes_at=now + 30 * DAY,
           rubric={"price": 100_000_000})["tender"]
    ok("tender_open", "carla", tender=t)
    ok("bid_submit", "bob", tender=t, vendor="buildco", payload_ref="vetkey:buildco", payload_hash=seal(900, "n"))
    t2 = ok("tender_create", "carla", title="Lamps", requester="Infrastructure", opens_at=now, closes_at=now + DAY,
            rubric={"price": 100_000_000})["tender"]
    ok("tender_open", "carla", tender=t2)
    b = ok("bid_submit", "bob", tender=t2, vendor="buildco", payload_ref="vetkey:lamps", payload_hash=seal(700, "m"))["bid"]
    fake_chain.state["now"] += 2 * DAY
    ok("bids_reveal", "carla", tender=t2, openings={b: {"price": 700, "nonce": "m"}})
    ok("dispute_file", "alice", respondent="Organization:buildco", title="Late works")
    world.seat("health.inspector", "dr-ana", depts["Health"], "document.manage")
    ok("document_store", "dr-ana", department="Health", keys={"dr-ana": "env:ana"}, title="Inspection",
       ref="files/health/1.enc", hash="sha256:ab12", languages=["en"])
    ok("delegation_grant", "alice", delegate="bob", operations=["proposal.vote"], expires_in=14 * DAY)
    ok("notification_send", "ctl", recipient="User:alice", title="Your proposal is open", href="/proposals/P-1")
    ok("land_register", "ctl", owner="User:alice", x=1, y=1, width=1, height=1, kind="residential")
    Contract(id="C-9", title="Works", parties=["Organization:buildco", "Department:Infrastructure"], status="active")
    ok("user_set_status", "ctl", user="mallory", status="banned")
    return {"proposal": p, "tender": t2, "dispute": Dispute.max_id() and f"D-{Dispute.max_id()}",
            "document": f"DOC-{Document.max_id()}", "contract": "C-9", "department": "Finance",
            "organization": "buildco", "user": "alice", "report": None}


def args_for(name, ids):
    """The arguments of a read: the record a get names, or none for a list."""
    key = name.split("_")[0]
    return {key: ids[key]} if ids.get(key) and name.endswith(("_get", "_view")) and key in ids else {}


@pytest.mark.parametrize("caller", CALLERS)
def test_no_ggg_read_gives_a_caller_a_value_the_operations_own_reply_does_not(caller):
    ids = realm_with_one_of_most_kinds()
    assert Member["id", "mallory"].status == "banned" and Proposal.count() >= 1
    fake_chain.state["mirror"] = "strict"
    mirror.PROBLEMS.clear()
    for name in READS:
        mirror.call(name, CALLERS[caller], args_for(name, ids), lambda n, c, **a: None)
    assert not mirror.PROBLEMS, mirror.PROBLEMS


def test_a_proposal_list_gives_each_proposal_its_tally_and_rule_as_its_get_does():
    """ggg-mcp's realm_status counts the votes cast from the list alone; a voting page shows the rule without a get."""
    ids = realm_with_one_of_most_kinds()
    fake_chain.state["caller"] = "stranger-1"
    items = ggg_methods.ggg_proposal_list({"cursor": None, "limit": 100, "status": None, "tags": None})["Ok"]["items"]
    listed = next(i for i in items if i["id"] == ids["proposal"])
    got = ggg_methods.ggg_proposal_get({"id": ids["proposal"], "cursor": None, "limit": None})["Ok"]["proposal"]
    assert (listed["tally"]["yes"], listed["tally"]["no"], listed["tally"]["abstain"]) == (1, 0, 0)
    assert listed == got
    row = next(r for r in ok("proposal_list", "stranger-1")["proposals"] if r["id"] == ids["proposal"])
    assert row["tally"]["yes"] == 1 and {"threshold", "threshold_of", "quorum", "opens_at", "description"} <= set(row)


def test_a_verdicts_penalties_name_the_verdict_they_are_shown_in():
    """resolution_query shows each penalty inside its verdict; GGG's Penalty names the verdict, the one that holds it."""
    from test_justice import agora, trial
    case, v = trial(agora(), "alice", "mallory", "Spam", [{"target": "mallory", "amount": 500, "symbol": "REALM"}])
    fake_chain.state["caller"] = "ctl"
    items = ggg_methods.ggg_resolution_query({"cursor": None, "limit": None, "since": None, "search": None})["Ok"]["items"]
    found = next(i for i in items if i["verdict"]["id"] == v)
    assert found["penalties"] and {p["verdict"] for p in found["penalties"]} == {v}
