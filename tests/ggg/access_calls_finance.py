"""The calls of access_table.md for Domain 4 (finance), Domain 5 (assets) and Domain 8 (procurement):
``{row: (setup, args, department)}``, as in access_calls_identity.

The scene adds what most finance calls stand on: the fiscal years FY2025 and FY2026 (now lies in FY2026), an adopted
FY2025 budget of ROOT, an allocation rule that sends half of every payment into ROOT on to ROADS, one paid invoice that
funds both, and one pending invoice. The rest is made by each row's ``setup``, so that no other group's call meets it:
budgets of FY2026, tenders, parcels, a licensed clinic, tax policies, loans.

Some calls act on what is the caller's own (an invoice, a payout account, a bid): they act for ``coop``, an
organization every column's caller administers, so one set of arguments is each caller's own."""

import fake_chain
import world
from api.procurement import seal
from core.ratio import PERCENT
from ggg import Codex, Department, Organization
from kit import ok
from test_assets import RX, metadata_reply, order
from test_taxes import RESIDENCE, REVENUE

DAY = 86400
LEDGER = "realm-ledger"  # world.build's REALM token
FY2025 = {"period": "FY2025", "starts_at": 1_735_689_600, "ends_at": 1_767_225_600}
FY2026 = {"period": "FY2026", "starts_at": 1_767_225_600, "ends_at": 1_798_761_600}
FY2027 = {"period": "FY2027", "starts_at": 1_798_761_600, "ends_at": 1_830_297_600}
RUBRIC = {"price": 60 * PERCENT, "quality": 40 * PERCENT}
COOP = ("alice", "officer", "other-officer", "root-officer", "frank", "ctl")  # each column's caller but the outsiders
HOME = "871f1d489ffffff"  # an h3 cell, a member's home
made = {}  # the ids the scene and the setups create, for the arguments that name them


# -- what the calls stand on ------------------------------------------------------------------------------------------

def ledger_answers(balance=1_000_000):
    """The REALM ledger answers: every transfer goes through, and an invoice's account holds ``balance``. Set by the
    calls that reach the ledger only, as the replies outlive the scene."""
    replies = fake_chain.state["replies"]
    replies[(LEDGER, "icrc1_transfer")] = "(variant { Ok = 18_234 : nat })"
    replies[(LEDGER, "icrc1_balance_of")] = f"({balance:_} : nat)"
    replies[(LEDGER, "force_transfer")] = "(variant { Ok = 7 : nat })"
    replies[(LEDGER, "freeze_account")] = "(variant { Ok = 8 : nat })"


def bill(payer, amount):
    """An invoice of one item, as the treasury bills it."""
    items = [{"concept": "market stall", "amount": amount}]
    return ok("invoice_create", "ctl", payer=payer, amount=amount, items=items, reason="Permit:market-stall")["invoice"]


def draft(fund, category, planned, period="FY2026"):
    return ok("budget_draft", "ctl", fund=fund, period=period, category=category, kind="expense",
              planned=planned)["budget"]


def scene():
    kept = dict(fake_chain.state["replies"])
    ledger_answers(1_000_010)
    for period in (FY2025, FY2026):
        ok("period_open", "ctl", **period)
    draft("ROOT", "operations", 200_000, period="FY2025")
    ok("budget_propose", "ctl", period="FY2025", fund="ROOT")
    rule = ok("allocation_rule_draft", "ctl", source_fund="ROOT", rules=[{"fund": "ROADS", "share": 50 * PERCENT}])
    ok("allocation_rule_propose", "ctl", rule=rule["rule"])
    ok("treasury_configure", "ctl", config={"auto_allocate": True})
    ok("invoice_check", "alice", invoice=bill("alice", 1_000_010))  # ROOT and ROADS gain 500 000 each
    made["pending"] = bill("alice", 2_500)
    fake_chain.state["replies"].clear()  # another group's call meets none of these answers
    fake_chain.state["replies"].update(kept)


def adopted():
    """An adopted FY2026 budget line of ROADS. Made here, not in the scene: an adopted budget is exhaustive, and would
    refuse another group's payment from ROADS in a category it has no line for."""
    made["line"] = draft("ROADS", "transfer", 1_000_000)
    ok("budget_propose", "ctl", period="FY2026", fund="ROADS")


def coop():
    """``coop``, an organization each column's caller administers."""
    Organization["coop"] or Organization(id="coop", description="Agora Works, a cooperative", admins=list(COOP))


def coop_invoice():
    coop()
    made["invoice"] = bill("Organization:coop", 3_000)
    ledger_answers(3_000)


def coop_account():
    coop()
    made["account"] = ok("payment_account_add", "alice", organization="coop", network="ICP", address="coop-wallet",
                         symbol="REALM")["account"]


def scheduled():
    """A payment from ROADS to BuildCo, due in a week."""
    ledger_answers()
    made["transfer"] = ok("transfer_create", "ctl", fund="ROADS", to="buildco", amount=1_000,
                          due_at=fake_chain.now() + 7 * DAY)["transfer"]


def bank():
    ok("external_add", "ctl", external="bank-a", name="Bank A", kind="lender", channel="manual")


def loan():
    bank()
    made["loan"] = ok("loan_create", "ctl", lender="bank-a", amount=500_000, term={"count": 10, "unit": "year"},
                      rate=3_200_000, fund="ROADS")["loan"]


def tax_policy(adopt=True):
    made["policy"] = ok("tax_policy_draft", "ctl", document={"symbol": "REALM"}, taxes=[RESIDENCE, REVENUE],
                        description="Agora taxes")["policy"]
    if adopt:
        ok("tax_policy_propose", "ctl", policy=made["policy"])


def payroll():
    ok("position_edit", "ctl", position="infrastructure.planning_officer", salary=4_000)  # Carla's seat
    ledger_answers()


# -- procurement: a tender of Infrastructure, taken as far as each call needs -----------------------------------------

STAGES = ("draft", "open", "bid", "close", "reveal", "score")


def tender(until, lots=()):
    """Tender T of Infrastructure (Carla), up to the stage ``until``: BuildCo (Bob) bids 48 000, on the lot ``north``
    when the tender has lots."""
    now, steps = fake_chain.now(), STAGES[:STAGES.index(until) + 1]
    more = {"lots": [{"id": lot, "title": f"{lot.title()} section"} for lot in lots]} if lots else {}
    t = made["tender"] = ok("tender_create", "carla", title="Bike lane works", requester="Infrastructure",
                            opens_at=now, closes_at=now + 30 * DAY, rubric=RUBRIC, **more)["tender"]
    lot = {"lot": lots[0]} if lots else {}
    if "open" in steps:
        ok("tender_open", "carla", tender=t)
    if "bid" in steps:
        made["bid"] = ok("bid_submit", "bob", tender=t, vendor="buildco", payload_ref=f"vetkey:buildco:{t}",
                         payload_hash=seal(48_000, "n1"), **lot)["bid"]
    if "close" in steps:
        fake_chain.state["now"] = now + 30 * DAY  # a tender with bids closes at its closing time
        ok("tender_close", "carla", tender=t)
    if "reveal" in steps:
        ok("bids_reveal", "carla", tender=t, openings={made["bid"]: {"price": 48_000, "nonce": "n1"}})
    if "score" in steps:
        ok("bid_score", "carla", bid=made["bid"], scores={"price": 9, "quality": 8})


def at(until, lots=()):
    return lambda: tender(until, lots)


def coop_bid():
    tender("open")
    coop()
    made["bid"] = ok("bid_submit", "alice", tender=made["tender"], vendor="coop", payload_ref="vetkey:coop",
                     payload_hash=seal(51_000, "n2"))["bid"]


def open_for_coop():
    tender("open")
    coop()


# -- assets: parcels, and credentials of Clinic B ----------------------------------------------------------------------

def parcel(owner="mallory"):
    made["land"] = ok("land_register", "ctl", owner=owner, x=12, y=40, width=3, height=2, kind="residential")["land"]


def zoned():
    parcel()
    ok("zone_define", "ctl", zone="riverside", name="Riverside", kind="district")


def disputed():
    """Mallory's parcel, which a court gave to Dana (verdict V-91)."""
    parcel()
    made["order"] = "Verdict:" + order(made["land"], plaintiff="dana", defendant="User:mallory", n=91)


def mintable():
    parcel()
    ok("nft_token_register", "ctl", symbol="LAND", canister="land-ledger", transferable=True)
    fake_chain.state["replies"][("land-ledger", "mint")] = "(variant { Ok = 4_412 : nat })"


def frozen():
    parcel()
    ok("land_freeze", "ctl", land=made["land"], reason="ownership dispute")


def home():
    ok("zone_set", "alice", zone=HOME, name="Home", kind="residential")


def clinic():
    """Clinic B, licensed by Health, issues prescriptions under the codex's schema RX from the seat of a physician.
    The officer holds such a seat too: the realm signs a credential only from a seat at the issuing organization."""
    ok("nft_token_register", "ctl", symbol="CRED", canister="cred-ledger", transferable=False,
       required_license="health")
    Codex(id="agora", status="active", manifest={"credentials": {RX: {
        "license": "health", "positions": ["clinic-b.physician"], "collection": "CRED", "public": ["class"],
        "after_license": "void"}}})
    for method in ("mint", "freeze_token"):
        fake_chain.state["replies"][("cred-ledger", method)] = "(variant { Ok = 4_412 : nat })"
    world.person("hector")
    world.seat("health.licensing", "hector", Department["Health"], "license.issue")
    lic = ok("entitlement_apply", "dr-ana", kind="health", holder="Organization:clinic-b",
             department="Health")["entitlement"]
    ok("entitlement_decide", "hector", entitlement=lic, approve=True)
    world.seat("clinic-b.physician", "officer", Organization["clinic-b"])


def prescription():
    return {"schema": RX, "holder": "alice", "organization": "clinic-b", "subject": "Contract:C-88",
            "payload_hash": "sha256:9f2c", "payload_ref": "user:alice:rx-88", "fields": {"class": "antibiotic"},
            "expires_at": fake_chain.now() + 30 * DAY}


def issued():
    clinic()
    made["header"] = ok("credential_issue", "dr-ana", **prescription())["header"]
    fake_chain.state["replies"][("cred-ledger", "icrc7_token_metadata")] = metadata_reply(made["header"])


def of(**names):
    """Arguments naming what a setup made: ``of(tender="tender")`` is ``{"tender": made["tender"]}``."""
    return lambda: {key: made[name] for key, name in names.items()}


def plus(names, **fixed):
    return lambda: {**{key: made[name] for key, name in names.items()}, **fixed}


CALLS = {
    # Domain 4: finance
    "treasury_view": (None, {}, None),
    "ledger_view": (None, {"fund": "ROADS"}, None),
    "report_view": (lambda: made.update(report=ok("report_issue", "ctl", period="FY2025")["report"]),
                    of(report="report"), None),
    "loan_list": (loan, {}, None),
    "treasury_configure": (None, {"config": {"epoch": "quarterly"}}, "Administration"),
    "token_register": (None, {"symbol": "ckUSDC", "ledger": "ckusdc-ledger", "decimals": 6, "fee": 10_000},
                       "Administration"),
    "token_set_active": (None, {"symbol": "REALM", "active": True}, "Administration"),
    "nft_token_register": (None, {"symbol": "LAND", "canister": "land-ledger", "name": "Agora parcels",
                                  "transferable": True}, "Administration"),
    "transfer_create": (ledger_answers, {"fund": "ROADS", "to": "buildco", "amount": 1_000,
                                         "description": "Bike lane survey"}, "Infrastructure"),
    "transfer_revert": (scheduled, plus({"transfer": "transfer"}, reason="works postponed"), "Infrastructure"),
    "transfer_pay": (scheduled, of(transfer="transfer"), "Infrastructure"),
    "transfer_list": (scheduled, {"fund": "ROADS"}, None),
    "invoice_create": (None, {"payer": "alice", "amount": 2_500, "items": [{"concept": "market stall", "amount": 2_500}],
                              "reason": "Permit:market-stall"}, None),
    "invoice_check": (coop_invoice, of(invoice="invoice"), None),
    "my_invoices": (None, {}, None),
    "invoice_refresh": (lambda: ledger_answers(2_500), of(invoice="pending"), None),
    "invoice_item_add": (None, plus({"invoice": "pending"}, item={"concept": "late fee", "amount": 100}), None),
    "fund_create": (None, {"fund": "HEALTH", "name": "Health fund", "kind": "special_revenue",
                           "department": "Health"}, "Administration"),
    "period_open": (None, FY2027, "Administration"),
    "period_close": (None, {"period": "FY2025"}, "Administration"),
    "budget_draft": (None, {"fund": "ROADS", "period": "FY2026", "category": "materials", "kind": "expense",
                            "planned": 50_000}, "Infrastructure"),
    "budget_propose": (lambda: draft("ROADS", "materials", 50_000), {"period": "FY2026", "fund": "ROADS"},
                       "Infrastructure"),
    "budget_extend": (None, {"period": "FY2026"}, None),
    "budget_amend": (adopted, plus({"budget": "line"}, planned=1_200_000), "Infrastructure"),
    "budget_stage": (adopted, plus({"budget": "line"}, reserve=10_000), "Infrastructure"),
    "budget_list": (adopted, {"period": "FY2026"}, None),
    "allocation_rule_draft": (None, {"source_fund": "ROOT", "rules": [{"fund": "ROADS", "share": 40 * PERCENT}]},
                              "Administration"),
    "allocation_rule_propose": (
        lambda: made.update(rule=ok("allocation_rule_draft", "ctl", source_fund="ROOT",
                                    rules=[{"fund": "ROADS", "share": 40 * PERCENT}])["rule"]),
        of(rule="rule"), "Administration"),
    "payroll_run": (payroll, {"department": "Infrastructure", "period": "2026-09"}, "Infrastructure"),
    "loan_create": (bank, {"lender": "bank-a", "amount": 500_000, "term": {"count": 10, "unit": "year"},
                           "rate": 3_200_000, "fund": "ROADS"}, "Administration"),
    "loan_repay": (loan, plus({"loan": "loan"}, amount=50_000), None),
    "report_issue": (None, {"period": "FY2026"}, None),
    "tax_policy_draft": (None, {"document": {"symbol": "REALM"}, "taxes": [RESIDENCE, REVENUE],
                                "description": "Agora taxes"}, "Administration"),
    "tax_policy_propose": (lambda: tax_policy(adopt=False), of(policy="policy"), "Administration"),
    "tax_assess": (tax_policy, {"period": "2026"}, None),
    "tax_declare": (tax_policy, {"period": "2026-Q3", "base": "revenue", "amount": 182_000 * 10**8}, None),
    "payment_account_add": (None, {"network": "ICP", "address": "payee-wallet", "symbol": "REALM",
                                   "label": "Savings"}, None),
    "payment_account_remove": (coop_account, plus({"account": "account"}, organization="coop"), None),
    "token_force_transfer": (ledger_answers, {"symbol": "REALM", "amount": 500, "from": "mallory", "to": "dana",
                                              "reason": "court order CASE-12"}, "Administration"),
    "token_freeze": (ledger_answers, {"symbol": "REALM", "account": "mallory", "reason": "court order CASE-12"},
                     "Administration"),
    # Domain 5: assets
    "land_list": (parcel, {}, None),
    "land_map": (parcel, {"x": 10, "y": 35, "w": 10, "h": 10}, None),
    "credential_verify": (issued, plus({"header": "header"}), None),
    "land_register": (None, {"owner": "alice", "x": 12, "y": 40, "width": 3, "height": 2, "kind": "residential"},
                      "Administration"),
    "land_zone_set": (zoned, plus({"land": "land"}, zones=["riverside"]), "Administration"),
    "land_transfer": (disputed, plus({"land": "land", "order": "order"}, to="dana"), "Administration"),
    "land_mint_nft": (mintable, of(land="land"), None),
    "land_assess": (parcel, plus({"land": "land"}, value=180_000, area=600, reference="CAD-2026-114"), None),
    "land_freeze": (parcel, plus({"land": "land"}, reason="ownership dispute"), None),
    "land_unfreeze": (frozen, of(land="land"), None),
    "zone_define": (None, {"zone": "riverside", "name": "Riverside", "kind": "district"}, "Administration"),
    "zone_set": (None, {"zone": HOME, "name": "Home", "kind": "residential"}, None),
    "zone_clear": (home, {"zone": HOME}, None),
    "credential_issue": (clinic, prescription, None),
    "credential_revoke": (issued, {"schema": RX, "organization": "clinic-b", "token_id": 4412,
                                   "reason": "issued in error"}, None),
    # Domain 8: procurement
    "tender_list": (at("draft"), {}, None),
    "tender_get": (at("open"), of(tender="tender"), None),
    "tender_create": (None, lambda: {"title": "Bike lane works", "requester": "Infrastructure",
                                     "opens_at": fake_chain.now(), "closes_at": fake_chain.now() + 30 * DAY,
                                     "rubric": RUBRIC}, "Infrastructure"),
    "tender_open": (at("draft"), of(tender="tender"), "Infrastructure"),
    "tender_close": (at("open"), of(tender="tender"), "Infrastructure"),
    "tender_cancel": (at("open"), of(tender="tender"), "Infrastructure"),
    "bid_submit": (open_for_coop, lambda: {"tender": made["tender"], "vendor": "coop", "payload_ref": "vetkey:coop",
                                           "payload_hash": seal(51_000, "n2")}, None),
    "bid_withdraw": (coop_bid, of(bid="bid"), None),
    "bids_reveal": (at("close"), lambda: {"tender": made["tender"],
                                          "openings": {made["bid"]: {"price": 48_000, "nonce": "n1"}}},
                    "Infrastructure"),
    "bid_score": (at("reveal"), plus({"bid": "bid"}, scores={"price": 9, "quality": 8}), "Infrastructure"),
    "tender_award": (at("score"), of(tender="tender"), "Infrastructure"),
    "tender_lot_void": (at("reveal", lots=("north", "south")), plus({"tender": "tender"}, lot="south",
                                                                    reason="no bid"), "Infrastructure"),
    "tender_notice": (at("draft"), plus({"tender": "tender"}, journal="realm", ref="Gazette 12/2026"),
                      "Infrastructure"),
}
