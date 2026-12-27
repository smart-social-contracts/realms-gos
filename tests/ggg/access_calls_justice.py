"""The calls of access_table.md for Domain 6 (entitlements, procedures, filings), Domain 7 (justice) and Domain 10
(codex, notifications, audit, tasks): ``{row: (setup, args, department)}``.

``setup`` (or None) runs after the caller is placed and before the call; ``args`` is a record or a function that gives
one; ``department`` is where the officer sits: the one the call belongs to (None: Finance, for a call no department
decides). The scene is world.build's running example, launched, with what ``scene`` adds.

Where an operation lets only one side act (the filer, the holder, a party, a judge sitting on the case, the creator of
a task), the officer is that side: the setup makes them so, as the realm would (they file, they are appointed and
assigned), and the other columns meet the operation's own check."""

import fake_chain
import world
from core import layered_codex as store
from core import legislation
from ggg import Department, LayeredCodex, Realm, Verdict
from kit import later, ok

DAY = 86400
ID = {}  # what the scene made, by name
CHAPTER = "from realms.legislation import above\n\nclass Tax(above('tax')):\n    pass\n"
CODEX = "from ggg_sdk import hook\n\n\n@hook\ndef init(args):\n    return {}\n"
FINE = {"target": "Organization:buildco", "kind": "fine", "amount": 500, "symbol": "REALM"}


def trial(claimant, respondent, title, judge=True, verdict=None, issue=False, penalties=()):
    """A dispute ``claimant`` files against ``respondent``, which Judge Elena accepts into the first-instance court:
    with ``judge`` she is assigned to it, with ``verdict`` she drafts that decision, with ``issue`` she issues it.
    Returns (case, verdict)."""
    d = ok("dispute_file", claimant, respondent=respondent, title=title)["dispute"]
    case = ok("dispute_accept", "elena", dispute=d, court=ID["north"])["case"]
    v = None
    if judge:
        ok("case_assign", "ctl", case=case, judge=ID["elena"])
    if verdict:
        v = ok("verdict_draft", "elena", case=case, decision=verdict, penalties=list(penalties))["verdict"]
    if issue:
        ok("verdict_issue", "elena", verdict=v)
    return case, v


def scene():
    # The permit desk of Infrastructure decides the applications the scene and the setups make.
    world.person("hector")
    world.seat("infrastructure.permits", "hector", Department["Infrastructure"], "license.issue", "license.revoke")
    world.person("ruth")
    ok("procedure_define", "ctl", kind="building_permit", initiated_by="the applicant", department="Infrastructure",
       decision_deadline={"count": 3, "unit": "month"}, silence="negative")
    # A parking permit is offered: its holder accepts it within ten days, by paying the fee.
    ok("procedure_define", "ctl", kind="parking_permit", initiated_by="the applicant", department="Infrastructure",
       acceptance={"count": 10, "unit": "day"})
    ID["applied"] = ok("entitlement_apply", "alice", kind="building_permit", subject="Garage on plot 12")["entitlement"]
    ID["active"] = ok("entitlement_apply", "alice", kind="building_permit", subject="Shed on plot 12")["entitlement"]
    ok("entitlement_decide", "hector", entitlement=ID["active"], approve=True)
    ID["request"] = ok("request_file", "alice", kind="petition", subject="Street lighting on Elm Street",
                       body="DOC-petition-1", department="Civil Registry")["request"]
    ID["filing"] = f"Request:{ID['request']}"
    ok("filing_message", "bob", filing=ID["filing"], body="Received; we will look into it")

    ID["appeals"] = ok("court_create", "ctl", name="Agora Appeals Court", operator="Department:Justice",
                       level="appellate")["court"]
    ID["north"] = ok("court_create", "ctl", name="North First Instance Court", operator="Department:Justice",
                     parent=ID["appeals"])["court"]
    ID["elena"] = ok("judge_appoint", "ctl", user="elena", court=ID["north"], specialization="civil")["judge"]
    ID["ruth"] = ok("judge_appoint", "ctl", user="ruth", court=ID["appeals"])["judge"]
    ID["dispute"] = ok("dispute_file", "alice", respondent="mallory", title="Noise at night")["dispute"]
    ID["dispute_infra"] = ok("dispute_file", "alice", respondent="Department:Infrastructure",
                             title="Building permit refused unfairly")["dispute"]
    ID["case_new"], _ = trial("bob", "mallory", "Fence on the boundary", judge=False)
    ID["case"], ID["draft"] = trial("alice", "mallory", "Damaged fence", verdict="Mallory repairs the fence")
    ID["evidence"] = ok("evidence_submit", "alice", case=ID["case"], ref="vetkey:alice:photos",
                        hash="sha256:9f2c")["evidence"]
    # A case against a department: whoever holds a seat in Infrastructure acts for a party to it.
    ID["case_infra"], _ = trial("alice", "Department:Infrastructure", "Road closure without notice")
    _, ID["verdict_infra"] = trial("alice", "Department:Infrastructure", "Drainage works on Elm Street",
                                   verdict="The works are annulled", issue=True)
    _, ID["verdict"] = trial("alice", "Organization:buildco", "Bike lane left unfinished",
                             verdict="BuildCo finishes the lane and pays a fine", issue=True, penalties=[FINE])
    _, appealed = trial("alice", "mallory", "Parking on the pavement", verdict="Claim dismissed", issue=True)
    ID["appeal"] = ok("appeal_file", "alice", verdict=appealed, grounds_ref="vetkey:alice:grounds")["appeal"]
    ID["contract"] = ok("contract_create", "ctl", title="Bike lane works", kind="works",
                        parties=["Department:Infrastructure", "Organization:buildco"])["contract"]

    ID["chapter"] = store.store_chapter(store.checksum(CHAPTER), CHAPTER).sha256
    ok("external_add", "ctl", external="bulletin", name="Official Bulletin", kind="journal", channel="manual")
    ID["dispatch"] = ok("notification_send", "ctl", recipient="External:bulletin", title="Ordinance 3/2026")["dispatch"]


# -- setups: the officer is the side the operation lets act ----------------------------------------------------------

def officer_applies(kind):
    def setup():
        e = ok("entitlement_apply", "officer", kind=kind, subject="Plot 7")["entitlement"]
        ok("entitlement_decide", "hector", entitlement=e, approve=True)
        ID["officers"] = e
    return setup


def officer_requests():
    ID["officers"] = ok("request_file", "officer", kind="petition", subject="A bench in the park", body="DOC-bench",
                        department="Civil Registry")["request"]
    banned_files()


def banned_files():
    """The banned member filed a request of their own before the ban."""
    ID["banned"] = ok("request_file", "banned", kind="petition", subject="A crossing at the school",
                      body="DOC-crossing", department="Civil Registry")["request"]


def officer_disputes():
    ID["officers"] = ok("dispute_file", "officer", respondent="mallory", title="Hedge over the path")["dispute"]


def officer_sits():
    """The officer is a judge of the first-instance court, assigned to the case in trial."""
    judge = ok("judge_appoint", "ctl", user="officer", court=ID["north"])["judge"]
    ok("case_assign", "ctl", case=ID["case"], judge=judge)


def officer_sits_on_appeals():
    ok("judge_appoint", "ctl", user="officer", court=ID["appeals"])


def appeal_window_passed():
    later(15 * DAY)


def verdict_final():
    later(15 * DAY)
    ok("verdict_finalize", "elena", verdict=ID["verdict"])


def officer_notified():
    ok("notification_send", "ctl", recipient="User:officer", title="Your permit is ready")


def officer_schedules():
    ID["task"] = ok("task_schedule", "officer", op="profile_update", args={"nickname": "Officer"},
                    at=fake_chain.now() + DAY)["task"]


def manifest(version):
    return {"id": "access", "version": version, "codex_api_version": 2, "capabilities": [], "hooks": ["init"]}


def pinned(*versions):
    """The admins allowlist the code of these versions (I-EXT-3): the realm requires the marketplace's approval, which
    no canister gives here."""
    from api.codex import digest_of

    pins = [f"sha256:{digest_of(manifest(v), CODEX)}" for v in versions]
    ok("realm_configure_trust_policy", "ctl", trusted_approvers=list(Realm["1"].trusted_approvers or []) + pins)


def codex_trusted():
    pinned("1.0.0")


def codex_installed():
    pinned("1.0.0")
    ok("codex_install", "ctl", manifest=manifest("1.0.0"), source=CODEX)


def codex_replaced():
    pinned("1.0.0", "1.1.0")
    ok("codex_install", "ctl", manifest=manifest("1.0.0"), source=CODEX)
    ok("codex_install", "ctl", manifest=manifest("1.1.0"), source=CODEX)


def codex_waiting():
    """A layered codex installed and checked but not yet in force, as an install leaves it (test_codex.waiting_codex):
    no operation makes one without fetching its chapters from another canister."""
    sha256 = ID["chapter"]
    chapters = {"town/tax": {"source": "town", "version": None, "sha256": sha256, "vouched_by": "town",
                             "route": "https", "fetched_at": fake_chain.now(), "url": "https://example.test/tax.py",
                             "size": len(CHAPTER)}}
    ID["waiting"] = LayeredCodex(id=store.codex_id(["town"], {"tax": ["town"]}, chapters), layers=["town"],
                                 layer_paths={"tax": ["town"]}, chapters=chapters, status="pending",
                                 installed_at=fake_chain.now()).id


def fresh_runtime(setup=None):
    """The legislation runtime as a new heap has it, then ``setup``: the scene restore puts back the rows but not the
    runtime, which a codex_activate cell leaves running the codex it activated."""
    def run():
        legislation.load(None)
        legislation._state.update(codex=legislation.UNKNOWN)
        if setup:
            setup()
    return run


def officers_entitlement():
    return {"entitlement": ID["officers"]}


CALLS = {
    # Domain 6: entitlements, procedures, filings
    "entitlement_list": (None, {"kind": "building_permit"}, "Infrastructure"),
    "entitlement_verify": (None, lambda: {"entitlement": ID["active"]}, "Infrastructure"),
    "procedure_list": (None, {}, None),
    "request_get": (officer_requests, lambda who: {"request": ID["banned" if who == "banned" else "officers"]}, None),
    "request_list": (None, {}, "Civil Registry"),
    "request_list [one department]": (None, {"department": "Civil Registry"}, "Civil Registry"),
    "filing_messages": (banned_files, lambda who: {"filing": f"Request:{ID['banned']}" if who == "banned"
                                                   else ID["filing"]}, "Civil Registry"),
    "entitlement_apply": (None, {"kind": "building_permit", "subject": "Porch on plot 3"}, None),
    "entitlement_accept": (officer_applies("parking_permit"), officers_entitlement, None),
    "entitlement_renew": (officer_applies("building_permit"), officers_entitlement, None),
    "entitlement_decide": (None, lambda: {"entitlement": ID["applied"], "approve": True}, "Infrastructure"),
    "entitlement_suspend": (None, lambda: {"entitlement": ID["active"]}, "Infrastructure"),
    "entitlement_revoke": (None, lambda: {"entitlement": ID["active"]}, "Infrastructure"),
    "procedure_define": (None, {"kind": "market_stall", "initiated_by": "the applicant",
                                "department": "Infrastructure"}, "Administration"),
    "request_file": (None, {"kind": "petition", "subject": "Bus shelter", "body": "DOC-shelter",
                            "department": "Infrastructure"}, None),
    "request_set_due": (None, lambda: {"request": ID["request"], "due_at": fake_chain.now() + 30 * DAY},
                        "Civil Registry"),
    "request_decide": (None, lambda: {"request": ID["request"], "decision": "granted", "reply": "DOC-reply-1"},
                       "Civil Registry"),
    # The petition went to Civil Registry; its staff send it on to Infrastructure, take it, and write on it.
    "filing_route": (None, lambda: {"filing": ID["filing"], "department": "Infrastructure"}, "Civil Registry"),
    "filing_assign": (None, lambda: {"filing": ID["filing"], "assignee": "officer"}, "Civil Registry"),
    "filing_message": (None, lambda: {"filing": ID["filing"], "body": "DOC-lighting-plan"}, "Civil Registry"),
    # Domain 7: justice. Whoever holds a seat in Infrastructure is on the respondent's side of a dispute against it.
    "dispute_get": (None, lambda: {"dispute": ID["dispute_infra"]}, "Infrastructure"),
    "dispute_list_all": (None, {}, "Justice"),
    "dispute_list_mine": (None, {}, None),
    "resolution_query": (None, {}, "Justice"),
    "dispute_file": (None, {"respondent": "mallory", "title": "Rubbish left in the street"}, None),
    "court_list": (None, {}, None),
    "dispute_withdraw": (officer_disputes, lambda: {"dispute": ID["officers"]}, None),
    "dispute_accept": (None, lambda: {"dispute": ID["dispute"], "court": ID["north"]}, "Justice"),
    "dispute_reject": (None, lambda: {"dispute": ID["dispute"]}, "Justice"),
    "case_assign": (None, lambda: {"case": ID["case_new"], "judge": ID["elena"]}, "Justice"),
    "evidence_submit": (None, lambda: {"case": ID["case_infra"], "ref": "vetkey:infra:notice", "hash": "sha256:51ab"},
                        "Infrastructure"),
    "evidence_evaluate": (officer_sits, lambda: {"case": ID["case"], "evidence": ID["evidence"]}, "Justice"),
    "verdict_draft": (officer_sits, lambda: {"case": ID["case"], "decision": "Mallory pays for the repair"},
                      "Justice"),
    "verdict_issue": (officer_sits, lambda: {"verdict": ID["draft"]}, "Justice"),
    "verdict_finalize": (appeal_window_passed, lambda: {"verdict": ID["verdict"]}, "Justice"),
    "verdict_link_contract": (None, lambda: {"verdict": ID["verdict"], "contract": ID["contract"]}, "Justice"),
    "verdict_modify_terms": (officer_sits, lambda: {"verdict": ID["draft"], "decision": "Mallory repairs it by May"},
                             "Justice"),
    "appeal_file": (None, lambda: {"verdict": ID["verdict_infra"], "grounds_ref": "vetkey:infra:grounds"},
                    "Infrastructure"),
    "appeal_decide": (officer_sits_on_appeals, lambda: {"appeal": ID["appeal"], "granted": False}, "Justice"),
    "penalty_execute": (verdict_final, lambda: {"penalty": Verdict[ID["verdict"]].penalties[0].id}, "Justice"),
    "enforcement_record": (None, lambda: {"verdict": ID["verdict"], "note": "Works resumed on 2 March"}, "Justice"),
    "enforcement_escalate": (None, lambda: {"verdict": ID["verdict"], "note": "No works yet"}, "Justice"),
    "enforcement_notify": (None, lambda: {"verdict": ID["verdict"], "to": "Organization:buildco"}, "Justice"),
    "court_create": (None, {"name": "Health Tribunal", "operator": "Department:Justice", "level": "specialized"},
                     "Administration"),
    "judge_appoint": (None, lambda: {"user": "dana", "court": ID["north"]}, "Administration"),
    "judge_revoke": (None, lambda: {"judge": ID["ruth"]}, "Administration"),
    # Domain 10: codex, notifications, audit, tasks
    "codex_status": (None, {}, "Administration"),
    "legislation_releases": (None, {}, "Administration"),
    "legislation_chapter": (None, lambda: {"chapter": ID["chapter"]}, "Administration"),
    "notification_list": (None, {}, None),
    "events": (None, {}, "Administration"),
    "external_list": (None, {}, None),
    "dispatch_list": (None, {}, "Administration"),
    "task_list": (None, {}, "Administration"),
    "codex_install": (codex_trusted, {"manifest": manifest("1.0.0"), "source": CODEX}, "Administration"),
    "codex_uninstall": (codex_installed, {}, "Administration"),
    "codex_revert": (codex_replaced, {"codex": "access@1.0.0"}, "Administration"),
    "codex_activate": (codex_waiting, lambda: {"codex": ID["waiting"]}, "Administration"),
    "legislation_release_publish": (None, lambda: {
        "source": "agora", "version": "1.0.0", "commit": "4be1c0d", "effective_from": fake_chain.now(),
        "chapters": [{"subject_matter": "tax", "checksum": ID["chapter"]}]}, "Administration"),
    "notification_read": (officer_notified, {"all": True}, None),
    "notification_send": (None, {"recipient": "User:alice", "title": "Road works on Elm Street"}, None),
    "external_add": (None, {"external": "land-registry", "name": "Land Registry", "kind": "authority",
                            "channel": "manual"}, "Administration"),
    "external_report": (None, {"external": "bulletin", "topic": "publication", "body": "Published as BOA-2026-7",
                               "evidence_ref": "DOC-boa-7"}, "Administration"),
    "dispatch_confirm": (None, lambda: {"dispatch": ID["dispatch"],
                                        "outcome": {"Confirmed": {"receipt": "BOA-2026-7"}}}, "Administration"),
    "task_schedule": (None, lambda: {"op": "profile_update", "args": {"nickname": "Later"},
                                     "at": fake_chain.now() + DAY}, None),
    "task_reschedule": (officer_schedules, lambda: {"task": ID["task"], "at": fake_chain.now() + 2 * DAY}, None),
    "task_cancel": (officer_schedules, lambda: {"task": ID["task"]}, None),
}
# Every call starts on the runtime a new heap has (``fresh_runtime``).
CALLS = {row: (fresh_runtime(setup), args, department) for row, (setup, args, department) in CALLS.items()}
