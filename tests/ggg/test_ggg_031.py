"""What GGG 0.3.1 changed, as Realms GOS does it (docs/ggg/spec.md, "GGG 0.3.1"): entitlements under their new names
with the licence names kept for stored actions and extensions, filings and their messages, dependants, dates written
YYYY-MM-DD, a token's rounding, federal votes listed, and quarters without splitting or merging."""

import pytest

import fake_chain
import ggg_api
import world
from api import taxes, treasury
from core import localtime, op, ranges
from ggg import Attribute, Department, FederalVote, FilingMessage, Human, License, Quarter, Realm, Request, Token
from kit import call, denied, direct, ok
from realms.legislation.rates import LegislationError, Money, cent, times
from test_entitlements import agora, apply_clinic
from test_federation import open_fv
from test_taxes import CENTS, REVENUE

ONE = 100_000_000


# Entitlements: the licence names a stored action or an extension still uses.

def test_an_action_stored_under_a_licence_name_runs_as_the_entitlement_operation():
    agora()
    lic = direct("license_apply", "dr-ana", kind="health", holder="Organization:clinic-b", department="Health",
                 evidence_ref="file:clinic-b-dossier")["entitlement"]
    out = direct("license_decide", "hector", license=lic, approve=True)
    assert out["ok"] and License[lic].status == "active"
    direct("license_suspend", "hector", license=lic)
    assert License[lic].status == "suspended"
    assert op.renamed("license_revoke", '{"license": "LIC-1", "reason": "x"}') == (
        "entitlement_revoke", {"entitlement": "LIC-1", "reason": "x"})
    assert op.renamed("license_revoke", "{not json") == ("entitlement_revoke", "{not json")
    assert op.renamed("entitlement_list", '{"a": 1}') == ("entitlement_list", '{"a": 1}')


def test_the_deprecated_licence_reads_answer_under_their_old_keys():
    agora()
    lic = apply_clinic()
    ok("entitlement_decide", "hector", entitlement=lic, approve=True)
    anyone = fake_chain.ANONYMOUS
    listed = direct("license_list", anyone, holder="Organization:clinic-b")
    assert [x["id"] for x in listed["licenses"]] == [lic] and listed["next"] is None
    assert listed["licenses"] == ok("entitlement_list", anyone, holder="Organization:clinic-b")["entitlements"]
    by_key = direct("license_verify", anyone, license=lic)
    assert by_key["valid"] and by_key["license"]["id"] == lic
    assert direct("license_verify", anyone, holder="Organization:clinic-b", kind="health")["valid"]


# Dates: GGG writes a Date YYYY-MM-DD; the operations keep seconds.

def test_a_date_written_as_ggg_writes_it_is_kept_as_the_seconds_of_its_day():
    agora()
    lic = apply_clinic()
    out = direct("entitlement_decide", "hector", entitlement=lic, approve=True, expires_at="2030-06-30")
    assert out["ok"], out
    kept = License[lic].expires_at
    assert kept == localtime.date_seconds("2030-06-30", "expires_at") == out["expires_at"]
    assert localtime.date_text(kept, "expires_at") == "2030-06-30"  # valid through the whole day it names


@pytest.mark.parametrize("day", ["2030-02-30", "30-06-2030", "tomorrow", ""])
def test_a_date_that_is_no_day_is_refused(day):
    agora()
    lic = apply_clinic()
    out = direct("entitlement_decide", "hector", entitlement=lic, approve=True, expires_at=day)
    if day == "":  # no date: the default, two years
        assert out["ok"]
    else:
        assert not out["ok"] and "YYYY-MM-DD" in out["error"], out
        assert License[lic].status == "applied"


def test_dates_inside_records_and_lists_are_converted_and_a_text_date_stays_text():
    due = ranges.dated("verdict_draft", {"case": "C-1", "penalties": [{"amount": 5, "due_at": "2030-01-01"}]})
    assert due["penalties"] == [{"amount": 5, "due_at": localtime.date_seconds("2030-01-01", "due_at")}]
    assert ranges.dated("tender_notice", {"at": "2030-01-01"})["at"] == localtime.date_seconds("2030-01-01", "at")
    assert ranges.dated("dependant_register", {"date_of_birth": "2018-03-02"}) == {"date_of_birth": "2018-03-02"}
    assert ranges.dated("entitlement_decide", {"expires_at": 1_900_000_000}) == {"expires_at": 1_900_000_000}
    assert ranges.dated("realm_info", {"x": "2030-01-01"}) == {"x": "2030-01-01"}  # no dates to read
    assert ranges.dated("entitlement_decide", "not a record") == "not a record"
    keyed = ranges.in_seconds("p", ["date"], {"a": "2030-01-01", "b": 7}, "due_at")
    assert keyed == {"a": localtime.date_seconds("2030-01-01", "due_at"), "b": 7}
    with pytest.raises(Exception, match="YYYY-MM-DD"):
        ranges.check("dependant_register", {"date_of_birth": "2018-02-30"})
    with pytest.raises(Exception, match="between"):
        ranges.check("entitlement_decide", {"expires_at": -1})


# Dependants: a person with no account, and who acts for them.

def reviewer():
    world.build()
    world.person("hector")
    world.seat("civil-registry.reviewer", "hector", Department["Civil Registry"], "attribute.review")


def test_a_guardian_registers_a_dependant_and_answers_for_them_once_verified():
    reviewer()
    a = ok("dependant_register", "alice", date_of_birth="2018-03-02", ref="file:birth-certificate")["attribute"]
    child = Human[Attribute[a].value]
    assert (child.user, child.date_of_birth, child.guardian_attributes) == ("", "2018-03-02", [a])
    from api.entitlements import answers_for, guardians

    assert guardians(child.id) == set() and not answers_for("alice", f"Human:{child.id}")  # pending review
    ok("attribute_review", "hector", attribute=a, status="verified")
    assert guardians(child.id) == {"alice"} and answers_for("alice", f"Human:{child.id}")
    assert not answers_for("bob", f"Human:{child.id}")


def test_a_second_guardian_named_by_an_attribute_is_listed_on_the_dependant():
    reviewer()
    first = ok("dependant_register", "alice", ref="file:birth-certificate")["attribute"]
    child = Attribute[first].value
    ok("attribute_review", "hector", attribute=first, status="verified")
    second = ok("attribute_submit", "bob", kind="guardian_of", value=child, ref="file:court-order")["attribute"]
    assert Human[child].guardian_attributes == [first, second]
    ok("attribute_review", "hector", attribute=second, status="verified")
    from api.entitlements import guardians

    assert guardians(child) == {"alice", "bob"}


def test_a_dependant_date_of_birth_must_be_a_day():
    world.build()
    assert "YYYY-MM-DD" in denied("dependant_register", "alice", date_of_birth="2018-13-01", ref="file:x")


# Filings: routed, taken, and talked about.

def filed(by="alice"):
    world.build()
    world.seat("registry.router", "carla", Department["Civil Registry"], "filing.route")
    return f"Request:{ok('request_file', by, kind='access_to_information', body={'asks_for': 'minutes'})['request']}"


def test_story_a_filing_is_routed_taken_given_and_talked_about():
    ref = filed()
    rid = ref.split(":")[1]
    assert "only whoever routes filings" in denied("filing_route", "mallory", filing=ref, department="Civil Registry")
    out = ok("filing_route", "carla", filing=ref, department="Civil Registry")["handling"]
    assert out == {"filing": ref, "department": "Civil Registry", "assignee": None}
    assert "no member of" in denied("filing_assign", "mallory", filing=ref, assignee="mallory")
    assert "only a member" in denied("filing_assign", "mallory", filing=ref, assignee="bob")  # only the head gives it
    assert "no member of" in call("filing_assign", "dana", filing=ref, assignee="mallory")["error"]
    assert ok("filing_assign", "bob", filing=ref, assignee="bob")["handling"]["assignee"] == "bob"  # a clerk takes it
    assert ok("filing_assign", "dana", filing=ref, assignee="dana")["handling"]["assignee"] == "dana"  # the head
    assert ok("filing_assign", "dana", filing=ref)["handling"]["assignee"] is None  # gives it back
    # The department sends it on: it waits for routing again, and nobody has it.
    ok("filing_assign", "bob", filing=ref, assignee="bob")
    out = ok("filing_route", "bob", filing=ref)["handling"]
    assert out == {"filing": ref, "department": None, "assignee": None} and Request[rid].assignee == ""
    assert "waits to be routed" in call("filing_assign", "bob", filing=ref, assignee="bob")["error"]
    ok("filing_route", "carla", filing=ref, department="Civil Registry")
    # The filer and the department write to each other; the department may ask for a reply by a day.
    m1 = ok("filing_message", "alice", filing=ref, body="DOC-7")["message"]
    assert "only the department asks" in call("filing_message", "alice", filing=ref, body="x", reply_by=2_000_000_000)[
        "error"]
    m2 = direct("filing_message", "bob", filing=ref, body="DOC-8", reply_by="2030-01-10")["message"]
    assert (FilingMessage[m1].sender, FilingMessage[m2].sender) == ("User:alice", "Department:Civil Registry")
    assert FilingMessage[m2].reply_by == localtime.date_seconds("2030-01-10", "reply_by")
    assert "has a body" in call("filing_message", "bob", filing=ref, body="")["error"]
    assert "only the filer" in denied("filing_message", "mallory", filing=ref, body="hello")
    page = ok("filing_messages", "alice", filing=ref, count=1)
    assert [m["id"] for m in page["messages"]] == [m1] and page["next"]
    assert [m["id"] for m in ok("filing_messages", "bob", filing=ref)["messages"]] == [m1, m2]
    assert "only the filer" in denied("filing_messages", "mallory", filing=ref)


def test_a_document_of_a_filing_is_not_implemented_yet():
    filed()
    world.seat("civil-registry.archivist", "bob", Department["Civil Registry"], "document.manage")
    out = call("document_store", "bob", department="Civil Registry", filing="Request:REQ-1", title="ID", languages=["en"],
               ref="r", hash="h")
    assert out["kind"] == "unavailable", out


def test_an_application_is_a_filing_too_and_a_decided_one_is_not_routed():
    agora()
    world.seat("registry.router", "carla", Department["Civil Registry"], "filing.route")
    lic = ok("entitlement_apply", "alice", kind="professional")["entitlement"]
    ref = f"Entitlement:{lic}"
    assert ok("filing_route", "carla", filing=ref, department="Health")["handling"]["department"] == "Health"
    assert License[lic].issued_by.id == "Health"
    ok("filing_assign", "hector", filing=ref, assignee="hector")
    assert License[lic].assignee == "hector"
    ok("entitlement_decide", "hector", entitlement=lic, approve=True)
    assert "is active" in call("filing_route", "carla", filing=ref, department="Finance")["error"]
    assert "a filing is a Request or an Entitlement" in call("filing_route", "carla", filing="Invoice:1")["error"]


# A token's rounding.

def test_rates_round_to_the_tokens_rounding_unit():
    assert cent(8) == 10**6 and cent(8, 0) == 10**8 and cent(2, 3) == 1 and cent(0) == 1
    with pytest.raises(LegislationError):
        cent(2, -1)
    half = ONE // 2
    assert [times(12_345, half, 2, r) for r in (2, 1, 0)] == [6_173, 6_170, 6_200]  # 61.725, half away from zero
    assert times(-12_345, half, 2, 0) == -6_200
    money = Money(12_345, 2, 0)
    assert money.times(half) == Money(6_200, 2, 0) and (money + Money(5)).rounding == 0
    assert (-money).rounding == 0 and (Money(5) - money).rounding == 0
    assert repr(money) == "Money(12345, 2, 0)" and repr(Money(1, 2)) == "Money(1, 2)" and repr(Money(1)) == "Money(1)"


def test_a_tax_owed_rounds_to_the_tokens_rounding():
    assert taxes.owed(REVENUE, 182_049, CENTS) == 3_641  # 3640.98: to the cent
    assert taxes.owed(REVENUE, 182_049, CENTS, 0) == 3_600  # to the whole unit


def test_a_token_is_registered_with_a_rounding_up_to_its_decimals():
    world.build()
    world.seat("finance.treasurer", "bob", Department["Finance"], "treasury.manage")
    ok("token_register", "bob", symbol="EURX", ledger="eurx-ledger", decimals=6, rounding=0)
    assert (Token["EURX"].rounding, treasury.rounding_of("EURX")) == (0, 0)
    ok("token_register", "bob", symbol="EURX", ledger="eurx-ledger", fee=3)  # keeps its rounding
    assert (Token["EURX"].rounding, Token["EURX"].decimals, Token["EURX"].fee) == (0, 6, 3)
    for bad in (7, -1, True, "2"):
        out = call("token_register", "bob", symbol="EURX", ledger="eurx-ledger", rounding=bad)
        assert not out["ok"] and "rounding" in out["error"], (bad, out)
    assert "rounding" in call("token_register", "bob", symbol="NEW", ledger="l", decimals=1, rounding=2)["error"]
    assert treasury.rounding_of("REALM") == 2 and treasury.rounding_of(Token["REALM"]) == 2  # none stored: the cent
    Token(id="TINY", ledger="l", decimals=1)
    assert treasury.rounding_of("TINY") == 1 and treasury.rounding_of("") == 0 and treasury.rounding_of("NOPE") == 0
    fix = ggg_api.FIX["Token"]
    assert [fix(Token[t])["rounding"] for t in ("EURX", "REALM", "TINY")] == [0, 2, 1]


def test_the_accounting_currency_has_a_rounding_its_token_takes():
    world.build()
    ok("realm_configure_tokens", "ctl", accounting_currency="EUR", accounting_currency_decimals=2,
       accounting_currency_rounding=0)
    assert Realm["1"].accounting_currency_rounding == 0
    assert ggg_api.FIX["Realm"](Realm["1"])["accounting_currency_rounding"] == 0
    out = call("realm_configure_tokens", "ctl", accounting_currency_rounding=3)
    assert not out["ok"] and "accounting_currency_rounding" in out["error"]
    out = call("realm_configure_tokens", "ctl", accounting_currency_decimals=1, accounting_currency_rounding=2)
    assert not out["ok"] and Realm["1"].accounting_currency_decimals == 2
    assert direct("realm_configure_tokens", "ctl", accounting_currency_rounding=None)["ok"]  # JSON only: GGG's null keeps it
    assert ggg_api.FIX["Realm"](Realm["1"])["accounting_currency_rounding"] == 2  # none chosen: the cent
    Realm["1"].accounting_currency = ""
    assert ggg_api.FIX["Realm"](Realm["1"])["accounting_currency_rounding"] is None


def test_a_registered_currency_takes_the_realms_rounding():
    from api import setup

    world.build()
    r = Realm["1"]
    r.accounting_currency, r.accounting_currency_decimals, r.accounting_currency_rounding = "EUR", 6, 1
    r.token_canister_id = "eur-ledger"
    setup.register_currency(7)
    assert (Token["EUR"].ledger, Token["EUR"].decimals, Token["EUR"].fee, Token["EUR"].rounding) == (
        "eur-ledger", 6, 7, 1)


# Federal votes and quarters.

def test_federal_votes_are_listed_and_held_by_quarters_only():
    v = open_fv("north", "south")
    out = ok("federal_vote_list", "alice")
    assert [x["id"] for x in out["votes"]] == [v] and out["next"] is None
    assert ok("federal_vote_list", "alice", status="open")["votes"][0]["id"] == v
    assert ok("federal_vote_list", "alice", status="cancelled")["votes"] == []
    action = {"op": "governance_update", "args": {"voting_threshold": 60 * 1_000_000}}
    out = call("federal_vote_propose", "alice", title="x", action=action, voters="members")
    assert out["kind"] == "unavailable", out
    assert FederalVote.count() == 1


def test_a_quarter_neither_splits_nor_merges_and_one_left_so_shows_as_active():
    world.build()
    Quarter(id="north", name="North", index=1, status="active")
    out = call("quarter_configure", "ctl", quarter="north", status="splitting")
    assert not out["ok"] and "cannot become splitting" in out["error"]
    q = Quarter(id="old", name="Old", index=2, status="merging")
    assert ggg_api.FIX["Quarter"](q)["status"] == "active"
    ok("quarter_configure", "ctl", quarter="old", status="active")
    assert Quarter["old"].status == "active"
