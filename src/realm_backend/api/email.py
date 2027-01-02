"""Member email (realms-gos#893): a member gives an address that only the realm's Email senders can read, proves that
it is theirs, and receives by email the notices addressed to them.

The member's browser encrypts the address twice with this canister's vetKD public key (api.crypto): for the identity
``email-senders:<epoch>`` (core.email_senders), whose key only the senders can fetch, and for the member's own
principal, so that Settings can show it again. The realm keeps the two ciphertexts, never the address. An address is
kept on the canister that keeps its member, and each canister has a vetKD key of its own: a sender reads every quarter.

The verification code is drawn by the sender, never by the realm: the sender mails it and reports only its hash, which
the code the member types must match, within CODE_TTL seconds and CODE_TRIES tries. The code is nowhere in the realm,
so no reply and no notice can show it.

What is mailed: the notices addressed to one member, of the topics the realm mails, to a verified address whose member
has not turned mail off, as the notice's title and a link into the realm, never its body; a verification code; an
admin's test mail, to their own verified address; and a join link. No operation takes a recipient, a subject or a text:
the sending program has a fixed template for each.

Removing a sender raises the epoch. New addresses are encrypted for the new one, and the senders encrypt the earlier
ones again (``rewrap``), with the keys of earlier epochs, which they may still fetch: no member's mail stops meanwhile,
and once that is done the removed sender's key opens nothing the realm keeps."""

import hashlib

from core import auth, chain, email_senders
from core.db import Conflict, Fail, Forbidden, NotFound, Unavailable, each, next_id, page, put
from ggg import EmailOut, EmailState, GuestUser, Member, MemberEmail, Notification, Quarter, Realm, User
from core.op import op
from api import crypto, quarters
from api.notifications import in_language
from api.proposals import realm_wide

DAY = 86400
CODE_TTL = 15 * 60  # seconds a mailed code can be typed
CODE_TRIES = 5
CODES_A_DAY = 5  # verification codes a member may ask for in a day
JOINS_A_DAY = 50  # join links a canister mails in a day
TESTS_A_DAY = 5  # test mails a canister sends in a day
KEYS_A_DAY = 20  # senders' keys a canister derives in a day, each a vetKD derivation it pays for
SENDERS_MAX = 5
NAME_MAX = 80
TOPICS_MAX = 50
CIPHERTEXT_MAX = 2048  # hex characters of a join link's ciphertext: an address and an invite's code, as JSON
# An address is kept as the vetKeys IBE ciphertext of its UTF-8 bytes, 136 bytes longer than the text, in hex. The
# Settings page takes an address of at most ADDRESS_MAX UTF-16 units (memberEmail.ts), at most 3 bytes of UTF-8 each:
# a longer ciphertext holds no address it gives.
ADDRESS_MAX = 254
ADDRESS_CIPHERTEXT_MAX = 2 * (136 + 3 * ADDRESS_MAX)
TITLE_MAX = 200  # characters of a notice's title in a mail
SCAN = 500  # notifications one email_queue reads at most
QUEUE = 100  # mails of each kind one email_queue gives at most
INBOX = "/messages"  # the link of a notice that names no page of the realm
HEX = set("0123456789abcdef")


def realm():
    return Realm["1"]


def today():
    return chain.now() // DAY


def state():
    """This canister's EmailState. The first one starts after the notices the realm already holds: none is mailed that
    was left before anyone could give an address."""
    return EmailState["1"] or EmailState(id="1", notices_after=Notification.max_id())


def counted(name, most):
    """Count one more of ``name`` (``joins``, ``tests``, ``keys``) for today; Fail once ``most`` are counted."""
    s = state()
    if s.day != today():
        put(s, day=today(), joins=0, tests=0, keys=0)
    if getattr(s, name) >= most:
        raise Fail(f"[email_daily_cap] the realm sends at most {most} of these a day: try again tomorrow")
    setattr(s, name, getattr(s, name) + 1)


def is_hex(value, most):
    return isinstance(value, str) and 0 < len(value) <= most and len(value) % 2 == 0 and set(value) <= HEX


def hex_text(value, name, most=CIPHERTEXT_MAX):
    """``value``, which must be hex of at most ``most`` characters."""
    if not is_hex(value, most):
        raise Fail(f"{name} is hex (lower case), at most {most} characters")
    return value


def named_senders():
    """The senders, as members see them; Unavailable when the realm names none, since nobody could send the mail."""
    senders = realm().email_senders or []
    if not senders:
        raise Unavailable("[email_no_senders] the realm names no Email senders: nobody could send this mail")
    return senders


def current_epoch(args):
    """The epoch the call says its ciphertext is for, which must be the realm's current one."""
    epoch = args.get("epoch")
    if epoch != realm().email_epoch:
        raise Conflict(f"[email_epoch_changed] encrypt for epoch {realm().email_epoch}: the Email senders changed")
    return epoch


def own_row(c):
    """The caller's address, which they must have given."""
    row = MemberEmail["id", c.user]
    if row is None:
        raise NotFound("[email_none] you gave no email address")
    return row


def address(row):
    """``row`` as its member reads it: never ``for_senders``, never the code's hash."""
    if row is None:
        return None
    sent = bool(row.code_hash) and chain.now() < row.code_expires and row.tries_left > 0
    return {"own_copy": row.own_copy, "epoch": row.epoch, "verified": bool(row.verified_at),
            "verified_at": row.verified_at, "enabled": row.enabled, "bounced": row.bounced,
            "code": "sent" if sent else "asked" if row.code_item and not row.code_hash else "",
            "code_expires": row.code_expires if sent else 0, "tries_left": row.tries_left if sent else 0}


def drop_mail(member):
    """Delete the mail still waiting for ``member``'s address: their code and any test mail."""
    for item in list(each(EmailOut, "member", member)):
        item.delete()


def forget(member):
    """Delete ``member``'s address and the mail waiting for it: they left, or moved to a quarter whose key the address
    is not encrypted with."""
    row = MemberEmail["id", member]
    if row is not None:
        drop_mail(member)
        row.delete()


def sender_only(c):
    """The permission check lets only an Email sender calling for itself through (core.auth); this refuses everyone
    else again, where that check does not run: the replay of an accepted proposal."""
    if c.origin != "user" or c.delegated or not email_senders.listed(c.user) or "all" in auth.permissions(c.user):
        raise Forbidden("only the realm's Email senders, each calling for itself, do this")


# ---- The member's own


@op("self.data_view", read=True)
def email_status(c, args):
    """Who can read members' addresses, and yours. ``senders``: each one's ``principal``, its ``name`` and ``since``,
    when it was named; ``epoch``, which a new address is encrypted for; ``topics``, the notice topics the realm mails
    ("*": all). ``email``: your address as only you can open it (``own_copy``), whether it is ``verified``, ``enabled``
    and ``bounced``, and its ``code``: "asked" until a sender has mailed it, "sent" while you can type it
    (``code_expires``, ``tries_left``); null when you gave none."""
    r = realm()
    return {"senders": r.email_senders or [], "epoch": r.email_epoch, "topics": r.email_topics or [],
            "email": address(MemberEmail["id", c.user])}


@op("self.data_manage", secret=("for_senders", "own_copy"))
def email_set(c, args):
    """Give your email address, or another in its place: ``for_senders``, encrypted for the identity
    ``email-senders:<epoch>``, and ``own_copy``, encrypted for your own principal, both with this canister's
    ``crypto_public_key`` (vetKeys IBE, in hex); ``epoch`` is the realm's current one (email_status). The realm keeps
    only the two, unverified until you type the code a sender mails to the address (email_verify); at most CODES_A_DAY
    codes a day, whether or not you deleted the address in between. Each is at most ADDRESS_CIPHERTEXT_MAX hex characters, what an address of ADDRESS_MAX characters
    encrypts to. Only a member kept on this canister has an address here. Returns ``email``, as email_status."""
    member = Member["id", c.user]
    if member is None:
        raise Forbidden("[email_not_member] only a member of this quarter keeps an address here")
    named_senders()
    epoch = current_epoch(args)
    for_senders = hex_text(args.get("for_senders"), "for_senders", ADDRESS_CIPHERTEXT_MAX)
    own_copy = hex_text(args.get("own_copy"), "own_copy", ADDRESS_CIPHERTEXT_MAX)
    row = MemberEmail["id", c.user]
    # Counted on the member, whom deleting the address leaves as they are; what the address counted the day this
    # release came counts too.
    asked = max(member.email_codes if member.email_codes_day == today() else 0,
                row.asked if row is not None and row.asked_day == today() else 0)
    if asked >= CODES_A_DAY:
        raise Fail(f"[email_too_many_codes] at most {CODES_A_DAY} codes a day: try again tomorrow")
    row = row or MemberEmail(id=c.user)
    member.email_codes, member.email_codes_day = asked + 1, today()
    drop_mail(c.user)
    item = EmailOut(id=next_id(EmailOut, "MAIL"), kind="code", member=c.user, at=chain.now())
    put(row, for_senders=for_senders, own_copy=own_copy, epoch=epoch, verified_at=0, bounced=False, code_item=item.id,
        code_hash="", code_expires=0, tries_left=0, asked_day=today(), asked=asked + 1)
    state()
    return {"email": address(row)}


@op("self.data_manage")
def email_verify(c, args):
    """Prove the address is yours: ``code``, the one a sender mailed to it. You have CODE_TRIES tries within CODE_TTL
    seconds of its sending; then ask for another with email_set. Returns ``email``, as email_status."""
    row = own_row(c)
    if not row.code_hash:
        raise Conflict("[email_no_verification] no code was mailed to this address yet")
    if chain.now() >= row.code_expires:
        raise Conflict("[email_code_expired] the code expired: ask for another")
    if row.tries_left <= 0:
        raise Conflict("[email_too_many_attempts] too many tries: ask for another code")
    typed = str(args.get("code") or "").strip()
    if hashlib.sha256(f"{row.code_item}:{typed}".encode()).hexdigest() != row.code_hash:
        row.tries_left = row.tries_left - 1  # kept: the refusal below writes nothing else
        raise Fail("[email_code_incorrect] that is not the code mailed to this address")
    put(row, verified_at=chain.now(), code_item="", code_hash="", code_expires=0, tries_left=0)
    return {"email": address(row)}


@op("self.data_manage")
def email_enable(c, args):
    """Turn mail to your address on or off: ``enabled``. Returns ``email``, as email_status."""
    if not isinstance(args.get("enabled"), bool):
        raise Fail("enabled is true or false")
    row = own_row(c)
    put(row, enabled=args["enabled"])
    return {"email": address(row)}


@op("self.data_manage")
def email_delete(c, args):
    """Delete your address: both copies, and any mail still waiting for it. Returns ``deleted``."""
    found = MemberEmail["id", c.user] is not None
    forget(c.user)
    return {"deleted": found}


# ---- The realm's settings and its admins' mail


def valid_senders(senders):
    """Refuse a senders list this release cannot use. A sender is no member, no controller, not the realm and not the
    canister that installed it: each of those holds ``all``, or is held to what a member does."""
    if not isinstance(senders, list) or len(senders) > SENDERS_MAX:
        raise Fail(f"senders is a list of at most {SENDERS_MAX}: {{principal, name}}")
    seen = set()
    for s in senders:
        if not isinstance(s, dict) or set(s) - {"principal", "name"}:
            raise Fail("each sender is {principal, name}")
        principal, name = s.get("principal"), s.get("name")
        if not chain.is_principal(principal) or principal == chain.ANONYMOUS:
            raise Fail(f"sender {principal!r} is no principal")
        if principal in seen:
            raise Fail(f"sender {principal} is listed twice")
        seen.add(principal)
        if chain.is_controller(principal) or principal in (chain.self_id(), realm().installer_canister_id):
            raise Fail(f"{principal} controls or installed the realm: it holds all, and cannot be an Email sender")
        if User["id", principal] is not None or Member["id", principal] is not None:
            raise Fail(f"{principal} is a member here: an Email sender is a principal of its own")
        if not (isinstance(name, str) and 0 < len(name.strip()) <= NAME_MAX and name.isprintable()):
            raise Fail(f"sender {principal}: name is the text members see, 1 to {NAME_MAX} characters on one line")


def valid_topics(topics):
    if not (isinstance(topics, list) and len(topics) <= TOPICS_MAX
            and all(isinstance(t, str) and t and t.isascii() and t.isprintable() and " " not in t for t in topics)):
        raise Fail(f"topics is a list of at most {TOPICS_MAX} notice topics, or \"*\" for all")


def configurable(args):
    """Refuse, before a vote is filed, what email_configure would refuse whatever the realm's state: a quarter's call,
    whose capital keeps these in sync, and values this release cannot use."""
    if "senders" not in args and "topics" not in args:
        raise Fail("give senders, topics or both")
    quarters.refuse_synced(("email_senders", "email_topics"))
    if "senders" in args:
        valid_senders(args["senders"])
    if "topics" in args:
        valid_topics(args["topics"])


@op("realm.configure.trust_policy", governed=realm_wide, check=configurable)
def email_configure(c, args):
    """Name the realm's Email senders, the only principals that can read members' addresses: ``senders``, the whole
    list, each a ``principal`` and the ``name`` members see beside it. A sender who stays keeps its ``since``; removing
    one raises the ``epoch``, so that new addresses are encrypted for a key the removed sender never fetched. ``topics``:
    the notice topics the realm mails, "*" for all, a family ("poa") for each of its topics. A capital keeps both in
    sync for its quarters, which refuse it. Returns ``senders``, ``epoch`` and ``topics``."""
    configurable(args)
    r, values = realm(), {}
    if "senders" in args:
        before = {s["principal"]: s for s in r.email_senders or []}
        values["email_senders"] = [{"principal": s["principal"], "name": s["name"].strip(),
                                    "since": before[s["principal"]]["since"] if s["principal"] in before
                                    else chain.now()} for s in args["senders"]]
        if set(before) - {s["principal"] for s in args["senders"]}:
            values["email_epoch"] = r.email_epoch + 1
    if "topics" in args:
        values["email_topics"] = args["topics"]
    if put(r, **values):
        quarters.push_settings()
    state()  # the senders' notice cursor starts here, for the capital's notices to members kept on its quarters
    return {"senders": r.email_senders, "epoch": r.email_epoch, "topics": r.email_topics}


@op("realm.configure")
def email_test(c, args):
    """Have the Email senders mail you a test, with their fixed text, to your own verified address: no other recipient,
    no subject and no text can be given. At most TESTS_A_DAY a day for this canister. Returns ``queued``."""
    row = MemberEmail["id", c.user]
    if row is None or not row.verified_at or row.bounced:
        raise Conflict("[email_test_needs_address] verify your own address first: a test goes only there")
    named_senders()
    counted("tests", TESTS_A_DAY)
    item = EmailOut(id=next_id(EmailOut, "MAIL"), kind="test", member=c.user, at=chain.now())
    return {"queued": item.id}


@op("invite.manage", secret=("ciphertext",))
def email_invite_send(c, args):
    """Have the Email senders mail a join link, with their fixed text: ``invite``, the handle of an invite that can still
    be used, and ``ciphertext``, the recipient's address and the invite's code as JSON (``{"to", "code"}``), encrypted
    for ``email-senders:<epoch>`` with ``epoch`` the current one. The senders mail it only if the code is the invite's.
    At most JOINS_A_DAY a day for this canister. Returns ``queued``."""
    from api import members  # imported here: api.members imports this module

    try:
        inv = members.invite_named(args.get("invite"))
    except NotFound:
        inv = None
    if not inv or inv.revoked or inv.uses >= inv.max_uses or (inv.expires_at and chain.now() >= inv.expires_at):
        raise Fail("this invite cannot be used")
    named_senders()
    epoch = current_epoch(args)
    ciphertext = hex_text(args.get("ciphertext"), "ciphertext")
    counted("joins", JOINS_A_DAY)
    item = EmailOut(id=next_id(EmailOut, "MAIL"), kind="join", ciphertext=ciphertext, epoch=epoch, invite=inv.id,
                    at=chain.now())
    return {"queued": item.id}


# ---- The senders'


def mails_topic(topic, topics):
    return "*" in topics or topic in topics or topic.split(".")[0] in topics


def link(href):
    """A notice's page as a path in the realm, which the sender adds to the realm's address: never another site."""
    return href if href.startswith("/") and not href.startswith("//") and "\\" not in href else INBOX


def takes_mail(row):
    return bool(row and row.verified_at and row.enabled and not row.bounced)


def home_elsewhere(member):
    """The quarter that keeps ``member`` and their address, when it is not this canister."""
    guest = GuestUser["id", member]
    home = guest.home_quarter if guest else ""
    return home if home and home != chain.self_id() else ""


def notice_mail(n, topics):
    """The mail of notice ``n``, or None when it is not mailed: it is not addressed to one member, its topic is not
    mailed, the member read it already, or has no verified address that takes mail. A member kept on another quarter
    has their address there: the mail names that ``quarter`` and the notice's time, ``at``, and the sender asks the
    quarter for the address (email_queue's ``members``)."""
    kind, _, member = n.recipient.partition(":")
    if kind != "User" or not mails_topic(n.topic, topics) or member in n.read_by:
        return None
    user = User["id", member]
    title = (in_language(n, user.language if user else "").get("title") or n.title)[:TITLE_MAX]
    mail = {"notice": n.id, "seq": int(n._id), "member": member, "title": title, "link": link(n.href)}
    row = MemberEmail["id", member]
    if row is None and home_elsewhere(member):
        return {**mail, "quarter": home_elsewhere(member), "at": n.at}
    if not takes_mail(row) or n.at < row.verified_at:
        return None
    return {**mail, "for_senders": row.for_senders, "epoch": row.epoch}


def addresses(members):
    """The addresses that take mail of ``members`` kept here, for the notices their capital keeps: each with its
    ``verified_at``, before which no notice is mailed to it."""
    if not isinstance(members, list) or len(members) > QUEUE:
        raise Fail(f"members is a list of at most {QUEUE} principals")
    rows = [MemberEmail["id", str(m)] for m in members]
    return [{"member": r.id, "for_senders": r.for_senders, "epoch": r.epoch, "verified_at": r.verified_at}
            for r in rows if takes_mail(r)]


def notices():
    """The notices to mail after the senders' cursor, at most QUEUE, and ``until``: the last notification read."""
    s = EmailState["1"]
    until = s.notices_after if s else Notification.max_id()
    topics, out = realm().email_topics or [], []
    for n in Notification.load_some(until + 1, SCAN):
        mail = notice_mail(n, topics)
        if mail and len(out) == QUEUE:
            break
        until = int(n._id)
        if mail:
            out.append(mail)
    return out, until


def item_mail(item):
    """What a sender needs of a waiting mail."""
    if item.kind == "join":
        return {"item": item.id, "kind": "join", "ciphertext": item.ciphertext, "epoch": item.epoch,
                "invite": item.invite}
    row = MemberEmail["id", item.member]  # deleting an address deletes its mail (forget)
    return {"item": item.id, "kind": item.kind, "for_senders": row.for_senders, "epoch": row.epoch}


def rewraps():
    """Addresses still encrypted for an earlier epoch than the current one, at most QUEUE."""
    out = []
    for epoch in range(1, realm().email_epoch):
        rows, _ = MemberEmail.find_by("epoch", epoch, count=QUEUE - len(out))
        out += [{"member": r.id, "for_senders": r.for_senders, "epoch": r.epoch} for r in rows]
        if len(out) >= QUEUE:
            break
    return out


@op(email_senders.PERMISSION, read=True)
def email_queue(c, args):
    """For an Email sender: what to mail. ``items``: verification codes (``kind`` code: draw a code, mail it, report
    its hash), test mails (``test``), each with the member's address (``for_senders``, ``epoch``), and join links
    (``join``: ``ciphertext`` holds the recipient and a code, mailed only if it is ``invite``'s), at most QUEUE from
    row ``from`` (default 1), and ``next``, the row the others start from, or null; ``notices``: the
    notices to mail, each with its ``title`` in the member's language, its ``link``, a path in the realm, and its
    ``seq``, and ``until``, to report once they are dealt with (or the ``seq`` before one that could not be sent yet); ``rewrap``: addresses encrypted for an earlier epoch, to encrypt
    for ``epoch`` again; ``realm``: its ``name`` and ``frontend`` canister; ``capital``: the realm's capital, this
    canister unless it is a quarter, so that a sender serves a canister as a quarter only of the capital it names; on a
    capital, its ``quarters``, which keep their members' addresses and are asked the same. ``members``, optional: the
    members of the capital's notices kept here, whose ``addresses`` the reply gives."""
    sender_only(c)
    r = realm()
    waiting, more = page(EmailOut, {**args, "count": QUEUE})
    mails, until = notices()
    out = {"epoch": r.email_epoch, "items": [item_mail(i) for i in waiting], "next": more, "notices": mails,
           "until": until, "rewrap": rewraps(), "realm": {"name": r.name, "frontend": r.frontend_canister_id}, "capital": quarters.capital(),
           "addresses": addresses(args.get("members") or [])}
    if not quarters.federated():
        out["quarters"] = [q.id for q in each(Quarter, "status", "active")]
    return out


def entries(args, name):
    """The list ``name`` of email_done; skipped (``[]`` and why) when it is not a list."""
    value = args.get(name)
    if value is None:
        return [], []
    return (value, []) if isinstance(value, list) else ([], [{"field": name, "error": f"{name} is a list"}])


TWICE = "named twice: the first is applied"


def results(args):
    """The well-formed ``items`` of email_done with the mail each names, and the others, each named with why it is
    skipped: one malformed item keeps no other from being applied. An item already dealt with is left out; one the
    report names again after its first entry is skipped."""
    out, given, skipped = [], *entries(args, "items")
    seen = set()
    for result in given:
        item = EmailOut["id", str(result.get("item") or "")] if isinstance(result, dict) else None
        if item is None:
            continue
        if item.id in seen:
            skipped.append({"item": item.id, "error": TWICE})
        elif result.get("status") not in ("sent", "bounced"):
            skipped.append({"item": item.id, "error": "status is sent or bounced"})
        elif result["status"] == "sent" and item.kind == "code" and not is_hex(result.get("code_hash"), 64):
            skipped.append({"item": item.id, "error": "code_hash is the sha256 (hex) of <item>:<code>"})
        else:
            out.append((item, result))
        seen.add(item.id)
    return out, skipped


def sent(item, result):
    """A sender mailed ``item``: for a code, keep the hash it reported, which the code the member types must match."""
    row = MemberEmail["id", item.member] if item.kind == "code" else None
    if row is not None and row.code_item == item.id:
        put(row, code_hash=result["code_hash"], code_expires=chain.now() + CODE_TTL, tries_left=CODE_TRIES)


def bounced(member):
    row = MemberEmail["id", member]
    if row is not None:
        put(row, bounced=True, code_item="", code_hash="", code_expires=0, tries_left=0)


def rewrapped(args):
    """The well-formed ``rewrapped`` entries of email_done, and the others, each named by its place in the list with
    why it is skipped, as ``items``."""
    out, given, skipped = [], *entries(args, "rewrapped")
    seen = set()
    for i, entry in enumerate(given):
        if not isinstance(entry, dict):
            skipped.append({"rewrapped": i, "error": "each rewrapped entry is {member, epoch, for_senders}"})
        elif str(entry.get("member")) in seen:
            skipped.append({"rewrapped": i, "error": TWICE})
        elif not is_hex(entry.get("for_senders"), ADDRESS_CIPHERTEXT_MAX):
            skipped.append({"rewrapped": i, "error": f"for_senders is hex (lower case), at most "
                                                      f"{ADDRESS_CIPHERTEXT_MAX} characters"})
        else:
            out.append(entry)
            seen.add(str(entry.get("member")))
    return out, skipped


def bounced_members(args):
    """The members of email_done's ``bounced``, each once, and the later entries naming one again, skipped."""
    given, skipped = entries(args, "bounced")
    out = []
    for i, member in enumerate(given):
        if str(member) in out:
            skipped.append({"bounced": i, "error": TWICE})
        else:
            out.append(str(member))
    return out, skipped


def rewrap(entry):
    """A sender encrypted ``entry``'s address for the current epoch again: kept if the row is still as it read it."""
    row = MemberEmail["id", str(entry.get("member") or "")]
    if row is not None and row.epoch == entry.get("epoch") and row.epoch < realm().email_epoch:
        put(row, for_senders=entry["for_senders"], epoch=realm().email_epoch)


@op(email_senders.PERMISSION, secret=("items", "rewrapped"))
def email_done(c, args):
    """For an Email sender: what became of the mail email_queue gave. ``items``: each ``item`` with its ``status``,
    ``sent``, or ``bounced`` when it cannot be delivered, for good; a sent code with its ``code_hash``, the sha256 (hex)
    of "<item>:<code>". ``bounced``: the members whose notice mail bounced. ``notices_until``: the queue's ``until``
    once its notices are dealt with, or less, to leave a notice still to send for the next call. ``rewrapped``: each
    ``member``'s address encrypted for the current epoch again (``for_senders``), from the ``epoch`` the queue gave.
    A mail it does not name waits for the next call. A malformed entry is skipped, and the others are applied: returns
    ``done``, how many items were, and ``skipped``, each entry left out with its ``error``, named by its ``item``, its
    place in ``rewrapped``, or its ``field``."""
    sender_only(c)
    (dealt, bad_items), (rewraps_given, bad_rewraps) = results(args), rewrapped(args)
    members, bad_bounced = bounced_members(args)
    skipped = bad_items + bad_rewraps + bad_bounced
    until = args.get("notices_until")
    if until is not None and (isinstance(until, bool) or not isinstance(until, int)):
        skipped.append({"field": "notices_until", "error": "notices_until is the queue's until"})
        until = None
    for item, result in dealt:
        if result["status"] == "sent":
            sent(item, result)
        elif item.member:
            bounced(item.member)
        item.delete()
    for member in members:
        bounced(member)
    for entry in rewraps_given:
        rewrap(entry)
    if until is not None:
        s = state()
        s.notices_after = max(s.notices_after, min(until, Notification.max_id()))
    return {"done": len(dealt), "skipped": skipped}


@op(email_senders.PERMISSION, secret=("encrypted_key",))
def email_sender_key(c, args):
    """For an Email sender: the senders' vetKey of ``epoch`` (default the current one; an earlier one opens the
    addresses not yet encrypted again), encrypted to ``transport_public_key`` (hex), and this canister's vetKD
    ``public_key``, which checks it and encrypts for the senders. Keep both: at most KEYS_A_DAY a day for this canister,
    each a derivation it pays for. Returns ``encrypted_key``, ``public_key`` and ``epoch``."""
    sender_only(c)
    epoch = args.get("epoch") or realm().email_epoch
    if isinstance(epoch, bool) or not (isinstance(epoch, int) and 1 <= epoch <= realm().email_epoch):
        raise Fail(f"epoch is from 1 to {realm().email_epoch}")
    transport = hex_text(args.get("transport_public_key"), "transport_public_key", 512)
    counted("keys", KEYS_A_DAY)
    public_key = yield from crypto.public_key()
    encrypted = yield from crypto.vetkey(email_senders.identity(epoch), transport)
    return {"encrypted_key": encrypted, "public_key": public_key, "epoch": epoch}
