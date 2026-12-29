"""``__shell__``, the terminal ``basilisk-toolkit shell`` opens, on the real wasm (tests/ggg/canister_methods.md): a
controller's Python runs in the canister itself. The alpha release refuses anyone else; once the shell is open, theirs
runs in the sandbox with their own permissions, and only for a holder of ``shell.execute``."""

import mock_ledger
import pytest
from ic.candid import Types, decode, encode
from ic.principal import Principal
from pic import CONTROLLER, Canister
from test_delegation_groups import ok

MARK = "from core import chain\nchain._shell_probe = {who!r}\nprint('ran')"
READ = "from core import chain\nprint(getattr(chain, '_shell_probe', 'nobody'))"
TAX = 2500


@pytest.fixture(scope="module")
def realm(wasm_of, people):
    """A launched realm where Alice and Bob hold the console, Alice may also create departments, and an invoice of
    ``TAX`` waits for Bob, which the ledger says is paid. The shell is opened once it has refused both and an admin."""
    realm = Canister(wasm_of("production"), installer=people["installer"])
    ctl, founder = people["ctl"], people["founder"]
    ok(realm, "setup_step", people["installer"], step="install", network="local", founder=founder)
    ok(realm, "setup_step", founder, step="realm", name="Agora", open_registration=True)
    ok(realm, "setup_step", founder, step="trust_policy", require_marketplace_approval=False)
    ok(realm, "setup_step", founder, step="tokens", accounting_currency="DEMO", accounting_currency_decimals=2)
    ok(realm, "token_register", ctl, symbol="DEMO", ledger=mock_ledger.install(realm.pic, TAX), decimals=2)
    realm.launch(founder)
    ok(realm, "profile_create", ctl, profile="console", allowed_to=["shell.execute"])
    ok(realm, "profile_create", ctl, profile="mayor", allowed_to=["org.create"])
    for who, profiles in (("alice", ("console", "mayor")), ("bob", ("console",)), ("mallory", ())):
        ok(realm, "realm_join", people[who])
        for profile in profiles:
            ok(realm, "role_assign", ctl, user=people[who], profile=profile)
    ok(realm, "invoice_create", ctl, payer=people["bob"], amount=TAX, items=[{"concept": "City tax", "amount": TAX}])
    ok(realm, "role_assign", ctl, user=founder, profile="admin")
    realm.alpha = {who: shell_as(realm, people[who], "1 + 1") for who in ("alice", "bob", "founder")}
    realm.alpha["controller"] = shell_as(realm, CONTROLLER, "print(1 + 1)")
    realm.shell("from api import setup\nsetup.ALPHA_RELEASE = False")
    return realm


def shell_as(realm, sender, code):
    """What ``__shell__`` prints for ``sender``."""
    realm.pic.set_sender(Principal.from_str(sender))
    reply = realm.pic.update_call(realm.id, "__shell__", encode([{"type": Types.Text, "value": code}]))
    return decode(bytes(reply))[0]["value"].rstrip("\n")


def test_the_alpha_release_answers_only_a_controller(realm):
    refusal = "Forbidden: only a person who controls this realm's canister can use the shell in the alpha release"
    assert realm.alpha == {"alice": refusal, "bob": refusal, "founder": refusal, "controller": "2"}


@pytest.mark.parametrize("who, refusal", [("anonymous", "Unauthenticated: sign in first"),
                                          ("mallory", "Forbidden: shell needs shell.execute")])
def test_the_shell_refuses_whoever_does_not_hold_the_console_and_runs_nothing_of_theirs(realm, people, who, refusal):
    sender = Principal.anonymous().to_str() if who == "anonymous" else people[who]
    assert shell_as(realm, sender, MARK.format(who=who)) == refusal
    assert shell_as(realm, CONTROLLER, READ) != who


@pytest.mark.parametrize("name, args", [("role_revoke", {"profile": "console"}),
                                        ("user_set_status", {"status": "suspended", "reason": "debt"}),
                                        ("user_set_status", {"status": "banned", "reason": "fraud"})])
def test_the_shell_refuses_whoever_no_longer_holds_the_console(realm, people, name, args):
    carol = Principal.self_authenticating(f"carol {args}".encode()).to_str()
    ok(realm, "realm_join", carol)
    ok(realm, "role_assign", people["ctl"], user=carol, profile="console")
    assert shell_as(realm, carol, "1 + 1") == "2"
    ok(realm, name, people["ctl"], user=carol, **args)
    assert shell_as(realm, carol, MARK.format(who="carol")).startswith("Forbidden: shell")
    assert shell_as(realm, CONTROLLER, READ) != "carol"


def test_the_shell_runs_a_controllers_code_in_the_canister(realm):
    assert shell_as(realm, CONTROLLER, MARK.format(who="controller")) == "ran"
    assert shell_as(realm, CONTROLLER, READ) == "controller"


def test_two_people_share_the_realms_records_and_nothing_else(realm, people):
    alice, bob = people["alice"], people["bob"]
    line = "ggg.department_create(department='Parks')['department']"
    assert shell_as(realm, bob, line) == "Forbidden: department_create needs org.create"
    assert shell_as(realm, alice, line) == "'Parks'"
    assert shell_as(realm, bob, "'Parks' in [d['id'] for d in ggg.department_list()['departments']]") == "True"
    assert shell_as(realm, alice, "note = 'mine'") == "" and shell_as(realm, alice, "note") == "'mine'"
    assert shell_as(realm, bob, "note").startswith("NameError")


def test_a_payment_checked_on_the_ledger_from_the_console_is_booked_once(realm, people):
    bob = people["bob"]
    shell_as(realm, bob, "tax = ggg.my_invoices()['invoices'][0]")
    made = "p = ggg.proposal_create(title='Benches')\nprint(ggg.invoice_check(invoice=tax['id'])['status'])"
    assert shell_as(realm, bob, made) == "paid"
    assert shell_as(realm, bob, "[p['title'] for p in ggg.proposal_list()['proposals']]") == "['Benches']"


@pytest.mark.parametrize("code", [
    "open('/note', 'w').write('x')", "open('/note')", "import os\nos.listdir('/')", "import io\nio.FileIO('/note', 'w')",
    "from core import chain", "from api import setup", "import basilisk", "import _basilisk_ic", "import _basilisk_sandbox",
    "import sys\nsys.modules['core.chain']", "rpc('other')"])
def test_a_console_reaches_no_file_and_nothing_of_the_canister(realm, people, code):
    out = shell_as(realm, people["bob"], code + "\nprint('reached')")
    print(out)
    assert "Error" in out and "reached" not in out, out


def test_a_payment_stays_booked_when_the_rest_of_the_code_fails(realm, people):
    bob = people["bob"]
    invoice = ok(realm, "invoice_create", people["ctl"], payer=bob, amount=TAX, items=[{"concept": "Fee", "amount": TAX}])
    code = f"print(ggg.invoice_check(invoice={invoice['invoice']!r})['status'])\nwhile True: pass"
    with pytest.raises(Exception, match=r"budget.*done, so do not send them again: invoice_check \(1\)"):
        shell_as(realm, bob, code)
    events = realm.call("events", {"op": "invoice_check"}, sender=people["ctl"], query=True)["events"]
    assert len([e for e in events if invoice["invoice"] in str(e["args"])]) == 1
    status = f"[i['status'] for i in ggg.my_invoices()['invoices'] if i['id'] == {invoice['invoice']!r}]"
    assert shell_as(realm, bob, status) == "['paid']"


def test_code_inside_code_is_refused_so_waits_do_not_multiply(realm, people):
    out = shell_as(realm, people["bob"], "ggg.shell(code='1')")
    assert "a console runs code for the person who sends it" in out


@pytest.mark.parametrize("code", ["x = 10**5000", "x = [[0] * 30_000]", "raise SystemExit", "x = 'a' * 5_000_000",
                                  "type(ggg).__getattr__.__globals__['repr'] = lambda v: 'x' * 30_000", "print('\\ud800')",
                                  "print('\\U0001f600' * 1_000_000)"])
def test_a_console_still_answers_after_what_could_break_it(realm, people, code):
    shell_as(realm, people["alice"], code)
    shell_as(realm, people["alice"], "0")
    assert shell_as(realm, people["alice"], "1 + 1") == "2"


def test_code_that_never_ends_is_stopped_and_changes_nothing(realm, people):
    bob = people["bob"]
    with pytest.raises(Exception, match="budget"):
        shell_as(realm, bob, "ggg.proposal_create(title='Endless')\nwhile True: pass")
    assert "Endless" not in shell_as(realm, bob, "[p['title'] for p in ggg.proposal_list()['proposals']]")


def test_what_a_line_of_the_console_costs(realm, people, costs):
    for what, code in (("nothing", "1"), ("one read", "ggg.proposal_list()['next']")):
        before = realm.pic.get_cycles_balance(realm.id)
        shell_as(realm, people["bob"], code)
        costs.report(f"cycles of a console line with {what}", before - realm.pic.get_cycles_balance(realm.id))
