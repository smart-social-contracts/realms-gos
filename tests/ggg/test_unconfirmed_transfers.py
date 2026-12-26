"""A payout whose ledger call has no answer, or an unclear one, may have moved the money: it is unconfirmed, and the realm
gives the money back only once the ledger's ICRC-3 log shows, back to before it was sent, that the transfer is not
there. A log it cannot read completely gives nothing back, and what the log shows is booked once.

The ledger's log is read by the bytes of principals, so the realm and its payee are named by real canister ids."""

import json
import re

import pytest

import fake_chain
from api import treasury
from core import ledger_log
from ggg import PaymentAccount, Token, Transfer
from kit import call, later, ok
from test_sweeps import REAL_CAPITAL as REALM, REAL_NORTH as PAYEE, blob, raw
from test_treasury import LEDGER, allocate, balanced, funds, receive, setup_finance, start, suspended

BLOCKS = (LEDGER, "icrc3_get_blocks")
NS = 1_000_000_000


def value(kind, inner):
    return "variant { " + kind + " = " + inner + " }"


def entry(key, inner):
    return f'record {{ "{key}"; {inner} }}'


def block(ts, amount=40, memo="TR-1", sender=REALM, to=PAYEE):
    def account(owner):
        return value("Array", "vec { " + value("Blob", blob(raw(owner))) + " }")
    tx = "; ".join([entry("op", value("Text", '"xfer"')), entry("from", account(sender)), entry("to", account(to)),
                    entry("amt", value("Nat", f"{amount} : nat")), entry("memo", value("Blob", blob(memo.encode())))])
    fields = [entry("tx", value("Map", "vec { " + tx + " }"))]
    if ts is not None:
        fields.insert(0, entry("ts", value("Nat", f"{ts} : nat")))
    return value("Map", "vec { " + "; ".join(fields) + " }")


def log(sent_at, ours=None, old=30, weird=None, gap=None, untimed=None, to=PAYEE):
    """The ledger's whole log, blocks 0 to 99: other transfers made after ``sent_at``, but block ``old``, made before
    it (less the drift a ledger's clock may have); ``ours`` the transfer TR-1; ``weird`` a block in a form no reader
    knows; ``gap`` one left out; ``untimed`` one with no time."""
    blocks = []
    for i in range(100):
        if i == gap:
            continue
        if i == weird:
            body = "variant { Weird = 1 : nat }"
        else:
            ts = None if i == untimed else ((sent_at - ledger_log.DRIFT - 60) if i == old else (sent_at + 1)) * NS
            body = block(ts, memo="TR-1" if i == ours else f"TR-other-{i}", to=to)
        blocks.append(f"record {{ id = {i} : nat; block = {body} }}")
    return f"(record {{ log_length = 100 : nat; blocks = vec {{ {'; '.join(blocks)} }}; archived_blocks = vec {{}} }})"


@pytest.fixture
def unconfirmed(monkeypatch):
    """The realm pays 40 from ROADS (which held 90 after the fee) to PAYEE, and the ledger's answer is lost."""
    monkeypatch.setattr(fake_chain, "SELF", REALM)
    setup_finance()
    allocate(ROADS=100)
    receive(100)
    fake_chain.state["replies"][(LEDGER, "icrc1_transfer")] = RuntimeError("no answer")
    out = ok("transfer_create", "ctl", fund="ROADS", to=PAYEE, amount=40)
    t = Transfer[out["transfer"]]
    assert (out["status"], t.status, funds()["ROADS"]) == ("unconfirmed", "unconfirmed", 50)
    return t


def test_the_transfer_carries_its_id_and_the_second_it_went_out_so_that_a_ledger_knows_a_repeat(unconfirmed):
    (arg,) = [c[2] for c in fake_chain.state["calls"] if c[:2] == (LEDGER, "icrc1_transfer") and "TR-1" not in c[2]
              and blob(b"TR-1") in c[2]]
    assert unconfirmed.sent_at and f"created_at_time = opt ({unconfirmed.sent_at * NS} : nat64)" in arg


def test_an_unconfirmed_transfer_the_log_shows_is_completed_and_nothing_is_given_back(unconfirmed):
    fake_chain.state["replies"][BLOCKS] = log(unconfirmed.sent_at, ours=60)
    out = ok("transfer_revert", "bob", transfer=unconfirmed.id)
    assert (out["status"], out["ledger_tx"]) == ("completed", "60")
    assert Transfer[unconfirmed.id].status == "completed" and funds()["ROADS"] == 50 and balanced()
    assert "only a pending" in call("transfer_revert", "bob", transfer=unconfirmed.id)["error"]


def test_an_unconfirmed_transfer_the_log_shows_is_not_there_back_to_before_it_was_sent_is_given_back(unconfirmed):
    fake_chain.state["replies"][BLOCKS] = log(unconfirmed.sent_at)
    refused = call("transfer_revert", "bob", transfer=unconfirmed.id)  # an answer to its call may still come
    assert refused["kind"] == "conflict" and "may still come" in refused["error"] and funds()["ROADS"] == 50
    later(treasury.IN_FLIGHT)
    assert ok("transfer_revert", "bob", transfer=unconfirmed.id)["status"] == "failed"
    assert funds()["ROADS"] == 100 and balanced()
    assert "only a pending" in call("transfer_revert", "bob", transfer=unconfirmed.id)["error"]
    assert funds()["ROADS"] == 100


@pytest.mark.parametrize("part", [dict(weird=80), dict(gap=50), dict(untimed=70)],
                         ids=["a block no reader knows", "a block left out", "a block with no time"])
def test_a_log_that_cannot_be_read_completely_gives_nothing_back(unconfirmed, part):
    fake_chain.state["replies"][BLOCKS] = log(unconfirmed.sent_at, **part)
    refused = call("transfer_revert", "bob", transfer=unconfirmed.id)
    assert refused["kind"] == "conflict" and "cannot show whether it arrived" in refused["error"]
    assert Transfer[unconfirmed.id].status == "unconfirmed" and funds()["ROADS"] == 50 and balanced()


def test_two_looks_at_once_give_back_once(unconfirmed, monkeypatch):
    later(treasury.IN_FLIGHT)
    monkeypatch.setattr(fake_chain, "call", suspended)
    reply = log(unconfirmed.sent_at)
    first = start("transfer_revert", "bob", transfer=unconfirmed.id)  # it asks where the log stands
    second = start("transfer_revert", "bob", transfer=unconfirmed.id)
    outs = []
    for message in (first, second):
        message.send(reply)  # the log's length; then it reads the blocks
        with pytest.raises(StopIteration) as done:
            message.send(reply)
        outs.append(json.loads(done.value.value))
    assert [o["status"] for o in outs] == ["failed", "failed"]
    assert funds()["ROADS"] == 100 and balanced()
    reversals = [e for e in Transfer[unconfirmed.id].ledger_entries if "reversal" in (e.description or "")]
    assert len({e.transaction for e in reversals}) == 1


ELSEWHERE = "r7inp-6aaaa-aaaaa-aaabq-cai"


@pytest.mark.parametrize("change", ["another", "none"], ids=["an account added", "the account removed"])
def test_a_payout_that_arrived_is_found_whatever_account_the_payee_has_since(monkeypatch, change):
    monkeypatch.setattr(fake_chain, "SELF", REALM)
    setup_finance()
    allocate(ROADS=100)
    receive(100)
    PaymentAccount(id="PA-payee-1", owner=PAYEE, address=ELSEWHERE, symbol="REALM")  # where the money goes
    fake_chain.state["replies"][(LEDGER, "icrc1_transfer")] = RuntimeError("no answer")
    t = Transfer[ok("transfer_create", "ctl", fund="ROADS", to=PAYEE, amount=40)["transfer"]]
    PaymentAccount["id", "PA-payee-1"].delete()
    if change == "another":
        PaymentAccount(id="PA-payee-2", owner=PAYEE, address=PAYEE, symbol="REALM")
    fake_chain.state["replies"][BLOCKS] = log(t.sent_at, ours=60, to=ELSEWHERE)
    later(treasury.IN_FLIGHT)
    assert ok("transfer_revert", "bob", transfer=t.id)["status"] == "completed"
    assert funds()["ROADS"] == 50 and balanced()


def test_on_a_ledger_without_icrc3_a_person_states_what_they_saw(unconfirmed):
    refused = call("transfer_revert", "bob", transfer=unconfirmed.id)
    assert "block" in refused["error"] and "not_there" in refused["error"]
    assert "may still come" in call("transfer_revert", "bob", transfer=unconfirmed.id, not_there=True)["error"]
    later(treasury.IN_FLIGHT)
    assert ok("transfer_revert", "bob", transfer=unconfirmed.id, not_there=True)["status"] == "failed"
    assert funds()["ROADS"] == 100 and balanced()


def test_a_block_a_person_names_completes_the_payout(unconfirmed):
    out = ok("transfer_revert", "bob", transfer=unconfirmed.id, block=7)
    assert (out["status"], out["ledger_tx"]) == ("completed", "7") and funds()["ROADS"] == 50


def test_a_payout_the_ledger_took_whose_answer_was_lost_is_completed_in_the_stated_block_and_the_books_match(
        monkeypatch):
    """A ledger that keeps the realm's balance and no ICRC-3 log takes the payout, and its answer is lost. The money
    stays reserved, a revert with nothing stated gives nothing back, and once a person states the block it arrived in
    the payout is completed there: nothing is given back, it is not paid again, and the books hold what the ledger
    holds."""
    monkeypatch.setattr(fake_chain, "SELF", REALM)
    setup_finance()
    allocate(ROADS=100)
    receive(100)
    fee = Token["REALM"].fee
    held, took = {"main": 100}, []  # the realm's main account on the ledger, after the payment received was moved in

    def transfer(arg):
        took.append(int(re.search(r"amount = ([\d_]+) : nat", arg).group(1).replace("_", "")))
        held["main"] -= took[-1] + fee
        raise RuntimeError("no answer")  # the ledger took it; its answer does not come back

    ledger = fake_chain.peer(LEDGER, icrc1_transfer=transfer, icrc1_balance_of=lambda arg: f"({held['main']:_} : nat)")
    assert sum(funds().values()) == held["main"]
    out = ok("transfer_create", "ctl", fund="ROADS", to=PAYEE, amount=40)
    tid = out["transfer"]
    assert (out["status"], took, held["main"], funds()["ROADS"]) == ("unconfirmed", [40], 50, 50)
    refused = call("transfer_revert", "bob", transfer=tid)
    assert refused["kind"] == "conflict" and "not_there" in refused["error"] and funds()["ROADS"] == 50
    done = ok("transfer_revert", "bob", transfer=tid, block=3)
    assert (done["status"], done["ledger_tx"]) == ("completed", "3")
    assert Transfer[tid].status == "completed" and Transfer[tid].ledger_tx == "3"
    assert sum(funds().values()) == held["main"] == 50 and balanced()
    assert call("transfer_revert", "bob", transfer=tid)["ok"] is False
    assert (took, sum(funds().values()), len(ledger.sent("icrc1_transfer"))) == ([40], held["main"], 1)


@pytest.mark.parametrize("memo, done", [("TR-1", True), ("TR-9", False)], ids=["the payout", "another transfer"])
def test_a_named_block_is_checked_against_a_log_that_shows_it(unconfirmed, memo, done):
    fake_chain.state["replies"][BLOCKS] = log(unconfirmed.sent_at, weird=80).replace(  # the log cannot tell on its own
        "TR-other-45", memo) if memo != "TR-1" else log(unconfirmed.sent_at, weird=80, ours=45)
    out = call("transfer_revert", "bob", transfer=unconfirmed.id, block=45)
    if done:
        assert out["ok"] and out["status"] == "completed" and out["ledger_tx"] == "45"
    else:
        assert out["kind"] == "conflict" and "not TR-1's transfer" in out["error"]
        assert Transfer[unconfirmed.id].status == "unconfirmed"


@pytest.mark.parametrize("stated", [dict(block=-1), dict(block="7"), dict(not_there="yes"), dict(not_there=False),
                                    dict(block=7, not_there=True)])
def test_a_statement_that_is_neither_a_block_nor_not_there_is_refused(unconfirmed, stated):
    assert call("transfer_revert", "bob", transfer=unconfirmed.id, **stated)["kind"] == "invalid_argument"
    assert Transfer[unconfirmed.id].status == "unconfirmed"


def test_a_period_does_not_close_while_it_holds_an_unconfirmed_payout(unconfirmed):
    refused = call("period_close", "bob", period="FY2026")
    assert refused["kind"] == "conflict" and "unconfirmed" in refused["error"] and unconfirmed.id in refused["error"]
    later(treasury.IN_FLIGHT)
    ok("transfer_revert", "bob", transfer=unconfirmed.id, not_there=True)
    assert ok("period_close", "bob", period="FY2026")["status"] == "closed"
