"""What a member realm reads in the realm it is a member of: the votes that wait for its own leg (federal_vote_list with
``caster``, over its link: link.sync), each as anyone reads a vote, and its own invoices, which it checks and pays.
Nothing else: the core gives it no realm.data_view, so it reads neither who voted how nor the other members."""

import json

import fake_chain
import pytest
from core import auth
from core.op import ops
from ggg import MemberRealm
from kit import call, denied, ok
from test_member_realms import ES, FR, realm, propose, union  # noqa: F401  the realm fixture

OTHERS = ("alice", "bob", "carla", "dana", "mallory", "dr-ana", "elena", FR)


@pytest.fixture
def members():
    union(es=48, fr=68)
    return propose()


def test_a_member_realm_holds_no_realm_data_view(members):
    held = auth.permissions(ES)
    assert "realm.data_view" not in held
    assert {"link.sync", "self.data_view", "self.invoice_refresh"} <= held
    MemberRealm["id", ES].status = "ended"
    assert "self.data_view" not in auth.permissions(ES)  # only while it is a member


def test_a_member_realm_reads_the_votes_that_wait_for_its_own_leg_and_no_others(members):
    vote = members
    listed = ok("federal_vote_list", ES, caster=ES, status="open", voters="member_realms")["votes"]
    assert [v["id"] for v in listed] == [vote]
    assert "caster is the caller" in denied("federal_vote_list", ES, caster=FR)
    assert "realm.data_view" in denied("federal_vote_list", ES)  # the realm's own list is its members'
    assert "link.sync" in denied("federal_vote_list", "alice", caster=ES)  # and the member realm's is its own


def test_the_votes_a_member_realm_reads_show_no_secret_of_their_action():
    from api import federation
    from ggg import FederalVote

    union(es=48, fr=68)
    vote = ok("federal_vote_propose", "alice", title="Where Alice lives", voters="member_realms",
              action={"op": "zone_set", "args": {"zone": "8a2a1072b59ffff"}})["vote"]
    assert FederalVote["id", vote].action["args"]["zone"] == "8a2a1072b59ffff"  # kept whole, to run if it passes
    listed = ok("federal_vote_list", ES, caster=ES)["votes"]
    assert listed and "8a2a1072b59ffff" not in json.dumps(listed)
    assert listed[0] == federation.shown(FederalVote["id", vote])


def test_a_member_realm_still_reads_and_checks_its_invoices(members):
    bill = dict(amount=100, items=[{"concept": "own resources", "amount": 100}], reason="budget")
    made = ok("invoice_create", "ctl", payer=f"MemberRealm:{ES}", **bill)["invoice"]
    assert [i["id"] for i in ok("my_invoices", ES)["invoices"]] == [made]
    fake_chain.state["replies"][("realm-ledger", "icrc1_balance_of")] = "(110 : nat)"  # paid, with the ledger's fee
    assert ok("invoice_check", ES, invoice=made)["status"] == "paid"


def test_a_member_realm_reads_nothing_else_of_the_realm(members):
    """Every read: refused for want of a permission, or an answer that names no member and no other member realm."""
    ok("invoice_create", "ctl", payer="User:alice", amount=5, items=[{"concept": "fee", "amount": 5}], reason="fee")
    answered = []
    for name, spec in sorted(ops().items()):
        if not spec["read"] or spec["public"]:
            continue  # what anyone reads
        out = call(name, ES)
        if out.get("denied"):
            continue
        text = json.dumps(out)
        named = [who for who in OTHERS if f'"{who}"' in text or f"User:{who}" in text]
        assert not named, (name, named, text[:300])
        answered.append(name)
    assert "my_invoices" in answered
    assert not [n for n in answered if ops()[n]["perm"] == "realm.data_view" and not ops()[n]["perm_for"]]
