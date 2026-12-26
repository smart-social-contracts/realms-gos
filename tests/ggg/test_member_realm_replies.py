"""What a linked realm answers is checked for its type before it is used: an answer that is not right counts as no answer,
and it never undoes or traps the call that asked. The other realms are scripted peers."""

import pytest
from api import member_realms
from fake_chain import peer
from ggg import Membership, MemberRealm
from kit import ok
from test_member_realm_looks import member_of_the_eu, run_timers
from test_member_realms import ES, EU, VOTED, info, realm  # noqa: F401  the realm fixture


def realm_info(realm_field):
    return {"ok": True, "realm": realm_field, "sync_sources": [], "memberships": []}


@pytest.mark.parametrize("answer", ["Spain", None, 7, ["Spain"], {"name": 7}, {"name": ["Spain"]}, {}])
def test_a_realm_whose_info_is_not_a_realm_record_is_accepted_all_the_same(answer):
    peer(ES, realm_info=realm_info(answer), link_notify=VOTED)
    ok("member_realm_accept", "ctl", member=ES)
    assert MemberRealm["id", ES].status == "active" and MemberRealm["id", ES].name == ""
    assert member_realms._timer["armed"]


def test_a_realm_whose_info_names_it_is_accepted_with_its_name_cut_to_size():
    peer(ES, realm_info=realm_info({"name": "Spain" * 100}), link_notify=VOTED)
    ok("member_realm_accept", "ctl", member=ES)
    assert MemberRealm["id", ES].name == ("Spain" * 100)[:member_realms.links.NAME_MAX]


@pytest.mark.parametrize("answer", [
    {"ok": True, "invoices": "none"},
    {"ok": True, "invoices": [None, 7, "I-1", {"id": 7, "status": "pending"}, {"id": "I-2", "status": "paid"}]},
    {"ok": True, "invoices": [{"id": "I-3", "status": "pending", "amount": {"lots": 1}, "symbol": ["EUR"], "due_at": "soon",
                               "reason": 5, "pay_to": {"a": 1}, "decimals": "8", "ledger": 9, "extra": "x" * 100}]},
])
def test_the_invoices_a_realm_bills_are_kept_only_with_what_an_invoice_holds(answer):
    eu = member_of_the_eu()
    eu.answer("my_invoices", answer)
    run_timers(member_realms.HOUR)
    kept = Membership["id", EU].invoices
    assert Membership["id", EU].error == ""
    for invoice in kept:
        assert set(invoice) <= set(member_realms.INVOICE_FIELDS) and isinstance(invoice["id"], str)
        assert invoice["status"] in ("pending", "overdue")
    if "I-3" in str(answer):
        assert kept == [{"id": "I-3", "status": "pending"}]  # its other fields were of no right type
    else:
        assert kept == []


def test_an_invoice_in_order_is_kept_whole():
    eu = member_of_the_eu()
    bill = {"id": "I-4", "status": "overdue", "amount": "12500", "symbol": "EUR", "due_at": 1_790_000_000,
            "reason": "budget", "pay_to": {"owner": EU, "subaccount": "ab" * 32}, "decimals": 2, "ledger": "ledger-1"}
    eu.answer("my_invoices", {"ok": True, "invoices": [bill], "next": None})
    run_timers(member_realms.HOUR)
    assert Membership["id", EU].invoices == [bill]


@pytest.mark.parametrize("answer", [
    {"ok": True, "votes": "none", "next": None},
    {"ok": True, "votes": [None, 1, "FV-1", {"id": 5}, {"id": "FV-2", "action": "x"}], "next": "more"},
    {"ok": True, "votes": [{"id": "FV-3", "action": {"op": 5}, "rule": [], "deadline": "later", "hash": 1}]},
])
def test_votes_that_are_not_votes_are_left_out_and_the_look_goes_on(answer):
    eu = member_of_the_eu()
    eu.answer("federal_vote_list", answer)
    run_timers(member_realms.HOUR)
    assert Membership["id", EU].error == "" and not member_realms.open_here(EU)
    assert eu.sent("my_invoices")  # the rest of the look ran
