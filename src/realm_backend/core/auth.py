from core import chain, email_senders, forbids, it_team, poa
from core.db import Forbidden, each

# A call is allowed when one permit holds and no guardrail refuses it. Each reads the call's context (``authorize``),
# what the user holds and whether they are banned.
PERMITS = (
    # Anyone may call a public operation.
    lambda c, held, banned: c["public"],
    # A user who holds the permission, or "all", may call the operation. "all" covers every permission but the Email
    # senders' (core.email_senders.PERMISSION).
    lambda c, held, banned: ("all" in held and c["permission"] != "email.deliver") or c["permission"] in held,
    # A codex may call the operations it declared.
    lambda c, held, banned: c["origin"] == "codex" and c["op"] in c["declared"],
)

# The realm's non-negotiable rules. A guardrail beats every permit; nothing at runtime can change them. The last: the
# Email senders' permission serves an Email sender calling for itself, never a holder of ``all``, a delegate, a codex,
# an extension, the shell or a task (core.email_senders).
GUARDRAILS = (
    # Agents never make signing acts (a judge's ruling, a licence, a freeze).
    lambda c, held, banned: c["signing"] and c["signer_agent"],
    # Signing acts are never done under a power of attorney...
    lambda c, held, banned: c["delegated"] and c["signing"],
    # ...nor are operations that are not direct (they ask the member each time, or are the member's own)...
    lambda c, held, banned: c["delegated"] and not c["delegable"],
    # ...nor anything the grant does not cover.
    lambda c, held, banned: c["delegated"] and not c["covered"],
    # Nobody decides a matter they are a party to.
    lambda c, held, banned: c["user"] in c["parties"] or c["signer"] in c["parties"],
    # A banned member can still read, but changes nothing.
    lambda c, held, banned: (banned or c["signer_banned"]) and not c["read"],
    # A suspended member acts for nobody, and a banned one reads for nobody.
    lambda c, held, banned: c["delegated"] and c["signer_suspended"] and not c["read"],
    lambda c, held, banned: c["delegated"] and c["signer_banned"],
    # Extensions and codices reach only the operations their manifest declares.
    lambda c, held, banned: c["origin"] in ("extension", "codex") and c["op"] not in c["declared"],
    lambda c, held, banned: c["permission"] == "email.deliver" and ("all" in held or c["origin"] != "user"
                                                                     or c["delegated"]),
)


def allowed(context, held, banned):
    """The permission decision on a call's ``context``, for a user who holds ``held`` and is ``banned`` or not."""
    return (not any(rule(context, held, banned) for rule in GUARDRAILS)
            and any(rule(context, held, banned) for rule in PERMITS))


class Denied(Forbidden):
    """Refused by the permission check. ``permission`` is the one the caller needs, when holding it would do."""

    def __init__(self, message, permission=None):
        super().__init__(message)
        self.permission = permission


class SignIn(Denied):
    kind = "unauthenticated"


# The forbids of the running codex (core.legislation's ``generated``), or None, and the operations whose forbids are
# unknown because the codex did not load.
live = {"forbids": None, "unloaded": frozenset()}


def use_forbids(generated=None, unloaded=()):
    """Put the forbids of the codex now running (core.legislation's ``generated``), or none, in force. ``unloaded``
    names the operations whose forbids are unknown because the codex did not load: they are refused
    (``refuse_forbidden``)."""
    live.update(forbids=generated, unloaded=frozenset(() if generated is not None else unloaded))


# What a suspended member keeps, of their member profile alone, whatever it holds besides: what concerns only
# themselves (GGG, Permissioning). Until reinstated they hold none of the powers of their other profiles, their direct
# grants and their seats, and do not vote.
SUSPENDED_KEEP = frozenset({
    "self.join", "self.update_public_profile", "self.update_private_data", "self.change_quarter",
    "self.invoice_refresh", "self.data_view", "self.data_manage", "self.delegate", "self.confirm", "realm.data_view",
    "extension.call", "dispute.create", "dispute.view", "identity.submit", "attribute.submit", "request.file",
    "tax.declare", "license.apply"})


# What a banned member keeps, of their member profile alone: the reads of their own records (GGG, Permissioning: a
# banned member reads only what is public and their own records). Their card, data and identity proofs, their ban,
# their invoices, notifications and requests (self.data_view), their own keys (self.data_manage), their own disputes
# (dispute.view), and what a delegate prepared for them (self.join, self.confirm). Nothing of their other profiles,
# direct grants or seats, nor realm.data_view, and every write is refused (GUARDRAILS).
BANNED_KEEP = frozenset({"self.join", "self.confirm", "self.data_view", "self.data_manage", "dispute.view"})


def status_of(principal):
    """``principal``'s membership status, or "" for one who has no membership, such as an agent."""
    from ggg import Member

    member = Member["id", principal]
    return member.status if member else ""


def acts_in_office(principal):
    """Whether ``principal`` acts through the seats they hold: not while suspended or banned. They still hold them: who
    occupies a seat and who acts in it are two questions."""
    return status_of(principal) not in ("suspended", "banned")


def admins_of(org):
    """The principals ``org`` lists as its admins. organization_register and organization_edit store a list of
    principals; a value stored otherwise counts for what it plainly names: a text as that one principal, and of a list
    only its texts."""
    listed = org.admins if org else None
    if isinstance(listed, str):
        return [listed] if listed else []
    if isinstance(listed, (list, tuple)):
        return [a for a in listed if isinstance(a, str) and a]
    return []


def acting_admin(org, user):
    """Whether ``user`` is an admin of the organization ``org`` who acts for it now: not while suspended, as a suspended
    member keeps only what concerns themselves; its other admins act. Who answers for it as a party is another question
    (api.entitlements.principals)."""
    return bool(org) and user in admins_of(org) and status_of(user) != "suspended"


def refuse_unless_acting_admin(org, user):
    """Refuse ``user`` acting for the organization ``org`` unless they are an admin who acts for it now
    (``acting_admin``), saying which they are not."""
    if user not in admins_of(org):
        raise Forbidden(f"you do not administer {org.id}")
    if not acting_admin(org, user):
        raise Forbidden(f"you administer {org.id}, and act for it again once reinstated")


def kept_while_suspended(user, keep=SUSPENDED_KEEP):
    """What a suspended ``user`` holds: SUSPENDED_KEEP, as far as their member profile gives it (``keep`` BANNED_KEEP for
    a banned one)."""
    from ggg import UserProfile

    member = UserProfile["member"]
    has = user is not None and member is not None and "member" in {p.id for p in user.profiles}
    return ((set(member.allowed_to or []) if has else set()) | {"self.join", "self.confirm"}) & keep


def permissions(principal, seated=None):
    """What ``principal`` holds, from every source; with ``seated``, a test of an appointment, only the seats it passes
    count among their sources (op.decides)."""
    if chain.is_controller(principal):
        return {"all"}
    if principal == chain.ANONYMOUS:
        return set()
    from ggg import Follower, GuestUser, Membership, MemberRealm, Quarter, Realm, SyncSource, User

    realm = Realm["1"]
    if realm and realm.status == "setup" and realm.installer_canister_id and realm.installer_canister_id == principal:
        return {"all"}  # the host sets a realm up; after the launch only the realm's rules decide (GGG, Onboarding)

    held = {"self.join"}
    user = User["id", principal]
    if status_of(principal) == "suspended":
        return kept_while_suspended(user)
    if status_of(principal) == "banned":
        return kept_while_suspended(user, BANNED_KEEP)
    if user:
        held.add("self.confirm")  # every member approves what a delegate prepared for them
        for profile in user.profiles:
            held |= set(profile.allowed_to or [])
        held |= {p.id for p in user.permissions}
    guest = GuestUser["id", principal]
    if guest:
        held |= set(guest.permissions or [])
    held |= {"quarter.sync"} if Quarter["id", principal] else set()
    linked = any(cls["id", principal] for cls in (Follower, SyncSource, Membership, MemberRealm))  # the capitals of its links
    held |= {"link.sync"} if linked else set()
    member = MemberRealm["id", principal]
    if member and member.status == "active":  # a member realm reads and pays its own invoices: its votes it reads
        held |= {"self.data_view", "self.invoice_refresh"}  # with link.sync (federation.federal_vote_list's caster)
    for a in seats(principal):
        if seated is None or seated(a):
            held |= seat_permissions(a)
    held.discard(email_senders.PERMISSION)  # whatever grants it: only the senders list does
    if email_senders.listed(principal):
        held.add(email_senders.PERMISSION)
    return held


def anyones(permission):
    """Whether nobody has to give ``permission`` to a caller for them to hold it: none, one over what is their own
    (``self.``), or one that joining gives."""
    from ggg import UserProfile

    member = UserProfile["member"]
    return not permission or permission.startswith("self.") or permission in (member.allowed_to or [] if member else [])


def entrusted(principal):
    """Whether ``principal`` holds a permission over more than what is their own, or a power of attorney. Their profiles
    come first: they are few, and seats may be many."""
    from ggg import Delegation, User

    def more(held):
        return any(not p.startswith("self.") for p in held or [])

    user = User["id", principal]
    return (any(more(p.allowed_to) for p in (user.profiles if user else ())) or more(permissions(principal))
            or any(d.status == "active" for d in each(Delegation, "delegate", principal)))


def sees_members_view(principal):
    """Whether ``principal`` reads what the realm shows its members beyond what it publishes (``realm.data_view``): who
    voted how on a proposal, and the codex's failures and install jobs."""
    return bool({"all", "realm.data_view"} & permissions(principal))


def seats(principal):
    """The active appointments of ``principal`` that give them permissions: none while they are suspended or banned
    (``acts_in_office``), and not those of a suspended or dissolved organization."""
    from ggg import Appointment

    if not acts_in_office(principal):
        return []
    return [a for a in each(Appointment, "user", principal)
            if a.status == "active" and not (a.position.organization and a.position.organization.status != "active")]


def seat_permissions(a):
    """What the appointment ``a`` gives its holder (``position_permissions``)."""
    return position_permissions(a.position)


def position_permissions(pos):
    """What a seat in position ``pos`` gives its holder: its profile and, for a seat in a department, the department's
    own permissions and the authorities granted to it."""
    from ggg import Authority

    held = set()
    if pos.profile:
        held |= set(pos.profile.allowed_to or [])
    if pos.department:
        held |= {p.id for p in pos.department.permissions}
        held |= {op for auth in each(Authority, "target", f"Department:{pos.department.id}")
                 for op in auth.operations or []}
        if pos.department.id == it_team.department_id():
            held.add(it_team.PERMISSION)  # the seat holders of the IT admin team (§10.2)
    return held


def seats_in(principal, department):
    """The active seats ``principal`` holds in the department with id ``department``."""
    return [a for a in seats(principal) if a.position.department and a.position.department.id == department]


def permissions_via(principal, department):
    """The permissions ``principal`` holds through their seats in ``department``, and through nothing else: a permission
    of a realm-wide profile, or of a seat elsewhere, is not office work of this department (core.poa)."""
    held = set()
    for a in seats_in(principal, department):
        held |= seat_permissions(a)
    return held


def is_agent(principal):
    from ggg import Appointment

    return any(a.agent and a.status == "active" for a in each(Appointment, "user", principal))


def is_banned(principal):
    from ggg import Member

    member = Member["id", principal]
    return bool(member and member.status == "banned")


def in_force(grant, now):
    """Whether ``grant``, which is active, has begun and not run out at time ``now``."""
    return grant.starts_at <= now and not (grant.expires_at and now >= grant.expires_at)


def active_grant(grantor, delegate):
    """The power of attorney ``delegate`` acts under for ``grantor`` now; Denied when there is none. Only the grants of
    that pair not yet closed are read (their ``link``): the open one and any that lapsed since, never the closed grants
    of the delegate's other grantors."""
    from ggg import Delegation

    now = chain.now()
    for d in each(Delegation, "link", f"{grantor}|{delegate}"):
        if d.grantor == grantor and d.delegate == delegate and d.status == "active":
            if d.expires_at and now >= d.expires_at:
                d.status = "expired"
            elif in_force(d, now):
                return d
    # A grant made before release 0.8.0 has no link, and is not read: the member grants it again
    raise Denied(f"{delegate} holds no active power of attorney from {grantor}; one made before release 0.8.0 is no "
                 f"longer read, and {grantor} grants it again")


def permission_needed(spec, args):
    """The permission a call of the operation ``spec`` with ``args`` needs (None for a public one)."""
    return spec["perm_for"](args) if spec.get("perm_for") else spec["perm"]


def authorize(user, by, name, spec, args, origin="user", declared=(), grant=None, at=None):
    """Refuse the call with Denied, or return the id of the power of attorney a delegate acts under ("" for no one).
    A delegate acts under its active grant from ``user``, or under ``grant`` when one is given. The grant's longest
    duration is measured at ``at`` (default now): the filing of a proposal that carries the call out."""
    if origin == "replay":
        return ""
    if by == chain.ANONYMOUS and not spec["public"]:
        raise SignIn("sign in first")
    held, banned = permissions(user), is_banned(user)
    grant = (grant or active_grant(user, by)) if user != by else None
    needed = permission_needed(spec, args)
    context = {
        "op": name, "permission": needed or "", "user": user, "signer": by, "origin": origin,
        "read": spec["read"], "public": spec["public"], "signing": spec["signing"],
        "delegable": poa.direct(grant, name, spec, args), "delegated": user != by,
        "signer_agent": spec["signing"] and is_agent(by),
        # GGG: a banned member can only read, and only for themselves; a suspended one acts for nobody.
        "signer_banned": banned if by == user else is_banned(by),
        "signer_suspended": user != by and status_of(by) == "suspended",
        "covered": poa.covered(grant, name, spec, needed, args, at) if grant else False,
        "declared": sorted(declared),
        # A party may be named by principal or as "User:<principal>" (I-ALL-3).
        "parties": sorted({q for p in spec["parties"](args) for q in (p, p.removeprefix("User:"))})
        if spec["parties"] else [],
    }
    if not allowed(context, held, banned):
        raise Denied(*reason(name, spec, context, held))
    return grant.id if grant else ""


def refuse_forbidden(user, name, spec, args, proposal):
    """Refuse the call with Denied when a forbid of the running codex's legislation fires on its facts (§6, §9.4): one
    request on the operation's action, and one per element of each list a forbid ranges over. It follows ``authorize``
    for every origin, a replay among them, where ``proposal`` is the proposal being executed. With no forbid on
    ``name``, or none may be asked of it, nothing is. A refusal names the forbids that fired, the id and citation of
    each."""
    in_force = live["forbids"]
    if in_force is None and not live["unloaded"]:
        return
    from core import legislation  # it imports core.op, which imports this module

    if legislation.is_reserved(name, args):  # a reserved operation, and a proposal or a vote about one: no forbid (§10.4)
        return
    if legislation.proposes_release(name, args):  # the realm votes only on when to install a release (§11.4)
        return
    if name in live["unloaded"]:  # a read too: the realm refuses what a forbid it cannot load would have judged
        raise Denied(f"{name} is forbidden by the legislation, which does not load: revert the codex to use it")
    if in_force is None:
        return
    for action, label, facts in forbids.requests(name, spec, args, proposal, in_force["targeted"], in_force["types"]):
        fired = forbids.firing(in_force["forbids"], action, facts)
        if fired:
            raise Denied(f"{name} is forbidden by the legislation: {label}{refused_by(fired)}")


def refuse_forbidden_action(user, action):
    """``refuse_forbidden`` for the call an ``action`` (``{op, args}``) carries to a vote or a replay: asked where it is
    filed or prepared, before it fixes anything, and asked again when it runs. ``action`` names an operation of the
    realm (api.proposals.check_action)."""
    from core.op import ops  # it imports this module

    refuse_forbidden(user, action["op"], ops()[action["op"]], action.get("args") or {}, "")


def refused_by(fired):
    """``: refused by <id> (<citation>)`` for the forbids that fired (core.forbids.firing), or nothing."""
    by = ", ".join(f.id[:200] + (f" ({f.legislation[:200]})" if f.legislation else "") for f in fired[:8])
    return f": refused by {by}" if by else ""


def reason(name, spec, context, held):
    """Why the call was refused, and the permission that would have allowed it, if one would."""
    if context["signing"] and context["signer_agent"]:
        return f"{name} must be done by a human, not an agent", None
    if not context["read"] and context["signer_banned"]:
        return f"{name}: {context['signer']} is banned, and a banned member can only read", None
    if context["delegated"] and context["signer_banned"]:
        return f"{name}: {context['signer']} is banned, and a banned member reads for nobody", None
    if not context["read"] and context["delegated"] and context["signer_suspended"]:
        return f"{name}: {context['signer']} is suspended, and acts for nobody until reinstated", None
    if not context["read"] and context["user"] != context["signer"] and is_banned(context["user"]):
        return f"{name}: {context['user']} is banned, and a banned member can only read", None
    if context["origin"] in ("extension", "codex") and name not in context["declared"]:
        return f"{name} is not declared by this {context['origin']}", None
    if context["delegated"]:
        return f"{name} cannot be done under this power of attorney: {why_not(spec, context)}", None
    if context["user"] in context["parties"] or context["signer"] in context["parties"]:
        return f"{name}: you are a party to this matter", None
    return f"{name} needs {context['permission']}", context["permission"] or None


def why_not(spec, context):
    """Why a delegate may not do this call: the grant does not reach it, it asks the member each time, it is not the
    kind of act a delegate does, or the member could not do it now."""
    if not context["covered"]:
        return "this grant does not cover it"
    if not context["delegable"]:
        return "it asks the member each time" if spec["tier"] == "confirm" or spec["confirm_if"] else "it is not delegable"
    return "the member may not do it now"
