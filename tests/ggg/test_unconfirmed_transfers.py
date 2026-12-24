"""A payout whose ledger call has no answer, or an unclear one, may have moved the money: it is unconfirmed, and the realm
gives the money back only once the ledger's ICRC-3 log shows, back to before it was sent, that the transfer is not
there. A log it cannot read completely gives nothing back, and what the log shows is booked once.

The ledger's log is read by the bytes of principals, so the realm and its payee are named by real canister ids."""

import json

import pytest

import fake_chain
from core import ledger_log
from ggg import Transfer
from kit import call, ok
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


def log(sent_at, ours=None, old=30, weird=None, gap=None, untimed=None):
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
            body = block(ts, memo="TR-1" if i == ours else f"TR-other-{i}")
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
