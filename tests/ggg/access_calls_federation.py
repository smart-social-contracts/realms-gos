"""The calls of access_table.md for Domain 9, quarters and federation, and the operations Realms GOS adds about
quarters, the host, the frontend, the journal, signatures, the codex's sync and installs, census letters, the IT team,
index conversion, invoice collection and orchestration: ``{row: (setup, args, department)}`` (see
access_calls_identity.py).

Most of these work only on a capital, on a quarter or with another canister answering. The scene, which every module
shares, keeps the realm independent, so each ``setup`` makes the world its call needs in a few rows: this realm a
quarter of CAPITAL (``on_quarter``) or the capital of QUARTER (``on_capital``), and the other canisters played by
``fake_chain.peer``. ``made`` keeps the ids a setup makes, for the arguments of its call."""

from datetime import datetime, timezone

import fake_chain
from api import treasury
from core import journal_signing, op
from ggg import (FederalVote, Follower, InstallJob, Invoice, Member, Membership, MemberRealm, Quarter, Realm, Sweep,
                 SyncSource, VerifierRequest)
from kit import later, ok
from signing_kit import management
from test_identity_verifiers import REGISTRY, VERIFIER, registry, result
from test_treasury import LEDGER, balance_reply, ledger_ok, one_item

CAPITAL = "agora-capital"  # the capital this realm is a quarter of, in the calls made on a quarter
QUARTER = "north"  # this realm's quarter, in the calls made on a capital
SOUTH = "south"  # another quarter of CAPITAL, which a member of this quarter moves to
FOLLOWER = "harbor-capital"  # a realm that takes legislation from this one
CONDUCTOR, BATON, FRONTEND = "casals-conductor", "casals-baton", "realm-frontend"
RECORD = {"Record": {"url": "https://laws.example.org/record.json", "checksum": "sha256:" + "a" * 64}}
ACTION = {"op": "governance_update", "args": {"voting_window": 5 * 86400}}
DAY = 86400
FY = {"period": "FY2026", "starts_at": 1_767_225_600, "ends_at": 1_798_761_600}  # holds the scene's clock
made = {}


# -- the worlds -------------------------------------------------------------------------------------------------------

def on_quarter(**answers):
    """This realm a quarter of CAPITAL, which answers ``answers``; the capital and SOUTH are known here through sync."""
    r = Realm["1"]
    r.is_quarter, r.is_capital, r.federation_realm_id = True, False, CAPITAL
    Quarter(id=CAPITAL, name="Capital", index=0, status="active")
    Quarter(id=SOUTH, name="South", index=2, status="active")
    return fake_chain.peer(CAPITAL, **answers)


def on_capital(**answers):
    """This realm the capital of QUARTER, registered by the administrators and reporting, which answers ``answers``."""
    ok("quarter_register", "ctl", quarter=QUARTER, name="North")
    ok("quarter_report", QUARTER, population=3)
    return fake_chain.peer(QUARTER, **answers)


def ok_reply(**out):
    return {"ok": True, **out}


def today():
    """The day of the realm's clock, as the journal names it (the scene's realm keeps UTC)."""
    return datetime.fromtimestamp(fake_chain.now(), timezone.utc).strftime("%Y-%m-%d")


def closed_day():
    """Yesterday, closed and made into a document of the journal by the realm's hourly sweep, which signs nothing. The
    management canister gives the realm's public key, which the document's text names."""
    management()
    made["day"] = today()
    later(DAY)
    op.run(journal_signing.sweep())


# -- quarters ---------------------------------------------------------------------------------------------------------

def synced_quarter():
    """A quarter whose capital answers its sync with the directory, the codex and its index."""
    rows = [{"id": cid, "name": cid, "index": n, "status": "active", "population": 3, "codex_id": "",
             "codex_version": "", "last_sync": 0} for n, cid in enumerate((CAPITAL, fake_chain.SELF, SOUTH))]
    on_quarter(quarter_sync=ok_reply(directory=rows, codex={"id": "", "version": ""}, index=1))


def needing_check():
    """A sweep of this quarter's ROADS fund whose ledger transfer had no answer within the ledger's window."""
    on_quarter()
    Sweep(id="SW-1", quarter=fake_chain.SELF, fund="ROADS", symbol="REALM", into="ROADS", rule="ROADS:REALM",
          to={"owner": CAPITAL, "subaccount": None}, epoch=0, amount=500, fee=10, created_at=fake_chain.now(),
          status="needs_check")


def reported_sweep():
    """This realm the capital of QUARTER, whose rule sweeps the quarter's ROADS into its own, and which QUARTER reported
    its sweep SW-1 to before the ledger showed it."""
    on_capital()
    ok("treasury_configure", "ctl", config={"sweep": [{"fund": "ROADS", "symbol": "REALM", "into": "ROADS", "keep": 0}]})
    ok("quarter_sweep_report", QUARTER, **SWEPT)


def moving_to_south():
    on_quarter(quarter_home=ok_reply())  # the capital keeps the realm's directory of homes
    fake_chain.peer(SOUTH, federation_message=ok_reply(member="moved"))


def moves_under_way():
    """This realm a quarter, and each member the columns call as on the move to SOUTH, which has not answered: the
    capital's directory still has them living here."""
    on_quarter(quarter_home=ok_reply(quarter=fake_chain.SELF))
    for who in ("alice", "banned", "officer", "other-officer", "root-officer", "frank"):
        member = Member[who]
        member.moving_to, member.moving_since = SOUTH, fake_chain.now()


def on_casals():
    """A capital that knows the Casals conductor and stand it runs on, whose conductor grows the stand."""
    on_capital()
    r = Realm["1"]
    r.manifest_data = {**r.manifest_data, "casals": {"conductor_canister_id": CONDUCTOR, "casals_stand": "agora"}}
    fake_chain.peer(CONDUCTOR, stand_grow=ok_reply(name="agora", members=["agora-quarter-2"]))


def joinable_capital():
    """The capital this independent realm joins answers its realm_info, in this realm's own currency."""
    r = Realm["1"]
    profile = {"timezone": r.timezone, "accounting_currency": r.accounting_currency,
               "accounting_currency_decimals": r.accounting_currency_decimals}
    fake_chain.peer(CAPITAL, realm_info=ok_reply(realm=profile))


# -- federal votes ----------------------------------------------------------------------------------------------------

def federation_voting():
    on_capital(federation_message=ok_reply(proposal="P-1"))


def open_vote():
    """A federal vote Alice proposed on the capital, open in QUARTER."""
    federation_voting()
    made["vote"] = ok("federal_vote_propose", "alice", title="A shorter voting window", action=ACTION)["vote"]


def decided_vote():
    """An open federal vote whose quarter reported its leg, past its deadline: anyone may ask for it to be decided."""
    open_vote()
    v = FederalVote[made["vote"]]
    leg = {"vote": v.id, "outcome": "passed", "yes": 2, "no": 0, "abstain": 0, "eligible": 3, "hash": v.hash}
    ok("quarter_report", QUARTER, population=3, leg=leg)
    later(8 * DAY)


def the_vote():
    return {"vote": made["vote"]}


# -- links ------------------------------------------------------------------------------------------------------------

def record_source():
    SyncSource(id=RECORD["Record"]["url"], checksum=RECORD["Record"]["checksum"], name="Laws", status="active")


def follower_answers():
    fake_chain.peer(FOLLOWER, link_notify=ok_reply(status="requested"))


def active_follower():
    Follower(id=FOLLOWER, status="active")
    follower_answers()


def info(name):
    """A realm's realm_info, as the other realm of a link reads it."""
    return {"ok": True, "realm": {"name": name}, "sync_sources": [], "memberships": []}


def membership_answers():
    """The realm whose capital is CAPITAL, which this one asks to be a member of: it answers and takes the notice."""
    fake_chain.peer(CAPITAL, realm_info=info("Capital"), link_notify=ok_reply(status="requested"))


def active_membership():
    Membership(id=CAPITAL, name="Capital", status="active")
    membership_answers()


def member_answers():
    """FOLLOWER, a realm that asks to be a member of this one: it answers and takes the notice."""
    fake_chain.peer(FOLLOWER, realm_info=info("Harbor"), link_notify=ok_reply(status="requested"))


def active_member():
    MemberRealm(id=FOLLOWER, name="Harbor", status="active")
    member_answers()


def done_job():
    InstallJob(id="J-1", step="done", status="done", started_at=fake_chain.now(),
               change_list={"url": "https://example.org/realms-package.json", "checksum": "sha256:" + "c" * 64})


def accepted_follower():
    """This realm voted to accept FOLLOWER, whose own vote is not in yet: the link is requested."""
    Follower(id=FOLLOWER, status="requested")


# -- identity relays on the capital -----------------------------------------------------------------------------------

def trusting_capital():
    """A capital that trusts a passport verifier, which makes requests from 7 and has answered request 7."""
    on_capital()
    Realm["1"].identity_verifiers = [VERIFIER]
    registry(**{"7": result(7)})


def asked_for_north():
    trusting_capital()
    VerifierRequest(id=f"{REGISTRY}:7", quarter=QUARTER, issuer=VERIFIER["issuer"], made_at=fake_chain.now())


def capitals_invite():
    on_capital()
    made["code"] = ok("invite_create", "ctl", profile="member", max_uses=1)["invite"]["code"]


def capital_journal():
    """A quarter whose capital answers for its journal's issue of today."""
    issue = {"realm": "Agora", "day": today(), "entries": []}
    on_quarter(journal_issue=ok_reply(issued=True, capital=CAPITAL, issue=issue))


# -- codex, installs and the IT team ----------------------------------------------------------------------------------

def staged_job():
    """A quarter's install job that staged the codex its capital announced, whose switch time has come."""
    on_quarter()
    InstallJob(id="J-1", step="wait", status="running", started_at=fake_chain.now(),
               staged={"announced": {"at": fake_chain.now() - 60, "capital": CAPITAL}})


def paused_job():
    InstallJob(id="J-1", step="fetch_chapters", status="paused", started_at=fake_chain.now())


def it_team_with_previous_codex():
    """Infrastructure, the IT admin team, under the default policy of 1 of 1; a codex that replaced another, both
    installed by the administrators under a trust policy that takes code the marketplace did not approve."""
    from test_codex import SOURCE, manifest

    ok("realm_configure_trust_policy", "ctl", require_marketplace_approval=False)
    for version in ("1.0.0", "1.1.0"):
        ok("codex_install", "ctl", manifest=manifest(version), source=SOURCE)
    ok("it_team_set", "ctl", department="Infrastructure")


def baton():
    r = Realm["1"]
    r.manifest_data = {**r.manifest_data, "casals": {"baton_canister_id": BATON}}
    fake_chain.peer(BATON, submit_approval=ok_reply(approved=True))


def frontend():
    """The realm's own frontend, which keeps the prefixes it is asked to pin and lists them."""
    Realm["1"].frontend_canister_id = FRONTEND
    pins = []

    def pin(arg):
        prefix = arg.split('"')[1]
        if prefix not in pins:
            pins.append(prefix)
        return "()"

    fake_chain.peer(FRONTEND, pin_directory=pin,
                    list_pinned_directories=lambda _: "(vec { " + "; ".join(f'"{p}"' for p in pins) + " })")


# -- invoices paid before the realm moved payments itself -------------------------------------------------------------

def billed(amount):
    """An invoice to Alice, in the fiscal period that holds the clock: one another module's scene opened, or FY2026."""
    if treasury.period_at(fake_chain.now()) is None:
        ok("period_open", "ctl", **FY)
    return ok("invoice_create", "ctl", payer="alice", amount=amount, symbol="REALM", items=one_item(amount))["invoice"]


def paid_before_collection():
    """An invoice of 120 paid and booked as the release before collection did: ROOT credited the whole amount and the
    money left in the invoice's own account, which the ledger shows; the ledger moves it."""
    inv = Invoice[billed(120)]
    root = treasury.source_fund()
    treasury.post(treasury.period(), [("asset", "cash", 120, 0, root), ("revenue", "invoice", 0, 120, root)],
                  "REALM", f"payment of {inv.id}", invoice=inv, user="alice")
    inv.status, inv.payment = "paid", {"received": 120, "subaccount": treasury.pay_to(inv)}
    made["invoice"] = inv.id
    balance_reply(120)
    ledger_ok(tx=60)


def stuck_on_a_fee_change():
    """An invoice of 120 paid, booked with the ledger fee of 10, whose move failed; the token's fee is now 12."""
    made["invoice"] = billed(120)
    balance_reply(120)
    fake_chain.state["replies"][(LEDGER, "icrc1_transfer")] = Exception("canister stopped")
    ok("invoice_check", "alice", invoice=made["invoice"])
    ok("token_register", "ctl", symbol="REALM", ledger=LEDGER, fee=12)
    ok("invoice_check", "alice", invoice=made["invoice"])
    ledger_ok(tx=80)


def invoice(**extra):
    return lambda: {"invoice": made["invoice"], **extra}


# A quarter's sweep as it reports it once its ledger gave a block (api.sweeps.report).
SWEPT = {"id": "SW-1", "quarter": QUARTER, "fund": "ROADS", "symbol": "REALM", "into": "ROADS",
         "to": {"owner": fake_chain.SELF, "subaccount": None}, "epoch": 0, "amount": 500, "fee": 10,
         "created_at": 1_790_000_000, "block": 18, "status": "sent"}

# The calls that only a registered quarter (QUARTER), the capital at the other side of a link (FOLLOWER) or the host
# makes have none of the columns as their caller: their arguments are those that caller sends.
CALLS = {
    # Domain 9
    "quarter_directory": (on_capital, {}, None),
    "join_targets": (on_capital, {}, None),
    "quarter_sync": (synced_quarter, {}, None),
    "quarter_report": (on_capital, {"population": 4}, None),
    "quarter_sweep": (synced_quarter, {}, None),
    "quarter_sweep_report": (on_capital, SWEPT, None),
    "sweep_resolve": (needing_check, {"sweep": "SW-1"}, "Infrastructure"),
    "sweep_confirm": (reported_sweep, {"sweep": f"{QUARTER}/SW-1"}, None),  # the capital's id of the quarter's sweep
    "sweep_list": (needing_check, {}, None),
    "quarter_register": (None, {"quarter": QUARTER, "name": "North"}, "Administration"),
    "quarter_deregister": (on_capital, {"quarter": QUARTER}, "Administration"),
    "quarter_configure": (on_capital, {"quarter": QUARTER, "status": "suspended"}, "Administration"),
    "quarter_secede": (lambda: on_quarter(federation_message=ok_reply()), {}, "Administration"),
    "quarter_join_federation": (joinable_capital, {"capital": CAPITAL}, "Administration"),
    "self_change_quarter": (moving_to_south, {"quarter": SOUTH}, None),
    "move_cancel": (moves_under_way, {}, None),
    "quarter_home": (on_capital, {"step": "claim", "users": ["alice"]}, None),
    "home_conflicts": (on_capital, {}, "Civil Registry"),
    "federal_vote_propose": (federation_voting, {"title": "A shorter voting window", "action": ACTION}, None),
    "federal_vote_cancel": (open_vote, the_vote, "Administration"),
    "federal_vote_finalize": (decided_vote, the_vote, None),
    "federal_vote_list": (open_vote, {}, None),
    "federation_message": (lambda: on_capital(federation_message=ok_reply()),
                           {"topic": "codex", "body": {"id": "agora", "version": "1.5.0"}}, None),
    "follower_list": (active_follower, {}, None),
    "sync_source_add": (None, {"source": RECORD, "name": "Laws"}, "Administration"),
    "sync_source_remove": (record_source, {"source": RECORD}, "Administration"),
    "follower_accept": (follower_answers, {"follower": FOLLOWER}, "Administration"),
    "follower_remove": (active_follower, {"follower": FOLLOWER}, "Administration"),
    "follower_report": (active_follower, {"layers": [], "compliance": "compliant", "population": 40}, None),
    "link_notify": (accepted_follower, {"side": "follower", "status": "active"}, None),
    "membership_add": (membership_answers, {"realm": CAPITAL, "name": "Capital"}, "Administration"),
    "membership_remove": (active_membership, {"realm": CAPITAL}, "Administration"),
    "member_realm_accept": (member_answers, {"member": FOLLOWER}, "Administration"),
    "member_realm_remove": (active_member, {"member": FOLLOWER}, "Administration"),
    "member_realm_report": (active_member, {"population": 40}, None),
    "membership_vote_cast": (active_membership, {"realm": CAPITAL, "vote": "FV-1"}, "Administration"),
    "membership_vote_list": (active_membership, {}, None),
    "install_job": (done_job, {"job": "J-1"}, None),
    "package_seal": (None, {"url": "https://example.org/realms-package.json", "checksum": "sha256:" + "c" * 64}, None),
    "member_realm_list": (None, {}, None),
    # spec.md §5
    "codex_switch_staged": (staged_job, {"job": "J-1"}, None),
    "orchestration_decide": (baton, {"action_id": "17", "decision": "approve"}, None),
    "journal_issue": (None, {}, None),
    "signature_proof": (closed_day, lambda: {"kind": "journal", "subject": made["day"]}, None),
    "journal_sign": (closed_day, lambda: {"day": made["day"]}, None),
    "journal_capital_issue": (capital_journal, {}, None),
    "quarter_identity_request": (trusting_capital, {"issuer": VERIFIER["issuer"], "kind": "passport"}, None),
    "quarter_identity_answer": (asked_for_north, {"issuer": VERIFIER["issuer"], "kind": "passport", "request": 7},
                                None),
    "realm_image": (None, {"image": "logo_url"}, None),
    "realm_numbers": (None, {}, None),
    "host_registry": (None, {"registry": "realm-registry"}, None),
    "host_join_screen": (None, {"text": "# Before you join\nBe kind.\n☐ I am kind."}, None),
    "join_screen": (None, {}, None),
    "quarter_add": (on_casals, {"name": "South"}, "Administration"),
    "quarter_extension_call": (lambda: on_capital(extension_call=ok_reply(result={"running": True})),
                               {"quarter": QUARTER, "extension": "demo_simulator", "function": "toggle",
                                "args": {"enabled": True}}, "Administration"),
    "quarter_invite_redeem": (capitals_invite, lambda: {"code": made["code"], "user": "newcomer"}, None),
    "identity_invite_create": (None, {"record": "C-1042"}, "Civil Registry"),
    "census_record_get": (None, {"record": "C-1042"}, "Civil Registry"),
    "realm_configure_infrastructure": (None, {"marketplace_canister_id": "realm-marketplace"}, "Administration"),
    "frontend_pin": (frontend, {}, None),
    "realm_export": (None, {"entity": "Department"}, None),
    "codex_install_resume": (paused_job, {"job": "J-1"}, None),
    "it_team_set": (None, {"department": "Infrastructure"}, "Administration"),
    "codex_revert_fast": (it_team_with_previous_codex, {}, "Infrastructure"),
    "codex_check_config": (None, {"interval": 12}, None),
    "codex_check_now": (None, {}, None),
    "codex_views": (None, {}, None),
    "codex_releases_found": (None, {}, None),
    "db_convert_indexes": (None, {}, None),
    "invoice_collect": (paid_before_collection, invoice(), "Administration"),
    "invoice_fee_rebook": (stuck_on_a_fee_change, invoice(fee=12, difference=2), "Administration"),
}
