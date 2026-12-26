from core import chain, language, legislation, poa
from core.db import Fail, Forbidden, deref, find, next_id, page_by, ref, view
from ggg import Delegation, Event, External, Follower, Membership, MemberRealm, Notification, Quarter, Realm, SyncSource, User
from core.op import op, ops, redacted
from api.external import queue
from api.proposals import acting_seats, appointed

SHOWN = ("id", "recipient", "topic", "title", "body", "href", "sender", "visibility", "at")


def notify(recipient, title, body="", href="", topic="", sender="", translations=(), sent_as=""):
    """Leave a notification for ``recipient`` ("User:alice", "Department:Health", "Organization:clinic-b"). A notice
    with no ``sender`` is the realm's own."""
    return Notification(id=next_id(Notification, "N"), recipient=recipient, title=title, body=body, href=href,
                        topic=topic, sender=sender, at=chain.now(), translations=list(translations),
                        sent_as=sent_as).id


def seats(user):
    """The departments and organizations where ``user`` acts in a seat, as refs ("Department:Economy")."""
    return {ref(a.position.department or a.position.organization) for a in acting_seats(user)}


def sender_card(sender, sent_as=""):
    """Who sent a notice, as its readers see it: ``kind`` and ``name``, by what the realm knows of the sender.

    - ``office``: a member sent it from a seat (notification_send's ``office``): the department's or organization's
      name, and ``by``, the member's;
    - ``user``: a member of this realm: their name (nickname) and ``seats``, the titles of the seats they hold now;
    - ``realm``: the realm itself (its own notices have no sender), the capital of this quarter, or a realm linked to
      this one (a sync source or a follower), by its name;
    - ``quarter``: one of this realm's quarters, by its name.

    None for a sender the realm does not know. A notice is its sender's act towards its readers, so they see who sent
    it, as on a letter, without ``user.view`` (the user, 2 Dec 2026: "the 'from' should have an alias"; 3 Dec: "what if
    the sender is a department or organization or another realm or quarter?")."""
    realm = Realm["1"]
    if not sender or sender == chain.self_id():
        return {"kind": "realm", "name": realm.name or ""}
    user = User["id", sender]
    if user and sent_as:
        return {"kind": "office", "name": sent_as.partition(":")[2], "by": (user.nickname or "").strip()}
    if user:
        titles = sorted({a.position.title for a in appointed(sender) if a.position and a.position.title})
        return {"kind": "user", "name": (user.nickname or "").strip(), "seats": titles}
    quarter = Quarter["id", sender]
    if quarter:
        return {"kind": "quarter", "name": quarter.name or f"Quarter {quarter.index}"}
    for link in (Membership["id", sender], MemberRealm["id", sender], SyncSource["id", sender], Follower["id", sender]):
        if link:
            return {"kind": "realm", "name": link.name or ""}
    if sender == (realm.federation_realm_id or ""):
        return {"kind": "realm", "name": ""}  # the capital of this quarter, which keeps no name for it
    return None


def in_language(n, tag):
    """``n`` as a reader whose language is ``tag`` reads it: the title and body in their language, when it has one."""
    found = language.pick(n.translations, tag)
    return {"title": found["title"], "body": found.get("body") or n.body} if found else {}


def addressed_to(c):
    """The recipients whose notifications the caller reads: themselves and where they hold a seat. A delegate reads the
    member's own, and the inbox of an office or organization only when its grant names that one (core.poa.reads_inbox):
    the inboxes of an office belong to the people who hold its seats."""
    held = seats(c.user)
    if c.delegated:
        return {f"User:{c.user}"} | {r for r in held if poa.reads_inbox(Delegation["id", c.grant], r)}
    return {f"User:{c.user}"} | held


def inbox(c, args):
    """``recipient`` (default "User:<you>"), which must be you or a department or organization where you hold a seat."""
    recipient = args.get("recipient") or f"User:{c.user}"
    if recipient not in addressed_to(c):
        raise Forbidden(f"you do not read {recipient}'s notifications")
    return recipient


@op("self.data_view", read=True, returns="notifications")
def notification_list(c, args):
    """The notifications of ``recipient`` (default "User:<you>"; or "Department:<id>", "Organization:<id>" where
    you hold a seat), oldest first, ``count`` at a time (default 100, at most 500) from row ``from`` (default 1);
    ``unread`` keeps only those you have not read. Returns ``notifications`` and ``next`` (null at the end); each
    notification's ``from`` says who sent it (sender_card)."""
    rows, nxt = page_by(Notification, "recipient", inbox(c, args), args)
    rows = [n for n in rows if not (args.get("unread") and c.user in n.read_by)]
    reader = User["id", c.user]
    tag = reader.language if reader else ""
    cards = {k: sender_card(*k) for k in {(n.sender, n.sent_as) for n in rows}}
    return {"notifications": [{**view(n, *SHOWN), **in_language(n, tag), "read": c.user in n.read_by,
                               "read_by": [c.user] if c.user in n.read_by else [],  # who else read it is theirs
                               "from": cards[(n.sender, n.sent_as)]} for n in rows],
            "next": nxt}


def left_unread(c, n):
    """A delegate leaves the member's power-of-attorney notices unread: they are how the member learns what it did, and
    what waits for their approval (topics ``poa`` and ``poa.confirm``)."""
    return c.delegated and n.topic.split(".")[0] == poa.TOPIC


@op("self.data_manage")
def notification_read(c, args):
    """Mark notifications as read: ``notification`` (one id), or with ``all`` a page of ``recipient``'s (default
    "User:<you>"), ``count`` (default 100, at most 500) from row ``from`` (default 1); call again with ``next`` until
    it is null. Returns ``read``, how many were newly marked. A delegate marks none of the member's power-of-attorney
    notices (topic ``poa``): by id it is refused, and with ``all`` they stay unread."""
    if args.get("all"):
        rows, nxt = page_by(Notification, "recipient", inbox(c, args), args)
    else:
        rows, nxt = [find(Notification, args["notification"])], None
        if rows[0].recipient not in addressed_to(c):
            raise Forbidden(f"notification {rows[0].id} is not addressed to you")
        if left_unread(c, rows[0]):
            raise Forbidden(f"notification {rows[0].id} tells you what your delegates did: only you mark it read")
    fresh = [n for n in rows if c.user not in n.read_by and not left_unread(c, n)]
    for n in fresh:
        n.read_by = n.read_by + [c.user]
    return {"read": len(fresh), "next": nxt}


def valid_translations(args):
    translations = args.get("translations") or []
    if not (isinstance(translations, list) and all(isinstance(t, dict) for t in translations)):
        raise Fail("translations are a list of {language, title, body}")
    for t in translations:
        language.require(t.get("language"))
        if not (isinstance(t.get("title"), str) and t["title"]) or not isinstance(t.get("body", ""), str):
            raise Fail("a translation has a title, and a body in text")


@op("notification.send", check=valid_translations)
def notification_send(c, args):
    """Notify ``recipient`` ("User:<id>", "Department:<id>", "Organization:<id>" or "External:<id>") with ``title`` and
    optional ``body``, ``href`` and ``topic``; you are the sender, and with ``office`` ("Department:<id>" or
    "Organization:<id>", where you hold a seat) you send it from that seat: its readers see the office, and you. ``translations`` (``[{language, title, body}]``) give
    each reader the notice in their language, else the title and body above. A notice to an outside body is queued as a
    dispatch for an operator to deliver, and a ``body`` that holds personal data must be the id of an encrypted
    Document, never the data. Returns ``notification``, or ``dispatch`` for an outside body."""
    kind, _, key = args["recipient"].partition(":")
    if kind == "External":
        body = {"text": args.get("body", "")}
        return {"dispatch": queue(find(External, key), args.get("topic", ""), args["title"], body).id}
    deref(args["recipient"])
    office = args.get("office") or ""
    if office and office not in seats(c.user):
        raise Forbidden(f"you hold no seat in {office}: a notice goes from an office only from one of yours")
    return {"notification": notify(args["recipient"], args["title"], args.get("body", ""), args.get("href", ""),
                                   args.get("topic", ""), c.user, args.get("translations") or [], office)}


def shown_event(e):
    """The audit event ``e`` as a read shows it: without its operation's secret and private arguments and reply fields,
    and without the secrets of the calls it carries, such as a proposal's action (core.op.redacted). The audit log
    keeps none of them; this hides them in an event an earlier release kept as well, before the operation named them."""
    row = view(e)
    args = row.get("args") if isinstance(row.get("args"), dict) else {}
    if isinstance(row.get("args"), dict):
        row["args"] = redacted(e.op, row["args"])
    if isinstance(row.get("result"), dict):
        row["result"] = redacted(e.op, row["result"], args)
    return legislation.carried(row)


@op("realm.monitor", read=True, returns="events")
def events(c, args):
    """The audit log, newest first: ``count`` events (default 100, at most 500) from id ``from`` (default the latest)
    down; ``next`` continues it. An event shows no secret of its operation nor of the calls it carries, such as a
    proposal's action, also one an earlier release kept (``shown_event``)."""
    start = int(args.get("from") or Event.max_id())
    count = min(int(args.get("count") or 100), 500)
    rows = [Event[str(i)] for i in range(start, max(start - count, 0), -1)]
    return {"events": [shown_event(e) for e in rows if e],
            "next": start - count if start > count else None}


@op(None, read=True, public=True)
def ops_list(c, args):
    """Every operation with its permission, flags and description. ``delegable`` says a power of attorney can reach it in
    this release (the groups it can be granted in are in ``delegable_operations``)."""
    return {"operations": [{"name": name, "perm": s["perm"], "read": s["read"], "delegable": poa.reachable(name, s),
                            "governed": s["governed"] is not None, "signing": s["signing"], "public": s["public"],
                            "doc": (s["fn"].__doc__ or "").strip()} for name, s in sorted(ops().items())]}
