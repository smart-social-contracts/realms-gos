"""What GGG 0.3.1 changed, as Realms GOS does it (docs/ggg/spec.md, "GGG 0.3.1"): entitlements under their new names
with the licence names kept for stored actions and extensions, filings and their messages, dependants, dates written
YYYY-MM-DD, a token's rounding, federal votes listed, and quarters without splitting or merging."""

import json

import pytest

import fake_chain
import ggg_api
import world
from api import filings, taxes, treasury
from core import localtime, op, ranges
from ggg import (Attribute, Department, FederalVote, FilingMessage, Human, Land, License, Quarter, Realm, Request, Token,
                 Transfer)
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
    assert kept == localtime.date_seconds("2030-06-30", "expires_at") and out["expires_at"] == "2030-06-30"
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
    assert "2018-03-02" not in json.dumps(ok("realm_export", "ctl", entity="Human"))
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


def test_story_a_filing_is_routed_taken_given_and_talked_about(monkeypatch):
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
    monkeypatch.setattr(filings, "MESSAGES_MAX", 2)
    ok("filing_message", "alice", filing=ref, body="DOC-9")  # one of the two there is the department's
    assert "you wrote 2 messages" in call("filing_message", "alice", filing=ref, body="DOC-9")["error"]
    ok("filing_message", "bob", filing=ref, body="DOC-9")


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

def test_federal_votes_are_listed_and_held_by_quarters_unless_they_say():
    v = open_fv("north", "south")
    out = ok("federal_vote_list", "alice")
    assert [x["id"] for x in out["votes"]] == [v] and out["next"] is None
    assert ok("federal_vote_list", "alice", status="open")["votes"][0]["id"] == v
    assert ok("federal_vote_list", "alice", status="cancelled")["votes"] == []
    action = {"op": "governance_update", "args": {"voting_threshold": 60 * 1_000_000}}
    out = call("federal_vote_propose", "alice", title="x", action=action, voters="members")
    assert out["kind"] == "invalid_argument" and "voters is" in out["error"], out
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


# Read and run reply as GGG's JSON writes money and Dates (ggg_api.json_reply).

BIG = 2**53 + 1  # the first whole number a JavaScript number cannot hold


def test_money_above_2_53_comes_back_exactly_through_read_and_run_as_digits():
    from test_assets import assessor, register

    assessor(agora())
    land = register()
    assert ok("land_assess", "hector", land=land, value=BIG)["land"] == land
    assert Land[land].assessed_value == BIG  # kept as the number
    assert ok("land_list", "bob")["lands"][0]["assessed_value"] == "9007199254740993"
    ok("land_assess", "hector", land=land, value=str(BIG + 2))  # the digits GGG writes are taken too
    assert Land[land].assessed_value == BIG + 2
    assert ok("land_list", "bob")["lands"][0]["assessed_value"] == "9007199254740995"
    assert op.call("land_list", {}, user="bob")["lands"][0]["assessed_value"] == BIG + 2  # Python computes with it
    for wrong in ("1e3", "12.5", "ten"):  # refused, where it used to trap in the operation
        assert "a whole number of the smallest unit, written in digits" in denied("land_assess", "hector", land=land,
                                                                                    value=wrong)
    assert Land[land].assessed_value == BIG + 2


def test_a_date_comes_back_as_the_day_in_the_realms_time_zone():
    from test_spending import staged_line

    ok("budget_stage", "bob", budget=staged_line(), reserve=100, commit=50)
    localtime.use("Asia/Tokyo")  # nine hours ahead of UTC, all year
    try:
        late = 1_792_533_600  # 2026-10-20 20:00 UTC, already the 21st in Tokyo
        made = ok("transfer_create", "ctl", fund="ROADS", to="buildco", amount=30, category="capital", committed=True,
                  due_at=late)["transfer"]
        assert Transfer[made].due_at == late
        owed = ok("transfer_list", "bob", fund="ROADS", status="scheduled")["transfers"]
        assert [(t["id"], t["due_at"], t["amount"]) for t in owed] == [(made, "2026-10-21", "30")]
        again = ok("transfer_create", "ctl", fund="ROADS", to="buildco", amount=5, category="capital", committed=True,
                   due_at="2026-11-02")["transfer"]  # a Date as GGG writes it, read in the realm's zone
        assert localtime.date_text(Transfer[again].due_at, "due_at") == "2026-11-02"
        assert {t["id"]: t["due_at"] for t in ok("transfer_list", "bob", fund="ROADS", status="scheduled")["transfers"]}[
            again] == "2026-11-02"
    finally:
        localtime.use("UTC")


def test_an_unset_date_is_null_and_the_licence_aliases_reply_as_ggg_writes_too():
    agora()
    lic = apply_clinic()
    anyone = fake_chain.ANONYMOUS
    applied = direct("license_list", anyone, holder="Organization:clinic-b")["licenses"][0]
    assert applied["expires_at"] is None and License[lic].expires_at == 0  # not issued yet: no expiry
    ok("entitlement_decide", "hector", entitlement=lic, approve=True, expires_at="2030-06-30")
    assert direct("license_list", anyone, holder="Organization:clinic-b")["licenses"][0]["expires_at"] == "2030-06-30"
    assert direct("license_verify", anyone, license=lic)["license"]["expires_at"] == "2030-06-30"
    assert ok("entitlement_verify", anyone, entitlement=lic)["entitlement"]["expires_at"] == "2030-06-30"


def test_a_canister_calling_read_or_run_is_given_the_numbers():
    agora()
    lic = apply_clinic()
    ok("entitlement_decide", "hector", entitlement=lic, approve=True, expires_at="2030-06-30")
    fake_chain.peer("other-realm")  # a quarter, the capital or a registry: their code reads numbers
    listed = direct("entitlement_list", "other-realm", holder="Organization:clinic-b")["entitlements"]
    assert listed[0]["expires_at"] == License[lic].expires_at == localtime.date_seconds("2030-06-30", "expires_at")
    assert direct("entitlement_list", "bob", holder="Organization:clinic-b")["entitlements"][0]["expires_at"] == "2030-06-30"
    from core import principal

    assert principal.is_canister("ryjl3-tyaaa-aaaaa-aaaba-cai") and principal.is_canister("rrkah-fqaaa-aaaaa-aaaaq-cai")
    person = principal.text_of(bytes(range(28)) + b"\x02")  # self-authenticating, as a key signs
    assert principal.valid(person) and not principal.is_canister(person)
    assert not principal.is_canister("2vxsx-fae") and not principal.is_canister("aaaaa-aa")
    assert not principal.is_canister("ryjl3-tyaaa-aaaaa-aaaba-caj") and not principal.is_canister("not a principal")


def test_json_reply_converts_what_ggg_types_and_leaves_the_rest():
    assert ggg_api.json_reply("land_list", {"lands": [{"id": "L-1", "assessed_value": BIG, "x": 7, "assessed_at": 0}],
                                            "next": None}) == {
        "lands": [{"id": "L-1", "assessed_value": str(BIG), "x": 7, "assessed_at": None}], "next": None}
    assert ggg_api.json_reply("filing_message", {"message": {"id": "M-1", "at": 7}}) == {
        "message": {"id": "M-1", "at": 7}}  # a Timestamp stays seconds
    assert ggg_api.json_reply("land_assess", {"land": "L-1"}) == {"land": "L-1"}  # an id
    assert ggg_api.json_reply("transfer_create", {"transfer": "T-1", "status": "pending"}) == {
        "transfer": "T-1", "status": "pending"}  # governed: the id of what it made
    assert ggg_api.json_reply("realm_info", {"realm": {"x": 1}}) == {"realm": {"x": 1}}
    assert ggg_api.json_reply("no_such_operation", {"amount": 1}) == {"amount": 1}
    assert ggg_api.json_reply("realm_export", {"amount": 1}) == {"amount": 1}  # an export imports as it was
    assert ggg_api.as_json({"amount": -3, "symbol": "X"}, "Balance") == {"amount": "-3", "symbol": "X"}
    assert ggg_api.as_json({"amount": "12"}, "Balance") == {"amount": "12"}  # already digits
    assert ggg_api.as_json({"Ok": {"amount": 4}}, "TransferReply") == {"Ok": {"amount": "4"}}
    assert ggg_api.as_json("not a record", "Transfer") == "not a record"
    assert ggg_api.digits([1, True, None, "2"]) == ["1", True, None, "2"]
    assert ggg_api.json_reply("read_for", {"lands": [{"assessed_value": 9}]},
                              {"method": "land_list", "args": {}}) == {"lands": [{"assessed_value": "9"}]}
    assert ggg_api.json_reply("call_for", {"land": "L-1"}, {"method": "land_assess", "args": None}) == {"land": "L-1"}
    funds = ggg_api.json_reply("budget_view", {"funds": [{"id": "F", "balances": {"REALM": 5}, "budgets": [
        {"id": "B-1", "planned": 7}]}, "not a fund"], "periods": [{"id": "P", "starts_at": 0}]})
    assert funds["funds"] == [{"id": "F", "balances": {"REALM": "5"}, "budgets": [{"id": "B-1", "planned": "7"}]},
                              "not a fund"]


def test_a_contracts_money_is_taken_as_ggg_digits_as_well_as_a_number():
    from ggg import Contract
    from test_contract_amend import bike_lane, spread

    world.build()
    c = bike_lane(value="50000", split=spread(("FY2026", "30000"), ("FY2027", "20000")))
    assert (Contract[c].value, Contract[c].split) == (50_000, spread(("FY2026", 30_000), ("FY2027", 20_000)))
    ok("contract_amend", "ctl", contract=c, value=str(BIG), split=spread(("FY2026", str(BIG - 1)), ("FY2027", "1")))
    assert (Contract[c].value, Contract[c].split) == (BIG, spread(("FY2026", BIG - 1), ("FY2027", 1)))
    assert ok("contract_get", "bob", contract=c)["contract"]["value"] == str(BIG)
    assert "written in digits" in denied("contract_amend", "ctl", contract=c, split=spread(("FY2026", "1.5")))
    assert Contract[c].value == BIG


def test_a_tax_policys_and_an_invoices_money_is_taken_as_ggg_digits():
    from ggg import Invoice, TaxPolicy
    from test_taxes import DOCUMENT, PROPERTY, RESIDENCE, setup_taxes
    from test_treasury import one_item

    setup_taxes()
    brackets = [{**PROPERTY["facts"]["brackets"][0], "up_to": "50000"}, PROPERTY["facts"]["brackets"][1]]
    p = ok("tax_policy_draft", "bob", document=DOCUMENT, description="Agora taxes",
           taxes=[{**RESIDENCE, "amount": "5"}, {**PROPERTY, "facts": {**PROPERTY["facts"], "brackets": brackets}}])["policy"]
    kept = {t["code"]: t for t in TaxPolicy[p].taxes}
    assert kept["residence"]["amount"] == 5 and kept["property"]["facts"]["brackets"][0]["up_to"] == 50_000
    inv = ok("invoice_create", "bob", payer="bob", amount="10", items=one_item("10"), reason="Member:bob")["invoice"]
    assert (Invoice[inv].amount, Invoice[inv].items[0]["amount"]) == (10, 10)


def test_a_sweep_rules_money_is_taken_as_ggg_digits():
    from test_sweeps import RULE, capital_with_a_quarter

    capital_with_a_quarter()
    ok("treasury_configure", "bob", config={"sweep": [{**RULE, "keep": str(BIG)}]})
    assert treasury.Treasury["1"].config["sweep"][0]["keep"] == BIG
    assert ok("treasury_view", "bob")["config"]["sweep"][0]["keep"] == str(BIG)


def day_start(text):
    """The first second of the day ``text`` in the realm's zone: what the procurement extension wrote for a contract's
    days before GGG 0.3.1 (its dayStart)."""
    return localtime.day_bounds(localtime.day_number(text))[0] // localtime.NS


def test_a_contract_and_a_fiscal_period_written_before_ggg_0_3_1_read_the_same_days():
    from ggg import Contract, FiscalPeriod
    from test_contract_amend import bike_lane

    world.build()
    localtime.use("Europe/Madrid")  # a day starts at 23:00 or 22:00 UTC: no day's start is a UTC midnight
    try:
        # As the procurement extension wrote a contract: each day as the second it starts, the end its last day.
        c = bike_lane(starts_at=day_start("2026-03-01"), ends_at=day_start("2026-06-30"))
        terms = ok("contract_get", "bob", contract=c)["contract"]
        assert (terms["starts_at"], terms["ends_at"]) == ("2026-03-01", "2026-06-30")
        assert {k["id"]: k["ends_at"] for k in ok("contract_list", "bob")["contracts"]}[c] == "2026-06-30"
        ok("contract_amend", "ctl", contract=c, ends_at="2026-07-31")
        assert Contract[c].ends_at == day_start("2026-07-31")  # what the extension writes for that day, still
        assert ok("contract_get", "bob", contract=c)["contract"]["ends_at"] == "2026-07-31"
        assert ok("contract_amend", "ctl", contract=c, starts_at="2026-07-31")  # a contract's last day may be its first
        assert "start after it ends" in denied("contract_amend", "ctl", contract=c, starts_at="2026-08-01")

        # A fiscal period runs from its start up to, not including, its end: the start of the day after its last.
        ok("period_open", "ctl", period="FY2027", starts_at=day_start("2027-01-01"), ends_at=day_start("2028-01-01"))
        assert treasury.period_at(day_start("2027-12-31")).id == "FY2027"
        shown = {p["id"]: (p["starts_at"], p["ends_at"]) for p in ok("budget_view", "bob")["periods"]}
        assert shown["FY2027"] == ("2027-01-01", "2027-12-31")
        ok("period_open", "ctl", period="FY2028", starts_at="2028-01-01", ends_at="2028-12-31")
        assert FiscalPeriod["FY2028"].ends_at == day_start("2029-01-01")
    finally:
        localtime.use("UTC")


def test_a_claim_to_be_someones_guardian_waits_for_review_one_at_a_time_and_a_rejected_one_is_not_listed():
    reviewer()
    first = ok("dependant_register", "alice", ref="file:birth-certificate")["attribute"]
    child = Attribute[first].value
    claim = ok("attribute_submit", "mallory", kind="guardian_of", value=child, ref="file:x")["attribute"]
    again = call("attribute_submit", "mallory", kind="guardian_of", value=child, ref="file:y")
    assert again["kind"] == "conflict" and "waits for review" in again["error"]
    assert Human[child].guardian_attributes == [first, claim]
    ok("attribute_review", "hector", attribute=claim, status="rejected")
    assert Human[child].guardian_attributes == [first]
    later = ok("attribute_submit", "mallory", kind="guardian_of", value=child, ref="file:z")["attribute"]
    assert Human[child].guardian_attributes == [first, later]


def test_a_persons_list_stored_with_many_claims_keeps_one_waiting_claim_per_claimant():
    """Stored before claims waited one at a time: a person's row listing many claims of one member. The next claim
    named on it leaves the verified ones and one waiting claim of each claimant."""
    reviewer()
    first = ok("dependant_register", "alice", ref="file:birth-certificate")["attribute"]
    child = Attribute[first].value
    ok("attribute_review", "hector", attribute=first, status="verified")
    mallory = ok("attribute_submit", "mallory", kind="guardian_of", value=child, ref="file:x")["attribute"]
    copies = [Attribute(id=f"ATTR-9{n}", human=Attribute[mallory].human, kind="guardian_of", value=child, ref="file:x").id
              for n in range(40)]
    Human[child].guardian_attributes = [first, mallory, *copies]
    bob = ok("attribute_submit", "bob", kind="guardian_of", value=child, ref="file:court-order")["attribute"]
    assert Human[child].guardian_attributes == [first, mallory, bob]
    from api.entitlements import guardians

    assert guardians(child) == {"alice"}


def test_a_person_has_at_most_ten_attributes_waiting_for_review_dependants_included():
    reviewer()
    first = ok("dependant_register", "alice", ref="file:birth-certificate")["attribute"]
    for n in range(9):
        ok("attribute_submit", "alice", kind=f"note-{n}", value="v", ref=f"file:{n}")
    for refused in (call("attribute_submit", "alice", kind="large_family", value="general", ref="file:x"),
                    call("dependant_register", "alice", ref="file:another-child")):
        assert refused["kind"] == "conflict" and "at most 10 wait at once" in refused["error"], refused
    humans = Human.count()
    ok("attribute_review", "hector", attribute=first, status="verified")
    ok("attribute_submit", "alice", kind="large_family", value="general", ref="file:x")
    assert Human.count() == humans and ok("attribute_submit", "bob", kind="note", value="v", ref="file:b")["ok"]


@pytest.mark.parametrize("missing", ["kind", "value", "ref"])
def test_an_attribute_refused_for_a_missing_argument_writes_nothing(missing):
    world.build()
    args = {k: v for k, v in {"kind": "large_family", "value": "general", "ref": "file:x"}.items() if k != missing}
    humans, attributes = Human.count(), Attribute.count()
    assert not call("attribute_submit", "mallory", **args)["ok"]  # a member with no Human yet
    assert (Human.count(), Attribute.count()) == (humans, attributes)


def test_an_attribute_refused_for_too_many_waiting_writes_nothing():
    reviewer()
    for n in range(10):
        ok("attribute_submit", "alice", kind=f"note-{n}", value="v", ref=f"file:{n}")
    humans, attributes = Human.count(), Attribute.count()
    assert not call("dependant_register", "alice", ref="file:child")["ok"]
    assert not call("attribute_submit", "alice", kind="large_family", value="general", ref="file:x")["ok"]
    assert (Human.count(), Attribute.count()) == (humans, attributes)
