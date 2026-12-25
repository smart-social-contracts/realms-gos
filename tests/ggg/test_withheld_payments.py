"""A part of a salary withheld for the employee's own overdue invoice (payroll_run's ``withhold``) is a payment of the
realm's to its own account of that invoice: whatever happens to its ledger call, it is settled as any payment is, by
what it was sent as, and paid or owed once."""

import fake_chain
import pytest
from api import treasury
from core import ledger_log
from ggg import Invoice, Transfer
from kit import later, ok, rows
from test_codex_tasks import WITHHOLD, crew, fill, owing, pay
from test_treasury import LEDGER, funds
from test_unconfirmed_transfers import NS, REALM, block


def log_of(t, ours=60):
    """The ledger's whole log, blocks 0 to 99, as test_unconfirmed_transfers.log has it: other transfers after ``t`` was
    sent, block 30 from before it, and at ``ours`` (None for nowhere) ``t`` as it was sent: the realm's, of its amount,
    with its id as memo."""
    blocks = []
    for i in range(100):
        ts = ((t.sent_at - ledger_log.DRIFT - 60) if i == 30 else (t.sent_at + 1)) * NS
        body = (block(ts, amount=t.amount, memo=t.id, sender=REALM, to=REALM) if i == ours
                else block(ts, memo=f"TR-other-{i}"))
        blocks.append(f"record {{ id = {i} : nat; block = {body} }}")
    return f"(record {{ log_length = 100 : nat; blocks = vec {{ {'; '.join(blocks)} }}; archived_blocks = vec {{}} }})"


def withheld_part_unconfirmed(monkeypatch):
    """carla's salary of 4 000 is paid, and 1 200 of it, withheld for her overdue tax of 5 000, goes out with no answer."""
    monkeypatch.setattr(fake_chain, "SELF", REALM)
    fill(crew(1), 100_000)
    inv = owing(5_000)
    sent = []

    def transfer(arg):
        sent.append(arg)
        if len(sent) > 1:
            raise Exception("no answer")
        return "(variant { Ok = 1 : nat })"

    ledger = fake_chain.peer(LEDGER, icrc1_transfer=transfer, icrc1_balance_of="(0 : nat)")
    assert pay(**WITHHOLD) == (1, 0)
    part = next(t for t in rows(Transfer) if t.to == f"Invoice:{inv}")
    assert (part.status, part.amount) == ("unconfirmed", 1_200)
    return inv, part, ledger


def test_an_unconfirmed_withheld_part_the_log_shows_is_completed_and_nothing_is_given_back(monkeypatch):
    inv, part, ledger = withheld_part_unconfirmed(monkeypatch)
    roads = funds()["ROADS"]
    ledger.answer("icrc3_get_blocks", log_of(part))
    out = ok("transfer_revert", "bob", transfer=part.id)
    assert (out["status"], out["ledger_tx"]) == ("completed", "60")
    assert Transfer[part.id].status == "completed" and funds()["ROADS"] == roads  # nothing went back to the fund
    assert pay(**WITHHOLD) == (0, 0)  # the salary is paid whole: nothing is owed to carla
    ledger.answer("icrc1_balance_of", "(1_200 : nat)")
    assert ok("invoice_refresh", "bob", invoice=inv)["ok"] and Invoice[inv].status == "overdue"  # 1 200 of 5 000


def test_an_unconfirmed_withheld_part_the_log_shows_is_not_there_goes_back_and_is_owed_to_the_employee(monkeypatch):
    inv, part, ledger = withheld_part_unconfirmed(monkeypatch)
    roads = funds()["ROADS"]
    ledger.answer("icrc3_get_blocks", log_of(part, ours=None))
    later(treasury.IN_FLIGHT)
    assert ok("transfer_revert", "bob", transfer=part.id)["status"] == "failed"  # the log shows it is not there
    assert funds()["ROADS"] == roads + 1_200 + 10  # its amount and fee are the fund's again
    ledger.answer("icrc1_transfer", "(variant { Ok = 2 : nat })")
    assert pay(**WITHHOLD) == (1, 0)  # owed again, and paid
    assert sum(t.amount for t in rows(Transfer) if t.status == "completed") == 4_000


PAID_HOOK = '''
from ggg_sdk import hook, realm


@hook
def on_invoice_paid(args):
    realm.effect("notification_send", recipient="User:alice", title="paid " + args["invoice"])
    return {}
'''


def test_two_checks_at_once_of_a_paid_invoice_book_it_and_tell_the_codex_once(monkeypatch):
    from test_codex import build
    from test_codex_tasks import titles
    from test_treasury import ledger_ok, setup_finance, start, suspended

    build()
    setup_finance()
    ledger_ok()
    ok("codex_install", "ctl", manifest={"id": "paid", "version": "1.0.0", "codex_api_version": 2,
                                         "hooks": ["on_invoice_paid"], "capabilities": ["notification_send"]},
       source=PAID_HOOK)
    inv = owing(5_000)
    monkeypatch.setattr(fake_chain, "call", suspended)
    first = start("invoice_refresh", "bob", invoice=inv)  # each asks what the invoice's account holds
    second = start("invoice_refresh", "bob", invoice=inv)
    first.send("(5_000 : nat)")  # paid: it is booked, and its money moves to the main account
    try:
        first.send("(variant { Ok = 3 : nat })")
    except StopIteration:
        pass
    try:
        second.send("(5_000 : nat)")  # it finds the invoice booked meanwhile
    except StopIteration:
        pass
    assert Invoice[inv].status == "paid" and titles() == [f"paid {inv}"]
    entries = [e for e in Invoice[inv].ledger_entries if "payment" in (e.description or "")]
    assert len({e.transaction for e in entries}) == 1


# --- a batch that stops half way

OK_REPLY = "(variant { Ok = 1 : nat })"


def statuses():
    return [t.status for t in rows(Transfer)]


def test_a_batch_that_stopped_half_way_leaves_nothing_sending_once_its_time_is_past(monkeypatch):
    from test_codex_tasks import PAY
    from test_treasury import start, suspended

    fill(crew(3), 1_000_000)
    roads = funds()["ROADS"]
    monkeypatch.setattr(fake_chain, "call", suspended)
    start("payroll_run", "bob", **PAY, limit=3)  # books three, sends the first, and is never answered: it stopped
    assert statuses() == ["sending"] * 3
    later(treasury.IN_FLIGHT)
    monkeypatch.undo()
    assert pay(limit=3) == (2, 0)  # the two never sent are given back and paid now; the one sent waits on the log
    assert statuses() == ["unconfirmed", "failed", "failed", "completed", "completed"]
    assert sorted(t.to for t in rows(Transfer) if t.status in ("unconfirmed", "completed")) == \
        ["carla", "worker-1", "worker-2"]  # each seat once
    assert funds()["ROADS"] == roads - 3 * 4_010


def test_a_batch_still_running_keeps_what_it_booked(monkeypatch):
    from test_codex_tasks import PAY
    from test_treasury import start, suspended

    fill(crew(3), 1_000_000)
    monkeypatch.setattr(fake_chain, "call", suspended)
    running = start("payroll_run", "bob", **PAY, limit=3)
    assert pay(limit=3) == (0, 0)  # within IN_FLIGHT: what the running batch booked is left to it
    assert statuses() == ["sending"] * 3
    for _ in range(3):  # it goes on, and pays the three
        try:
            running.send(OK_REPLY)
        except StopIteration:
            break
    assert statuses() == ["completed"] * 3


# --- when a payroll of a time that is over is done

def test_a_span_in_which_nobody_held_a_seat_marks_no_payroll_done():
    import time
    from ggg import Treasury

    def day(seconds):  # the tests' realm keeps UTC
        return time.strftime("%Y-%m-%d", time.gmtime(seconds))

    fill(crew(1), 1_000_000)
    first = day(fake_chain.now())  # carla holds her seat from today
    later(40 * 86400)
    last = day(fake_chain.now() - 5 * 86400)
    assert pay(limit=5, since="2020-01-01", until="2020-02-01") == (0, 0)  # nobody held a seat then
    assert Treasury["1"].payrolls_done == []
    assert pay(limit=5, since=first, until=last) == (1, 0)  # the right span still pays her
    assert pay(limit=5, since=first, until=last) == (0, 0)  # and now it is done, with its span
    assert [d.rsplit(" ", 1)[1] for d in Treasury["1"].payrolls_done] == [
        "-".join(str(s) for s in treasury.batch_terms({"limit": 1, "since": first, "until": last})[3])]


def test_a_batch_that_withholds_pays_at_most_fifty_and_leaves_the_rest_for_the_next_call():
    fill(crew(60, salary=100), 1_000_000)
    first = pay(limit=500, withhold=30_000_000, kinds=["tax"])
    assert first == (treasury.WITHHOLD_MOST, 60 - treasury.WITHHOLD_MOST)
    assert pay(limit=500, withhold=30_000_000, kinds=["tax"]) == (60 - treasury.WITHHOLD_MOST, 0)


@pytest.mark.parametrize("answer", [OK_REPLY, "(variant { Err = variant { TemporarilyUnavailable } })"],
                         ids=["the transfer went through", "the ledger refused it"])
def test_an_answer_that_comes_after_a_later_call_recovered_the_batch_pays_each_seat_once(monkeypatch, answer):
    from test_codex_tasks import PAY
    from test_treasury import start, suspended

    fill(crew(3), 1_000_000)
    roads, real, held = funds()["ROADS"], fake_chain.call, []

    def first_waits(cid, method, candid="()", cycles=0):  # the batch's first transfer is answered only when the test says
        if method == "icrc1_transfer" and not held:
            held.append(candid)
            return (yield from suspended(cid, method, candid, cycles))
        return (yield from real(cid, method, candid, cycles))

    monkeypatch.setattr(fake_chain, "call", first_waits)
    waiting = start("payroll_run", "bob", **PAY, limit=3)  # books three and sends the first, which waits
    later(treasury.IN_FLIGHT)
    assert pay(limit=3) == (2, 0)  # taken for stopped: the two never sent are given back and paid again
    with pytest.raises(StopIteration):
        waiting.send(answer)  # the answer comes; the loop goes on to the two it had booked, and sends neither
    if answer != OK_REPLY:  # refused: given back, and the next call pays the seat
        assert statuses() == ["failed", "failed", "failed", "completed", "completed"]
        assert pay(limit=3) == (1, 0)
    assert statuses()[1:5] == ["failed", "failed", "completed", "completed"]
    assert statuses()[0] == ("completed" if answer == OK_REPLY else "failed")  # the late answer is taken
    sent = [c for c in fake_chain.state["calls"] if c[:2] == (LEDGER, "icrc1_transfer")]
    assert len(sent) == (3 if answer == OK_REPLY else 4)  # what the ledger took: one transfer for each seat
    assert sorted(t.to for t in rows(Transfer) if t.status == "completed") == ["carla", "worker-1", "worker-2"]
    assert funds()["ROADS"] == roads - 3 * 4_010  # the fund's books are what left it on the ledger
    assert "sending" not in statuses()


def test_a_payroll_is_paid_in_one_token():
    from ggg import Token
    from kit import denied

    fill(crew(3), 1_000_000)
    Token(id="DOM", ledger="dom-ledger", fee=10, decimals=8)
    assert pay(limit=1) == (1, 2)  # one seat paid in REALM
    refused = denied("payroll_run", "bob", department="Infrastructure", period="2026-11", limit=5, symbol="DOM")
    assert "is paid in REALM" in refused  # no seat counts as paid, or unpaid, in a token it was not paid in
    assert pay(limit=5) == (2, 0)  # in its own token it goes on
