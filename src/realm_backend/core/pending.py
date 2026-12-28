"""Pending actions: a call that asks the member each time (core.poa) is prepared by the delegate, and runs only when the
member approves it.

``prepare`` files a delegate's call as a PendingAction instead of running it: the exact operation and arguments, sealed
with a hash, described in the realm's own words. The member reads that description and approves with the id and the hash
alone (``approve``), and the realm then runs the stored call as the member. Nothing else changes the call: the record is
never edited, it lasts a day, it works once, and it dies with its grant. Expiry and a lost grant are worked out when an
action is read, listed or approved (``settled``); nothing sweeps.
"""
import json

from core import auth, chain, poa, ranges, texts
from core.db import Conflict, Fail, Forbidden, JSON_MAX, NotFound, Unavailable, bounded, each, find, next_id, view

TTL = 86400  # a pending action lasts a day
APPROVING_TTL = 600  # an approval still running after this long ended in a trap
OPEN_MAX = 10  # actions waiting between one member and one delegate
FILED_MAX = 3 * OPEN_MAX  # actions one delegate files for one member in a day, those it took back included
# The operations that carry a call of their own, ``action``, and what approving them starts.
OPENS = {"proposal_create": "Files a proposal in your name", "federal_vote_propose": "Opens a federal vote"}
CARRIES = tuple(OPENS)
# The characters of a call's arguments as canonical JSON: a Json field holds 65,536, and the page shows the whole call.
ARGS_MAX = 32 * 1024
NOTE_MAX = 500
WAITING = ("pending", "approved")  # an approved read waits for its delegate to collect it
TOPIC = poa.TOPIC + ".confirm"  # of the notice that tells the member an action waits for them
LINK = "/delegations/confirm/"
CARD = ("id", "grantor", "delegate", "grant", "method", "args", "summary", "risk", "note", "status", "hash", "filed_at",
        "expires_at", "decided_at")
REFUSALS = {"not_found": NotFound, "forbidden": Forbidden, "conflict": Conflict, "unavailable": Unavailable}


# What a line of the realm's cannot show as it is is written as an escape, \uXXXX (a pair of them for a character past
# U+FFFF, as JSON writes it): every character that is not printable (control characters, which could start a line of
# the realm's own; the line and paragraph separators; the bidi controls, which reorder what is around them; the
# zero-width and format characters, tag characters and soft hyphen, which hide; the surrogates, private-use and
# unassigned code points) except the space separators, and the printable characters that render as nothing (the
# default-ignorables: the combining grapheme joiner, the Hangul fillers, the Mongolian and variation selectors).
# Letters, marks, digits, punctuation and spaces of every script stay as they are, so that an official reads the act
# in their own language. A zero-width joiner is escaped too: two zero-width characters are enough to carry hidden bits.
SPACES = "\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u202f\u205f\u3000"


def escape(char):
    """``char`` as JSON writes it with ensure_ascii: ``\\uXXXX``, or the escapes of its surrogate pair past U+FFFF."""
    code = ord(char)
    if code > 0xFFFF:
        code -= 0x10000
        return "\\u%04x\\u%04x" % (0xD800 + (code >> 10), 0xDC00 + (code & 0x3FF))
    return "\\u%04x" % code


HIDDEN = frozenset(map(chr, (
    0x034F, 0x115F, 0x1160, 0x17B4, 0x17B5, *range(0x180B, 0x1810), 0x3164, *range(0xFE00, 0xFE10), 0xFFA0,
    *range(0xE0100, 0xE01F0))))


def unsafe(text):
    """``text`` with every character that cannot show as it is written as an escape. Text that is plain ASCII has none,
    and is known so in one pass in C. Otherwise the distinct characters are found, and one pass in C translates those
    that cannot show: str.translate is dearer than a pass of ``replace`` on text past ASCII, so it is run once."""
    if text.isascii() and text.isprintable():
        return text
    hidden = {ord(char): escape(char) for char in set(text) if char in HIDDEN or not (char.isprintable() or char in SPACES)}
    return text.translate(hidden) if hidden else text


# A quotation sits in an isolate (first-strong isolate, then pop directional isolate): the direction of its own text
# cannot reorder the realm's words around it, nor the quotation next to it. The text cannot carry its own, which are escaped.
FSI, PDI = "\u2068", "\u2069"


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def seal(aid, method, args, grantor, delegate, grant, expires_at):
    """The hash of a record: the realm's canister id (so no action works in another realm), the id, the call, who prepared
    it for whom under which grant, and when it lapses."""
    from core.sandbox import sha256  # it imports core.op, which imports this module

    return sha256(canonical({"realm": chain.self_id(), "id": aid, "method": method, "args": args, "grantor": grantor,
                             "delegate": delegate, "grant": grant, "expires_at": expires_at}))


def refusal(out):
    """The exception that stands for a refused call's reply ``out`` (``ok`` false), so that it is refused again."""
    if out.get("denied"):
        return auth.Denied(out["error"], out.get("permission"))
    return REFUSALS.get(out.get("kind"), Fail)(out["error"])


# ---- Filing


def asked_under(user, by, spec, args):
    """The grant the delegate ``by`` acts for ``user`` under, when this call of ``spec`` asks the member each time: its
    group grant, else None. A call under no grant, or under an old one, is refused as any delegated call that is not
    direct is (core.auth.authorize)."""
    try:
        grant = auth.active_grant(user, by)
    except auth.Denied:
        return None
    return grant if poa.asks(grant, spec, args) else None


def prepare(grant, user, by, name, spec, args, note="", origin="user", declared=()):
    """File the call of ``name`` with ``args`` that the delegate ``by`` makes for ``user`` under ``grant``, in place of
    running it. The grant must cover it and the member, acting for themselves, be allowed it now (an extension's call
    only if it declared the operation, ``origin`` and ``declared``). Returns the action's id, the path of the page where
    the member decides, and when it lapses."""
    from core.op import audit, ops, refuse_untyped
    from ggg import PendingAction

    standing = auth.status_of(by)
    if standing in ("banned", "suspended"):  # they act for nobody, so they prepare nothing either (holds)
        raise auth.Denied(f"{by} is {standing}: they act for nobody")
    needed = spec["perm_for"](args) if spec["perm_for"] else spec["perm"]
    if not poa.covered(grant, name, spec, needed, args):
        raise auth.Denied(f"{name} cannot be done under this power of attorney: this grant does not cover it")
    auth.authorize(user, user, name, spec, args, origin, declared)
    auth.refuse_forbidden(user, name, spec, {**args, "on_behalf_of": user}, "")  # a forbidden action is never prepared
    carried = args.get("action") if name in CARRIES else None
    if isinstance(carried, dict) and carried.get("op") in ops() and isinstance(carried.get("args") or {}, dict):
        auth.refuse_forbidden_action(user, carried)  # nor one that carries a forbidden call to the vote
    ranges.check(name, args)
    texts.check(name, args)  # what the member's approval would run is refused now, not after the approval
    if spec["check"]:
        spec["check"](args)
    if len(canonical(args)) > ARGS_MAX:
        raise Fail(f"the arguments are over {ARGS_MAX // 1024} KB: the member could not read them")
    if len(note) > NOTE_MAX:
        raise Fail(f"a note is at most {NOTE_MAX} characters")
    pair = f"{user}|{by}"
    held = [a for a in (settled(a) for a in list(each(PendingAction, "open_link", pair))) if a.open_link]
    if sum(a.status != "withdrawn" for a in held) >= OPEN_MAX:
        raise Conflict(f"{by} has {OPEN_MAX} actions waiting for {user}: wait for answers first")
    # One the delegate took back counts until its day is over (withdraw): what a delegate files for a member in a day,
    # and the notices it leaves them, is bounded, however often it takes actions back.
    if len(held) >= FILED_MAX:
        raise Conflict(f"{by} has filed {FILED_MAX} actions for {user} in a day, those it took back included: wait "
                       "until the first of them is a day old")
    aid, now = next_id(PendingAction, "AC"), chain.now()
    lines = summary_of(user, name, spec, args, grant)
    if len(json.dumps(lines)) > JSON_MAX - 1000:
        raise Fail("the call is too long to show the member")
    refuse_untyped((name, args))  # the call the action keeps, and the one it carries, as GGG's readers show them
    refuse_untyped(carried_call(name, args))
    PendingAction(id=aid, grantor=user, delegate=by, grant=grant.id, method=name, args=args,
                  hash=seal(aid, name, args, user, by, grant.id, now + TTL), summary=lines, risk=risk_of(name),
                  note=note, filed_at=now, expires_at=now + TTL, open_link=pair)
    audit(name, user, by, origin, args, {"pending": aid}, grant.id)
    tell(grant, aid, name)
    return {"pending": aid, "approve_link": LINK + aid, "expires_at": now + TTL}


def carried_call(name, args):
    """``(op, args)`` of the action a call of ``name`` carries (a proposal's, a federal vote's), or None."""
    carried = args.get("action") if name in CARRIES else None
    if isinstance(carried, dict) and isinstance(carried.get("args") or {}, dict) and carried.get("op"):
        return carried["op"], carried.get("args") or {}
    return None


def tell(grant, aid, name):
    """Leave the member a notice that the action waits for them. A delegate cannot mark it read (api.notifications)."""
    from ggg import Notification

    who = named(grant)  # the label the requester chose, quoted
    Notification(id=next_id(Notification, "N"), recipient=f"User:{grant.grantor}", topic=TOPIC,
                 title=f"{who} asks you to approve {name}", body="It waits for you for a day.", href=LINK + aid,
                 sender=grant.delegate, at=chain.now())


# ---- What the member reads


def risk_of(name):
    """The sentence of the group the operation belongs to: what it risks."""
    group = poa.group_of(name)
    return poa.GROUPS[group][2] if group else ""


def summary_of(user, name, spec, args, grant):
    """The realm's words about the call that the delegate of ``grant`` prepares for ``user``, a label and a value per line:
    each argument under its own name, a lower-case word, then what the operation says of its effect (its ``summary``
    hook) and what happens when the member approves it, under labels of several words that start with a capital. An
    argument can never take a label of the realm's: a label of the realm's has a space in it, and an argument's name is a
    single word."""
    for key in args:
        if not (key.isascii() and key.isidentifier() and key == key.lower()):
            raise Fail(f"'{key}' is not an argument name: they are lower-case words")
    lines = [{"label": key, "value": shown(key, value, args)} for key, value in sorted(args.items())]
    if spec["summary"]:
        lines += spec["summary"](user, args, grant)
    department = spec["governed"](args) if spec["governed"] else None
    lines.append({"label": "What happens next",
                  "value": consequence(department, name, user, auth.permission_needed(spec, args))})
    return lines


def quoted(text):
    """Text the delegate supplied, inside a sentence of the realm's: quoted, so that it cannot pass for the realm's words.
    It is a JSON string, with the characters of ``unsafe`` escaped and every other as it is, in an isolate (``FSI``)."""
    escaped = str(text).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    return FSI + '"' + unsafe(escaped) + '"' + PDI


def readable(value):
    """``value`` as JSON for a line of the realm's, as ``canonical`` writes it but with the characters of every script as
    they are, those of ``unsafe`` escaped. For showing, never for sealing."""
    return unsafe(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False))


def you_sign(sentence, *details):
    """The lines of a signing act (an operation's ``summary``): one sentence for what the official signs, then ``(label,
    value)`` details for the texts it carries, whole. Whatever a delegate or another member wrote is in them quoted."""
    return [{"label": "You sign", "value": sentence}] + [{"label": label, "value": value} for label, value in details]


def money(units, symbol):
    """``units`` of the token ``symbol`` in its own decimals; a symbol that is no token of the realm is quoted."""
    from ggg import Token

    token = Token["id", str(symbol)]
    return f"{amount(units, token.decimals)} {token.id}" if token else f"{units} {quoted(symbol)}"


def named(grant):
    """The delegate of ``grant`` as a sentence of the realm's names it: the label the grant gives, quoted since the
    requester chose it, else the delegate's principal."""
    return quoted(grant.label) if grant.label else grant.delegate


def moment(seconds):
    """``seconds`` since 1970, a time the member reads: UTC, to the minute."""
    from core.civil import civil_from_days

    days, rest = divmod(seconds, 86400)
    year, month, day = civil_from_days(days)
    return f"{year:04d}-{month:02d}-{day:02d} {rest // 3600:02d}:{rest % 3600 // 60:02d} UTC"


def nicknamed(value):
    """``value`` with the nickname of the member it names, if it names one."""
    from ggg import User

    member = User["id", value] if isinstance(value, str) and len(value) <= 64 else None
    return f"{value} ({quoted(member.nickname)})" if member and member.nickname else value


def principal(value):
    """``value``, a principal a delegate named, as the realm's own line shows it: with the nickname of the member it
    names, if it names one. Text that is not a principal's is refused, since it would stand in the realm's sentence
    as the delegate's words, unquoted."""
    if not chain.is_principal(value):
        raise Fail(f"{quoted(value)[:60]} is not a principal")
    return nicknamed(value)


def principals(value, what):
    """The principals in ``value`` (a list, or a mapping of principal to key) as the member reads them, refused if
    ``value`` is neither or names anything but principals. ``what`` names the argument."""
    if not isinstance(value, (list, dict)) or not all(isinstance(p, str) for p in value):
        raise Fail(f"{what} are principals")
    return ", ".join(principal(p) for p in sorted(value)) or "no one"


def held(value):
    """A principal the realm itself holds, such as an admin: shown as a principal, or quoted if what it holds is not one."""
    return nicknamed(value) if chain.is_principal(value) else quoted(value)


def shown(key, value, args):
    """An argument as the member reads it: a principal with its nickname, an amount in the token's decimals when the
    call names the token, any structure as JSON, and text with a line break or another unprintable character quoted."""
    from ggg import Token

    token = Token["id", str(args["symbol"])] if args.get("symbol") else None
    if key == "amount" and isinstance(value, int) and not isinstance(value, bool) and token:
        return f"{amount(value, token.decimals)} {token.id}"
    if isinstance(value, str):
        if not value.isprintable():  # a line break could start a line of the realm's own
            return quoted(value)
        return nicknamed(value)
    return readable(value)


def amount(units, decimals):
    """``units`` of a token with ``decimals`` places as a decimal number."""
    whole, part = divmod(units, 10 ** decimals)
    return f"{whole}.{part:0{decimals}d}".rstrip("0").rstrip(".") if decimals else str(whole)


def consequence(department, name, user, permission):
    """What approving the call of ``name`` does: a call no department governs, or one ``department`` decides as
    ``user``'s, who approves it, runs at once (op.decides). One that carries an action only starts the vote that
    decides whether the action runs."""
    from core.op import decides, with_voters

    if name in CARRIES:
        return f"{OPENS[name]} when you approve; the action runs only if the vote passes"
    if department is None or decides(department, user, permission):
        return "Runs at once when you approve"
    return f"Files a proposal under {with_voters(department).id}; the realm votes"


def title_of(name):
    """The plain name of operation ``name`` that heads its action, written beside the operation: the realm's, never the
    delegate's. An operation without one shows its own name."""
    from core.op import ops

    spec = ops().get(name)
    return (spec and spec["title"]) or name


def reads(c, a):
    """Whether the call ``c`` reads the action ``a``: its grantor in person, or the delegate that prepared it. A delegate
    acting for the grantor reads the actions it prepared and no others: another delegate's card holds what that
    delegate asked for, its codes, keys and private data among them."""
    if c.delegated:
        return (c.user, c.by) == (a.grantor, a.delegate)
    return c.user in (a.grantor, a.delegate)


def card(c, a, result=None):
    """An action as the call ``c`` reads it. ``result`` replaces the stored one: the approval's own reply carries what is
    not kept (``blank``). ``title`` and ``delegate_is_member`` (a member, or an AI connection) are the realm's own words.
    Only the grantor or the delegate, calling in person, reads the secret fields of the call the action holds; to any
    other reader, such as a task or an extension, they are blank (``without_secrets``)."""
    from ggg import User

    out = {**view(a, *CARD), "title": title_of(a.method), "delegate_is_member": User["id", a.delegate] is not None,
           "result": a.result if result is None else result}
    return out if reads(c, a) and c.origin == "user" else without_secrets(a.method, out)


def without_secrets(method, shown):
    """``shown``, a card or an exported row of an action whose call is to operation ``method``, with the secret fields of
    that call blank in its ``args`` and ``result`` and left out of its ``summary``, and those of a call it carries too
    (a proposal's action). The summary keeps the lines as they were stored, and the line of an argument is made again
    only where blanking changed that argument: making a line again is the dearest part of reading a page of cards."""
    from core import legislation

    hidden = secrets_of(method, delivered=False)
    args = legislation.carried(blank(method, shown["args"], delivered=False))
    lines = [line if args.get(line["label"]) == shown["args"].get(line["label"]) else remade(line, args)
             for line in shown["summary"] if line["label"] not in hidden]
    return {**shown, "args": args, "result": legislation.carried(blank(method, shown["result"], delivered=False)),
            "summary": lines}


def remade(line, args):
    """The summary line of the argument that ``line`` is for, as it reads from ``args``."""
    return {"label": line["label"], "value": shown(line["label"], args[line["label"]], args)}


# ---- States


def holds(a):
    """Whether the grant ``a`` was prepared under still lets its delegate prepare it: active, in force, and covering the
    operation (its groups, its limits), and its delegate neither banned nor suspended since: they act for nobody."""
    from core.op import ops
    from ggg import Delegation

    grant, spec = Delegation["id", a.grant], ops().get(a.method)
    return bool(grant and spec and grant.status == "active" and auth.in_force(grant, chain.now())
                and poa.covered(grant, a.method, spec, spec["perm"], a.args)
                and auth.status_of(a.delegate) not in ("banned", "suspended"))


def close(a, state):
    a.status, a.open_link = state, None


def settled(a):
    """``a`` with what the clock and its grant have brought about worked out: a waiting action past its time is expired, one
    whose grant ended or no longer covers it, or whose delegate is banned, is void, and an approval that has run for
    longer than a call can ended in a trap: it failed, and is never retried. A withdrawn one no longer counts among the
    actions its delegate filed in a day (FILED_MAX) once its day is over."""
    now = chain.now()
    if a.status == "approving":
        if now - a.decided_at >= APPROVING_TTL:
            a.status = "failed"
    elif a.status == "withdrawn":
        if a.open_link and now >= a.expires_at:  # its day is over
            a.open_link = None
    elif a.status in WAITING:
        if now >= a.expires_at:
            close(a, "expired")
        elif not holds(a):
            close(a, "void")
    return a


def secrets_of(name, delivered=True):
    """The names of the fields of a call to operation ``name`` that its audit event keeps out: those in SECRET, its
    ``private`` and its ``secret`` ones. The secrets the operation ``delivers`` are not among them when ``delivered``: the
    member approved handing them to the delegate."""
    from core.op import SECRET, ops

    spec = ops().get(name)
    hidden = set(SECRET)
    if spec:
        hidden |= set(spec["private"]) | (set(spec["secret"]) - (set(spec["delivers"]) if delivered else set()))
    return hidden


def blank(name, value, delivered=True):
    """``value``, the reply of operation ``name``, with its secrets (``secrets_of``) blanked at any depth: the action keeps
    the reply for whoever reads it later. A secret the operation ``delivers`` stays, unless ``delivered`` is false; a name
    in SECRET is blanked whatever an operation delivers."""
    hidden = secrets_of(name, delivered)

    def clean(x):
        if isinstance(x, dict):
            return {k: "" if k in hidden else clean(v) for k, v in x.items()}
        return [clean(i) for i in x] if isinstance(x, list) else x

    return clean(value)


# ---- Deciding


def decision(c, aid):
    """The action ``aid`` for its grantor to decide, as it stands: the member's own act, so never under a grant, and
    not from a task, an extension, a codex, a shell or a replay."""
    from ggg import PendingAction

    if c.delegated or c.origin != "user":
        raise Forbidden("approving or declining is the member's own act: never under a grant or from another operation")
    a = settled(find(PendingAction, aid))
    if a.grantor != c.user:
        raise Forbidden(f"{a.id} is not yours to decide")
    if a.status not in WAITING:
        raise Conflict(f"{a.id} is {a.status}")
    return a


def approve(c, aid, sent):
    """Run the call of the action ``aid`` as its grantor, on the grantor's own approval that sends its hash. A generator.
    Returns the action and the reply of the call; the call's own refusal fails the action, it does not undo the approval."""
    from core.op import dispatch, ops
    from ggg import PendingAction

    a = decision(c, aid)
    if a.status != "pending":
        raise Conflict(f"{a.id} is {a.status}")
    if sent != a.hash:
        raise Fail(f"the hash does not match {a.id}: read it again")
    if seal(a.id, a.method, a.args, a.grantor, a.delegate, a.grant, a.expires_at) != a.hash:
        raise Conflict(f"{a.id} no longer matches its own hash: the record was changed")
    spec = ops()[a.method]
    # An act is described from records the hash does not seal (the member's payout accounts, a draft verdict, a ledger):
    # the member approves what they were shown, or nothing. What the description reads from that refuses the call now
    # fails the action, as the call's own refusal would, and nothing runs.
    try:
        lines = as_filed(a, spec)
    except Exception as e:
        out = {"ok": False, "error": f"missing {e}" if isinstance(e, KeyError) else str(e),
               "kind": getattr(e, "kind", Fail.kind)}
        a.decided_at, a.result = chain.now(), bounded(blank(a.method, out))
        close(a, "failed")
        return a, out
    if lines != a.summary:
        raise Conflict(f"what {a.id} shows has changed since it was prepared: decline it and ask for it again")
    a.decided_at = chain.now()
    if spec["read"]:  # a read is approved once, and its delegate collects it
        a.status = "approved"
        return a, None
    # Before anything awaits: a second approval that arrives while the call waits on another canister meets this.
    a.status, a.open_link = "approving", None
    out = json.loads((yield from dispatch(a.method, json.dumps(a.args), origin="confirmed", signer=a.grantor, prepared=a)))
    a = find(PendingAction, a.id)  # read again: the call may have ended the message
    a.result, a.status = bounded(blank(a.method, out)), "done" if out["ok"] else "failed"
    return a, out


def as_filed(a, spec):
    """The summary of the action ``a`` as its records read now, with the clock where it was when ``a`` was filed: a line
    the clock gives (an end so many days on) reads as it did, a line a record gives reads as that record is now."""
    from ggg import Delegation

    chain.pin(a.filed_at)
    try:
        return summary_of(a.grantor, a.method, spec, a.args, Delegation["id", a.grant])
    finally:
        chain.pin(None)


def decline(c, aid):
    a = decision(c, aid)
    a.decided_at = chain.now()
    close(a, "declined")
    return a


def withdraw(c, aid):
    """The delegate takes back its own action while it waits. It no longer waits, but it counts among the actions the
    delegate filed for the member in a day (FILED_MAX) until its day is over (``settled``)."""
    from ggg import PendingAction

    a = settled(find(PendingAction, aid))
    if a.delegate != c.user or c.delegated:
        raise Forbidden(f"{a.id} was not prepared by you")
    if a.status not in WAITING:
        raise Conflict(f"{a.id} is {a.status}")
    a.status = "withdrawn"
    return a


def collect(c, aid):
    """Run the read of the approved action ``aid`` once, as its grantor, for the delegate that prepared it. A generator.
    The audit log records that it was collected, never what it returned. Returns the action and the reply."""
    from core.op import audit, dispatch
    from ggg import PendingAction

    if c.origin != "user":
        raise Forbidden("collecting is the delegate's own call: not from another operation")
    a = settled(find(PendingAction, aid))
    if a.delegate != c.user or c.delegated:
        raise Forbidden(f"{a.id} was not prepared by you")
    if a.status != "approved":
        raise Conflict(f"{a.id} is {a.status}")
    close(a, "done")  # once: nothing awaits before this
    out = json.loads((yield from dispatch(a.method, json.dumps(a.args), origin="confirmed", signer=a.grantor)))
    a = find(PendingAction, a.id)  # read again: the call may have ended the message
    if not out["ok"]:
        a.status = "failed"
        raise refusal(out)
    audit(a.method, a.grantor, a.delegate, "confirmed", a.args, {"collected": a.id}, a.grant, a.delegate)
    return a, out
