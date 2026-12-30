"""Money paid in a quarter reaches the capital's funds (ggg D36, I-FED-5 to I-FED-7): the capital's rules, the quarter's
sweeps, their ledger transfers, and the capital's books."""

import pytest

import fake_chain
import world
from api import quarters, sweeps, treasury
from core import candid, principal
from ggg import FiscalPeriod, LedgerEntry, Quarter, Realm, Sweep
from kit import call, direct, fire_timers, later, ok, timers_but_the_look
from test_quarters import CAPITAL
from test_treasury import LEDGER, finish, ledger_ok, payouts, receive, setup_finance, start, suspended

RULE = {"fund": "ROOT", "symbol": "REALM", "into": "ROADS", "keep": 100}
TO = {"owner": CAPITAL, "subaccount": None}
EPOCH = treasury.EPOCHS["monthly"]
DUPLICATE = "(variant { Err = variant { Duplicate = record { duplicate_of = 77 : nat } } })"
TOO_OLD = "(variant { Err = variant { TooOld } })"
REFUSED = "(variant { Err = variant { InsufficientFunds = record { balance = 3 : nat } } })"
ICRC1 = (LEDGER, "icrc1_transfer")


@pytest.fixture(autouse=True)
def timer_not_armed():
    sweeps._timer["armed"] = False


def transfers():
    """The arguments of every sweep the quarter sent to the ledger: the transfers from its main account, since a payment's
    collection leaves the invoice's (treasury.collect)."""
    return [c[2] for c in payouts() if c[:2] == ICRC1]


def held():
    return treasury.balance(treasury.Fund["ROOT"], "REALM")


def sync_reply(*rules):
    directory = [{"id": i, "name": i, "index": n, "status": "active", "population": 0, "codex_id": "",
                  "codex_version": "", "last_sync": 0} for n, i in enumerate((CAPITAL, "north"))]
    return {"ok": True, "directory": directory, "codex": {"id": "", "version": ""}, "index": 1, "zones": [],
            "sweep": {"to": TO, "rules": list(rules)}}


def north(monkeypatch, balance=1_000, rules=(RULE,)):
    """North, a quarter of Agora holding ``balance`` in ROOT, whose capital sends ``rules`` with quarter_sync and books
    what is reported to it."""
    monkeypatch.setattr(fake_chain, "SELF", "north")
    setup_finance()
    receive(balance)
    realm = Realm["1"]
    realm.is_quarter, realm.is_capital, realm.federation_realm_id = True, False, CAPITAL
    Quarter(id=CAPITAL, name="Capital", index=0, status="active")
    return fake_chain.peer(CAPITAL, quarter_sync=sync_reply(*rules), quarter_sweep_report={"ok": True})


def sweep_now(**args):
    out = ok("quarter_sweep", "bob", **args)
    return [Sweep[s] for s in out["sweeps"]]


# --- what the ledger shows the capital -----------------------------------------------------------
# The capital reads a block's accounts as the bytes of principals: these tests name the capital and its quarter by real
# canister ids, where the others name them as the fixtures do.

REAL_CAPITAL, REAL_NORTH = "rrkah-fqaaa-aaaaa-aaaaq-cai", "ryjl3-tyaaa-aaaaa-aaaba-cai"
BLOCKS = (LEDGER, "icrc3_get_blocks")


def raw(text):
    """The bytes of the principal ``text``."""
    letters, bits = text.replace("-", ""), 0
    for letter in letters:
        bits = bits << 5 | principal.INDEX[letter]
    size, spare = divmod(len(letters) * 5, 8)
    return (bits >> spare).to_bytes(size, "big")[principal.CRC_BYTES:]


def blob(data):
    return 'blob "' + "".join(f"\\{b:02x}" for b in data) + '"'


def blocks_reply(index=77, amount=890, memo="SW-1", sender=REAL_NORTH, to=REAL_CAPITAL, op="xfer", numbered=False):
    """What a ledger answers icrc3_get_blocks for its block ``index``, a transfer; ``numbered``: with the labels as
    numbers, as a reply decoded without its type prints them."""
    def case(name):
        return str(candid.idl_hash(name)) if numbered else name

    def label(name):
        return f"{candid.idl_hash(name)}" if numbered else name

    def entry(key, value):
        return f'record {{ "{key}"; {value} }}'

    def value(kind, inner):
        return "variant { " + case(kind) + " = " + inner + " }"

    def account(owner):
        return value("Array", "vec { " + value("Blob", blob(raw(owner))) + " }")
    tx = "; ".join([entry("op", value("Text", f'"{op}"')), entry("from", account(sender)), entry("to", account(to)),
                    entry("amt", value("Nat", f"{amount} : nat")), entry("memo", value("Blob", blob(memo.encode())))])
    block = value("Map", "vec { " + entry("ts", value("Nat", "1 : nat")) + "; " + entry("tx", value("Map", "vec { " + tx
                                                                                                  + " }")) + " }")
    return (f"(record {{ {label('log_length')} = {index + 1} : nat; {label('blocks')} = vec {{ record {{ {label('id')} = "
            f"{index} : nat; {label('block')} = {block} }} }}; {label('archived_blocks')} = vec {{}} }})")


@pytest.fixture
def real_capital(monkeypatch):
    """The capital, by a real canister id, with North registered by one, its rule that North's ROOT in REALM sweeps
    into ROADS, and a ledger that shows North's sweep SW-1 of 890 to the capital as its block 77."""
    monkeypatch.setattr(fake_chain, "SELF", REAL_CAPITAL)
    setup_finance()
    ok("quarter_register", "ctl", quarter=REAL_NORTH, name="North")
    ok("quarter_report", REAL_NORTH, population=0)
    ok("treasury_configure", "bob", config={"sweep": [RULE]})
    fake_chain.state["replies"][BLOCKS] = blocks_reply()


def shown_report(**over):
    return reported(**{"quarter": REAL_NORTH, "to": {"owner": REAL_CAPITAL, "subaccount": None}, **over})


def roads():
    return treasury.balance(treasury.Fund["ROADS"], "REALM")


# --- the capital's rules --------------------------------------------------------------------------

def capital_with_a_quarter():
    setup_finance()
    ok("quarter_register", "ctl", quarter="north", name="North")
    ok("quarter_report", "north", population=0)


def test_only_a_capital_sets_sweep_rules():
    setup_finance()
    out = call("treasury_configure", "bob", config={"sweep": [RULE]})
    assert out["kind"] == "invalid_argument" and "only a capital" in out["error"]
    assert "sweep" not in (treasury.Treasury["1"].config if treasury.Treasury["1"] else {})


def test_a_capital_names_its_own_funds_and_tokens_and_each_pair_once():
    capital_with_a_quarter()
    assert call("treasury_configure", "bob", config={"sweep": [{**RULE, "into": "NOWHERE"}]})["kind"] == "not_found"
    assert call("treasury_configure", "bob", config={"sweep": [{**RULE, "symbol": "NOPE"}]})["kind"] == "not_found"
    twice = call("treasury_configure", "bob", config={"sweep": [RULE, {**RULE, "into": "ROOT"}]})
    assert twice["kind"] == "invalid_argument" and "two sweep rules for ROOT in REALM" in twice["error"]
    assert direct("treasury_configure", "bob", config={"sweep": [{"fund": "ROOT"}]})["kind"] == "invalid_argument"

    ok("treasury_configure", "bob", config={"sweep": [RULE, {**RULE, "fund": "ROADS", "keep": 0}]})
    assert len(treasury.Treasury["1"].config["sweep"]) == 2
    ok("treasury_configure", "bob", config={"sweep": [RULE]})  # the rules given replace the earlier ones
    assert treasury.Treasury["1"].config["sweep"] == [RULE]
    ok("treasury_configure", "bob", config={"epoch": "yearly"})  # another setting leaves them as they are
    assert treasury.Treasury["1"].config["sweep"] == [RULE]


def test_quarter_sync_carries_the_rules_and_the_capitals_account_to_a_quarter():
    capital_with_a_quarter()
    ok("treasury_configure", "bob", config={"sweep": [RULE]})
    out = ok("quarter_sync", "north", population=0)
    assert out["sweep"] == {"to": {"owner": fake_chain.SELF, "subaccount": None}, "rules": [RULE]}


# --- the capital books a sweep --------------------------------------------------------------------

def reported(**over):
    return {"id": "SW-1", "quarter": "north", "fund": "ROOT", "symbol": "REALM", "into": "ROADS", "to": TO,
            "epoch": 1_787_011_200, "amount": 890, "fee": 10, "created_at": 1_790_000_000, "block": 77, "status": "sent",
            "reason": None, "reported_at": None, **over}


def test_the_capital_books_a_reported_sweep_into_its_fund_once_the_ledger_shows_it(real_capital):
    before = roads()
    out = ok("quarter_sweep_report", REAL_NORTH, **shown_report())
    booked = out["sweep"]
    assert (booked, out["status"]) == (f"{REAL_NORTH}/SW-1", "booked")
    row = Sweep[booked]
    assert (row.status, row.block, row.quarter, row.amount) == ("booked", "77", REAL_NORTH, 890)
    assert roads() == before + 890
    entries = [(e.kind, e.category, e.debit, e.credit) for e in LedgerEntry.load_some(1, LedgerEntry.max_id()) if e.sweep]
    assert entries == [("asset", "cash", 890, 0), ("equity", "sweep", 0, 890)]
    asked = [c[2] for c in fake_chain.state["calls"] if c[:2] == BLOCKS]
    assert asked == ["(vec { record { start = 77 : nat; length = 1 : nat } })"]

    assert ok("quarter_sweep_report", REAL_NORTH, **shown_report())["sweep"] == booked  # again: nothing booked twice
    assert roads() == before + 890 and Sweep.count() == 1
    other = call("quarter_sweep_report", REAL_NORTH, **shown_report(amount=891))
    assert other["kind"] == "conflict" and "reported with other figures" in other["error"]


def test_ledger_view_names_the_sweep_an_entry_books(real_capital):
    ok("quarter_sweep_report", REAL_NORTH, **shown_report())
    entries = ok("ledger_view", "bob")["entries"]
    named = f"{REAL_NORTH}/SW-1"
    assert [(e["category"], e["sweep"]) for e in entries if e["sweep"]] == [("cash", named), ("sweep", named)]
    assert all(e["sweep"] == "" for e in entries if e["category"] not in ("cash", "sweep"))


def test_a_sweep_the_ledger_does_not_show_yet_stays_sent_until_a_report_or_sweep_confirm_finds_it(real_capital):
    before = roads()
    del fake_chain.state["replies"][BLOCKS]  # the block is not in the ledger's log yet
    out = ok("quarter_sweep_report", REAL_NORTH, **shown_report())
    assert out["status"] == "sent" and Sweep[out["sweep"]].status == "sent" and roads() == before
    assert ok("quarter_sweep_report", REAL_NORTH, **shown_report())["status"] == "sent" and roads() == before
    fake_chain.state["replies"][BLOCKS] = blocks_reply()
    assert ok("sweep_confirm", "bob", sweep=out["sweep"])["status"] == "booked" and roads() == before + 890
    assert ok("quarter_sweep_report", REAL_NORTH, **shown_report())["status"] == "booked" and roads() == before + 890
    assert call("sweep_confirm", "bob", sweep=out["sweep"])["kind"] == "conflict"


def test_the_capitals_symbol_stays_on_its_ledger_while_a_reported_sweep_is_not_booked(real_capital):
    del fake_chain.state["replies"][BLOCKS]
    sweep = ok("quarter_sweep_report", REAL_NORTH, **shown_report())["sweep"]
    refused = call("token_register", "bob", symbol="REALM", ledger="new-ledger")
    assert not refused["ok"] and f"the sweep {sweep} in REALM is sent" in refused["error"], refused


@pytest.mark.parametrize("block", [dict(amount=10 ** 12), dict(memo="SW-2"), dict(sender=REAL_CAPITAL),
                                   dict(to=REAL_NORTH), dict(op="approve"), dict(index=76)])
def test_a_block_that_is_not_the_sweeps_transfer_books_nothing(real_capital, block):
    fake_chain.state["replies"][BLOCKS] = blocks_reply(**block)
    before = roads()
    assert ok("quarter_sweep_report", REAL_NORTH, **shown_report())["status"] == "sent"
    assert roads() == before


def test_the_capital_reads_a_block_whose_labels_are_numbers_as_the_ic_decodes_it(real_capital):
    fake_chain.state["replies"][BLOCKS] = blocks_reply(numbered=True)
    assert ok("quarter_sweep_report", REAL_NORTH, **shown_report())["status"] == "booked"


NO_ICRC3 = Exception("icrc3_get_blocks on realm-ledger failed: Canister has no update method 'icrc3_get_blocks'")


@pytest.mark.parametrize("answer,seen_books", [
    (NO_ICRC3, True),
    (Exception("icrc3_get_blocks on realm-ledger failed: the ledger is stopping"), False),
    ("(record { nonsense = 1 : nat })", False),
])
def test_without_icrc3_a_reported_sweep_waits_for_a_person_who_found_it_on_the_ledger(real_capital, answer, seen_books):
    """A ledger that keeps no log shows no transfer, and what the capital's account holds says nothing of who paid it
    in: the sweep waits, whatever the balance, until a person who found the transfer confirms it. A ledger that keeps a
    log books only what its log shows, whoever says what."""
    fake_chain.state["replies"][BLOCKS] = answer
    before = roads()
    held = sum(treasury.balance(f, "REALM") for f in treasury.Fund.load_some(1, treasury.Fund.max_id()))
    fake_chain.state["replies"][(LEDGER, "icrc1_balance_of")] = f"({held + 10 ** 9} : nat)"
    out = ok("quarter_sweep_report", REAL_NORTH, **shown_report())
    assert out["status"] == "sent" and ok("quarter_sweep_report", REAL_NORTH, **shown_report())["status"] == "sent"
    assert ok("sweep_confirm", "bob", sweep=out["sweep"])["status"] == "sent" and roads() == before
    if answer is NO_ICRC3:
        assert Sweep[out["sweep"]].reason == sweeps.NO_LOG
    status = ok("sweep_confirm", "bob", sweep=out["sweep"], seen=True)["status"]
    assert (status, roads()) == (("booked", before + 890) if seen_books else ("sent", before))


def test_a_sweep_is_reported_to_the_capital_whose_account_it_reached(real_capital):
    refused = call("quarter_sweep_report", REAL_NORTH, **shown_report(to={"owner": REAL_NORTH, "subaccount": None}))
    assert refused["kind"] == "invalid_argument" and Sweep.count() == 0


def test_the_capital_takes_a_report_only_from_a_registered_quarter_for_a_sent_sweep_with_a_block():
    capital_with_a_quarter()
    assert call("quarter_sweep_report", "harbor", **reported())["kind"] == "forbidden"
    assert call("quarter_sweep_report", "north", **reported(status="booked"))["kind"] == "invalid_argument"
    assert call("quarter_sweep_report", "north", **{**reported(), "block": None})["kind"] == "invalid_argument"
    assert call("quarter_sweep_report", "north", **reported(into="NOWHERE"))["kind"] == "not_found"
    assert Sweep.count() == 0


def test_sweep_list_reads_the_capitals_booked_sweeps_by_quarter_and_status(real_capital):
    ok("quarter_sweep_report", REAL_NORTH, **shown_report())
    named = f"{REAL_NORTH}/SW-1"
    assert [s["id"] for s in ok("sweep_list", "bob")["sweeps"]] == [named]
    assert [s["id"] for s in ok("sweep_list", "bob", quarter=REAL_NORTH, status="booked")["sweeps"]] == [named]
    assert ok("sweep_list", "bob", quarter="south")["sweeps"] == []
    assert ok("sweep_list", "bob", status="failed")["sweeps"] == []


# --- a quarter sweeps -----------------------------------------------------------------------------

def test_only_a_quarter_sweeps():
    setup_finance()
    assert call("quarter_sweep", "bob")["kind"] == "conflict"


def test_a_quarter_moves_what_its_fund_holds_above_what_it_keeps_and_the_fee_and_the_capital_books_it(monkeypatch):
    capital = north(monkeypatch)
    ledger_ok(90_113)
    (s,) = sweep_now()

    assert (s.id, s.status, s.block, s.amount, s.fee, s.fund, s.into) == ("SW-1", "booked", "90113", 890, 10, "ROOT", "ROADS")
    assert s.epoch == fake_chain.state["now"] - fake_chain.state["now"] % EPOCH and s.created_at == fake_chain.state["now"]
    (arg,) = transfers()
    assert f'principal "{CAPITAL}"' in arg and "amount = 890 : nat" in arg and "fee = opt (10 : nat)" in arg
    assert 'memo = opt blob "\\53\\57\\2d\\31"' in arg  # the sweep's id, SW-1
    assert f"created_at_time = opt ({s.created_at * 1_000_000_000} : nat64)" in arg
    assert held() == 100  # what it keeps
    entries = [(e.kind, e.category, e.debit, e.credit) for e in LedgerEntry.load_some(1, LedgerEntry.max_id()) if e.sweep]
    assert entries == [("asset", "cash", 0, 900), ("equity", "sweep", 890, 0), ("expense", "ledger_fee", 10, 0)]
    (told,) = capital.sent("quarter_sweep_report")
    assert (told["id"], told["block"], told["status"], told["amount"]) == ("SW-1", 90_113, "sent", 890)

    assert sweep_now() == []  # one sweep a rule and treasury epoch
    assert len(transfers()) == 1


@pytest.mark.parametrize("status", ["sent", "needs_check"])
def test_a_quarter_that_was_a_capital_sweeps_its_own_fund_and_not_what_its_quarters_reported(monkeypatch, status):
    """A sweep that south reported when this realm was its capital, from south's fund of the same name in this epoch,
    is south's: it is neither reported to the new capital nor counted as this quarter's sweep of the epoch."""
    capital = north(monkeypatch)
    now = fake_chain.state["now"]
    Sweep(id="south/SW-4", quarter="south", fund="ROOT", symbol="REALM", into="ROADS", rule="ROOT:REALM", status=status,
          to={"owner": "north", "subaccount": None}, epoch=now - now % EPOCH, amount=50, fee=10, created_at=now,
          block="12")
    ledger_ok(90_113)
    (s,) = sweep_now()
    assert (s.quarter, s.status, s.amount) == ("north", "booked", 890)
    assert [told["id"] for told in capital.sent("quarter_sweep_report")] == [s.id]
    assert Sweep["id", "south/SW-4"].status == status


def test_a_sweep_is_booked_in_no_period_when_the_period_that_covers_now_has_closed(monkeypatch):
    north(monkeypatch)
    ledger_ok()
    FiscalPeriod["FY2026"].status = "closed"  # the money moves all the same: its books cannot wait for a period
    (s,) = sweep_now()
    assert s.status == "booked" and held() == 100
    assert {e.period for e in LedgerEntry.load_some(1, LedgerEntry.max_id()) if e.sweep} == {None}


def test_nothing_is_swept_when_the_fund_holds_no_more_than_it_keeps_and_the_fee(monkeypatch):
    north(monkeypatch, balance=110)
    assert sweep_now() == [] and Sweep.count() == 0 and not transfers()


@pytest.mark.parametrize("to", [{"owner": CAPITAL + '"; subaccount = null }) //', "subaccount": None},
                                {"owner": CAPITAL, "subaccount": "not hex"}])
def test_a_sweep_to_an_account_that_is_not_valid_fails_and_moves_nothing(monkeypatch, to):
    north(monkeypatch)
    fake_chain.peer(CAPITAL, quarter_sync={**sync_reply(RULE), "sweep": {"to": to, "rules": [RULE]}},
                    quarter_sweep_report={"ok": True})
    ledger_ok()
    (s,) = sweep_now()
    assert s.status == "failed" and s.reason, (s.status, s.reason)
    assert not transfers() and held() == 1_000


def test_a_quarter_sweeps_only_the_fund_it_is_asked_for(monkeypatch):
    north(monkeypatch, rules=(RULE, {**RULE, "fund": "ROADS"}))
    ledger_ok()
    assert sweep_now(fund="WELFARE") == []
    assert [s.fund for s in sweep_now(fund="ROOT")] == ["ROOT"]


def test_the_quarter_keeps_the_last_rules_when_the_capital_does_not_answer(monkeypatch):
    capital = north(monkeypatch)
    ledger_ok()
    capital.answer("quarter_sync", fake_chain.rejects("capital is down"))
    assert sweep_now() == []  # it has never heard of a rule

    capital.answer("quarter_sync", sync_reply(RULE))
    ok("quarter_sync", "ctl")
    capital.answer("quarter_sync", fake_chain.rejects("capital is down"))
    assert [s.status for s in sweep_now()] == ["booked"]


def test_a_capital_that_does_not_answer_leaves_the_sweep_sent_and_the_quarter_reports_again(monkeypatch):
    capital = north(monkeypatch)
    ledger_ok()
    capital.answer("quarter_sweep_report", fake_chain.rejects("capital is down"))
    (s,) = sweep_now()
    assert (s.status, s.block) == ("sent", "18234")
    assert held() == 100  # the quarter booked it: the money is on the capital's account

    capital.answer("quarter_sweep_report", {"ok": True})
    (again,) = sweep_now()  # a new message: the sweep it touched is the same row, never the same instance
    assert again.id == s.id and Sweep[s.id].status == "booked"
    assert len(transfers()) == 1 and LedgerEntry.count() > 0
    assert len([e for e in LedgerEntry.load_some(1, LedgerEntry.max_id()) if e.sweep]) == 3  # booked once


def test_a_capital_whose_ledger_does_not_show_the_sweep_yet_has_it_reported_again_until_it_books_it(monkeypatch):
    capital = north(monkeypatch)
    ledger_ok()
    capital.answer("quarter_sweep_report", {"ok": True, "sweep": "north/SW-1", "status": "sent"})
    (s,) = sweep_now()
    assert Sweep[s.id].status == "sent" and len(capital.sent("quarter_sweep_report")) == 1
    capital.answer("quarter_sweep_report", {"ok": True, "sweep": "north/SW-1", "status": "booked"})
    sweep_now()
    assert Sweep[s.id].status == "booked" and len(capital.sent("quarter_sweep_report")) == 2
    assert len(transfers()) == 1  # sent once


def test_a_ledger_that_refuses_the_transfer_moves_nothing_and_the_next_epoch_sweeps_again(monkeypatch):
    north(monkeypatch)
    fake_chain.state["replies"][ICRC1] = REFUSED
    (s,) = sweep_now()
    assert s.status == "failed" and "InsufficientFunds" in s.reason and held() == 1_000
    assert sweep_now() == []  # this epoch has its sweep

    later(EPOCH)
    ledger_ok()
    (next_epoch,) = sweep_now()
    assert (next_epoch.id, next_epoch.status) == ("SW-2", "booked") and held() == 100


LOG_AT_77 = "(record { log_length = 77 : nat; blocks = vec {}; archived_blocks = vec {} })"


def real_north(monkeypatch):
    """North by a real canister id, holding 1,000 in ROOT, whose capital, by a real id too, books what it is told. Its
    ledger's log stands at block 77 before the sweep is sent."""
    monkeypatch.setattr(fake_chain, "SELF", REAL_NORTH)
    setup_finance()
    receive(1_000)
    realm = Realm["1"]
    realm.is_quarter, realm.is_capital, realm.federation_realm_id = True, False, REAL_CAPITAL
    Quarter(id=REAL_CAPITAL, name="Capital", index=0, status="active")
    reply = sync_reply(RULE)
    reply["directory"] = [{**row, "id": i} for row, i in zip(reply["directory"], (REAL_CAPITAL, REAL_NORTH))]
    reply["sweep"]["to"] = {"owner": REAL_CAPITAL, "subaccount": None}
    fake_chain.state["replies"][BLOCKS] = LOG_AT_77
    return fake_chain.peer(REAL_CAPITAL, quarter_sync=reply, quarter_sweep_report={"ok": True, "status": "booked"})


def lost_answer(monkeypatch):
    """North sends its sweep SW-1 of 890, and the ledger's answer is lost."""
    capital = real_north(monkeypatch)
    fake_chain.state["replies"][ICRC1] = Exception("no answer")
    (s,) = sweep_now()
    assert (s.status, s.log_from, held()) == ("sending", 77, 1_000)
    return capital, s


def test_a_sweep_whose_answer_was_lost_is_found_in_the_ledgers_log_and_never_sent_again(monkeypatch):
    _, s = lost_answer(monkeypatch)
    fake_chain.state["replies"][ICRC1] = "(variant { Ok = 99 : nat })"
    fake_chain.state["replies"][BLOCKS] = blocks_reply(77, sender=REAL_NORTH, to=REAL_CAPITAL)
    later(sweeps.IN_FLIGHT)
    assert [x.status for x in sweep_now()] == ["booked"]
    assert (Sweep[s.id].block, held()) == ("77", 100) and len(transfers()) == 1


def test_a_sweep_the_ledgers_log_shows_did_not_arrive_is_sent_again(monkeypatch):
    _, s = lost_answer(monkeypatch)
    fake_chain.state["replies"][BLOCKS] = blocks_reply(77, memo="SW-0", sender=REAL_NORTH, to=REAL_CAPITAL)
    ledger_ok(78)
    later(sweeps.IN_FLIGHT)
    assert [x.status for x in sweep_now()] == ["booked"]
    assert Sweep[s.id].block == "78" and len(transfers()) == 2
    first, second = transfers()
    assert first == second  # the same transfer, which a ledger that knows it answers with Duplicate


UNREADABLE_77 = ("(record { log_length = 78 : nat; blocks = vec { record { id = 77 : nat; block = variant { Weird = 1 : nat } "
                 "} }; archived_blocks = vec {} })")


@pytest.mark.parametrize("log", [blocks_reply(80, memo="SW-0", sender=REAL_NORTH, to=REAL_CAPITAL), UNREADABLE_77],
                         ids=["archived from where it looks", "a block it cannot read"])
def test_a_sweep_is_not_sent_again_while_part_of_the_log_it_looks_in_cannot_be_read(monkeypatch, log):
    _, s = lost_answer(monkeypatch)
    fake_chain.state["replies"][BLOCKS] = log
    ledger_ok(81)
    for _ in range(3):
        later(sweeps.IN_FLIGHT)
        assert [x.status for x in sweep_now()] == ["sending"]
    assert len(transfers()) == 1 and Sweep[s.id].searched_to in (-1, 77)
    later(sweeps.RESEND_LIMIT)
    assert [x.status for x in sweep_now()] == ["needs_check"] and len(transfers()) == 1  # a person settles it


def test_a_sweep_is_neither_sent_again_nor_looked_for_while_its_answer_may_still_come(monkeypatch):
    _, s = lost_answer(monkeypatch)
    asked = len(fake_chain.state["calls"])
    later(sweeps.IN_FLIGHT - 1)
    assert [x.status for x in sweep_now()] == ["sending"]
    assert [c for c in fake_chain.state["calls"][asked:] if c[0] == LEDGER] == []


def test_on_a_ledger_without_icrc3_a_lost_answer_is_settled_by_a_person_and_never_sent_again(monkeypatch):
    real_north(monkeypatch)
    del fake_chain.state["replies"][BLOCKS]
    fake_chain.state["replies"][ICRC1] = Exception("no answer")
    (s,) = sweep_now()
    assert s.log_from == -1
    ledger_ok()
    later(sweeps.IN_FLIGHT)
    assert [x.status for x in sweep_now()] == ["needs_check"] and len(transfers()) == 1
    assert ok("sweep_resolve", "ctl", sweep=s.id, block=90_877)["status"] == "sent"


def test_a_quarters_symbol_stays_on_its_ledger_until_its_sweep_left_the_fund(monkeypatch):
    real_north(monkeypatch)
    del fake_chain.state["replies"][BLOCKS]
    fake_chain.state["replies"][ICRC1] = Exception("no answer")
    (s,) = sweep_now()
    fund = treasury.Fund[s.fund]
    held, fund.balances = fund.balances, {}  # spent meanwhile
    for status in ("sending", "needs_check"):
        Sweep[s.id].status = status
        with pytest.raises(Exception, match=f"the sweep {s.id} in REALM is {status} on its ledger"):
            treasury.in_use("REALM")
    treasury.Fund[s.fund].balances = held
    ok("sweep_resolve", "ctl", sweep=s.id, block=90_877)
    treasury.Fund[s.fund].balances = {}
    treasury.in_use("REALM")  # sent: the quarter booked it, and only its capital still has to


def test_a_sweep_the_release_before_left_sending_is_settled_by_a_person(monkeypatch):
    north(monkeypatch)
    fake_chain.state["replies"][ICRC1] = Exception("no answer")
    (s,) = sweep_now()
    Sweep[s.id].sent_at = 0  # as the release before kept it
    later(3_600)
    ledger_ok()
    assert [x.status for x in sweep_now()] == ["needs_check"] and len(transfers()) == 1


def test_a_sweep_still_unknown_after_23_hours_is_never_sent_again_until_a_person_resolves_it(monkeypatch):
    north(monkeypatch)
    fake_chain.state["replies"][ICRC1] = Exception("no answer")
    (s,) = sweep_now()
    later(23 * 3_600)
    assert [x.status for x in sweep_now()] == ["needs_check"]
    ledger_ok()
    assert [x.status for x in sweep_now()] == ["needs_check"] and len(transfers()) == 1
    later(EPOCH)
    assert [x.id for x in sweep_now()] == ["SW-1"]  # a later epoch starts no sweep of this rule while one needs checking
    assert len(transfers()) == 1

    out = ok("sweep_resolve", "ctl", sweep=s.id, block=90_877)
    assert out["status"] == "sent" and (Sweep[s.id].block, held()) == ("90877", 100)
    assert [x.status for x in sweep_now()] == ["booked"]  # reported at the next sweep
    assert len(transfers()) == 1


def test_a_sweep_the_ledger_never_applied_is_resolved_as_failed(monkeypatch):
    north(monkeypatch)
    fake_chain.state["replies"][ICRC1] = TOO_OLD
    (s,) = sweep_now()
    assert s.status == "needs_check"  # the ledger will not recognise a repeat any more
    ok("sweep_resolve", "ctl", sweep=s.id)
    assert (s.status, held()) == ("failed", 1_000)
    assert call("sweep_resolve", "ctl", sweep=s.id)["kind"] == "conflict"  # only a sweep that needs checking
    assert call("sweep_resolve", "ctl", sweep="SW-404")["kind"] == "not_found"


def test_two_calls_at_once_record_one_sweep_send_it_once_and_book_it_once(monkeypatch):
    north(monkeypatch)
    monkeypatch.setattr(fake_chain, "call", suspended)
    first = start("quarter_sweep", "bob")  # it asks where the ledger's log stands, then sends
    first.send(LOG_AT_77)
    assert ok("quarter_sweep", "bob")["sweeps"] == ["SW-1"]  # the ledger has not answered the first: nothing is sent
    assert Sweep.count() == 1 and len(transfers()) == 1

    assert [s for s in finish(first, "(variant { Ok = 5 : nat })")["sweeps"]] == ["SW-1"]
    s = Sweep["SW-1"]
    assert (s.status, s.block, held()) == ("booked", "5", 100)
    assert len([e for e in LedgerEntry.load_some(1, LedgerEntry.max_id()) if e.sweep]) == 3


def test_a_quarter_sweeps_when_its_treasury_epoch_ends(monkeypatch):
    north(monkeypatch)
    ledger_ok()
    assert not timers_but_the_look()
    ok("quarter_sync", "ctl")  # the rules arrive: the timer is armed for the end of the epoch
    (seconds, _), *_ = [t for t in fake_chain.state["timers"] if t[1] is sweeps.end_of_epoch]
    assert seconds == EPOCH - fake_chain.state["now"] % EPOCH

    receive(500)
    later(seconds)
    fire_timers()
    (s,) = Sweep.load_some(1, 1)
    assert (s.amount, s.status, held()) == (1_500 - 100 - 10, "booked", 100)
    assert [t for t in fake_chain.state["timers"] if t[1] is sweeps.end_of_epoch]  # and the next one


def test_the_timer_is_armed_again_when_a_quarter_starts_after_an_upgrade(monkeypatch):
    north(monkeypatch)
    ok("quarter_sync", "ctl")
    sweeps._timer["armed"] = False
    fake_chain.state["timers"].clear()
    quarters.resume()
    assert [t for t in fake_chain.state["timers"] if t[1] is sweeps.end_of_epoch]


def test_what_the_quarter_sent_reaches_the_gge_methods_as_a_sweep(monkeypatch):
    north(monkeypatch)
    ledger_ok()
    (s,) = sweep_now()
    listed = ok("sweep_list", "bob", quarter="north")["sweeps"]
    assert [(x["id"], x["status"], x["block"], x["to"]) for x in listed] == [(s.id, "booked", "18234", TO)]


def test_a_reported_sweep_enters_the_fund_the_capitals_own_rule_names(real_capital):
    before, general = roads(), treasury.balance(treasury.Fund["ROOT"], "REALM")
    out = ok("quarter_sweep_report", REAL_NORTH, **shown_report(into="ROOT"))
    assert out["status"] == "booked" and Sweep[out["sweep"]].into == "ROADS"
    assert roads() == before + 890 and treasury.balance(treasury.Fund["ROOT"], "REALM") == general
    assert ok("quarter_sweep_report", REAL_NORTH, **shown_report(into="ROOT"))["status"] == "booked"
    assert roads() == before + 890


def test_a_sweep_the_capital_has_no_rule_for_or_sent_to_a_subaccount_is_not_taken(real_capital):
    no_rule = call("quarter_sweep_report", REAL_NORTH, **shown_report(fund="ROADS"))
    assert no_rule["kind"] == "not_found" and "no sweep rule for ROADS in REALM" in no_rule["error"]
    elsewhere = call("quarter_sweep_report", REAL_NORTH,
                     **shown_report(to={"owner": REAL_CAPITAL, "subaccount": "01" * 32}))
    assert elsewhere["kind"] == "invalid_argument" and "no subaccount" in elsewhere["error"]
    assert Sweep.count() == 0


def test_a_sweep_confirmed_on_a_persons_word_is_decided_by_the_department_that_owns_the_fund_it_enters(real_capital):
    fake_chain.state["replies"][BLOCKS] = NO_ICRC3
    swept = ok("quarter_sweep_report", REAL_NORTH, **shown_report())["sweep"]
    world.policy(treasury.Fund["ROADS"].department, 2, 3)
    out = ok("sweep_confirm", "bob", sweep=swept, seen=True)
    assert out.get("proposal") and Sweep[swept].status == "sent"
