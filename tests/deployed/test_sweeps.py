"""A quarter sweeps what is paid in it into its capital's funds (ggg D36, I-FED-5 to I-FED-7), on the real wasm: the capital
sends its rules with quarter_sync, the quarter pushes at the end of its treasury epoch and when asked, a transfer a ledger
without a log did not answer is never sent again and a person settles it with its block, and the money is booked once on
each side.

The ledger of DOM is scripted (scripted_ledger): each test sets what it answers a transfer with, and the balance the
capital's account shows once the sweeps sent to it have arrived. It keeps no log, so it shows the capital no sweep: a
person who found each one on the ledger confirms it there (sweep_confirm with seen, by a vote), and the quarter's next
sweep learns it is booked. The realm keeps a token on one ledger while it holds it, so the answers change, not the
ledger. One that is
stopped stands for a ledger that does not answer. Each test starts a treasury epoch of its own: the end-of-epoch timer of
the quarter does the sweeping in it.
"""

import mock_ledger
import pytest
from ic.principal import Principal
from network import Network
from pic import _CANISTER, _management, CONTROLLER
from scripted_ledger import ScriptedLedger

FUNDS = 1_000  # what the mock ledger reports every invoice paid with
KEEP, FEE = 100, 10
PAID = FUNDS - FEE  # what such an invoice leaves in ROOT: the realm pays the fee to move it into its main account
FIRST = PAID - KEEP - FEE  # what a quarter holding PAID sweeps
AGAIN = PAID - FEE  # what it sweeps after that: it keeps KEEP already, and PAID comes in
EPOCH = 30 * 86_400  # a "monthly" treasury epoch
HOUR = 3_600
RULE = {"fund": "ROOT", "symbol": "DOM", "into": "GENERAL", "keep": KEEP}


class Ledger(ScriptedLedger):
    """The scripted ledger on the instance of the network, which the test can stop: a ledger that does not answer."""

    def __init__(self, pic):
        super().__init__(pic, CONTROLLER, FUNDS)

    def stop(self):
        self._lifecycle("stop_canister")

    def start(self):
        self._lifecycle("start_canister")

    def _lifecycle(self, method):
        canister = Principal.from_str(self.id)
        self.pic.set_sender(Principal.from_str(CONTROLLER))
        _management(self.pic, canister, method, _CANISTER, {"canister_id": canister.bytes})


@pytest.fixture(scope="module")
def net(wasm_of, people):
    return Network(wasm_of("production"), people)


@pytest.fixture(scope="module")
def ledger(net):
    return Ledger(net.pic)


def with_dom(realm, ledger):
    realm.ok("token_register", "ctl", symbol="DOM", ledger=ledger.id, decimals=8, fee=FEE)
    return realm


@pytest.fixture(scope="module")
def capital(net, ledger):
    realm = with_dom(net.realm("capital"), ledger)
    realm.ok("fund_create", "ctl", fund="GENERAL")
    return realm


@pytest.fixture(scope="module")
def north(net, ledger, capital):
    quarter = with_dom(net.realm("north", members=("alice",)), ledger)  # its ROOT is the fund setup made
    net.register_quarters(capital, quarter)
    capital.govern("treasury_configure", {"config": {"sweep": [RULE]}})
    quarter.ok("quarter_sync", "ctl")  # the rules arrive, and the timer is armed for the end of the epoch
    return quarter


def fund(realm, people):
    """Pay FUNDS into the quarter's ROOT fund, which gains PAID: an invoice the mock ledger says is paid."""
    items = [{"concept": "funds", "amount": FUNDS}]
    invoice = realm.ok("invoice_create", "ctl", payer=people["alice"], amount=FUNDS, items=items)["invoice"]
    assert realm.ok("invoice_check", "alice", invoice=invoice)["status"] == "paid"


def held(realm, fund_id):
    return int(realm.ok("treasury_view", "ctl", query=True)["funds"][fund_id].get("DOM", "0"))  # Money: digits


def sweeps(realm, **filters):
    return {s["id"]: s for s in realm.ok("sweep_list", "ctl", query=True, **filters)["sweeps"]}


def confirmed_at_the_capital(capital, north, *ids):
    """The sweeps ``ids`` of North wait at the capital, whose ledger keeps no log to show them in, until a person who
    found them on the ledger confirms them, by a vote; North's next sweep reports them again and learns they are
    booked."""
    for i in ids:
        swept = sweeps(capital, quarter=north.cid)[f"{north.cid}/{i}"]
        assert swept["status"] == "sent" and "booked once a person" in swept["reason"], swept
        capital.govern("sweep_confirm", {"sweep": f"{north.cid}/{i}", "seen": True})
        assert sweeps(capital, quarter=north.cid)[f"{north.cid}/{i}"]["status"] == "booked"
    north.ok("quarter_sweep", "ctl")


def into_the_next_epoch(net, realm):
    """Let the clock reach the start of the next treasury epoch, where the timer of the quarter sweeps, and the calls it
    makes finish."""
    net.wait(EPOCH - realm.now() % EPOCH + 1)
    net.wait(1)


def test_two_calls_at_once_make_one_sweep_that_the_quarter_and_the_capital_book_once(net, capital, north, ledger,
                                                                                     people):
    fund(north, people)
    ledger.shows(capital.cid, FIRST)  # where the sweep arrives
    first, second = (north.submit("quarter_sweep", {}, sender=people["ctl"]) for _ in range(2))
    for reply in north.finish(first, second):
        assert reply["ok"], reply

    (sweep,) = sweeps(north).values()
    assert (sweep["id"], sweep["status"], sweep["block"], sweep["amount"], sweep["fee"]) == (
        "SW-1", "sent", "1", str(FIRST), str(FEE))  # Money: GGG's JSON writes digits
    assert held(north, "ROOT") == KEEP  # the amount and the fee left once
    assert held(capital, "GENERAL") == 0  # nothing booked on the balance alone
    confirmed_at_the_capital(capital, north, "SW-1")
    assert sweeps(north)["SW-1"]["status"] == "booked"
    booked = sweeps(capital, quarter=north.cid)
    assert list(booked) == [f"{north.cid}/SW-1"] and booked[f"{north.cid}/SW-1"]["status"] == "booked"
    assert held(capital, "GENERAL") == FIRST  # booked once


def test_the_quarter_sweeps_when_its_treasury_epoch_ends(net, capital, north, ledger, people):
    fund(north, people)
    ledger.shows(capital.cid, FIRST + AGAIN)
    into_the_next_epoch(net, north)
    confirmed_at_the_capital(capital, north, "SW-2")

    assert sweeps(north)["SW-2"]["status"] == "booked" and held(north, "ROOT") == KEEP
    assert held(capital, "GENERAL") == FIRST + AGAIN


def test_a_transfer_a_ledger_did_not_answer_is_never_sent_again_and_a_person_settles_it_with_its_block(
        net, capital, north, ledger, people):
    """A ledger that keeps no log cannot show where a transfer without an answer went: the quarter does not send it
    again, and a person who finds it on the ledger settles it with its block."""
    fund(north, people)
    ledger.stop()
    into_the_next_epoch(net, north)
    assert sweeps(north)["SW-3"]["status"] == "sending" and held(north, "ROOT") == KEEP + PAID  # nothing moved

    ledger.start()
    asked = ledger.transfers()
    net.wait(HOUR)
    north.ok("quarter_sweep", "ctl")
    sweep = sweeps(north)["SW-3"]
    assert (sweep["status"], sweep["reason"]) == ("needs_check", "no answer, and the ledger keeps no log to look in")
    north.ok("quarter_sweep", "ctl")
    assert sweeps(north)["SW-3"]["status"] == "needs_check" and ledger.transfers() == asked  # never sent again

    north.govern("sweep_resolve", {"sweep": "SW-3", "block": 77})  # a person found it on the ledger, in block 77
    assert sweeps(north)["SW-3"]["status"] == "sent" and held(north, "ROOT") == KEEP
    ledger.shows(capital.cid, FIRST + 2 * AGAIN)  # where it arrived
    north.ok("quarter_sweep", "ctl")  # reported at the next sweep
    confirmed_at_the_capital(capital, north, "SW-3")
    sweep = sweeps(north)["SW-3"]
    assert (sweep["status"], sweep["block"]) == ("booked", "77")
    assert held(north, "ROOT") == KEEP and held(capital, "GENERAL") == FIRST + 2 * AGAIN  # once on each side
    assert len(sweeps(capital, quarter=north.cid)) == 3 and ledger.transfers() == asked


def test_a_sweep_still_unknown_after_23_hours_needs_a_check_and_a_person_settles_it(net, capital, north, ledger, people):
    ledger.answers(mock_ledger.candid_ok_nat(1))
    fund(north, people)
    ledger.stop()
    into_the_next_epoch(net, north)
    assert sweeps(north)["SW-4"]["status"] == "sending"

    net.wait(23 * HOUR)
    north.ok("quarter_sweep", "ctl")
    assert sweeps(north)["SW-4"]["status"] == "needs_check"
    ledger.start()
    north.ok("quarter_sweep", "ctl")  # it is never sent again
    assert sweeps(north)["SW-4"]["status"] == "needs_check" and held(capital, "GENERAL") == FIRST + 2 * AGAIN

    north.govern("sweep_resolve", {"sweep": "SW-4", "block": 9})  # a person found it on the ledger, in block 9
    assert sweeps(north)["SW-4"]["status"] == "sent" and held(north, "ROOT") == KEEP
    ledger.shows(capital.cid, FIRST + 3 * AGAIN)  # where it arrived
    north.ok("quarter_sweep", "ctl")  # reported at the next sweep
    confirmed_at_the_capital(capital, north, "SW-4")
    assert (sweeps(north)["SW-4"]["status"], sweeps(north)["SW-4"]["block"]) == ("booked", "9")
    assert held(capital, "GENERAL") == FIRST + 3 * AGAIN


def test_a_transfer_older_than_the_ledgers_window_needs_a_check_at_once_and_resolves_as_failed(net, capital, north, ledger,
                                                                                               people):
    ledger.answers(mock_ledger.candid_err_too_old())
    fund(north, people)
    into_the_next_epoch(net, north)
    assert sweeps(north)["SW-5"]["status"] == "needs_check"

    north.govern("sweep_resolve", {"sweep": "SW-5"})  # the ledger holds no such transfer
    assert sweeps(north)["SW-5"]["status"] == "failed"
    assert held(north, "ROOT") == KEEP + PAID and held(capital, "GENERAL") == FIRST + 3 * AGAIN


def test_a_ledger_that_answers_a_transfer_with_duplicate_applied_it_in_that_block(net, capital, north, ledger):
    """The answer that names the block of a transfer the ledger applied already: the sweep is sent, in that block, and
    booked once on each side. ROOT holds what the refused sweep before left in it."""
    ledger.answers(mock_ledger.candid_err_duplicate(88))
    ledger.shows(capital.cid, FIRST + 4 * AGAIN)
    asked = ledger.transfers()
    into_the_next_epoch(net, north)
    confirmed_at_the_capital(capital, north, "SW-6")
    sweep = sweeps(north)["SW-6"]
    assert (sweep["status"], sweep["block"], sweep["amount"]) == ("booked", "88", str(AGAIN)), sweep
    assert ledger.transfers() == asked + 1
    assert held(north, "ROOT") == KEEP and held(capital, "GENERAL") == FIRST + 4 * AGAIN
