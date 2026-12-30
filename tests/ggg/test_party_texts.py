"""What a party hands in for the court, sealed for its readers (a dispute's ``description_ref``, evidence's ``ref``, an
appeal's ``grounds_ref``), is secret as a sealed bid's ``payload_ref`` is: no audit event keeps it, and no read of an event
shows it, delegation_activity's included. ``secret`` hides an argument from what is read, never from the call: one that
waits for someone's confirmation (a pending action prepared under a power of attorney, a proposal that carries it) runs
with it whole."""
import json

import fake_chain
from api.procurement import seal
from core.op import ops
from ggg import Bid, Case, Dispute, Event, Member, Proposal
from kit import ok, rows
from test_justice import agora
from test_procurement import agora as procurement, tender

DESCRIPTION, EVIDENCE, GROUNDS = "vetkey:bob:sealed-description", "vetkey:bob:sealed-evidence", "vetkey:infra:sealed-grounds"
SEALED = (DESCRIPTION, EVIDENCE, GROUNDS)
DAY = 86400


def held(value, texts=SEALED):
    return [text for text in texts if text in json.dumps(value)]


def every_event(user="ctl"):
    rows, start = [], 1
    while start:
        page = ok("realm_export", user, entity="Event", **{"from": start, "count": 500})
        rows, start = rows + page["rows"], page["next"]
    return rows


def vote_through(proposal):
    """Every active member votes yes: the last vote ends the vote and runs the action."""
    for m in rows(Member):
        if m.status == "active" and Proposal[proposal].status == "voting":
            ok("proposal_vote", m.id, proposal=proposal, choice="yes")
    assert Proposal[proposal].status == "executed", Proposal[proposal].result


def grant(group, grantor="alice", delegate="claude-conn"):
    return ok("delegation_grant", grantor, delegate=delegate, groups=[group], expires_in=30 * DAY)["delegation"]


def test_no_event_keeps_what_a_party_hands_in_and_the_records_keep_it():
    a = agora()
    d = ok("dispute_file", "bob", respondent="Department:Infrastructure", title="Permit refused",
           description_ref=DESCRIPTION)["dispute"]
    case = ok("dispute_accept", "elena", dispute=d, court=a["north"])["case"]
    ok("case_assign", "ctl", case=case, judge=a["elena"])
    ok("evidence_submit", "bob", case=case, ref=EVIDENCE, hash="sha256:4be1")
    v = ok("verdict_draft", "elena", case=case, decision="Upheld")["verdict"]
    ok("verdict_issue", "elena", verdict=v)
    ok("appeal_file", "carla", verdict=v, grounds_ref=GROUNDS)
    assert held(ok("events", "ctl", count=500)) == [] and held(every_event()) == []
    assert Dispute[d].description_ref == DESCRIPTION and held(ok("dispute_get", "bob", dispute=d)) == [DESCRIPTION]
    assert [e["ref"] for e in Case[case].evidence] == [EVIDENCE]  # the case's record, which its court reads


def test_the_events_of_a_grant_show_no_secret_also_one_an_earlier_release_kept():
    agora()
    d = grant("justice")
    ok("dispute_file", "claude-conn", on_behalf_of="alice", respondent="Department:Infrastructure", title="Noise",
       description_ref=DESCRIPTION)
    Event(id=str(Event.max_id() + 1), op="dispute_file", user="alice", by="claude-conn", origin="user", grant=d,
          at=fake_chain.now(), args={"title": "Old", "description_ref": DESCRIPTION}, result={"dispute": "D-9"})
    shown = ok("delegation_activity", "alice", delegation=d)["events"]
    assert {e["args"].get("title") for e in shown if e["op"] == "dispute_file"} == {"Noise", "Old"}
    assert held(shown) == []


def test_a_dispute_that_waits_for_its_members_approval_or_a_vote_is_filed_with_its_description(monkeypatch):
    agora()
    monkeypatch.setitem(ops()["dispute_file"], "tier", "confirm")  # as an operation that asks the member each time
    grant("justice")
    action = ok("dispute_file", "claude-conn", on_behalf_of="alice", respondent="Department:Infrastructure",
                title="Asked", description_ref=DESCRIPTION)["pending"]
    card = ok("action_get", "alice", action=action)["action"]
    assert held(card) == [DESCRIPTION]  # the member reads the call they approve; anyone else does not
    assert held(ok("realm_export", "ctl", entity="PendingAction")) == []
    ok("action_approve", "alice", action=action, hash=card["hash"])
    monkeypatch.setitem(ops()["dispute_file"], "tier", "direct")
    p = ok("proposal_create", "bob", title="File it", action={"op": "dispute_file", "args": {
        "respondent": "Department:Infrastructure", "title": "Voted", "description_ref": DESCRIPTION}})["proposal"]
    assert held(ok("proposal_get", "bob", proposal=p)) == []
    vote_through(p)
    filed = {x.title: x.description_ref for x in rows(Dispute)}
    assert filed == {"Asked": DESCRIPTION, "Voted": DESCRIPTION}


def test_a_bid_that_waits_for_its_members_approval_or_a_vote_is_made_with_its_sealed_reference(monkeypatch):
    procurement()
    t = tender()["tender"]
    ok("tender_open", "carla", tender=t)
    monkeypatch.setitem(ops()["bid_submit"], "tier", "confirm")
    grant("filings", grantor="bob")
    action = ok("bid_submit", "claude-conn", on_behalf_of="bob", tender=t, vendor="buildco", payload_ref=DESCRIPTION,
                payload_hash=seal(48000, "n1"))["pending"]
    card = ok("action_get", "bob", action=action)["action"]
    assert held(card) == [DESCRIPTION] and held(ok("realm_export", "ctl", entity="PendingAction")) == []
    ok("action_approve", "bob", action=action, hash=card["hash"])
    monkeypatch.setitem(ops()["bid_submit"], "tier", "direct")
    p = ok("proposal_create", "alice", title="Bid", action={"op": "bid_submit", "args": {
        "tender": t, "vendor": "roadcorp", "payload_ref": EVIDENCE, "payload_hash": seal(52000, "n2")}})["proposal"]
    vote_through(p)
    assert {b.vendor.id: b.payload_ref for b in rows(Bid)} == {"buildco": DESCRIPTION, "roadcorp": EVIDENCE}
