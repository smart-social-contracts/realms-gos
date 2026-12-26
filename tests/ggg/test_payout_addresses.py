"""The realm pays only valid account ids. A payout account's address is the text of a principal, checked when it is
saved and again when a payment is sent; every principal a ledger call names is written into it as one quoted text.
A payment whose payee has no valid account id fails on its own, its money back in its fund, and the others are paid."""

import pytest

import fake_chain
import world
from api import crypto, treasury
from core import ic_keys, signing
from core.db import Fail
from ggg import Organization, PaymentAccount, Position, Proposal, Token, Transfer
from kit import call, later, ok, rows
from test_treasury import LEDGER, allocate, funds, ledger_ok, payouts, receive, setup_finance

# Addresses that are not valid account ids, so not accepted: text with quotes and Candid after a principal, a phrase,
# nothing, capital letters, a principal followed by a line break, a Bitcoin address.
NOT_ACCOUNT_IDS = [
    'aaaaa-aa"; subaccount = null }; amount = 999990 : nat; fee = null; memo = null; '
    'from_subaccount = null; created_at_time = null }) //',
    "alice wallet",
    "",
    "Alice-Wallet",
    "aaaaa-aa\n",
    "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa",
]
QUOTED = NOT_ACCOUNT_IDS[0]
ALICE_PAYS, CLINIC_PAYS = "r7inp-6aaaa-aaaaa-aaabq-cai", "rrkah-fqaaa-aaaaa-aaaaq-cai"  # principals somebody spends from
LOST = [("aaaaa-aa", "the management canister"), ("2vxsx-fae", "the anonymous principal")]


def saved_by_an_earlier_release(owner, address, symbol="REALM"):
    """A payout account as a release that did not check addresses could have stored it."""
    return PaymentAccount(id=f"PA-{PaymentAccount.count() + 1}", owner=owner, network="ICP", address=address,
                          symbol=symbol)


def ledger_calls(method):
    return [c for c in fake_chain.state["calls"] if c[1] == method]


@pytest.mark.parametrize("address", NOT_ACCOUNT_IDS)
def test_a_payout_address_that_is_not_a_valid_account_id_is_not_saved(address):
    setup_finance()
    accounts = PaymentAccount.count()
    out = call("payment_account_add", "alice", network="ICP", address=address, symbol="REALM")
    assert out["kind"] == "invalid_argument" and "not a valid account id" in out["error"], out
    assert "enter the principal of the account that should receive the token" in out["error"]
    out = call("payment_account_add", "bob", organization="buildco", network="ICP", address=address, symbol="REALM")
    assert "not a valid account id" in out["error"] and PaymentAccount.count() == accounts


def test_a_delegate_cannot_prepare_a_payout_address_that_is_not_a_valid_account_id():
    setup_finance()
    ok("delegation_grant", "alice", delegate="claude-conn", groups=["payout"], expires_in=86_400)
    accounts = PaymentAccount.count()
    out = call("payment_account_add", "claude-conn", on_behalf_of="alice", network="ICP", address=QUOTED,
               symbol="REALM")
    assert out["kind"] == "invalid_argument" and "not a valid account id" in out["error"], out
    assert ok("action_list", "alice")["actions"] == [] and PaymentAccount.count() == accounts


def test_a_payout_address_that_is_a_principal_is_saved_and_paid():
    setup_finance()
    receive(10_000)
    ledger_ok()
    ok("payment_account_add", "alice", network="ICP", address=ALICE_PAYS, symbol="REALM")
    ok("payment_account_add", "dr-ana", organization="clinic-b", network="ICP", address=CLINIC_PAYS, symbol="REALM")
    assert ok("transfer_create", "ctl", fund="ROOT", to="alice", amount=100)["status"] == "completed"
    assert f'owner = principal "{ALICE_PAYS}"' in payouts()[-1][2]
    assert ok("transfer_create", "ctl", fund="ROOT", to="Organization:clinic-b", amount=100)["status"] == "completed"
    assert f'owner = principal "{CLINIC_PAYS}"' in payouts()[-1][2]


def test_a_payee_whose_saved_address_is_not_valid_is_refused_when_the_payment_is_made_out():
    setup_finance()
    receive(10_000)
    ledger_ok()
    saved_by_an_earlier_release("User:alice", QUOTED)
    held, before = funds()["ROOT"], len(payouts())
    out = call("transfer_create", "ctl", fund="ROOT", to="alice", amount=100)
    assert out["kind"] == "invalid_argument" and "not a valid account id" in out["error"], out
    assert (Transfer.count(), funds()["ROOT"], len(payouts())) == (0, held, before)


def roads_decided_by_vote():
    """ROADS holds 1,000, and Infrastructure decides its payments by Carla's vote, a proposal each."""
    depts = setup_finance()
    allocate(ROADS=100)
    receive(1_000)
    world.grant(depts["Infrastructure"], "transfer.create")
    world.policy(depts["Infrastructure"], 1, 1, quorum=1)
    ledger_ok()


def test_a_proposal_to_pay_an_address_that_is_no_longer_valid_fails_without_paying():
    roads_decided_by_vote()
    saved = ok("payment_account_add", "alice", network="ICP", address=ALICE_PAYS, symbol="REALM")["account"]
    p = ok("transfer_create", "carla", fund="ROADS", to="alice", amount=100)["proposal"]
    PaymentAccount[saved].address = QUOTED  # as only an earlier release, or a hand on the database, could write it
    before, held = len(payouts()), funds()["ROADS"]
    ok("proposal_vote", "carla", proposal=p, choice="yes")
    assert Proposal[p].status == "failed" and "not a valid account id" in Proposal[p].result["error"]
    assert (Transfer.count(), len(payouts()), funds()["ROADS"]) == (0, before, held)


def test_a_payee_with_no_payout_account_yet_can_be_voted_a_payment_and_is_paid_at_the_one_it_adds():
    roads_decided_by_vote()
    Organization(id="Build Co", description="a contractor whose name is not a principal", admins=["bob"])
    p = ok("transfer_create", "carla", fund="ROADS", to="Organization:Build Co", amount=100)["proposal"]
    ok("payment_account_add", "bob", organization="Build Co", network="ICP", address=CLINIC_PAYS, symbol="REALM")
    ok("proposal_vote", "carla", proposal=p, choice="yes")
    assert Proposal[p].status == "executed" and Proposal[p].result["status"] == "completed"
    assert f'owner = principal "{CLINIC_PAYS}"' in payouts()[-1][2]


def test_a_payment_to_a_payee_with_no_valid_account_id_fails_on_its_own_and_gives_the_money_back():
    setup_finance()
    receive(10_000)
    ledger_ok()
    Organization(id="Build Co", description="a contractor whose name is not a principal", admins=["bob"])
    held, before = funds()["ROOT"], len(payouts())
    out = ok("transfer_create", "ctl", fund="ROOT", to="Build Co", amount=100)
    assert out["status"] == "failed" and "not a valid account id" in out["error"], out
    assert Transfer[out["transfer"]].status == "failed" and len(payouts()) == before and funds()["ROOT"] == held
    assert ok("transfer_create", "ctl", fund="ROOT", to="bob", amount=100)["status"] == "completed"


def test_a_scheduled_payment_to_an_address_that_became_invalid_fails_clearly_and_gives_the_money_back():
    setup_finance()
    receive(10_000)
    ledger_ok()
    saved = ok("payment_account_add", "alice", network="ICP", address=ALICE_PAYS, symbol="REALM")["account"]
    held = funds()["ROOT"]
    t = ok("transfer_create", "ctl", fund="ROOT", to="alice", amount=100, due_at=fake_chain.now() + 86_400)["transfer"]
    assert funds()["ROOT"] < held  # the payment is owed: its fund has set it aside
    PaymentAccount[saved].address = QUOTED
    later(86_400)
    before = len(payouts())
    out = ok("transfer_pay", "ctl", transfer=t)
    assert out["status"] == "failed" and "not a valid account id" in out["error"], out
    assert Transfer[t].status == "failed" and len(payouts()) == before
    assert funds()["ROOT"] == held


def seat_two_salaries():
    """Infrastructure pays carla and dana 2,000 each from ROADS, which holds 10,000."""
    depts = setup_finance()
    allocate(ROADS=100)
    receive(10_000)
    world.seat("infrastructure.surveyor", "dana", depts["Infrastructure"])
    Position["infrastructure.planning_officer"].salary = Position["infrastructure.surveyor"].salary = 2_000
    ledger_ok()


def test_one_payee_with_no_valid_address_fails_its_own_payment_and_the_rest_of_a_payroll_is_paid():
    seat_two_salaries()
    saved_by_an_earlier_release("User:carla", QUOTED)
    ok("payment_account_add", "dana", network="ICP", address=ALICE_PAYS, symbol="REALM")
    before, held = len(payouts()), funds()["ROADS"]
    out = ok("payroll_run", "bob", department="Infrastructure", period="2026-11")
    by_status = {r["status"]: r for r in out["transfers"]}
    assert sorted(by_status) == ["completed", "failed"], out
    assert "not a valid account id" in by_status["failed"]["error"]
    assert len(payouts()) == before + 1 and f'owner = principal "{ALICE_PAYS}"' in payouts()[-1][2]
    assert funds()["ROADS"] == held - 2_000 - Token["REALM"].fee  # the failed salary and its fee are back in the fund


def test_a_payroll_of_members_with_no_payout_account_is_paid_at_their_own_principals():
    seat_two_salaries()
    out = ok("payroll_run", "bob", department="Infrastructure", period="2026-11")
    assert [r["status"] for r in out["transfers"]] == ["completed", "completed"]
    sent = " ".join(c[2] for c in payouts())
    assert 'owner = principal "carla"' in sent and 'owner = principal "dana"' in sent


@pytest.mark.parametrize("field", ["from", "to"])
def test_a_court_ordered_move_names_two_principals(field):
    setup_finance()
    fake_chain.state["replies"][(LEDGER, "force_transfer")] = "(variant { Ok = 7 : nat })"
    accounts = {"from": "alice", "to": "mallory", field: QUOTED}
    out = call("token_force_transfer", "ctl", symbol="REALM", amount=5, reason="CASE-12", **accounts)
    assert out["kind"] == "invalid_argument" and "not a valid account id" in out["error"], out
    assert not ledger_calls("force_transfer") and Transfer.count() == 0


def test_a_court_ordered_move_between_principals_is_sent():
    setup_finance()
    fake_chain.state["replies"][(LEDGER, "force_transfer")] = "(variant { Ok = 7 : nat })"
    out = ok("token_force_transfer", "ctl", symbol="REALM", amount=5, reason="CASE-12",
             **{"from": "alice", "to": "mallory"})
    assert out["status"] == "completed"
    sent = ledger_calls("force_transfer")[0][2]
    assert 'from = record { owner = principal "alice"' in sent and 'to = record { owner = principal "mallory"' in sent


def test_freezing_names_a_principal():
    setup_finance()
    fake_chain.state["replies"][(LEDGER, "freeze_account")] = "(variant { Ok = 8 : nat })"
    out = call("token_freeze", "ctl", symbol="REALM", account=QUOTED, reason="CASE-12")
    assert out["kind"] == "invalid_argument" and "not a valid account id" in out["error"], out
    assert not ledger_calls("freeze_account")
    ok("token_freeze", "ctl", symbol="REALM", account="mallory", reason="CASE-12")
    assert 'owner = principal "mallory"' in ledger_calls("freeze_account")[0][2]


def test_an_account_is_written_with_its_principal_quoted(monkeypatch):
    assert treasury.account(ALICE_PAYS) == f'record {{ owner = principal "{ALICE_PAYS}"; subaccount = null }}'
    for address in NOT_ACCOUNT_IDS:
        with pytest.raises(Fail, match="not a valid account id"):
            treasury.account(address)
    # Even a text that got past the check would stay one quoted text.
    monkeypatch.setattr(fake_chain, "is_principal", lambda text: True)
    assert treasury.account('a"; amount = 9 : nat; //') == \
        'record { owner = principal "a\\"; amount = 9 : nat; //"; subaccount = null }'


def test_the_payments_of_a_realm_whose_payees_have_valid_account_ids_are_unchanged():
    setup_finance()
    receive(10_000)
    ledger_ok()
    out = ok("transfer_create", "ctl", fund="ROOT", to="User:bob", amount=100)
    assert out["status"] == "completed" and rows(Transfer)[-1].to == "User:bob"
    assert 'owner = principal "bob"' in payouts()[-1][2]


@pytest.mark.parametrize("key", ['ab"; input = blob "00', "abc", "", "zz"])
def test_a_transport_public_key_is_whole_bytes_in_hex(key):
    world.build()
    out = call("crypto_derive_key", "alice", transport_public_key=key)
    assert out["kind"] == "invalid_argument" and "transport_public_key is hex" in out["error"], out
    assert not ledger_calls("vetkd_derive_key")
    fake_chain.state["replies"][("aaaaa-aa", "vetkd_derive_key")] = '(record { encrypted_key = blob "\\02" })'
    ok("crypto_derive_key", "alice", transport_public_key="beef")
    assert ledger_calls("vetkd_derive_key")[0][2].endswith('transport_public_key = blob "\\be\\ef" })')


def test_the_names_of_the_realms_keys_are_written_as_quoted_text(monkeypatch):
    monkeypatch.setattr(ic_keys, "key_name", lambda: 'key_1"; x = "y')
    assert 'name = "key_1\\"; x = \\"y"' in crypto.key_id()
    assert 'name = "key_1\\"; x = \\"y"' in signing.key_args("journal", 'key_1"; x = "y')


@pytest.mark.parametrize("name", ["aaaaa-aa", "2vxsx-fae", "User:alice", "Follower:north", "Organization:acme", "a:b"])
def test_a_new_organization_takes_no_principal_and_no_reference_as_its_name(name):
    """An organization's name is its own: a principal, or text a reference reads as another kind, would let it stand
    where a person or another record is named."""
    setup_finance()
    world.profile("org-admin", "organization.add", "organization.edit")
    world.person("dr-ana", "org-admin")
    out = call("organization_register", "dr-ana", organization=name)
    assert not out["ok"] and "cannot be an organization's name" in out["error"], out
    assert Organization["id", name] is None
    assert ok("organization_register", "dr-ana", organization="acme-works")["organization"] == "acme-works"


def test_an_organization_stored_under_a_users_id_never_takes_that_users_payments():
    """Stored before such names were refused: an organization named alice, with its own payout account. A payment to
    alice, bare or as User:alice, goes to Alice; only one written Organization:alice pays the organization, as before."""
    setup_finance()
    receive(10_000)
    ledger_ok()
    Organization(id="alice", description="named after a member, before names were checked", admins=["mallory"])
    ok("payment_account_add", "mallory", organization="alice", network="ICP", address="mallory", symbol="REALM")
    for to in ("alice", "User:alice"):
        assert ok("transfer_create", "ctl", fund="ROOT", to=to, amount=100)["status"] == "completed"
        assert 'owner = principal "alice"' in payouts()[-1][2], to
        assert "mallory" not in treasury.payees({"to": to, "symbol": "REALM"})
    assert ok("transfer_create", "ctl", fund="ROOT", to="Organization:alice", amount=100)["status"] == "completed"
    assert 'owner = principal "mallory"' in payouts()[-1][2]
    assert "mallory" in treasury.payees({"to": "Organization:alice", "symbol": "REALM"})


def test_a_salary_goes_to_the_seat_holders_own_account_whatever_organization_shares_their_id():
    seat_two_salaries()
    Organization(id="carla", description="named after a member, before names were checked", admins=["mallory"])
    ok("payment_account_add", "mallory", organization="carla", network="ICP", address="mallory", symbol="REALM")
    out = ok("payroll_run", "bob", department="Infrastructure", period="2026-11")
    assert [r["status"] for r in out["transfers"]] == ["completed", "completed"]
    sent = " ".join(c[2] for c in payouts())
    assert 'owner = principal "carla"' in sent and "mallory" not in sent


@pytest.mark.parametrize("address, what", LOST, ids=["management canister", "anonymous principal"])
def test_an_address_where_money_would_be_lost_is_never_saved(address, what):
    setup_finance()
    accounts = PaymentAccount.count()
    out = call("payment_account_add", "alice", network="ICP", address=address, symbol="REALM")
    assert out["kind"] == "invalid_argument" and what in out["error"] and "would be lost" in out["error"], out
    assert PaymentAccount.count() == accounts


@pytest.mark.parametrize("address, what", LOST, ids=["management canister", "anonymous principal"])
def test_a_payment_to_where_money_would_be_lost_is_refused_when_it_is_made_out(address, what):
    setup_finance()
    receive(10_000)
    ledger_ok()
    saved_by_an_earlier_release("User:bob", address)
    held, before = funds()["ROOT"], len(payouts())
    for to in (address, "bob"):
        out = call("transfer_create", "ctl", fund="ROOT", to=to, amount=100)
        assert out["kind"] == "invalid_argument" and what in out["error"], (to, out)
    assert (Transfer.count(), funds()["ROOT"], len(payouts())) == (0, held, before)


@pytest.mark.parametrize("address, what", LOST, ids=["management canister", "anonymous principal"])
def test_a_scheduled_payment_to_where_money_would_be_lost_fails_on_its_own_and_gives_the_money_back(address, what):
    setup_finance()
    receive(10_000)
    ledger_ok()
    saved = ok("payment_account_add", "alice", network="ICP", address=ALICE_PAYS, symbol="REALM")["account"]
    held = funds()["ROOT"]
    t = ok("transfer_create", "ctl", fund="ROOT", to="alice", amount=100, due_at=fake_chain.now() + 86_400)["transfer"]
    PaymentAccount[saved].address = address  # as only an earlier release, or a hand on the database, could write it
    later(86_400)
    before = len(payouts())
    out = ok("transfer_pay", "ctl", transfer=t)
    assert out["status"] == "failed" and what in out["error"], out
    assert Transfer[t].status == "failed" and len(payouts()) == before and funds()["ROOT"] == held


def test_what_a_refusal_says_of_an_address_names_no_real_principal_as_an_example():
    setup_finance()
    out = call("payment_account_add", "alice", network="ICP", address=NOT_ACCOUNT_IDS[-1], symbol="REALM")
    assert "groups of letters and digits joined by dashes" in out["error"] and "aaaaa-aa" not in out["error"], out
    Organization(id="Build Co", description="a contractor whose name is not a principal", admins=["bob"])
    receive(10_000)
    ledger_ok()
    out = ok("transfer_create", "ctl", fund="ROOT", to="Build Co", amount=1)
    assert out["status"] == "failed" and "aaaaa-aa" not in out["error"], out

