"""Filings (GGG Domain 6): a request, or an application for an entitlement, and who handles it.

A filing goes to the department its filer chose or its kind's Procedure names; with neither it waits for whoever routes
filings (a holder of ``filing.route``) to send it on. In its department any member may take it, and the head may give it
to one. The filer and the department talk through messages on it; a message that carries personal data refers to an
encrypted document.

No permission covers these operations: who may call one depends on the filing (its filer's side, the department it is
with, whoever routes filings), so each is ``public`` to the permission check and refuses anyone else itself."""
from core import auth, chain, poa
from core.db import Conflict, Fail, Forbidden, each, find, indexed_ids, next_id, page_by, sized, view
from ggg import Department, FilingMessage, License, Request
from api.entitlements import acts_for, answers_for, holds
from core.op import op

# The rows a filing can be, by the kind its Ref names. GGG names an application an Entitlement.
KINDS = {"Request": Request, "License": License, "Entitlement": License}
MESSAGES_MAX = 500  # the messages a filer writes on a filing, each a row of the realm


def filing_of(ref):
    """The Request or License that the Ref ``ref`` ("Request:REQ-1", "Entitlement:LIC-2") names."""
    kind, _, key = str(ref or "").partition(":")
    if kind not in KINDS:
        raise Fail(f"a filing is a Request or an Entitlement, not {ref!r}")
    return find(KINDS[kind], key)


def ref_of(row):
    return f"{'Request' if isinstance(row, Request) else 'License'}:{row.id}"


def department_of(row):
    """The id of the department the filing is with, or ""."""
    if isinstance(row, Request):
        return row.department
    return row.issued_by.id if row.issued_by else ""


def set_department(row, department):
    if isinstance(row, Request):
        row.department = department.id if department else ""
    else:
        row.issued_by = department


def filer(row):
    """The Ref of who filed: a request's ``by``, an application's holder."""
    return row.by if isinstance(row, Request) else row.holder


def staff(department, user):
    from api.crypto import on_staff

    return bool(department) and on_staff(department, user)


def head(department, user):
    return bool(department) and find(Department, department).head == user and auth.acts_in_office(user)


def handling(row):
    return {"filing": ref_of(row), "department": department_of(row) or None, "assignee": row.assignee or None}


def open_filing(args):
    row = filing_of(args["filing"])
    if row.status not in ("filed", "applied"):
        raise Conflict(f"{row.id} is {row.status}: a filing is routed and taken only while it waits for a decision")
    return row


@op(None, public=True, returns="handling")
def filing_route(c, args):
    """Send the waiting ``filing`` (``Request:id`` or ``Entitlement:id``) to ``department``, or with none back to whoever
    routes filings: by a holder of ``filing.route``, or by a member of the department it is with. The member who took
    it no longer has it. Returns its ``handling``: the filing, its department and its assignee."""
    row = open_filing(args)
    if not (holds(c.user, "filing.route") or staff(department_of(row), c.user)):
        raise Forbidden("only whoever routes filings, or the department it is with, sends a filing on")
    set_department(row, find(Department, args["department"]) if args.get("department") else None)
    row.assignee = ""
    return {"handling": handling(row)}


@op(None, public=True, returns="handling")
def filing_assign(c, args):
    """Who handles the waiting ``filing`` in its department: a member takes it (``assignee`` themselves), the head gives
    it to a member, and with no ``assignee`` the member who has it, or the head, gives it back. Returns its
    ``handling``."""
    row = open_filing(args)
    department, assignee = department_of(row), args.get("assignee") or ""
    if not department:
        raise Conflict(f"{row.id} waits to be routed to a department")
    if assignee and not staff(department, assignee):
        raise Fail(f"{assignee} is no member of {department}")
    if assignee == c.user or head(department, c.user) or (not assignee and row.assignee == c.user):
        row.assignee = assignee
        return {"handling": handling(row)}
    raise Forbidden(f"only a member of {department} takes it, and only its head gives it to another")


def side(row, user, writing=False):
    """The Ref a message by ``user`` on the filing is from: the filer's (the filer, their guardian or an administrator
    of the filing organization), or the department's it is with; None for anyone else. Who writes (``writing``) for an
    organization's filing acts for it now (``acts_for``), whoever filed it; a filing of their own stays theirs."""
    who = filer(row)
    if writing:
        mine = who == f"User:{user}" or acts_for(user, who)
    else:
        mine = row.by == f"User:{user}" or answers_for(user, who)
    if mine:
        return who
    department = department_of(row)
    return f"Department:{department}" if staff(department, user) else None


def refuse_side(c, sender):
    """Refuse a delegate's call that would speak or read for ``sender``, a department or an organization, under a grant
    that does not reach it: a grant reaches an office's or an organization's filings as it reaches its inbox, by naming
    it or by saying everything (core.poa.reads_inbox). A member's own side needs no more than the grant that covers the
    call."""
    from ggg import Delegation

    if not c.delegated or sender.partition(":")[0] not in poa.INBOX_GROUPS:
        return
    grant = Delegation["id", c.grant] if c.grant else None
    if grant is None or not poa.reads_inbox(grant, sender):
        raise auth.Denied(f"{sender} answers for itself: this power of attorney does not reach it")


@op(None, public=True, returns="message")
def filing_message(c, args):
    """Write a message on ``filing``, by its filer or a member of the department it is with: ``body`` refers to an
    encrypted document whenever it carries personal data, and ``reply_by`` (a date) asks the filer for something by
    that day, such as a missing document. The filer writes at most MESSAGES_MAX on a filing. Returns
    ``message``."""
    row = filing_of(args["filing"])
    sender = side(row, c.user, writing=True)
    if sender is None:
        raise Forbidden("only the filer and the department the filing is with write on it")
    refuse_side(c, sender)
    if not (isinstance(args.get("body"), str) and args["body"]):
        raise Fail("a message has a body")
    reply_by = int(args.get("reply_by") or 0)
    if reply_by and not sender.startswith("Department:"):
        raise Fail("only the department asks the filer to reply by a date")
    if (not sender.startswith("Department:")
            and len(indexed_ids(FilingMessage, "filing", ref_of(row), 1, MESSAGES_MAX)) == MESSAGES_MAX
            and sum(not m.sender.startswith("Department:") for m in each(FilingMessage, "filing", ref_of(row))) >= MESSAGES_MAX):
        raise Conflict(f"you wrote {MESSAGES_MAX} messages on {ref_of(row)} already, the most a filer writes on one")
    m = FilingMessage(id=next_id(FilingMessage, "MSG"), filing=ref_of(row), sender=sender, author=c.user,
                      body=args["body"], reply_by=reply_by, at=chain.now())
    return {"message": m.id}


@op(None, read=True, public=True, returns="messages")
def filing_messages(c, args):
    """One page of the messages on ``filing`` (``from``, ``count``), for its filer and the department it is with;
    ``next`` continues it. A page also ends by size (core.db.sized)."""
    row = filing_of(args["filing"])
    reader = side(row, c.user)
    if reader is None:
        raise Forbidden("only the filer and the department the filing is with read its messages")
    refuse_side(c, reader)
    rows, more = page_by(FilingMessage, "filing", ref_of(row), args)
    shown, more = sized(rows, view, more)
    return {"messages": shown, "next": more}
