import json

from core import auth, chain
from core.db import (JSON_MAX, Conflict, Fail, Forbidden, NotFound, deref, each, find, next_id, page, page_by, sized,
                     view, window)
from core.pending import money, quoted, you_sign
from ggg import (Appeal, Case, Contract, Court, Department, Dispute, Judge, License, Member, Notification, Organization,
                 Penalty, User, Verdict)
from api.entitlements import active
from core.op import op, ops
from api.proposals import acting_holders, day_of, realm_wide
from api.treasury import new_invoice, refuse_inactive

LEVELS = {"first_instance": 1, "specialized": 1, "appellate": 2, "supreme": 3}
APPEAL_WINDOW = 14 * 86400
PAY_WITHIN = 30 * 86400
TRIAL = ("assigned", "in_progress")
PENDING = ("filed", "under_review")
PENALTIES = ("fine", "restitution", "community_service", "suspension", "revocation", "injunction", "freeze",
             "termination")
TARGETS = {"suspension": ("User", "Organization"), "revocation": ("License",), "termination": ("Contract",)}
CARRIED_OUT_WITH = {"fine": "fine.apply", "restitution": "fine.apply", "suspension": "access.revoke",
                    "revocation": "access.revoke", "termination": "contract.terminate", "freeze": "instrument.lock",
                    "injunction": "enforcement.record", "community_service": "enforcement.record"}


def people(ref):
    """The principals behind a party: a user; a department's appointees and head; an organization's admins and
    representatives."""
    kind, _, key = (ref or "").partition(":")
    if kind == "User":
        return {key}
    if kind == "Department" and Department["id", key]:
        d = Department["id", key]
        return acting_holders(d) | ({d.head} - {""} if auth.acts_in_office(d.head) else set())
    if kind == "Organization" and Organization["id", key]:
        o = Organization["id", key]
        return set(auth.admins_of(o)) | {a.user for p in o.positions for a in p.appointments if a.status == "active"}
    return set()


def dispute_people(d):
    return people(f"User:{d.claimant}") | people(d.respondent)


def case_people(case):
    return people(case.plaintiff) | people(case.defendant)


def of_dispute(args):
    return dispute_people(find(Dispute, args["dispute"]))


def of_case(args):
    return case_people(find(Case, args["case"]))


def of_verdict(args):
    return case_people(find(Verdict, args["verdict"]).case)


def of_appeal(args):
    return case_people(find(Appeal, args["appeal"]).case)


def of_penalty(args):
    return case_people(find(Penalty, args["penalty"]).verdict.case)


def operating(court):
    if court.status != "active":
        raise Conflict(f"court {court.id} is {court.status}")
    if court.operator.startswith("Organization:") and active(court.operator, "court") is None:
        raise Conflict(f"court {court.id} has no active court licence")


def sitting(case, user):
    for j in case.judges:
        if j.user == user and j.status == "active":
            return j
    raise Forbidden(f"you are not a judge assigned to {case.id}")


def on_its_bench(v, user):
    """The judge ``user`` as one who may change the verdict ``v``: one sitting on its case, for a draft or a verdict
    the case's own court issued; for a verdict another court issued (an appeal's), an active judge of that court."""
    court = v.issued_by.court if v.issued_by else None
    if court is None or v.case.court is not None and court.id == v.case.court.id:
        return sitting(v.case, user)
    for j in each(Judge, "user", user):
        if j.status == "active" and j.court and j.court.id == court.id:
            return j
    raise Forbidden(f"{v.id} was issued by {court.id}: you are no judge of that court")


def pending(case):
    return any(a.status in PENDING for a in case.appeals)


def as_ref(text):
    return text if ":" in text else f"User:{text}"


def penalty_terms(t):
    kind, target = t.get("kind", "fine"), as_ref(t["target"])
    if kind not in PENALTIES:
        raise Fail(f"penalty kind must be one of {', '.join(PENALTIES)}")
    row = deref(target)
    if kind in TARGETS and type(row).__name__ not in TARGETS[kind]:
        raise Fail(f"a {kind} applies to {' or '.join(TARGETS[kind])}, not {target}")
    amount = int(t.get("amount", 0))
    if kind in ("fine", "restitution"):
        if amount <= 0 or not t.get("symbol"):
            raise Fail(f"a {kind} needs a positive amount and a symbol")
        refuse_inactive(t["symbol"])
    return {"kind": kind, "target": target, "amount": amount, "symbol": t.get("symbol", ""),
            "due_at": int(t.get("due_at", 0))}


def add_penalties(verdict, terms):
    for t in terms:
        Penalty(id=next_id(Penalty, "PEN"), verdict=verdict, **t)


def verdict_view(v):
    """A verdict as a reader follows its case: its penalties, the case's status, and the appeals against it with how
    each ended (``new_verdict`` when one was granted)."""
    return {**view(v, "id", "decision", "reasoning_ref", "status", "contract", "issued_at"), "case": v.case.id,
            "court": v.case.court.id if v.case.court else "", "title": v.case.title, "case_status": v.case.status,
            "issued_by": v.issued_by.id if v.issued_by else "",
            "penalties": [view(p, "id", "kind", "target", "amount", "symbol", "status", "invoice")
                          for p in v.penalties],
            "appeals": [{**view(a, "id", "status", "decision", "new_verdict"), "court": a.court.id if a.court else ""}
                        for a in v.case.appeals if a.verdict == v.id]}


def in_words(terms):
    """A penalty's terms (``penalty_terms``' form) as the judge signs them."""
    fine = f" of {money(terms['amount'], terms['symbol'])}" if terms["kind"] in ("fine", "restitution") else ""
    due = f", due {day_of(terms['due_at'])}" if terms["due_at"] else ""
    return f"{terms['kind']}{fine} on {quoted(terms['target'])}{due}"


def terms_of(p):
    """The terms of the stored penalty ``p``, in the form ``penalty_terms`` gives them."""
    return {"kind": p.kind, "target": p.target, "amount": p.amount, "symbol": p.symbol, "due_at": p.due_at}


def verdict_text(decision, reasoning, terms):
    """The text and terms of a verdict, whole, as the judge signs them."""
    return [("Verdict text", quoted(decision)), ("Verdict reasoning", quoted(reasoning) if reasoning else "none"),
            ("Verdict penalties", "; ".join(map(in_words, terms)) or "none")]


def notify(recipient, topic, title, body, sender):
    n = Notification(id=next_id(Notification, "N"), recipient=recipient, topic=topic, title=title, body=body,
                     sender=sender, at=chain.now())
    return n.id


@op("dispute.create", returns="dispute", secret=("description_ref",))
def dispute_file(c, args):
    """File a dispute titled ``title`` against ``respondent`` (an ``Entity:id`` ref, or a user id), with optional
    ``subject`` (e.g. ``Contract:C-9``) and ``description_ref``. Returns ``dispute``.
    Example: ``{"respondent": "Department:infrastructure", "title": "Permit refused"}`` → ``D-14``."""
    respondent = as_ref(args["respondent"])
    deref(respondent)
    d = Dispute(id=next_id(Dispute, "D"), claimant=c.user, respondent=respondent, subject=args.get("subject", ""),
                title=args["title"], description_ref=args.get("description_ref", ""))
    return {"dispute": d.id}


@op("dispute.create", returns="dispute")
def dispute_withdraw(c, args):
    """Withdraw ``dispute``, a dispute you filed that has not been accepted or rejected yet."""
    d = find(Dispute, args["dispute"])
    if d.claimant != c.user:
        raise Forbidden(f"{d.id} is not your dispute")
    if d.status != "filed":
        raise Conflict(f"{d.id} is {d.status}; only a filed dispute can be withdrawn")
    d.status = "withdrawn"
    return {"dispute": d.id}


def concerns(user, d, banned, behind=people):
    """Whether ``user`` filed the dispute ``d`` or acts for its respondent (``behind`` gives a party's people); a
    ``banned`` member's own only, not an organization's."""
    if banned:
        return user in (d.claimant, user_of(d.respondent))
    return user == d.claimant or user in behind(d.respondent)


@op("dispute.view", read=True, returns="dispute")
def dispute_get(c, args):
    """Show ``dispute`` in full, if you filed it or act for its respondent. Returns ``dispute``."""
    d = find(Dispute, args["dispute"])
    if not concerns(c.user, d, auth.is_banned(c.user)):
        raise Forbidden(f"{d.id} is not your dispute")
    return {"dispute": view(d)}


@op("dispute.view", read=True, returns="disputes")
def dispute_list_mine(c, args):
    """The disputes dispute_get shows you, in full: those you filed and those against a party you act for, from the
    rows ``from`` (default 1) to ``from + count - 1`` (``count`` default 100, at most 500). Returns ``disputes`` and
    ``next``, the ``from`` of the next rows (null at the end); a page can be short or empty, so follow ``next``. A page
    also ends by size (core.db.sized). A dispute the legislation keeps from dispute_get is left out."""
    banned, seen = auth.is_banned(c.user), {}

    def behind(ref):
        if ref not in seen:
            seen[ref] = people(ref)
        return seen[ref]

    def readable(d):
        if not concerns(c.user, d, banned, behind):
            return False
        try:
            auth.refuse_forbidden(c.user, "dispute_get", ops()["dispute_get"], {"dispute": d.id}, "")
        except Fail:
            return False
        return True

    rows, nxt = page(Dispute, args, keep=readable)
    shown, nxt = sized(rows, view, nxt)
    return {"disputes": shown, "next": nxt}


def user_of(ref):
    """The principal a ``User:`` party is, or "" for an organization or a department."""
    kind, _, key = (ref or "").partition(":")
    return key if kind == "User" else ""


@op("dispute.view_all", read=True, returns="disputes")
def dispute_list_all(c, args):
    """List disputes, or only those whose ``status`` is filed, accepted, rejected or withdrawn, ``count`` rows at a time
    (default 100, at most 500) from row ``from`` (default 1). Returns ``disputes`` and ``next``, the ``from`` of the
    next page (null at the end). A page also ends by size (core.db.sized)."""
    status = args.get("status")
    rows, nxt = page_by(Dispute, "status", status, args) if status else page(Dispute, args)
    shown, nxt = sized(rows, lambda d: view(d, "id", "claimant", "respondent", "title", "status", "case"), nxt)
    return {"disputes": shown, "next": nxt}


def of_the_dispute(d):
    return f"dispute {d.id} {quoted(d.title)} from {quoted(d.claimant)} against {quoted(d.respondent)}"


def accepting_dispute(user, args, grant):
    d, court = find(Dispute, args["dispute"]), find(Court, args["court"])
    return you_sign(f"Accepts {of_the_dispute(d)} into court {court.id} {quoted(court.name)}; "
                    "a case between them opens")


@op("dispute.accept", signing=True, parties=of_dispute, returns="case", summary=accepting_dispute,
    title="Accept a dispute")
def dispute_accept(c, args):
    """Accept the filed ``dispute`` into ``court`` (an operating court), opening a case between claimant and
    respondent. Returns ``case``."""
    d, court = find(Dispute, args["dispute"]), find(Court, args["court"])
    if d.status != "filed":
        raise Conflict(f"{d.id} is {d.status}")
    operating(court)
    case = Case(id=next_id(Case, "CASE"), court=court, plaintiff=f"User:{d.claimant}", defendant=d.respondent,
                title=d.title, dispute=d.id, filed_at=chain.now())
    d.status, d.case = "accepted", case.id
    return {"case": case.id}


def rejecting_dispute(user, args, grant):
    return you_sign(f"Rejects {of_the_dispute(find(Dispute, args['dispute']))}; no case opens")


@op("dispute.reject", signing=True, parties=of_dispute, returns="dispute", summary=rejecting_dispute,
    title="Reject a dispute")
def dispute_reject(c, args):
    """Reject the filed ``dispute``."""
    d = find(Dispute, args["dispute"])
    if d.status != "filed":
        raise Conflict(f"{d.id} is {d.status}")
    d.status = "rejected"
    return {"dispute": d.id}


@op("dispute.assign", parties=of_case, returns="case")
def case_assign(c, args):
    """Assign ``judge`` to ``case`` (filed, assigned or in progress). The judge must sit at the case's court and must
    not be, or act for, a party."""
    case, judge = find(Case, args["case"]), find(Judge, args["judge"])
    if case.status not in ("filed",) + TRIAL:
        raise Conflict(f"{case.id} is {case.status}")
    if judge.status != "active" or judge.court is None or judge.court.id != case.court.id:
        raise Fail(f"{judge.id} does not sit at {case.court.id}")
    if judge.user in case_people(case):
        raise Forbidden(f"{judge.id} is a party to {case.id}")
    operating(case.court)
    case.judges = [j for j in case.judges if j.id != judge.id] + [judge]
    if case.status == "filed":
        case.status = "assigned"
    return {"case": case.id}


# What each side of a case, the plaintiff's and the defendant's, may file as evidence: half of what the case's record
# keeps (Case.evidence, a Json field), less room for the statuses a judge gives it, so that neither fills it for the other.
EVIDENCE_SIDE_MAX = (JSON_MAX - 2048) // 2


@op("dispute.create", returns="evidence", secret=("ref",))
def evidence_submit(c, args):
    """As a party to ``case`` (assigned or in progress), submit evidence: ``ref`` (an encrypted reference) and its
    ``hash`` (``sha256:…``). Each side, the plaintiff's and the defendant's, files at most half of what the case's
    record keeps (EVIDENCE_SIDE_MAX characters): a Conflict past it. Returns ``evidence``, its id within the case
    (e.g. ``E-1``)."""
    case = find(Case, args["case"])
    if c.user not in case_people(case):
        raise Forbidden(f"only a party to {case.id} submits evidence")
    if case.status not in TRIAL:
        raise Conflict(f"{case.id} is {case.status}")
    if not args.get("ref") or not str(args.get("hash", "")).startswith("sha256:"):
        raise Fail("evidence is an encrypted reference with its sha256 hash")
    items = case.evidence or []
    item = {"id": f"E-{len(items) + 1}", "by": c.user, "ref": args["ref"], "hash": args["hash"],
            "status": "submitted", "at": chain.now()}
    side = people(case.plaintiff) if c.user in people(case.plaintiff) else people(case.defendant)
    if len(json.dumps([e for e in items if e.get("by") in side] + [item])) > EVIDENCE_SIDE_MAX:
        raise Conflict(f"{case.id} keeps no more evidence from this side: each side files at most "
                       f"{EVIDENCE_SIDE_MAX} characters of it")
    case.evidence, case.status = items + [item], "in_progress"
    return {"evidence": item["id"]}


def evaluating_evidence(user, args, grant):
    case = find(Case, args["case"])
    item = next((i for i in case.evidence or [] if i["id"] == args["evidence"]), None)
    if item is None:
        raise NotFound(f"unknown evidence '{args['evidence']}' in {case.id}")
    verb = "Admits" if args.get("admitted", True) else "Excludes"
    return you_sign(f"{verb} evidence {item['id']} in case {case.id} {quoted(case.title)}",
                    ("Evidence", f"submitted by {quoted(item['by'])}, hash {quoted(item['hash'])}"))


@op("evidence.evaluate", signing=True, parties=of_case, returns="admitted", summary=evaluating_evidence,
    title="Admit or exclude evidence")
def evidence_evaluate(c, args):
    """As a judge sitting on ``case``, admit ``evidence`` (e.g. ``E-1``), or exclude it with ``admitted`` false
    (default true). Returns ``status``, admitted or excluded, and ``admitted``."""
    case = find(Case, args["case"])
    sitting(case, c.user)
    items = case.evidence or []
    match = [i for i in items if i["id"] == args["evidence"]]
    if not match:
        raise NotFound(f"unknown evidence '{args['evidence']}' in {case.id}")
    match[0]["status"] = "admitted" if args.get("admitted", True) else "excluded"
    case.evidence = items
    return {"status": match[0]["status"], "admitted": match[0]["status"] == "admitted"}


@op("resolution.draft", parties=of_case, returns="verdict")
def verdict_draft(c, args):
    """Draft a verdict on ``case`` (assigned or in progress): ``decision``, optional ``reasoning_ref`` and
    ``penalties``, a list of ``{kind, target, amount, symbol, due_at}``; kind is fine (default), restitution,
    community_service, suspension, revocation, injunction, freeze or termination. Returns ``verdict``."""
    case = find(Case, args["case"])
    if case.status not in TRIAL:
        raise Conflict(f"{case.id} is {case.status}")
    terms = [penalty_terms(t) for t in args.get("penalties", [])]
    v = Verdict(id=next_id(Verdict, "VER"), case=case, decision=args["decision"],
                reasoning_ref=args.get("reasoning_ref", ""))
    add_penalties(v, terms)
    case.status = "in_progress"
    return {"verdict": v.id}


def of_the_verdict(v):
    return f"verdict {v.id} in case {v.case.id} {quoted(v.case.title)}"


def issuing_verdict(user, args, grant):
    v = find(Verdict, args["verdict"])
    return you_sign(f"Issues {of_the_verdict(v)}; the parties may appeal it for {APPEAL_WINDOW // 86400} days",
                    *verdict_text(v.decision, v.reasoning_ref, [terms_of(p) for p in v.penalties]))


@op("resolution.issue", signing=True, parties=of_verdict, returns="verdict", summary=issuing_verdict,
    title="Issue a verdict")
def verdict_issue(c, args):
    """As a judge sitting on the case, issue the draft ``verdict``; the parties may appeal it for 14 days.
    Returns ``appealable_until``."""
    v = find(Verdict, args["verdict"])
    if v.status != "draft" or v.case.status not in TRIAL:
        raise Conflict(f"{v.id} cannot be issued")
    judge = sitting(v.case, c.user)
    operating(v.case.court)
    v.issued_by, v.status, v.issued_at = judge, "issued", chain.now()
    v.case.status = "verdict_issued"
    return {"verdict": v.id, "appealable_until": v.issued_at + APPEAL_WINDOW}


def finalizing_verdict(user, args, grant):
    v = find(Verdict, args["verdict"])
    return you_sign(f"Makes {of_the_verdict(v)} final and closes the case",
                    *verdict_text(v.decision, v.reasoning_ref, [terms_of(p) for p in v.penalties]))


@op("resolution.finalize", signing=True, parties=of_verdict, returns="verdict", summary=finalizing_verdict,
    title="Make a verdict final")
def verdict_finalize(c, args):
    """Make the issued ``verdict`` final and close its case, once its 14-day appeal window has passed with no appeal
    pending."""
    v = find(Verdict, args["verdict"])
    if v.status != "issued":
        raise Conflict(f"{v.id} is {v.status}")
    if chain.now() < v.issued_at + APPEAL_WINDOW:
        raise Conflict(f"{v.id} can be appealed until {v.issued_at + APPEAL_WINDOW}")
    if pending(v.case):
        raise Conflict(f"an appeal against {v.case.id} is pending")
    v.status = "final"
    v.case.status, v.case.closed_at = "closed", chain.now()
    return {"verdict": v.id}


def linking_verdict(user, args, grant):
    v, k = find(Verdict, args["verdict"]), find(Contract, args["contract"])
    disputed = "; the active contract becomes disputed" if k.status == "active" else ""
    return you_sign(f"Links {of_the_verdict(v)} to contract {k.id} {quoted(k.title)}, which is {k.status}{disputed}",
                    ("Verdict text", quoted(v.decision)))


@op("resolution.link_contract", signing=True, parties=of_verdict, returns="verdict", summary=linking_verdict,
    title="Link a verdict to a contract")
def verdict_link_contract(c, args):
    """Link ``verdict`` (not overturned) to ``contract`` (not terminated or fulfilled); an active contract becomes
    disputed."""
    v, k = find(Verdict, args["verdict"]), find(Contract, args["contract"])
    if v.status == "overturned" or k.status in ("terminated", "fulfilled"):
        raise Conflict(f"{v.id} cannot be linked to {k.id}")
    v.contract = k.id
    if k.status == "active":
        k.status = "disputed"
    return {"verdict": v.id}


def modifying_verdict(user, args, grant):
    v = find(Verdict, args["verdict"])
    terms = [penalty_terms(t) for t in args["penalties"]] if "penalties" in args else [terms_of(p) for p in v.penalties]
    reopens = f"; it restarts the {APPEAL_WINDOW // 86400}-day appeal window" if v.status == "issued" else ""
    return you_sign(f"Changes the {v.status} {of_the_verdict(v)} to read as follows{reopens}",
                    *verdict_text(args.get("decision", v.decision), args.get("reasoning_ref", v.reasoning_ref), terms))


@op("resolution.modify_terms", signing=True, parties=of_verdict, returns="verdict", summary=modifying_verdict,
    title="Change the terms of a verdict")
def verdict_modify_terms(c, args):
    """As a judge of the bench that gave it, change a draft or issued ``verdict``'s ``decision``, ``reasoning_ref`` or
    ``penalties`` (a new list replaces them all, as in verdict_draft): a judge sitting on the case for a verdict of the
    case's court, a judge of the appeal's court for the verdict an appeal issued. Changing an issued verdict restarts
    its 14-day appeal window."""
    v = find(Verdict, args["verdict"])
    if v.status not in ("draft", "issued"):
        raise Conflict(f"{v.id} is {v.status} and cannot change")
    on_its_bench(v, c.user)
    terms = [penalty_terms(t) for t in args["penalties"]] if "penalties" in args else None
    v.decision = args.get("decision", v.decision)
    v.reasoning_ref = args.get("reasoning_ref", v.reasoning_ref)
    if terms is not None:
        for p in list(v.penalties):
            p.delete()
        add_penalties(v, terms)
    if v.status == "issued":
        v.issued_at = chain.now()  # changed terms reopen the appeal window
    return {"verdict": v.id}


@op("dispute.create", returns="appeal", secret=("grounds_ref",))
def appeal_file(c, args):
    """As a party, appeal the issued ``verdict`` within 14 days to ``court`` (default the issuing court's parent),
    which must rank above the issuing court; optional ``grounds_ref``. Returns ``appeal`` and ``court``."""
    v = find(Verdict, args["verdict"])
    case = v.case
    if c.user not in case_people(case):
        raise Forbidden(f"only a party to {case.id} can appeal")
    if v.status != "issued" or chain.now() > v.issued_at + APPEAL_WINDOW or pending(case):
        raise Conflict(f"{v.id} cannot be appealed")
    below = v.issued_by.court
    court = find(Court, args["court"]) if args.get("court") else below.parent
    if court is None or LEVELS.get(court.level, 1) <= LEVELS.get(below.level, 1):
        raise Fail(f"an appeal goes to a court above {below.id}")
    operating(court)
    a = Appeal(id=next_id(Appeal, "APL"), case=case, verdict=v.id, court=court, appellant=c.user,
               grounds_ref=args.get("grounds_ref", ""))
    case.status = "appealed"
    return {"appeal": a.id, "court": court.id}


def deciding_appeal(user, args, grant):
    a = find(Appeal, args["appeal"])
    appeal = f"appeal {a.id} against verdict {a.verdict} in case {a.case.id} {quoted(a.case.title)}"
    if not args["granted"]:
        return you_sign(f"Denies {appeal}; the verdict stands")
    terms = [penalty_terms(t) for t in args.get("penalties", [])]
    return you_sign(f"Grants {appeal}; the verdict is overturned and a new one is issued as follows",
                    *verdict_text(args.get("decision", ""), args.get("reasoning_ref", ""), terms))


@op("appeal.allow", signing=True, parties=of_appeal, returns="appeal", summary=deciding_appeal,
    title="Decide an appeal")
def appeal_decide(c, args):
    """As a judge of the appeal's court, grant or deny ``appeal`` with ``granted`` true or false. Granting needs a new
    ``decision`` (optional ``reasoning_ref``, ``penalties`` as in verdict_draft) and issues a verdict that overturns
    the old one. Returns ``status`` and ``verdict``, the one now in force."""
    a = find(Appeal, args["appeal"])
    if a.status not in PENDING:
        raise Conflict(f"{a.id} is {a.status}")
    judges = [j for j in each(Judge, "user", c.user) if j.status == "active" and j.court and j.court.id == a.court.id]
    if not judges:
        raise Forbidden(f"only a judge of {a.court.id} decides {a.id}")
    operating(a.court)
    granted = bool(args["granted"])
    terms = [penalty_terms(t) for t in args.get("penalties", [])]
    if granted and not args.get("decision"):
        raise Fail("a granted appeal needs the new decision")
    a.status, a.decision = ("granted" if granted else "denied"), args.get("decision", "")
    if granted:
        find(Verdict, a.verdict).status = "overturned"
        new = Verdict(id=next_id(Verdict, "VER"), case=a.case, issued_by=judges[0], decision=args["decision"],
                      reasoning_ref=args.get("reasoning_ref", ""), status="issued", issued_at=chain.now())
        add_penalties(new, terms)
        a.new_verdict = new.id
    a.case.status = "verdict_issued"
    return {"appeal": a.id, "status": a.status, "verdict": a.new_verdict or a.verdict}


EFFECTS = {"fine": "Invoices the target", "restitution": "Invoices the target", "suspension": "Suspends the target",
           "revocation": "Revokes the target", "termination": "Terminates the target"}


def executing_penalty(user, args, grant):
    p = find(Penalty, args["penalty"])
    effect = EFFECTS.get(p.kind, "Only marks the penalty executed: its own operation carries it out")
    undated = p.kind in ("fine", "restitution") and not p.due_at
    due = f", due {PAY_WITHIN // 86400} days after you sign" if undated else ""
    return you_sign(f"Carries out penalty {p.id} of {of_the_verdict(p.verdict)}: {in_words(terms_of(p))}{due}",
                    ("Penalty effect", effect))


@op("fine.apply", signing=True, parties=of_penalty,
    perm_for=lambda args: CARRIED_OUT_WITH[find(Penalty, args["penalty"]).kind], returns="penalty",
    summary=executing_penalty, title="Carry out a penalty")
def penalty_execute(c, args):
    """Carry out pending ``penalty`` once its verdict is final: a fine or restitution becomes an invoice (due in 30 days
    unless set), a suspension, revocation or termination changes its target's status as the target's own operation
    would (``carry_out``), other kinds are only marked executed. Returns ``penalty`` and ``invoice``, and a ``note`` when
    the target holds that status or a final one already. The permission depends on the kind: fine.apply for a fine or
    restitution, access.revoke for a suspension or revocation, contract.terminate for a termination, instrument.lock
    for a freeze, enforcement.record for an injunction or community service."""
    p = find(Penalty, args["penalty"])
    if p.status != "pending":
        raise Conflict(f"{p.id} is {p.status}")
    if p.verdict.status != "final":
        raise Conflict(f"{p.verdict.id} is not final yet")
    target, now = deref(p.target), chain.now()
    if p.kind == "suspension" and isinstance(target, User):
        target = find(Member, target.id)
    note = (yield from carry_out(p.kind, target)) if p.kind in TARGETS else ""  # refused before anything is written
    p = find(Penalty, args["penalty"])  # read again: ending a member's move asks the capital first
    if p.status != "pending":
        raise Conflict(f"{p.id} is {p.status}")
    due = p.due_at or now + PAY_WITHIN
    if p.kind in ("fine", "restitution"):
        p.invoice = new_invoice(p.target, [{"concept": p.kind, "amount": p.amount}], p.symbol, due, f"Penalty:{p.id}",
                                decided=True).id
    p.due_at = due
    # freeze, injunction and community service are recorded here and carried out by their own operations.
    p.status, p.executed_at = "executed", now
    return {"penalty": p.id, "invoice": p.invoice, **({"note": note} if note else {})}


# What each kind of penalty makes of its target, and the statuses that leave it nothing to change: the one it gives, or
# one that is final (a ban, a dissolution, an entitlement or a contract that has ended).
GIVES = {"suspension": "suspended", "revocation": "revoked", "termination": "terminated"}
SETTLED = {"Member": {"banned"}, "Organization": {"dissolved"}, "License": {"rejected", "expired"},
           "Contract": {"fulfilled"}}


def carry_out(kind, target):
    """Give ``target`` the status a penalty of ``kind`` gives, by the rule of the operation that gives it otherwise
    (user_set_status, organization_set_status, entitlement_revoke, contract_terminate), so that no penalty lowers a ban or
    reopens what has ended. A target that holds that status or a final one already keeps it: returns why. One that
    cannot take it now (an inactive member) is refused (Conflict), and the penalty waits. A member on the move to
    another quarter: the move ends as for user_set_status, and the sentence that says how is returned. A generator."""
    from api import entitlements, members, orgs, proposals  # they import this module, or what imports it

    now = entitlements.status_of(target) if isinstance(target, License) else target.status
    if now == GIVES[kind] or now in SETTLED.get(type(target).__name__, ()):
        return f"{target.id} is {now} already, which a {kind} does not change"
    if isinstance(target, Member):
        return (yield from members.change_status(target, GIVES[kind]))
    if isinstance(target, Organization):
        orgs.change_status(target, GIVES[kind])
    elif isinstance(target, License):
        entitlements.revoke(target)
    else:
        proposals.terminate(target)
    return ""


def enforceable(args):
    v = find(Verdict, args["verdict"])
    if v.status not in ("issued", "final"):
        raise Conflict(f"{v.id} is {v.status}")
    return v


@op("enforcement.record")
def enforcement_record(c, args):
    """Record ``note`` about carrying out an issued or final ``verdict``; the note is kept in the realm's event log
    only. Returns ``verdict`` and ``note``."""
    v = enforceable(args)
    return {"verdict": v.id, "note": args["note"]}


@op("enforcement.escalate", returns="notification")
def enforcement_escalate(c, args):
    """Escalate the enforcement of an issued or final ``verdict``: notify the operator of its court with ``note``.
    Returns ``notification``."""
    v = enforceable(args)
    court = v.case.court
    return {"notification": notify(court.operator, "enforcement.escalate", f"{v.case.id}: enforcement escalated",
                                   args["note"], c.user)}


@op("notification.send", returns="notification")
def enforcement_notify(c, args):
    """Notify ``to`` (an ``Entity:id`` ref, or a user id) about an issued or final ``verdict``, with optional ``title``
    (default "Verdict <id>") and ``body`` (default the decision). Returns ``notification``."""
    v = enforceable(args)
    to = as_ref(args["to"])
    deref(to)
    return {"notification": notify(to, "enforcement.notify", args.get("title", f"Verdict {v.id}"),
                                   args.get("body", v.decision), c.user)}


@op("org.create", governed=realm_wide, returns="court")
def court_create(c, args):
    """Create court ``name`` run by ``operator`` (``Department:id``, or ``Organization:id`` with an active court
    licence), with optional ``level`` (first_instance by default, specialized, appellate or supreme), ``jurisdiction``
    and ``parent``, the court its appeals go to. Returns ``court``."""
    operator = args["operator"]
    if type(deref(operator)).__name__ not in ("Department", "Organization"):
        raise Fail("a court is run by a Department or an Organization")
    level = args.get("level", "first_instance")
    if level not in LEVELS:
        raise Fail(f"level must be one of {', '.join(LEVELS)}")
    parent = find(Court, args["parent"]) if args.get("parent") else None
    lic = active(operator, "court")
    if operator.startswith("Organization:") and lic is None:
        raise Conflict(f"{operator} holds no active court licence")
    court = Court(id=next_id(Court, "COURT"), name=args["name"], operator=operator, level=level,
                  jurisdiction=args.get("jurisdiction", ""), parent=parent, license=lic.id if lic else "")
    return {"court": court.id}


COURT_SHOWN = ("id", "name", "operator", "level", "jurisdiction", "parent", "status")


@op("dispute.create", read=True, returns="courts")
def court_list(c, args):
    """The realm's courts, ``count`` rows at a time (default 100, at most 500) from row ``from`` (default 1), a closed one
    too: each one's ``id``, ``name``, ``operator`` (``Department:id`` or ``Organization:id``, whoever runs it), ``level``,
    ``jurisdiction``, ``parent`` (the court its appeals go to) and ``status``. Whoever may file a dispute reads where it
    may go; the court that takes it is named when it is accepted (dispute_accept). Returns ``courts`` and ``next``, the
    ``from`` of the next page (null at the end). A page also ends by size (core.db.sized)."""
    rows, nxt = page(Court, args)
    shown, nxt = sized(rows, lambda court: view(court, *COURT_SHOWN), nxt)
    return {"courts": shown, "next": nxt}


@op("org.appoint", governed=realm_wide, returns="judge")
def judge_appoint(c, args):
    """Appoint ``user`` as a judge of ``court``, with optional ``specialization``; one active seat per user and court.
    Returns ``judge``."""
    user, court = find(User, args["user"]), find(Court, args["court"])
    operating(court)
    if any(j.status == "active" and j.court and j.court.id == court.id for j in each(Judge, "user", user.id)):
        raise Conflict(f"{user.id} already sits at {court.id}")
    j = Judge(id=next_id(Judge, "J"), user=user.id, court=court, specialization=args.get("specialization", ""),
              appointed_at=chain.now())
    return {"judge": j.id}


@op("org.appoint", governed=realm_wide)
def judge_revoke(c, args):
    """Revoke the active ``judge``."""
    j = find(Judge, args["judge"])
    if j.status != "active":
        raise Conflict(f"{j.id} is {j.status}")
    j.status = "revoked"


@op("resolution.query", read=True)
def resolution_query(c, args):
    """Search verdicts that are no longer drafts, optionally only those issued at or after ``since`` (seconds), at
    ``court``, or with ``text`` in their decision or case title, newest first: ``count`` rows (default 100, at most
    500) from row ``from`` (default the newest) down. Returns ``verdicts`` with their penalties and ``next``, the
    ``from`` of the older page (null at the end); a page can be short or empty, so follow ``next``."""
    since, text, court = int(args.get("since", 0)), args.get("text", "").lower(), args.get("court")
    top, count = int(args.get("from") or Verdict.max_id()), window(args)[1]
    start = max(top - count + 1, 1)
    rows = reversed(Verdict.load_some(start, top - start + 1)) if top else []
    found = [v for v in rows if v.status != "draft"
             and v.issued_at >= since and (not court or (v.case.court and v.case.court.id == court))
             and text in f"{v.decision} {v.case.title}".lower()]
    return {"verdicts": [verdict_view(v) for v in found], "next": start - 1 if start > 1 else None}
