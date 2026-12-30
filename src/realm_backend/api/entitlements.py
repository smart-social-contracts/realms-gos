"""Entitlements (GGG Domain 6): a right a department grants a holder by a decision, a permit, a school place, a
benefit. GGG called them licences until 0.3.1; the rows keep the name ``License`` and the permissions theirs
(``license.apply``, ``license.issue``, ``license.revoke``), so that stored licences and the profiles that grant them
stay as they are. ``license_list`` and ``license_verify`` answer as they did, for the extensions that still call them.

An application is a filing: it goes to the department its kind's Procedure names, or the applicant's choice, or with
neither waits for whoever routes filings (api.filings)."""
from core import auth, chain, localtime
from core.db import Conflict, Fail, Forbidden, Unavailable, deref, each, find, next_id, page, page_by, sized, view
from core.pending import quoted, readable, you_sign
from ggg import Attribute, Calendar, Department, Human, Land, License, Organization, Procedure
from core.op import holds_for, op
from api.proposals import realm_wide, whole

SHOWN = ("id", "kind", "holder", "subject", "assignee", "decision_due", "issued_at", "accept_by", "expires_at", "land")
NS = 10**9  # the chain counts seconds, localtime nanoseconds
# The operations' text for GGG's PeriodUnit, as the legislation library tags it.
PERIOD_UNITS = {"day": "Day", "working_day": "WorkingDay", "month": "Month", "year": "Year"}
STATUSES = ("applied", "offered", "active", "rejected", "suspended", "revoked", "expired")


def status_of(e):
    """Its status now: an offer not accepted by its last day is expired, whoever reads it."""
    if e.status == "offered" and e.accept_by and chain.now() >= e.accept_by:
        return "expired"
    return e.status


def valid(e):
    return status_of(e) == "active" and (not e.expires_at or chain.now() < e.expires_at)


def active(holder, kind):
    """The entitlement of ``kind`` that authorizes ``holder`` (`Entity:id`) now, or None."""
    return next((x for x in each(License, "holder", holder) if x.kind == kind and valid(x)), None)


def representatives(org):
    return {a.user for p in org.positions for a in p.appointments if a.status == "active"}


def guards(a, human):
    """Whether attribute ``a`` makes its person the guardian of the person ``human`` (an id) now."""
    return (a.kind == "guardian_of" and a.value == human and a.status == "verified"
            and (not a.expires_at or chain.now() < a.expires_at))


def guardian(user, human):
    """Whether ``user`` is the verified guardian of the person ``human`` (an id): their own person's attributes say."""
    return any(guards(a, human) for h in each(Human, "user", user) for a in each(Attribute, "human", h.id))


def guardians(human):
    """Who acts for the person ``human``: the members whose verified ``guardian_of`` attribute names them, found from
    the attributes the person's row lists (Human.guardian_attributes)."""
    person, found = Human["id", human], set()
    for key in (person.guardian_attributes if person and isinstance(person.guardian_attributes, list) else []):
        a = Attribute["id", key]
        if a and guards(a, human) and Human["id", a.human]:
            found.add(Human["id", a.human].user)
    return found - {""}


def answers_for(user, ref):
    """Whether ``user`` answers for `Entity:id` (``principals``), asked of one user."""
    kind, _, key = ref.partition(":")
    if kind == "Organization":  # a banned member reads only their own records, not an organization's
        org = find(Organization, key)
        return (user in auth.admins_of(org) or user in representatives(org)) and not auth.is_banned(user)
    if kind == "Human":
        return find(Human, key).user == user or guardian(user, key)
    return key == user


def acts_for(user, ref):
    """Whether ``user`` acts for `Entity:id` now: as ``answers_for``, but for an organization only an admin or a
    representative who is not suspended (auth.acting_admin, auth.acts_in_office). A verified guardian keeps acting for
    the person in their care: a child does not lose their filings because a parent is suspended."""
    kind, _, key = ref.partition(":")
    if kind == "Organization":
        org = find(Organization, key)
        return auth.acting_admin(org, user) or (user in representatives(org) and auth.acts_in_office(user))
    return answers_for(user, ref)


def principals(ref):
    """Who answers for `Entity:id`: the user, an organization's admins and representatives, or a person's own account
    and their verified guardians."""
    kind, _, key = ref.partition(":")
    if kind == "Organization":
        org = find(Organization, key)
        return set(auth.admins_of(org)) | representatives(org)
    if kind == "Human":
        person = find(Human, key)
        return ({person.user} if person.user else set()) | guardians(person.id)
    return {key}


def holders(args):
    return principals(find(License, args["entitlement"]).holder)


def administers(org, user):
    """Whether ``user`` acts for the active organization ``org`` as its admin (auth.acting_admin)."""
    return org.status == "active" and auth.acting_admin(org, user)


def applicant(ref, user):
    """Refuse ``user`` applying for ``ref``: they apply for themselves, an organization they administer, or a person
    they are the verified guardian of."""
    entity = deref(ref)
    if ref == f"User:{user}" or isinstance(entity, Organization) and administers(entity, user):
        return
    if isinstance(entity, Human) and (entity.user == user or guardian(user, entity.id)):
        return
    raise Forbidden(f"you cannot apply for {ref}")


def holds(user, permission):
    held = auth.permissions(user)
    return permission in held or "all" in held


def due_by(kind, period, start, what):
    """The end, in seconds, of the realm-local day ``period`` (a Period) after ``start``: that day counts in full.
    Working days need the calendar of the layers the realm runs (realms-gos#505); a realm with none cannot date it."""
    from realms.legislation.calendar import Calendar as Layers
    from realms.legislation.errors import LegislationError
    from realms.legislation.periods import Period

    try:
        _, _, end = localtime.add_period(start * NS, Period(period["count"], PERIOD_UNITS[period["unit"]]), Layers())
    except LegislationError as e:
        raise Unavailable(f"the {what} of a {kind} entitlement cannot be dated: {e}")
    return end // NS


def decision_due(kind, applied_at):
    """When a decision on an application of ``kind``, made at ``applied_at``, is due by its Procedure: the end of the
    last day of the deadline on the realm's clock, because that day counts in full and positive silence applies only
    after it. 0 when the kind has no procedure, or none with a deadline."""
    procedure = Procedure["id", kind]
    deadline = procedure.decision_deadline if procedure else None
    return due_by(kind, deadline, applied_at, "decision") if deadline else 0


def routed_to(kind, chosen):
    """The department a filing of ``kind`` goes to: the filer's choice, else its Procedure's; None to wait for whoever
    routes filings."""
    name = chosen or (Procedure["id", kind].department if Procedure["id", kind] else "")
    return find(Department, name) if name else None


def given(conditions):
    """``conditions`` as a caller gives them. Which entitlement an application renews is the realm's to record:
    entitlement_renew records it, for the entitlement it is asked to renew."""
    if isinstance(conditions, dict) and "renews" in conditions:
        raise Fail("conditions do not name the entitlement an application renews: entitlement_renew records it")
    return conditions


def renewed(e):
    """The active entitlement that granting ``e`` ends: the one it renews (entitlement_renew), when that is still the
    same holder's, of the same kind. None otherwise."""
    old = License["id", (e.conditions or {}).get("renews") or "-"] if isinstance(e.conditions, dict) else None
    if old and old.id != e.id and old.holder == e.holder and old.kind == e.kind and old.status == "active":
        return old
    return None


# The applications one holder (a member, an organization, a dependant) may have waiting at once, applied for or offered:
# each is a row the realm keeps. A decided one frees its place.
OPEN_MAX = 20
ORGANIZATION_OPEN_MAX = 100  # an organization, which holds many permits under one id


def refuse_more_open(holder):
    """Refuse a new application for ``holder`` while OPEN_MAX of theirs wait for a decision or an acceptance,
    ORGANIZATION_OPEN_MAX for an organization."""
    most = ORGANIZATION_OPEN_MAX if holder.startswith("Organization:") else OPEN_MAX
    waiting = sum(1 for e in each(License, "holder", holder) if e.status in ("applied", "offered"))
    if waiting >= most:
        raise Conflict(f"{waiting} applications of {holder} wait already: at most {most} wait at once")


def application(c, kind, subject, holder, department, evidence_ref, conditions, land):
    applicant(holder, c.user)
    refuse_more_open(holder)
    issuer = routed_to(kind, department)
    parcel = find(Land, land).id if land else ""
    now = chain.now()
    e = License(id=next_id(License, "LIC"), kind=kind, holder=holder, by=f"User:{c.user}", subject=subject or "",
                status="applied", applied_at=now, decision_due=decision_due(kind, now), evidence_ref=evidence_ref,
                conditions=conditions, land=parcel)
    if issuer:
        e.issued_by = issuer
    return {"entitlement": e.id}


@op("license.apply", returns="entitlement")
def entitlement_apply(c, args):
    """Apply for an entitlement of ``kind``, about ``subject`` (in clear, with no personal data: whoever routes filings
    reads it), for ``holder`` (default you; ``Organization:id`` of one you administer, or ``Human:id`` of a person you
    are the verified guardian of), to ``department`` (default the one its kind's Procedure names; with neither it waits
    to be routed), with optional ``evidence_ref``, ``conditions`` and the parcel ``land`` it is for, which must exist.
    At most OPEN_MAX of a holder's applications wait at once, ORGANIZATION_OPEN_MAX of an organization's. Returns
    ``entitlement``."""
    return application(c, args["kind"], args.get("subject", ""), args.get("holder") or f"User:{c.user}",
                       args.get("department"), args.get("evidence_ref", ""), given(args.get("conditions", {})),
                       args.get("land", ""))


@op("license.apply", returns="entitlement")
def entitlement_renew(c, args):
    """Apply to renew the active or expired ``entitlement``, optionally with new ``evidence_ref``. Approving the renewal
    expires the old one. Returns the new application's ``entitlement``."""
    old = find(License, args["entitlement"])
    if status_of(old) not in ("active", "expired"):
        raise Conflict(f"{old.id} is {status_of(old)}")
    return application(c, old.kind, old.subject, old.holder, old.issued_by.id if old.issued_by else None,
                       args.get("evidence_ref", old.evidence_ref), {**(old.conditions or {}), "renews": old.id}, old.land)


@op("license.apply", returns="entitlement")
def entitlement_accept(c, args):
    """Accept the offered ``entitlement`` by its ``accept_by`` day (enrol, pay a fee): its holder, or the holder's
    verified guardian, does. It is active from then; an offer not accepted in time is expired."""
    e = find(License, args["entitlement"])
    if not acts_for(c.user, e.holder):
        raise Forbidden(f"only the holder of {e.id} accepts it")
    if status_of(e) != "offered":
        raise Conflict(f"{e.id} is {status_of(e)}, not offered")
    e.status = "active"
    return {"entitlement": e.id, "status": e.status}


def of_the_entitlement(e):
    return f"entitlement {e.id} ({quoted(e.kind)}) of {quoted(e.holder)}"


def deciding(user, args, grant):
    e = find(License, args["entitlement"])
    if not args.get("approve"):
        return you_sign(f"Rejects the application for {of_the_entitlement(e)}")
    if args.get("expires_at"):
        expires = f"at the end of {localtime.date_text(whole('expires_at', args['expires_at']), 'expires_at')}"
    else:  # the default term runs from the day it is signed: a date would differ between the filing and the approval
        expires = f"{review_cycle() // 86400} days after you sign it"
    issuer = find(Department, args.get("department") or (e.issued_by.id if e.issued_by else ""))
    conditions = {**(e.conditions or {}), **given(args.get("conditions", {}))}
    old = renewed(e)
    ends = f"; it ends entitlement {old.id}, which is active" if old else ""
    return you_sign(f"Grants {of_the_entitlement(e)}, which expires {expires}{ends}",
                    ("Conditions", readable(conditions)), ("Issuing department", quoted(issuer.id)))


def in_zones(args, proposal=""):
    """The fact of an entitlement_decide call that is not one of its arguments (GGG's derived facts): the zones of the
    parcel the entitlement is for, for the legislation of a plan that holds back the decisions on its parcels."""
    land = find(License, args["entitlement"]).land
    return {"zones": Land["id", land].lies_in if land else []}


def on_its_department(c, department, permission, what):
    """Refuse a decision on the filing ``what`` to a caller who does not hold ``permission`` for ``department``, the one
    the filing is with (op.holds_for): a department decides on its own filings. One that waits to be routed, with no
    department yet, is any holder's; a replay of a decision the realm voted and a codex's call act for the realm."""
    if department is None or c.origin in ("replay", "codex"):
        return
    if not holds_for(department, c.user, permission):
        raise Forbidden(f"{what} is with {department.id}: you hold {permission} through no seat of it")


def review_cycle():
    cal = Calendar["1"]
    return cal.license_review_cycle if cal else 2 * 365 * 86400


@op("license.issue", signing=True, parties=holders, returns="entitlement", summary=deciding,
    title="Grant or reject an entitlement", derived=in_zones)
def entitlement_decide(c, args):
    """Grant the applied-for ``entitlement`` if ``approve`` is true, else reject it; the deciding ``department``
    defaults to the one it is with. On approval: ``expires_at`` (default now plus the entitlement review cycle, 2
    years) and extra ``conditions``. When its kind's Procedure gives the holder a time to accept (``acceptance``), a
    grant is offered until ``accept_by``; otherwise it is active at once. Returns ``status`` and ``expires_at``."""
    e, extra = find(License, args["entitlement"]), given(args.get("conditions", {}))
    if e.status != "applied":
        raise Conflict(f"{e.id} is {status_of(e)}, not an application")
    if not (args.get("department") or e.issued_by):
        raise Conflict(f"{e.id} waits to be routed to a department")
    if e.issued_by and args.get("department") and args["department"] != e.issued_by.id:
        raise Forbidden(f"{e.id} is with {e.issued_by.id}, which decides it, not {args['department']}")
    department = e.issued_by or find(Department, args["department"])
    on_its_department(c, department, "license.issue", e.id)
    e.issued_by = department
    if not args.get("approve"):
        e.status = "rejected"
        return {"entitlement": e.id, "status": e.status}
    now, procedure = chain.now(), Procedure["id", e.kind]
    acceptance = procedure.acceptance if procedure else None
    e.status, e.issued_at = ("offered" if acceptance else "active"), now
    e.accept_by = due_by(e.kind, acceptance, now, "acceptance") if acceptance else 0
    e.expires_at = int(args.get("expires_at") or now + review_cycle())
    e.conditions = {**(e.conditions or {}), **extra}
    old = renewed(e)
    if old:
        old.status = "expired"
    return {"entitlement": e.id, "status": e.status, "expires_at": e.expires_at}


def suspending(user, args, grant):
    e = find(License, args["entitlement"])
    if args.get("resume"):
        return you_sign(f"Reinstates the suspended {of_the_entitlement(e)}")
    return you_sign(f"Suspends the {status_of(e)} {of_the_entitlement(e)}")


@op("license.revoke", signing=True, parties=holders, returns="entitlement", summary=suspending,
    title="Suspend or reinstate an entitlement")
def entitlement_suspend(c, args):
    """Suspend the active ``entitlement``, or with ``resume`` true reinstate a suspended one."""
    e = find(License, args["entitlement"])
    on_its_department(c, e.issued_by, "license.revoke", e.id)
    before, after = ("suspended", "active") if args.get("resume") else ("active", "suspended")
    if status_of(e) != before:
        raise Conflict(f"{e.id} is {status_of(e)}")
    e.status = after
    return {"entitlement": e.id, "status": after}


def revoking(user, args, grant):
    e = find(License, args["entitlement"])
    return you_sign(f"Revokes for good the {status_of(e)} {of_the_entitlement(e)}")


@op("license.revoke", signing=True, parties=holders, returns="entitlement", summary=revoking,
    title="Revoke an entitlement")
def entitlement_revoke(c, args):
    """Revoke the active or suspended ``entitlement`` for good."""
    e = find(License, args["entitlement"])
    on_its_department(c, e.issued_by, "license.revoke", e.id)
    revoke(e)
    return {"entitlement": e.id, "status": e.status}


def revoke(e):
    """Entitlement ``e`` revoked for good, whoever revokes it (entitlement_revoke, a penalty): only an active or a
    suspended one. Conflict otherwise."""
    if status_of(e) not in ("active", "suspended"):
        raise Conflict(f"{e.id} is {status_of(e)}")
    e.status = "revoked"


def shown(e):
    department = e.issued_by.id if e.issued_by else ""
    return {**view(e, *SHOWN), "status": status_of(e), "by": e.by or e.holder, "department": department,
            "issued_by": department, "valid": valid(e)}


def private(e):
    procedure = Procedure["id", e.kind]
    return bool(procedure and procedure.private_filer)


def reads(e, user):
    """Whether ``user`` reads ``e``: anyone, unless its kind's Procedure keeps who filed private, which then only the
    filer, the holder's side, the department it is with and, while it waits to be routed, whoever routes filings read."""
    if not private(e):
        return True
    from api.crypto import on_staff

    if e.by == f"User:{user}" or answers_for(user, e.holder):
        return True
    if e.issued_by:
        return on_staff(e.issued_by.id, user)
    return holds(user, "filing.route")


def matches(e, args):
    if any(args.get(k) and getattr(e, k) != args[k] for k in ("kind", "holder", "assignee")):
        return False
    if args.get("status") and status_of(e) != args["status"]:
        return False
    if args.get("department") and not (e.issued_by and e.issued_by.id == args["department"]):
        return False
    return args.get("routed") is None or bool(e.issued_by) == bool(args["routed"])


def listing(c, args):
    rows, more = page_by(License, "holder", args["holder"], args) if args.get("holder") else page(License, args)
    return sized([x for x in rows if matches(x, args) and reads(x, c.user)], shown, more)


@op(None, read=True, public=True, returns="entitlements")
def entitlement_list(c, args):
    """One page of entitlements (``from``, ``count``), optionally only those of ``holder``, ``kind``, ``status``,
    ``department``, ``assignee``, and with ``routed`` false those waiting to be routed; ``next`` continues it. A page can
    hold fewer matches than ``count``: follow ``next``. The kinds whose Procedure keeps who filed private are listed
    only to the filer, the department and, while unrouted, whoever routes filings. A page also ends by size
    (core.db.sized)."""
    rows, more = listing(c, args)
    return {"entitlements": rows, "next": more}


def verified(c, key, args):
    """Whether the entitlement asked about is valid, and its record, for ``c.user``. Of a kind whose Procedure keeps
    who filed private, only who reads it (``reads``) learns either: to anyone else it reads as one that is not valid,
    as one that does not exist does."""
    e = find(License, key) if key else active(args["holder"], args["kind"])
    if e is None or not reads(e, c.user):
        return False, None
    return valid(e), shown(e)


@op(None, read=True, public=True)
def entitlement_verify(c, args):
    """Whether ``entitlement``, or else the entitlement of ``kind`` that ``holder`` (``Entity:id``) holds, is valid
    now. Returns ``valid`` and the ``entitlement``."""
    ok, shows = verified(c, args.get("entitlement"), args)
    return {"valid": ok, "entitlement": shows}


@op(None, read=True, public=True, returns="licenses")
def license_list(c, args):
    """Deprecated since 0.8.3, for the extensions that still call it: entitlement_list, under the name GGG 0.2 gave it.
    Returns ``licenses`` and ``next``."""
    rows, more = listing(c, args)
    return {"licenses": rows, "next": more}


@op(None, read=True, public=True)
def license_verify(c, args):
    """Deprecated since 0.8.3: entitlement_verify, under the name GGG 0.2 gave it, with ``license`` for
    ``entitlement``. Returns ``valid`` and the ``license``."""
    ok, shows = verified(c, args.get("license"), args)
    return {"valid": ok, "license": shows}


SILENCES = ("positive", "negative")


def valid_period(args, name):
    period = args.get(name)
    if period is not None and not (
            isinstance(period, dict) and type(period.get("count")) is int and period["count"] >= 0
            and isinstance(period.get("unit"), str) and period["unit"] in PERIOD_UNITS):
        raise Fail(f"{name} is a count of {', '.join(PERIOD_UNITS)}, such as 3 months")


def valid_procedure(args):
    """Refuse a deadline or an acceptance that is no Period, or a silence that is neither positive nor negative."""
    valid_period(args, "decision_deadline")
    valid_period(args, "acceptance")
    if args.get("silence") not in (None, *SILENCES):
        raise Fail(f"silence is {' or '.join(SILENCES)}")


@op("procedure.define", governed=realm_wide, check=valid_procedure, returns="procedure")
def procedure_define(c, args):
    """Define, or redefine, how filings of ``kind`` (applications for an entitlement, or requests) are handled: who
    starts it (``initiated_by``), optionally the ``matter``, the ``department`` they go to (none: whoever routes filings
    sends each one on), whether who filed is private (``private_filer``), a ``decision_deadline`` (a Period
    ``{"count": 3, "unit": "month"}``, the unit day, working_day, month or year), what ``silence`` means (positive
    grants, negative refuses), how long a holder has to accept a grant (``acceptance``, a Period; none: active at once),
    the ``legislation`` that says so and ``facts``. The filings that follow take their ``decision_due`` from it.
    Returns ``procedure``, the kind."""
    if args.get("department"):
        find(Department, args["department"])
    p = Procedure["id", args["kind"]] or Procedure(id=args["kind"])
    p.initiated_by, p.matter = args["initiated_by"], args.get("matter", "")
    p.department, p.private_filer = args.get("department") or "", bool(args.get("private_filer"))
    p.decision_deadline, p.silence = args.get("decision_deadline"), args.get("silence", "")
    p.acceptance = args.get("acceptance")
    p.legislation, p.facts = args.get("legislation", ""), args.get("facts") or {}
    return {"procedure": p.id}


@op("realm.data_view", read=True, returns="procedures")
def procedure_list(c, args):
    """The realm's procedures, ``count`` at a time (default 100, at most 500) from row ``from`` (default 1). Returns
    ``procedures`` and ``next`` (null at the end)."""
    rows, nxt = page(Procedure, args)
    return {"procedures": [view(p) for p in rows], "next": nxt}
