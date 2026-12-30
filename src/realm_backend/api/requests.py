"""Requests to the realm: a petition, a complaint, a request for information or for one's personal data (GGG Domain 6).

The kinds are the realm's. Legislation sets a request's due date and says what silence means, recording it with
``request_decide``. A ``body`` or ``reply`` that holds personal data is the id of an encrypted Document. A request is a
filing: it goes to the department the filer chose or its kind's Procedure names, or waits for whoever routes filings
(api.filings)."""
from core import auth, chain
from core.db import Conflict, Fail, Forbidden, NotFound, each, find, next_id, page, sized, view
from ggg import Department, Organization, Request
from api.entitlements import administers, holds, on_its_department, principals, routed_to
from core.op import holds_for, op


# The requests one filer (a member, an organization, a dependant) may have waiting for a decision at once: each is a row
# the realm keeps, with a body of up to a Json field. A decided request frees its place. One filed before the realm
# counted them (Request.by unindexed then) is not counted.
OPEN_MAX = 20
ORGANIZATION_OPEN_MAX = 100  # an organization, which files for many under one id


def refuse_more_open(by):
    """Refuse a new request of ``by`` while OPEN_MAX of theirs wait for a decision, ORGANIZATION_OPEN_MAX for an
    organization."""
    most = ORGANIZATION_OPEN_MAX if by.startswith("Organization:") else OPEN_MAX
    waiting = sum(1 for r in each(Request, "by", by) if r.status == "filed")
    if waiting >= most:
        raise Conflict(f"{waiting} requests of {by} wait for a decision already: at most {most} wait at once")


def filer(user, organization):
    """Who files: ``user``, or the ``organization`` they administer."""
    if not organization:
        return f"User:{user}"
    org = find(Organization, organization)
    if not administers(org, user):
        raise Forbidden(f"you do not administer {org.id}")
    return f"Organization:{org.id}"


def filed_by(args):
    return principals(find(Request, args["request"]).by)


def valid_filing(args):
    if not (isinstance(args["kind"], str) and args["kind"]):
        raise Fail("a request has a kind")


def valid_due(args):
    for key in ("due_at", "extension_limit"):
        if args.get(key) is not None and type(args[key]) is not int:
            raise Fail(f"{key} is a date, YYYY-MM-DD, or a time in seconds")


@op("request.file", check=valid_filing, private=("body",), secret=("body",), returns="request")
def request_file(c, args):
    """File a request of ``kind`` (the realm's word, such as petition) about ``subject`` (in clear, with no personal
    data: whoever routes filings reads it) with a ``body``, for you or for an ``organization`` you administer, to
    ``department`` (default the one its kind's Procedure names; with neither it waits to be routed). A body that holds
    personal data is the id of an encrypted Document, never the data; the audit log keeps neither. At most OPEN_MAX of
    a filer's requests wait for a decision at once, ORGANIZATION_OPEN_MAX of an organization's. Returns ``request``,
    filed."""
    department = routed_to(args["kind"], args.get("department"))
    by = filer(c.user, args.get("organization"))
    refuse_more_open(by)
    r = Request(id=next_id(Request, "REQ"), kind=args["kind"], by=by,
                subject=args.get("subject") or "", body=args["body"], filed_at=chain.now(),
                department=department.id if department else "")
    return {"request": r.id}


@op("self.data_view", read=True, returns="request")
def request_get(c, args):
    """``request`` (an id), if it is yours or your organization's; any other is not found. Anyone who decides
    requests lists them with request_list. Returns the ``request``."""
    r = find(Request, args["request"])
    if c.user not in principals(r.by) or (auth.is_banned(c.user) and r.by != f"User:{c.user}"):
        raise NotFound(f"unknown Request '{r.id}'")  # a banned member reads only their own, not an organization's
    return {"request": view(r)}


def orphaned(r):
    """Whether ``r`` is with a department that was deleted: it waits for whoever routes filings to send it on
    (filing_route), and nobody decides it before."""
    return bool(r.department) and Department["id", r.department] is None


def decides(c, r, held=None):
    """Whether ``c`` is among those who decide ``r`` and read it whole (request_list): a holder of request.decide for
    the department it is with, anyone who holds it while it waits to be routed, and whoever routes filings for one
    whose department was deleted. ``held`` keeps the answer per department for a page."""
    if not r.department or c.origin in ("replay", "codex"):
        return True
    held = {} if held is None else held
    if r.department not in held:
        d = Department["id", r.department]
        held[r.department] = holds(c.user, "filing.route") if d is None else holds_for(d, c.user, "request.decide")
    return held[r.department]


def exported(c, r, shown):
    """``shown``, request ``r`` as an export gives it: whole to its filer and to whoever decides it (``decides``, with
    request.decide), as their own reads give it; to anyone else without its ``body`` and ``reply``."""
    if c.user in principals(r.by) or holds(c.user, "request.decide") and decides(c, r):
        return shown
    return {**shown, "body": None, "reply": ""}


def listed(r, args):
    if any(args.get(k) and getattr(r, k) != args[k] for k in ("kind", "status", "department", "assignee")):
        return False
    return args.get("routed") is None or bool(r.department) == bool(args["routed"])


@op("request.decide", read=True, returns="requests")
def request_list(c, args):
    """One page of requests (``from``, ``count``), optionally only those of ``kind``, ``status`` (filed or
    decided), ``department`` and ``assignee``, and with ``routed`` false those waiting to be routed; ``next`` continues
    it. A page can hold fewer matches than ``count``: follow ``next``. It lists the requests of the departments the caller
    holds request.decide for (op.holds_for), and those waiting to be routed; a ``department`` the caller does not hold
    it for is refused. The requests of a department that was deleted are listed to whoever routes filings
    (``filing.route``). A page also ends by size (core.db.sized)."""
    if args.get("department"):
        on_its_department(c, find(Department, args["department"]), "request.decide",
                          f"the list of {args['department']}'s requests")
    held = {}
    rows, more = page(Request, args, lambda r: listed(r, args) and decides(c, r, held))
    shown, more = sized(rows, view, more)
    return {"requests": shown, "next": more}


def open_request(c, args):
    """The request a deadline or a decision is about: it must still be filed (I-LIC-3: a decided request is final), and
    the caller hold request.decide for the department it is with (entitlements.on_its_department). One that was with
    a department since deleted is sent on first (``orphaned``)."""
    r = find(Request, args["request"])
    if orphaned(r) and c.origin not in ("replay", "codex"):
        raise Conflict(f"{r.id} was with {r.department}, which was deleted: whoever routes filings sends it on first "
                       "(filing_route)")
    on_its_department(c, Department["id", r.department] if r.department else None, "request.decide", r.id)
    if r.status != "filed":
        raise Conflict(f"{r.id} is {r.status}")
    return r


@op("request.decide", parties=filed_by, check=valid_due, returns="request")
def request_set_due(c, args):
    """Set or move the deadline ``due_at`` of the filed ``request``, never past its ``extension_limit``. The limit
    can be given once, with the first deadline or later; a second one is a conflict."""
    r, given = open_request(c, args), args.get("extension_limit")
    if given and r.extension_limit:
        raise Conflict(f"{r.id} has its extension limit already")
    limit = given or r.extension_limit
    if limit and args["due_at"] > limit:
        raise Fail(f"the deadline of {r.id} cannot pass its extension limit")
    r.due_at, r.extension_limit = args["due_at"], limit
    return {"request": r.id}


@op("request.decide", parties=filed_by, private=("reply",), secret=("reply",), returns="request")
def request_decide(c, args):
    """Decide the filed ``request``: ``decision`` is the realm's word for the outcome (granted, refused,
    refused_by_silence), with an optional ``reply``; a reply that holds personal data is the id of an encrypted
    Document. A decided request is final."""
    r = open_request(c, args)
    if not (isinstance(args["decision"], str) and args["decision"]):
        raise Fail("a decision says what was decided")
    r.status, r.decision, r.reply, r.decided_at = "decided", args["decision"], args.get("reply", ""), chain.now()
    return {"request": r.id}
