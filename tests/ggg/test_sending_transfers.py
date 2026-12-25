"""A transfer left sending by a message that ended before its result was kept (a trap after the ledger call, an upgrade)
is taken out of it by transfer_revert once IN_FLIGHT has passed: sent, it is unconfirmed and settled by the ledger's log;
never sent, it is reversed. Until then it stays refused, and a payroll's waits for its whole batch."""

import pytest

import fake_chain
from api import treasury
from ggg import Transfer
from kit import call, later, ok
from test_treasury import LEDGER, allocate, balanced, funds, receive, setup_finance, start, suspended
from test_unconfirmed_transfers import BLOCKS, PAYEE, REALM, log

OK = "(variant { Ok = 61 : nat })"


@pytest.fixture
def sending(monkeypatch):
    """The realm pays 40 from ROADS (which held 90 after the fee) to PAYEE; the message that sent it ends after the
    ledger call, before its answer is kept: the transfer stays sending, with the second it went out."""
    monkeypatch.setattr(fake_chain, "SELF", REALM)
    setup_finance()
    allocate(ROADS=100)
    receive(100)
    monkeypatch.setattr(fake_chain, "call", suspended)
    message = start("transfer_create", "ctl", fund="ROADS", to=PAYEE, amount=40)
    monkeypatch.undo()
    monkeypatch.setattr(fake_chain, "SELF", REALM)
    (t,) = [r for r in Transfer.instances()]
    assert (t.status, bool(t.sent_at), funds()["ROADS"]) == ("sending", True, 50)
    return t, message


def test_a_sending_transfer_is_refused_while_its_call_may_be_answered(sending):
    t, _ = sending
    refused = call("transfer_revert", "bob", transfer=t.id)
    assert refused["kind"] == "conflict" and "may still be answered" in refused["error"]
    assert Transfer[t.id].status == "sending" and funds()["ROADS"] == 50


def test_a_sent_one_the_log_shows_is_completed_and_nothing_is_given_back(sending):
    t, _ = sending
    later(treasury.IN_FLIGHT)
    fake_chain.state["replies"][BLOCKS] = log(t.sent_at, ours=60)
    out = ok("transfer_revert", "bob", transfer=t.id)
    assert (out["status"], out["ledger_tx"]) == ("completed", "60") and funds()["ROADS"] == 50 and balanced()


def test_a_sent_one_the_log_shows_is_not_there_is_reversed_and_a_late_answer_changes_nothing(sending):
    t, message = sending
    later(treasury.IN_FLIGHT)
    fake_chain.state["replies"][BLOCKS] = log(t.sent_at)
    assert ok("transfer_revert", "bob", transfer=t.id)["status"] == "failed"
    assert funds()["ROADS"] == 100 and balanced()
    with pytest.raises(StopIteration):
        message.send(OK)  # the answer comes after all: it neither pays nor refunds again
    assert Transfer[t.id].status == "failed" and funds()["ROADS"] == 100 and balanced()


def test_a_late_answer_to_one_taken_for_unconfirmed_decides_it_once(sending):
    t, message = sending
    later(treasury.IN_FLIGHT)
    fake_chain.state["replies"][BLOCKS] = log(t.sent_at, weird=80)  # a log it cannot read whole: it stays unconfirmed
    assert call("transfer_revert", "bob", transfer=t.id)["kind"] == "conflict"
    assert Transfer[t.id].status == "unconfirmed" and funds()["ROADS"] == 50
    with pytest.raises(StopIteration):
        message.send(OK)
    assert (Transfer[t.id].status, Transfer[t.id].ledger_tx) == ("completed", "61") and funds()["ROADS"] == 50
    assert "only a pending" in call("transfer_revert", "bob", transfer=t.id)["error"]


def test_one_never_sent_is_reversed(monkeypatch):
    monkeypatch.setattr(fake_chain, "SELF", REALM)
    setup_finance()
    allocate(ROADS=100)
    receive(100)
    fund = treasury.find(treasury.Fund, "ROADS")
    t = treasury.reserve(treasury.period(), fund, PAYEE, "REALM", 40, "transfer")  # booked; its message ended there
    assert (t.status, funds()["ROADS"]) == ("sending", 50) and not t.sent_at
    assert call("transfer_revert", "bob", transfer=t.id)["kind"] == "conflict"

    def transfers():
        return len([c for c in fake_chain.state["calls"] if c[:2] == (LEDGER, "icrc1_transfer")])

    made = transfers()
    later(treasury.IN_FLIGHT)
    assert ok("transfer_revert", "bob", transfer=t.id)["status"] == "failed"
    assert funds()["ROADS"] == 100 and balanced() and transfers() == made  # given back, and never sent


def test_a_payrolls_transfer_waits_for_its_batch(monkeypatch):
    from test_codex_tasks import PAY, crew, fill

    fill(crew(2), 1_000_000)
    monkeypatch.setattr(fake_chain, "call", suspended)
    start("payroll_run", "bob", **PAY, limit=2)  # books two, sends the first, and is never answered
    monkeypatch.undo()
    first, second = sorted(Transfer.instances(), key=lambda r: int(r._id))
    later(treasury.IN_FLIGHT // 2)
    refused = call("transfer_revert", "bob", transfer=second.id)
    assert refused["kind"] == "conflict" and "may still be running" in refused["error"]
    later(treasury.IN_FLIGHT)
    assert ok("transfer_revert", "bob", transfer=second.id)["status"] == "failed"  # never sent: given back
    assert Transfer[first.id].status == "unconfirmed"  # its batch's sent one, taken out of sending with it
