import hashlib

from core import auth
from core import build_variant
from core import chain
from core import it_team
from core.invites import handle, invite_named
from api import delegation
from api import assets, orgs
from core import language
from core import letters
from core import picture
from core import randomness
from core import sandbox
from core.db import Conflict, Fail, Forbidden, each, find, next_id, page, page_by, put, sized, view
from ggg import (AcceptedTerms, Appointment, Attribute, CensusRecord, Department, Human, Identity, Invite, Member,
                 Position, Proposal, Realm, User, UserPicture, UserProfile)
from api import codex
from core import verifiers
from core.op import op, ops
from core.pending import moment, quoted, you_sign
from api.proposals import day_of, root

MOVES = {"active": {"inactive", "suspended", "banned"}, "inactive": {"active", "banned"},
         "suspended": {"active", "banned"}, "banned": set()}


def may_act_now(principal):
    """Whether ``principal`` may act here now as far as a move goes: not from the first call of a move to another quarter
    to its end (``Member.moving_to``), when the realm's directory of homes says where they live. Whatever asks whether
    someone may vote or move asks this; their status is for core.auth and the electorate's rules
    (api.proposals.in_electorate) to read."""
    m = Member["id", principal]
    return m is None or not m.moving_to


def within(c, perms):
    """I-ID-3: nobody hands out a permission they do not hold. A realm-wide vote acts for the realm, and so does a
    legacy codex's effect (``Call.legacy``, the mark only the legacy hook path sets); a department's vote holds only
    what that department does, like org.grant_authority; a layered codex holds nothing, so handing out a permission
    takes a vote, which its effects file as proposals. A proposal whose department was deleted holds nothing: it is
    refused, never treated as realm-wide."""
    if c.legacy:
        return
    if c.origin == "replay":
        proposal = Proposal["id", c.proposal]
        if proposal is None or proposal.department is None:
            raise Forbidden("the proposal's department no longer exists")
        if proposal.department.is_root:
            return
        held = powers(proposal.department)
    else:
        held = auth.permissions(c.user)
    missing = [] if "all" in held else sorted(set(perms) - held)
    if missing:
        raise Forbidden(f"you do not hold {', '.join(missing)}")


def powers(department):
    perms = {p.id for p in department.permissions}
    for pos in department.positions:
        perms |= set(pos.profile.allowed_to or []) if pos.profile else set()
    return perms


def decides_alone(principal, department, perm):
    """Whether the word of ``principal`` is the word of ``department``, whose policy asks for no vote (core.op.direct): they
    hold ``perm`` through a seat in it. A permission from anywhere else, a profile or a seat in another department, lets
    them propose there and not decide. The root is no office of anyone's: its policy alone says who decides."""
    return bool(department.is_root or auth.permissions_via(principal, department.id) & {perm, "all"})


# The operations no vote governs that hand out permissions: they ask ``within``, which asks nothing of a codex.
HANDS_OUT = ("invite_create", "representative_add")


def beyond(name, department, held=None):
    """Why the department named ``department``, which holds the permissions ``held`` (by default, those of this realm's
    department), cannot let a codex do the operation ``name`` by itself, or "" when it can. A codex does it as the realm, with no vote and no check of who holds what, so the
    department may allow only what it may do itself whatever the arguments: it holds the permission, nobody votes on the
    operation, and the operation hands out no permission. One that asks for no permission goes by who calls, and the
    realm is not the department: only what such a one shows is allowed."""
    spec = ops().get(name)
    if spec is None:
        return "it is no operation of this realm"
    if spec["governed"]:
        return "a department votes on it, and nobody votes on what a chapter does by itself"
    if name in HANDS_OUT:
        return "it hands out permissions"
    if spec["perm_for"]:
        return "the permission it needs depends on its arguments"
    if not spec["perm"]:
        return "" if spec["read"] else "it goes by who calls, not by what they hold"
    if held is None:
        if Department["id", department] is None:
            return "that department no longer exists"
        held = powers(Department["id", department])
    return "" if {spec["perm"], "all"} & set(held) else f"{department} does not hold {spec['perm']}"


def in_charge(perm):
    """Governed by the department named in ``args`` (it must handle ``perm``), else by the root."""
    def governing(args):
        if not args.get("department"):
            return root()
        d = find(Department, args["department"])
        if perm not in powers(d):
            raise Fail(f"{d.id} does not handle {perm}")
        return d
    return governing


def subject(args):
    return {args["user"]}


def card(user):
    m = Member["id", user.id]
    return {**view(user, "id", "nickname", "avatar", "home_quarter", "language", "home_zone"), "status": m.status if m else "",
            "joined_at": m.joined_at if m else 0, "profiles": [p.id for p in user.profiles]}


def has(user, profile):
    return profile.id in {p.id for p in user.profiles}


def give(user, profile):
    """Give ``user`` the ``profile``: by role_assign, an invite or user_add alike. The founder profile only in setup."""
    if profile.id == "founder" and Realm["1"] is not None and Realm["1"].status != "setup":
        raise Forbidden("the founder profile is held only while the realm is in setup: nobody is given it after the launch")
    if not has(user, profile):
        user.profiles = list(user.profiles) + [profile]


def enroll(principal, nickname=""):
    user = User["id", principal] or User(id=principal, nickname=nickname)
    Member["id", principal] or Member(id=principal, status="active", joined_at=chain.now())
    give(user, find(UserProfile, "member"))
    return user


def check_language(args):
    """Refuse a ``language`` that is no BCP 47 tag, before anything is written."""
    if "language" in args:
        language.require(args["language"])


def check_choices(args):
    """Refuse a ``language`` that is no BCP 47 tag and a ``home_zone`` the realm has not defined."""
    check_language(args)
    if "home_zone" in args:
        assets.defined_zone(args["home_zone"])


def apply_choices(user, args):
    """Set the ``language`` and ``home_zone`` a call states; ``check_choices`` has accepted them."""
    user.language = args.get("language", user.language)
    if "home_zone" in args:
        assets.move_home(user, args["home_zone"])


def new_avatar(user, args):
    """The ``avatar`` a call gives ``user``, None when it changes nothing; refused before anything is written. It is a
    picture (a data URL, core.picture), or "" for none. The value the user holds now changes nothing, so a client may send
    back what it read. Anything else is refused, an address on another site too: every page that showed it would tell
    that site who is looking."""
    value = args.get("avatar")
    if value is None or value == user.avatar:
        return None
    if value and not picture.is_data_url(value):
        raise Fail("avatar is a picture, a data URL of a JPEG, PNG or WebP, or empty for none: a picture on another "
                   "site would tell that site who looks at it")
    if value:
        picture.check(value)
    return value


def set_avatar(user, value):
    """Keep ``value`` as ``user``'s picture, outside the User row, or remove it ("")."""
    if value:
        (UserPicture["id", user.id] or UserPicture(id=user.id)).data = value
        user.avatar = picture.reference(value)
    else:
        forget_picture(user)


def forget_picture(user):
    if UserPicture["id", user.id]:
        UserPicture["id", user.id].delete()
    user.avatar = ""


def held_picture(user):
    """``user``'s avatar with the picture itself in place of its reference: what a move to another quarter carries."""
    kept = UserPicture["id", user.id] if user.avatar.startswith(picture.REFERENCE) else None
    return kept.data if kept else user.avatar


def carried_picture(user, value):
    """Keep the avatar a member's move from another quarter carries (``held_picture`` there). A picture is checked as
    profile_update checks it, and one this realm refuses, stored before pictures were checked, is dropped: the move is
    never refused for it. An avatar stored as text before pictures were kept, an address, stays as it was."""
    if picture.is_data_url(value):
        try:
            picture.check(value)
        except Fail:
            value = ""
        set_avatar(user, value)
    else:
        forget_picture(user)
        if not value.startswith(picture.REFERENCE):
            user.avatar = value


def digest(code):
    return hashlib.sha256(code.strip().upper().encode()).hexdigest()


def capitals_code(code):
    """Whether ``code`` is one this quarter must have its capital redeem: it is not one of its own. A realm's invites
    are made on its capital, and the join page sends a newcomer to the quarter with the most room, so on a quarter a
    code it does not hold is the capital's (until 28 Nov 2026 it was refused there, and once a realm had grown a
    quarter its invitations stopped working)."""
    from api import quarters

    return bool(code) and Invite["id", digest(code)] is None and quarters.federated()


def redeemed_at_capital(code, principal):
    """The capital redeems ``code`` for ``principal``, who joins this quarter: it counts the use where the code is
    kept, so a code's uses are counted once for the whole realm. Returns the profile it gives and the census record it
    verifies, "" for an ordinary invite. A generator."""
    from api import quarters

    reply = yield from quarters.ask(quarters.capital(), "quarter_invite_redeem", {"code": code, "user": principal})
    if not reply.get("ok"):
        raise Fail(reply.get("error") or "the capital did not redeem this invite code")
    return reply.get("profile") or "member", reply.get("census") or ""


@op("quarter.sync", secret=("code", "census"))
def quarter_invite_redeem(c, args):
    """On the capital, for one of its quarters (the caller): redeem the invite ``code`` for ``user``, who joins that
    quarter. Counts the use here, gives them that home in the realm's directory (refused, the code unused, when they
    live in another quarter), and returns the ``profile`` the code gives and, for a registration letter, the ``census``
    record it verifies (core.letters). A code that gives a seat is not redeemed for a quarter: the seat is the
    capital's, so its holder joins the capital."""
    from api import quarters

    if quarters.federated():
        raise Forbidden("only the capital redeems its invite codes")
    quarters.registered(c.user)
    inv = redeemable(args["code"], args["user"])
    if inv.position:
        raise Fail("this invite code gives a seat: join the realm's capital with it")
    quarters.claim(c.user, [args["user"]])
    return {"profile": inv.profile, "census": redeem(inv, args["user"], c.user)}


def redeemable(code, principal):
    """The invite of ``code`` that ``principal`` may use now, before anything of it is written: one that gives the
    founder profile is not valid after the launch (members.give), for admission, a quarter's check and the summary."""
    inv = Invite["id", digest(code)]
    if not inv or inv.revoked or inv.uses >= inv.max_uses or (inv.expires_at and chain.now() >= inv.expires_at):
        raise Fail("this invite code is not valid")
    if inv.profile == "founder" and Realm["1"] is not None and Realm["1"].status != "setup":
        raise Fail("this invite code is not valid: the founder profile it gives is held only while the realm is in setup")
    if principal in inv.redeemed_by:
        raise Conflict("you already used this invite")
    letters.check(inv, principal)
    return inv


def redeem(inv, principal, quarter):
    """Count ``principal``'s use of ``inv`` to join ``quarter``. Returns the census record it verifies, "" for none."""
    inv.uses, inv.redeemed_by = inv.uses + 1, inv.redeemed_by + [principal]
    return letters.take(inv, principal, quarter)


def seat_line(label, position):
    return {"label": label, "value": f"{quoted(position.title or position.id)} of {quoted(orgs.body(position).id)}"}


def terms_hash():
    """The SHA-256 of the realm's terms, in hex, "" for a realm that has written none."""
    realm = Realm["1"]
    return sandbox.sha256(realm.terms) if realm and realm.terms else ""


def accepted_terms(args):
    """The realm's terms, which the person says they accepted, "" when they state none. Refused when the realm has others."""
    stated = args.get("terms_sha256")
    if stated is not None and stated != terms_hash():
        raise Conflict("[terms_changed] the realm's terms are not the ones you accepted: read them again")
    return Realm["1"].terms if stated else ""


def keep_terms(sha256, text):
    """Keep ``text``, whose hash is ``sha256``, once: a member accepted it."""
    AcceptedTerms["id", sha256] or AcceptedTerms(id=sha256, text=text)


def joining(user, args, grant):
    """What the invite code carries, which joining takes, and that joining is the member's consent to the realm's terms."""
    code = args.get("code") or ""
    if capitals_code(code):
        return [{"label": "Profile you take", "value": "the one the realm's invite code gives"},
                {"label": "What changes", "value": "You join the realm, which is your consent to its terms"}]
    inv = redeemable(code, user) if code else None
    lines = [{"label": "Profile you take", "value": quoted(inv.profile)}] if inv else []
    if inv and inv.position:
        lines.append(seat_line("Seat you take", find(Position, inv.position)))
    if inv and letters.of(inv):
        lines.append({"label": "What it verifies", "value": "that you are the person the realm's letter was sent to"})
    taken = " with the profile and seat of the code" if inv else ""
    return lines + [{"label": "What changes", "value": f"You join the realm{taken}, which is your consent to its terms"}]


@op("self.join", check=check_choices, secret=("code",), summary=joining, title="Join the realm with an invite code")
def realm_join(c, args):
    """Join with an invite ``code`` (needed unless registration is open, or a test build's ``user_self_registration``
    flag is on) and an optional ``nickname``,
    ``language`` (a BCP 47 tag) and ``home_zone`` (a zone of the realm). ``terms_sha256``, the SHA-256 of the realm's
    terms the person accepted ("" when it had none), is recorded with the date (terms_accepted); the join is refused if
    the realm has others by now, and it may leave it out. A member can join again with a code to gain its
    profile and seat. The code of a registration letter also verifies who they are (core.letters). Returns ``user``, ``status`` and ``profiles``.
    Example: ``{"code": "X7K-29Q"}`` → ``{"user": "bob", "status": "active", "profiles": ["member"]}``."""
    from api import quarters  # it imports this module

    member, inv, at_capital = admission(c, args)
    terms = accepted_terms(args)  # once: terms changed while the capital answers would cost the person their code
    if member is not None:  # joining again with a code: the home is here already
        return (yield from enter(c, args, inv, terms))
    # Before anything is written: a join the capital refuses, or misses, leaves the code unused.
    profile, record = None, ""
    if at_capital:  # the capital gives the home with the code
        profile, record = yield from redeemed_at_capital(args["code"], c.user)
    else:
        yield from quarters.take_home(c.user)
    try:
        member, inv, at_capital = admission(c, args)  # again: another join may have come in while the capital answered
        if member is not None:
            raise Conflict("you are already a member")
        return (yield from enter(c, args, inv, terms, profile, record))
    except Fail:
        yield from quarters.refused_after_claim([c.user])
        raise


def admission(c, args):
    """realm_join's checks for ``c.user`` and ``args``, made before the capital is asked and again once it has answered.
    Returns the membership they hold here, the invite of this canister's own they use and whether their code is the
    capital's."""
    member, realm = Member["id", c.user], Realm["1"]
    code = args.get("code") or ""
    at_capital = capitals_code(code)
    inv = redeemable(code, c.user) if code and not at_capital else None
    if member and member.status != "active":
        raise Forbidden(f"your membership is {member.status}")
    if member and inv is None:
        raise Conflict("you are already a member")
    open_door = realm and (realm.open_registration or build_variant.self_registration(realm))
    if inv is None and not at_capital and not open_door and not chain.is_controller(c.user):
        raise Fail("this realm needs an invite code to join")
    return member, inv, at_capital


def enter(c, args, inv, terms, profile=None, record=""):
    """realm_join's writes, once ``admission`` has accepted it: the ``terms`` accepted, the seat and profile of ``inv``, or the ``profile`` and
    census ``record`` the capital gave with its code. A generator."""
    if inv and inv.position:
        orgs.fill(find(Position, inv.position), c.user)
    user = enroll(c.user, args.get("nickname", ""))
    apply_choices(user, args)
    if terms:
        keep_terms(args["terms_sha256"], terms)
        put(Member["id", c.user], terms_sha256=args["terms_sha256"], terms_accepted_at=chain.now())
    if inv:
        give(user, find(UserProfile, inv.profile))
        record = redeem(inv, c.user, chain.self_id())
    elif profile:
        give(user, find(UserProfile, profile))
    if record:
        letters.verify(c.user, record)
    yield from codex.hook("on_user_register", {"user": c.user})
    joined()
    return {"user": c.user, "status": Member["id", c.user].status, "profiles": [p.id for p in user.profiles]}


@op("user.view", read=True)
def user_get(c, args):
    """The public card of ``user`` (a principal): nickname, avatar, home quarter, membership status and profiles."""
    return {"user": card(find(User, args["user"]))}


@op("user.view", read=True, returns="users")
def user_list(c, args):
    """Users' cards, ``count`` rows at a time (default 100, at most 500) from row ``from`` (default 1).
    Returns ``users`` and ``next``, the ``from`` of the next page (null at the end). A page also ends by size
    (core.db.sized)."""
    rows, nxt = page(User, args)
    shown, nxt = sized(rows, card, nxt)
    return {"users": shown, "next": nxt}


def own_or_view(args):
    """A member reads their own picture and accepted terms with no permission of their own, as ``ggg_user_get`` answers
    about oneself; anyone else's needs ``user.view``, as their card does."""
    return "self.data_view" if args.get("user") == chain.caller() else "user.view"


@op("user.view", read=True, perm_for=own_or_view)
def user_picture(c, args):
    """The picture of ``user`` (a principal) as ``value``, a data URL, "" when the realm keeps none. A card names a
    picture by its reference in ``avatar`` (``picture:`` and 8 hex digits of its fingerprint), so that a list of users
    carries no picture: a page reads each one here, and the reference changes with the picture."""
    kept = UserPicture["id", args["user"]]
    return {"user": args["user"], "value": kept.data if kept else ""}


@op("user.view", read=True, perm_for=own_or_view)
def terms_accepted(c, args):
    """The realm's terms that ``user`` (a principal) accepted when they joined: ``sha256``, ``accepted_at`` and the
    ``text`` itself, "" and 0 for a member who joined without stating any. A text accepted in another quarter, before a
    move here, is kept there if it is no longer the realm's."""
    m = Member["id", args["user"]]
    sha256 = m.terms_sha256 if m else ""
    kept = AcceptedTerms["id", sha256] if sha256 else None
    return {"user": args["user"], "sha256": sha256, "accepted_at": m.terms_accepted_at if m else 0,
            "text": kept.text if kept else ""}


@op("self.data_view", read=True)
def me(c, args):
    """Your card, permissions and the first page of your delegations each way (``next`` in it continues them with
    delegation_list), plus, when you call it yourself (not as a delegate), your private data and your identity
    proofs: ``identities``, each its ``id``, ``kind``, ``issuer`` and ``status`` (not where the proof is kept)."""
    user = User["id", c.user]
    out = {"user": card(user) if user else {"id": c.user}, "permissions": sorted(auth.permissions(c.user)),
           "delegations": delegation.mine(c.user)}
    if user and not c.delegated:
        out["private_data"] = user.private_data
        human = next(each(Human, "user", c.user), None)
        out["identities"] = [view(i, "id", "kind", "issuer", "status") for i in (human.identities if human else [])]
    return out


@op("self.update_public_profile", check=check_language, returns="user")
def profile_update(c, args):
    """Change your public ``nickname`` and ``avatar`` and your ``language`` (a BCP 47 tag); a field you leave out
    stays as it is. Returns ``user``. ``avatar`` is your picture, a data URL of a JPEG, PNG or WebP of at most 40 KiB and
    512 pixels a side, or "" to remove it; your card then names it by reference (user_picture)."""
    user = find(User, c.user)
    avatar = new_avatar(user, args)
    user.nickname = args.get("nickname", user.nickname)
    user.language = args.get("language", user.language)
    if avatar is not None:
        set_avatar(user, avatar)
    return {"user": user.id}


def replacing_private_data(user, args, grant):
    effect = "Your private data is replaced by the text shown here; what is stored now is lost"
    return [{"label": "What changes", "value": effect}]


@op("self.update_private_data", returns="user", secret=("private_data",), summary=replacing_private_data,
    title="Replace your private data")
def private_data_update(c, args):
    """Replace your ``private_data``; it is stored as given, so encrypt it first (vetKeys ciphertext). Returns
    ``user``."""
    user = find(User, c.user)
    user.private_data = args["private_data"]
    return {"user": user.id}


@op("user.add", governed=in_charge("user.add"), returns="user")
def user_add(c, args):
    """Add ``user`` (a principal not yet known) as an active member with an optional ``nickname``. Returns ``user``.
    An optional ``department`` (one that handles adding users) decides instead of the root department."""
    from api import quarters  # it imports this module

    if User["id", args["user"]]:
        raise Conflict(f"{args['user']} is already a user")
    yield from quarters.take_home(args["user"])
    try:
        if User["id", args["user"]]:  # again: another addition may have come in while the capital answered
            raise Conflict(f"{args['user']} is already a user")
        enroll(args["user"], args.get("nickname", ""))
    except Fail:
        yield from quarters.refused_after_claim([args["user"]])
        raise
    joined()
    return {"user": args["user"]}


@op("user.add", governed=in_charge("user.add"))
def user_import(c, args):
    """Add many members at once: ``users``, a list of ``{"user", "nickname"}``, at most quarters.HOME_PAGE on a quarter or
    a capital, whose directory of homes takes them all or none. Returns ``added``, their number. Nobody is added if one
    is already known, listed twice or a member of another quarter; an optional ``department`` decides as in user_add."""
    from api import quarters  # it imports this module

    ids = [u["user"] for u in args["users"]]
    known_or_repeated(ids)
    if len(ids) > quarters.HOME_PAGE and (quarters.federated() or quarters.is_capital()):
        raise Fail(f"a realm with quarters imports at most {quarters.HOME_PAGE} members at a time")
    yield from quarters.take_homes(ids)
    try:
        known_or_repeated(ids)  # again: another addition may have come in while the capital answered
        for u in args["users"]:
            enroll(u["user"], u.get("nickname", ""))
    except Fail:
        yield from quarters.refused_after_claim(ids)
        raise
    joined()
    return {"added": len(ids)}


def known_or_repeated(ids):
    taken = sorted(i for i in set(ids) if User["id", i]) or sorted({i for i in ids if ids.count(i) > 1})
    if taken:
        raise Conflict(f"already known or repeated: {', '.join(taken)}")


def joined():
    """Members were added here, as a join adds one: a capital checks whether it needs another quarter, a quarter whether
    it has just filled (``quarters.joined``). An import that filled the capital would otherwise never ask for one, since
    only a join or a quarter's report checked."""
    from api import quarters  # it imports this module

    quarters.joined()


def check_edit(args):
    """As ``check_choices``, and refuse a ``home_quarter`` that is neither "" nor one of the realm's quarters: a member's
    pages talk to their home quarter."""
    from api import quarters  # it imports this module

    check_choices(args)
    if args.get("home_quarter", "") != "" and not quarters.of_this_realm(args["home_quarter"]):
        raise Fail(f"'{args['home_quarter']}' is not a quarter of this realm: a home quarter is its capital, this "
                   "canister or a quarter its directory lists")


@op("user.edit", check=check_edit, returns="user")
def user_edit(c, args):
    """Edit ``user``'s ``nickname``, ``home_quarter`` ("" or one of the realm's quarters), ``language`` (a BCP 47 tag) or
    ``home_zone`` (a zone of the realm), or remove their picture with ``avatar`` ""; only the fields given change. A
    member sets their own picture (profile_update): whoever edits users may only take one down."""
    user = find(User, args["user"])
    if args.get("avatar") not in (None, "", user.avatar):
        raise Forbidden("a member sets their own picture: user_edit may only remove it, with avatar \"\"")
    for field in ("nickname", "home_quarter"):
        if field in args:
            setattr(user, field, args[field])
    apply_choices(user, args)
    if args.get("avatar") == "":
        forget_picture(user)
    return {"user": user.id}


@op("user.update_status", governed=in_charge("user.update_status"), parties=subject, private=("reason",))
def user_set_status(c, args):
    """Set ``user``'s membership ``status``: active, inactive, suspended or banned (final; inactive and suspended
    return only to active), with an optional ``reason`` of at most 200 characters. Returns ``status``. An optional
    ``department`` decides as in user_add. For a member on the move to another quarter the status holds here, and ends
    the move unless the destination has taken them in already; ``note`` then says how it ended
    (api.quarters.status_on_the_move).
    Example: ``{"user": "mallory", "status": "suspended"}`` → proposal ``P-9``."""
    m = find(Member, args["user"])
    reason = args.get("reason") or ""
    if not isinstance(reason, str) or len(reason) > 200:
        raise Fail("reason is a text of at most 200 characters")
    note = yield from change_status(m, args["status"], reason)
    return {"status": args["status"], **({"note": note} if note else {})}


def change_status(m, status, reason=None):
    """Member ``m``'s membership status moved to ``status`` as MOVES allows, whoever moves it (user_set_status, a
    penalty): a ban is final, and inactive and suspended return only to active. Conflict otherwise. ``reason``, when
    given, is kept as why it was set (``status_reason``). For a member on the move to another quarter the status holds
    here, and ends the move unless the destination has taken them in already (api.quarters.status_on_the_move).
    Returns "" or the sentence that says how the move ended. A generator."""
    if status not in MOVES[m.status]:
        raise Conflict(f"a {m.status} member cannot become {status}")
    if status == "active":
        m.active_since = chain.now()  # back from inactive or suspended: a vote open now does not count them
    m.status = status
    if reason is not None:
        m.status_reason = reason
    if not m.moving_to:
        return ""
    from api import quarters  # it imports this module

    return (yield from quarters.status_on_the_move(m))  # the move ends as the realm's directory says


@op("user.view", read=True)
def member_standing(c, args):
    """The membership ``status`` of ``user`` and the ``reason`` it was set for, each "" when there is none."""
    m = Member["id", args["user"]]
    return {"status": m.status if m else "", "reason": m.status_reason if m else ""}


@op("user.delete", governed=in_charge("user.delete"), parties=subject)
def user_remove(c, args):
    """Delete ``user`` and their membership; they must hold no active appointment.
    An optional ``department`` decides as in user_add. On a quarter whose capital has not let go of their home yet,
    ``note`` says so: the removal stands, and the quarter tells the capital at its catch-ups."""
    from api import quarters  # it imports this module

    user = find(User, args["user"])
    if any(a.status == "active" for a in each(Appointment, "user", user.id)):
        raise Conflict(f"{user.id} still holds appointments; end them first")
    if Member["id", user.id]:
        Member["id", user.id].delete()
    assets.leave_home(user)
    forget_picture(user)
    from api import email  # it imports api.quarters, which imports this module

    email.forget(user.id)
    user.delete()
    note = yield from quarters.leave_home(user.id)  # last: leaving never waits for the capital
    return {"note": note} if note else {}


def person(user):
    """The Human behind ``user``, made on the first identity or attribute they submit."""
    return next(each(Human, "user", user), None) or Human(id=next_id(Human, "H"), user=user)


@op("identity.submit", returns="identity", title="Submit an identity proof")
def identity_submit(c, args):
    """Submit a proof of who you are for review: ``kind`` (e.g. passport, email, registry), optional ``category`` (a
    subdivision of the kind), ``issuer``, ``expires_at`` and ``ref`` (where the proof is kept). Returns ``identity``,
    pending until reviewed. An ``issuer`` the realm trusts for the ``kind`` (its ``identity_verifiers``) is asked by
    the realm itself and needs no review: an empty ``ref`` makes the request, whose link comes back as ``ref``, and
    the same ``ref`` again reads the answer (core.verifiers). At most ten of a person's proofs wait at once."""
    verifier = verifiers.trusted(args.get("issuer", ""), args["kind"])
    if verifier:
        return verifiers.submit(c, args, verifier, person)  # a generator: the realm calls the verifier
    verifiers.refuse_more_waiting(next(each(Human, "user", c.user), None))
    i = Identity(id=next_id(Identity, "ID"), human=person(c.user), kind=args["kind"],
                 category=args.get("category", ""), issuer=args.get("issuer", ""), ref=args.get("ref", ""),
                 expires_at=int(args.get("expires_at") or 0))
    return {"identity": i.id}


@op("quarter.sync")
def quarter_identity_request(c, args):
    """On a capital, from one of its quarters: make a request at the verifier the realm trusts for ``issuer`` and
    ``kind``, the capital being the realm's one requester, for a member of that quarter (core.verifiers). Returns the
    verifier's ``reply``, which the quarter reads."""
    return verifiers.request_for(c, args)


@op("quarter.sync")
def quarter_identity_answer(c, args):
    """On a capital, from one of its quarters: the verifier's ``info`` and ``result`` about ``request``, which the
    capital made for that quarter alone (core.verifiers). The quarter checks them."""
    return verifiers.answer_for(c, args)


def identity_owner(args):
    return {find(Identity, args["identity"]).human.user}


def reviewing_identity(user, args, grant):
    i = find(Identity, args["identity"])
    proof = quoted(i.kind) + (f" ({quoted(i.category)})" if i.category else "")
    return you_sign(f"Marks identity proof {i.id} of {quoted(i.human.user)} as {quoted(args['status'])}",
                    ("Identity proof", f"{proof}, issued by {quoted(i.issuer)}, kept at {quoted(i.ref)}, "
                     + (f"expires {day_of(i.expires_at)}" if i.expires_at else "never expires")))


@op("identity.review", signing=True, parties=identity_owner, returns="identity", summary=reviewing_identity,
    title="Verify or reject an identity proof")
def identity_review(c, args):
    """Decide a pending ``identity``: ``status`` verified or rejected. Returns ``status``."""
    i = find(Identity, args["identity"])
    if args["status"] not in ("verified", "rejected") or i.status != "pending":
        raise Conflict(f"{i.id} is {i.status}; it can only go from pending to verified or rejected")
    i.status, i.verified_at = args["status"], chain.now() if args["status"] == "verified" else 0
    return {"identity": i.id, "status": i.status}


# The attributes one person may have waiting for review at once, their own and the dependants they register: each is
# a row the realm keeps, and a reviewer reads them all in one queue (attribute_pending_list).
PENDING_ATTRIBUTES_MAX = 10


def refuse_more_attributes(claimant):
    """Refuse a new attribute of ``claimant`` (a Human, or None before their first) while PENDING_ATTRIBUTES_MAX of
    theirs wait for review."""
    waiting = sum(1 for a in each(Attribute, "human", claimant.id) if a.status == "pending") if claimant else 0
    if waiting >= PENDING_ATTRIBUTES_MAX:
        raise Conflict(f"{waiting} of your attributes wait for review already: at most {PENDING_ATTRIBUTES_MAX} wait "
                       "at once")


@op("attribute.submit", private=("kind", "value"), returns="attribute")
def attribute_submit(c, args):
    """Submit a certified attribute of your own person for review: ``kind`` (such as large_family), ``value`` (such
    as general), ``ref`` (where the proof is kept) and optional ``issuer`` and ``expires_at``. Returns ``attribute``,
    pending until reviewed. Its kind and value are personal data (I-PRV-1): only you, whoever holds
    attribute.review and the codex read them, and the audit log does not keep them. A claim to be a person's guardian
    (``guardian_of``, its value the person's id) waits for review one at a time: a second one while it waits is a
    Conflict. At most ten of a person's attributes, the dependants they register among them, wait at once."""
    kind, value, ref = args["kind"], args["value"], args["ref"]  # read before anything is written
    expires_at = int(args.get("expires_at") or 0)
    known = next(each(Human, "user", c.user), None)
    refuse_more_attributes(known)
    if kind == "guardian_of" and known and any(b.kind == "guardian_of" and b.value == value and b.status == "pending"
                                               for b in each(Attribute, "human", known.id)):
        raise Conflict(f"your claim to be the guardian of {value} waits for review already")
    claimant = known or person(c.user)
    a = Attribute(id=next_id(Attribute, "ATTR"), human=claimant.id, kind=kind, value=value,
                  issuer=args.get("issuer", ""), ref=ref, expires_at=expires_at)
    names_guardian(a)  # a second guardian of a dependant, say
    return {"attribute": a.id}


def valid_dependant(args):
    if args.get("date_of_birth"):
        from core import localtime

        try:
            localtime.day_number(args["date_of_birth"])
        except ValueError as e:
            raise Fail(f"date_of_birth: {e}")
    if not (isinstance(args.get("ref"), str) and args["ref"]):
        raise Fail("a dependant is registered with a proof: ref says where it is kept")


def registering_dependant(user, args, grant):
    return you_sign("Registers a person with no account of their own, such as your child, and asks the realm to "
                    "verify that you are their guardian",
                    ("Proof", "Where the proof is kept: " + quoted(args["ref"])))


@op("attribute.submit", check=valid_dependant, private=("date_of_birth", "ref"), returns="attribute",
    summary=registering_dependant, title="Register a dependant")
def dependant_register(c, args):
    """Register a person with no account of their own, such as your child: the realm makes their Human, with an
    optional ``date_of_birth`` (YYYY-MM-DD), and your ``guardian_of`` attribute naming them, pending review, with
    ``ref`` where the proof is kept (a birth certificate, a court order, stored encrypted or off-chain). Once it is
    verified you act for them: you apply for an entitlement in their name and accept it, and write on its filing.
    Returns the ``attribute``. It waits for review among the attributes of yours that do (attribute_submit)."""
    refuse_more_attributes(next(each(Human, "user", c.user), None))  # before anything is written
    claimant = person(c.user)
    dependant = Human(id=next_id(Human, "H"), user="", date_of_birth=args.get("date_of_birth") or "")
    a = Attribute(id=next_id(Attribute, "ATTR"), human=claimant.id, kind="guardian_of", value=dependant.id,
                  issuer="", ref=args["ref"])
    dependant.guardian_attributes = [a.id]
    return {"attribute": a.id}


def names_guardian(a):
    """List a ``guardian_of`` attribute on the person it names, so that who acts for them can be found, among the
    claims that still count (``claims_kept``)."""
    named = Human["id", a.value] if a.kind == "guardian_of" else None
    if named is not None:
        listed = named.guardian_attributes if isinstance(named.guardian_attributes, list) else []
        named.guardian_attributes = [k for k in claims_kept(listed) if k != a.id] + [a.id]


def claims_kept(keys):
    """Of the guardian claims a person's row lists, those that still count: the verified ones and, of those waiting for
    review, one per claimant, the first. A rejected claim, or one listed twice, is dropped."""
    kept, waiting = [], set()
    for key in keys:
        b = Attribute["id", key] if isinstance(key, str) else None
        if b is None or b.status not in ("verified", "pending") or key in kept:
            continue
        if b.status == "pending":
            if b.human in waiting:
                continue
            waiting.add(b.human)
        kept.append(key)
    return kept


def unlists_guardian(a):
    """A rejected ``guardian_of`` attribute is no longer listed on the person it names."""
    named = Human["id", a.value] if a.kind == "guardian_of" else None
    if named is not None and isinstance(named.guardian_attributes, list) and a.id in named.guardian_attributes:
        named.guardian_attributes = [k for k in named.guardian_attributes if k != a.id]


def attribute_owner(args):
    return {Human["id", find(Attribute, args["attribute"]).human].user}


def reviewing_attribute(user, args, grant):
    a = find(Attribute, args["attribute"])
    # Its kind and value are personal data (I-PRV-1), and the delegate reads this card: they stay out of it.
    return you_sign(f"Marks attribute {a.id} of {quoted(Human['id', a.human].user)} as {quoted(args['status'])}",
                    ("Attribute details", "Its kind and value are personal data, so they are not shown here: "
                                          "read them where you review attributes before you approve"))


@op("attribute.review", signing=True, parties=attribute_owner, returns="attribute", summary=reviewing_attribute,
    title="Verify or reject an attribute")
def attribute_review(c, args):
    """Decide a pending ``attribute``: ``status`` verified or rejected. Returns ``attribute`` and ``status``."""
    a = find(Attribute, args["attribute"])
    if args["status"] not in ("verified", "rejected") or a.status != "pending":
        raise Conflict(f"{a.id} is {a.status}; it can only go from pending to verified or rejected")
    a.status, a.verified_at = args["status"], chain.now() if args["status"] == "verified" else 0
    if a.status == "rejected":
        unlists_guardian(a)
    return {"attribute": a.id, "status": a.status}


@op("attribute.review", read=True, returns="attributes")
def attribute_pending_list(c, args):
    """The attributes awaiting review, with their ``kind`` and ``value`` in clear (I-PRV-1), ``count`` rows at a time
    (default 100, at most 500) from row ``from`` (default 1). Returns ``attributes`` and ``next`` (null at the end); a
    page can hold fewer than ``count``: follow ``next``, which goes by row, so that deciding a page skips none. A page
    also ends by size (core.db.sized)."""
    rows, nxt = page(Attribute, args, keep=lambda a: a.status == "pending")
    shown, nxt = sized(rows, view, nxt)
    return {"attributes": shown, "next": nxt}


@op("self.data_view", read=True, returns="attributes")
def attribute_list(c, args):
    """Your own attributes, all or only those of ``kind``, ``count`` rows at a time (default 100, at most 500) from
    row ``from`` (default 1). Returns ``attributes`` and ``next`` (null at the end); a page can hold fewer than
    ``count`` when ``kind`` is given: follow ``next``. A page also ends by size (core.db.sized)."""
    human = next(each(Human, "user", c.user), None)
    if human is None:
        return {"attributes": [], "next": None}
    rows, nxt = page_by(Attribute, "human", human.id, args)
    shown, nxt = sized([a for a in rows if args.get("kind") in (None, a.kind)], view, nxt)
    return {"attributes": shown, "next": nxt}


def inviting(user, args, grant):
    """What an invite that carries a profile or a seat lets whoever holds its code take."""
    profile = find(UserProfile, args.get("profile") or "member")
    pos = find(Position, args["position"]) if args.get("position") else None
    if pos and pos.department is None:
        raise Fail(f"{pos.id} is not a seat of a department")
    expires = invite_expiry(args)
    lines = [{"label": "Profile it carries", "value": quoted(profile.id)}]
    if pos:
        lines.append(seat_line("Seat it carries", pos))
    uses, lapse = int(args.get("max_uses", 1)), f"until {moment(expires)}" if expires else "with no end date"
    effect = (f"Whoever holds the code can use it {uses} time{'' if uses == 1 else 's'} to take the profile"
              f"{' and seat' if pos else ''} above, {lapse}")
    return lines + [{"label": "What changes",
                     "value": effect + ("" if args.get("code") else ". You are shown the code once, when you approve")}]


def invite_expiry(args):
    """When the invite lapses, from ``expires_at`` or ``expires_in`` seconds from now: 0 for never."""
    lasts = int(args.get("expires_in") or 0)
    return int(args.get("expires_at") or 0) or (chain.now() + lasts if lasts else 0)


def voted_with_code(args, proposal):
    """A proposal carries an invite only with its ``code``: the proposal shows it to nobody and keeps no code from the
    vote's run (``legislation.kept``), so its proposer, who chose it, is the one who holds it. The code has as many
    letters and digits as one the realm draws, since the invite's id, its digest, is no harder to try than the code."""
    code = str(args.get("code") or "")
    if sum(ch.isascii() and ch.isalnum() for ch in code) < randomness.CODE_LETTERS:
        raise Fail(f"an invite a proposal carries names its code, of at least {randomness.CODE_LETTERS} letters and "
                   "digits, as many as a code the realm draws: give `code` in the action and hand it on once the "
                   "proposal is accepted; nobody can read the code of a proposal, nor one the vote made")


def seat_decider(args):
    """The department that decides an invite to seat ``position``, as it decides appointing to it (orgs.appointing):
    GGG, each department decides by its own voting policy. None for an invite without a seat."""
    return orgs.appointing(args) if args.get("position") else None


def filed_by_hand(args, department):
    """Why a seat invite that its department decides by a vote is not made at once, and how to file it."""
    return (f"an invite to {args['position']} is {department.id}'s decision: file a proposal in {department.id} that "
            f"carries invite_create with a code of at least {randomness.CODE_LETTERS} letters and digits, which works "
            "once the proposal is accepted")


# The reply names the invite by its handle; a record keeps it no more than the code (``secret=``), but for the member and
# the delegate that prepared the call, who read it in the pending action (``delivers``).
@op("invite.manage", governed=seat_decider, unfiled=filed_by_hand, secret=("code", "id"), delivers=("id",),
    summary=inviting, fixes=voted_with_code, title="Create an invite that carries a profile or a seat")
def invite_create(c, args):
    """Create an invite to ``profile`` (default member) and optionally seat ``position`` of ``department``, only with
    permissions you hold: ``code`` (default a random one), ``max_uses`` (default 1), ``expires_at`` or ``expires_in``
    seconds (default never). Returns ``invite`` with its ``id`` and ``code``; the code is shown only this once. The shell
    and an extension's backend cannot wait for a random code: they give their own. A proposal carries one only with its
    ``code``, of at least 16 letters and digits, which nobody reads in the proposal, nor the invite's id: its proposer
    holds it. An invite to a seat takes what appointing to it takes: ``org.appoint``, every permission the seat gives,
    its department's own among them, and the decision of the seat's department. Where that department decides by a
    vote, the call is refused, since GGG's reply to it cannot name a proposal: a proposal in that department carries
    it instead, with its code."""
    code = (args.get("code") or (yield from randomness.code())).strip().upper()
    profile = find(UserProfile, args.get("profile") or "member")
    pos = find(Position, args["position"]) if args.get("position") else None
    department = args.get("department") or (pos.department.id if pos and pos.department else "")
    if pos and (pos.department is None or pos.department.id != department):
        raise Fail(f"{pos.id} is not a seat of {department or 'a department'}")
    if profile.id != "member":  # what joining gives anyone (enroll) takes no permission to hand out
        within(c, profile.allowed_to or [])
    if pos and c.origin != "replay":  # an accepted vote is the department's decision, as for an appointment
        within(c, ["org.appoint", *sorted(auth.position_permissions(pos))])
    if Invite["id", digest(code)]:
        raise Conflict("this code is taken")
    invite = Invite(id=digest(code), profile=profile.id, department=department, position=pos.id if pos else "",
                    max_uses=int(args.get("max_uses", 1)), expires_at=invite_expiry(args), created_by=c.user)
    # Shown once, nested so the audit log never keeps it.
    return {"invite": {"id": handle(invite), "code": code}}


def never_by_vote(args, proposal):
    raise Fail("an official makes a registration letter in person: no proposal carries one, where its census record "
               "would be public")


@op("identity.review", signing=True, secret=("record",), fixes=never_by_vote, title="Make a registration letter")
def identity_invite_create(c, args):
    """Make the code of a registration letter: a one-use invite to the ``member`` profile that also verifies who joins
    with it, as the person of ``record``, your census's own id for them (core.letters). You vouch for them, so it takes
    identity.review and invite.manage, and no agent or delegate can do it. While an earlier letter of the record still
    works it is refused, unless ``replace`` is true, which cancels that one; once a member joined with one it always is.
    ``expires_at`` or ``expires_in`` seconds (default 15 days). Only on the
    realm's capital. Returns ``invite`` with its ``id``, ``code`` and ``expires_at``; the code is shown only this once,
    and the realm keeps only a fingerprint of the record."""
    from api import quarters

    if c.origin != "user":
        raise Forbidden("an official makes a registration letter in person: not from another operation")
    if quarters.federated():
        raise Forbidden("the realm's capital makes its registration letters: switch to the capital")
    letters.normal(args["record"])
    within(c, ["invite.manage", *(find(UserProfile, "member").allowed_to or [])])  # before anything is drawn or kept
    code = yield from randomness.code()
    yield from letters.draw_key()
    expires = invite_expiry(args) or chain.now() + letters.LASTS
    if expires <= chain.now():
        raise Fail("the letter would lapse before it is sent")
    record = letters.fingerprint(args["record"])
    letters.refuse_second(record, args.get("replace") is True)
    invite = Invite(id=digest(code), expires_at=expires, created_by=c.user)
    letters.issue(record, invite.id)
    return {"invite": {"id": handle(invite), "code": code, "expires_at": expires}}


@op("identity.review", read=True)
def census_record_get(c, args):
    """What became of the registration letter of ``record``, your census's own id of a person: ``status`` (none,
    waiting, lapsed, cancelled or joined), its ``invite`` and, once joined, the ``user`` and the ``quarter`` they joined.
    This is how an office finds the account behind a stolen letter. Only on the realm's capital."""
    kept = CensusRecord["id", letters.fingerprint(args["record"])] if letters.has_key() else None
    if kept is None:
        return {"status": "none", "invite": "", "user": "", "quarter": ""}
    invite = Invite["id", kept.invite]
    return {"status": letters.status(kept), "invite": handle(invite) if invite else "", "user": kept.user or "",
            "quarter": kept.quarter}


@op("invite.manage", returns="invite")
def invite_revoke(c, args):
    """Revoke ``invite`` (its handle, as invite_list shows it, not its code) so nobody can use it any more."""
    inv = invite_named(args["invite"])
    if inv.revoked:
        raise Conflict("this invite is already revoked")
    inv.revoked = True
    return {"invite": handle(inv)}


@op("invite.manage", read=True, returns="invites")
def invite_list(c, args):
    """Invites with their profile, seat, uses, expiry and whether they are revoked, each by its ``id``, its handle; codes
    are never shown, nor anything a code can be tried against. ``count`` rows at a time (default 100, at most 500) from
    row ``from`` (default 1). Returns ``invites`` and ``next``, the ``from`` of the next page (null at the end)."""
    rows, nxt = page(Invite, args)
    return {"invites": [{**view(i, "profile", "department", "position", "max_uses", "uses", "expires_at", "revoked",
                                "created_by"), "id": handle(i)} for i in rows], "next": nxt}


@op("permission.grant", governed=in_charge("permission.grant"), returns="profile")
def profile_create(c, args):
    """Create ``profile`` (a new name) with an optional ``description`` and ``allowed_to``, a list of permissions you
    hold. Returns ``profile``. An optional ``department`` decides as in user_add."""
    if UserProfile["id", args["profile"]]:
        raise Conflict(f"profile {args['profile']} exists")
    within(c, args.get("allowed_to", []))
    it_team.refuse_grant(args.get("allowed_to"))
    UserProfile(id=args["profile"], description=args.get("description", ""), allowed_to=args.get("allowed_to", []))
    return {"profile": args["profile"]}


@op("user.view", read=True)
def profile_get(c, args):
    """The ``description`` of ``profile`` and ``allowed_to``, the permissions it gives."""
    p = find(UserProfile, args["profile"])
    return {"profile": p.id, "description": p.description, "allowed_to": list(p.allowed_to or [])}


@op("permission.grant", governed=in_charge("permission.grant"))
def profile_edit(c, args):
    """Change ``profile``'s ``description`` or replace its ``allowed_to`` list (only permissions you hold); a field you
    leave out stays. An optional ``department`` decides as in user_add."""
    p = find(UserProfile, args["profile"])
    within(c, args.get("allowed_to", []))
    it_team.refuse_grant(args.get("allowed_to"))
    p.description, p.allowed_to = args.get("description", p.description), args.get("allowed_to", p.allowed_to)


@op("role.assign", governed=in_charge("role.assign"), parties=subject)
def role_assign(c, args):
    """Give ``user`` the ``profile``, which may hold only permissions you hold.
    An optional ``department`` decides as in user_add."""
    user, profile = find(User, args["user"]), find(UserProfile, args["profile"])
    if has(user, profile):
        raise Conflict(f"{user.id} already has {profile.id}")
    within(c, profile.allowed_to or [])
    give(user, profile)


@op("role.revoke", governed=in_charge("role.revoke"), parties=subject)
def role_revoke(c, args):
    """Take ``profile`` away from ``user``. An optional ``department`` decides as in user_add."""
    user, profile = find(User, args["user"]), find(UserProfile, args["profile"])
    if not has(user, profile):
        raise Conflict(f"{user.id} does not have {profile.id}")
    user.profiles = [p for p in user.profiles if p.id != profile.id]
