from core import chain, email_senders, forbids, it_team, poa
from core.db import Fail, Forbidden, each

CONTEXT = {"op": "String", "permission": "String", "user": "String", "signer": "String", "origin": "String",
           "read": "Bool", "public": "Bool", "signing": "Bool", "delegable": "Bool", "delegated": "Bool",
           "signer_agent": "Bool", "signer_banned": "Bool", "signer_suspended": "Bool", "covered": "Bool",
           "declared": "Set<String>", "parties": "Set<String>"}
SCHEMA = """namespace Realm {
  entity User = { permissions: Set<String>, banned: Bool };
  entity Realm;
  action call appliesTo { principal: [User], resource: [Realm], context: { %s } };
}""" % ", ".join(f"{k}: {v}" for k, v in CONTEXT.items())

# Every operation's Cedar action is ``in`` ``call`` (§9.4), so the permits and guardrails cover it too. ``all`` covers
# every permission but the Email senders' (core.email_senders.PERMISSION).
POLICIES = """
permit (principal, action in Realm::Action::"call", resource) when { context.public };
permit (principal, action in Realm::Action::"call", resource)
  when { (principal.permissions.contains("all") && context.permission != "email.deliver")
         || principal.permissions.contains(context.permission) };
permit (principal, action in Realm::Action::"call", resource)
  when { context.origin == "codex" && context.declared.contains(context.op) };
"""

# The realm's non-negotiable rules. A forbid beats every permit; nothing at runtime can change them. The last: the Email
# senders' permission serves an Email sender calling for itself, never a holder of ``all``, a delegate, a codex, an
# extension, the shell or a task (core.email_senders).
GUARDRAILS = """
forbid (principal, action, resource) when { context.signing && context.signer_agent };
forbid (principal, action, resource) when { context.delegated && context.signing };
forbid (principal, action, resource) when { context.delegated && !context.delegable };
forbid (principal, action, resource) when { context.delegated && !context.covered };
forbid (principal, action, resource)
  when { context.parties.contains(context.user) || context.parties.contains(context.signer) };
forbid (principal, action, resource) when { (principal.banned || context.signer_banned) && !context.read };
forbid (principal, action, resource) when { context.delegated && context.signer_suspended && !context.read };
forbid (principal, action, resource) when { context.delegated && context.signer_banned };
forbid (principal, action, resource)
  when { (context.origin == "extension" || context.origin == "codex") && !context.declared.contains(context.op) };
forbid (principal, action, resource)
  when { context.permission == "email.deliver"
         && (principal.permissions.contains("all") || context.origin != "user" || context.delegated) };
"""


class Denied(Forbidden):
    """Refused by the permission check. ``permission`` is the one the caller needs, when holding it would do."""

    def __init__(self, message, permission=None):
        super().__init__(message)
        self.permission = permission


class SignIn(Denied):
    kind = "unauthenticated"


# The generated forbids of a layered codex are asked on their own, apart from the permission decision: the request
# carries only the operation and its facts, under this origin, which this permit lets through so that only a forbid
# can refuse it. That is how an accepted proposal's replay meets the legislation's forbids, with no permit or guardrail
# to deny it (the vote was the permission). Never the permission decision itself, which is the action ``call``.
FORBIDS_ONLY = ('permit (principal, action in Realm::Action::"call", resource) when { context.origin == "forbids" }\n'
                '  unless { action == Realm::Action::"call" };\n')
BLANK = {k: "" if t == "String" else False if t == "Bool" else [] for k, t in CONTEXT.items()}
BASE = GUARDRAILS + POLICIES
# What the Cedar engine holds: the realm's own policies, and with a layered codex the generated forbids and the schema
# they validate against (``forbids``: core.legislation's ``generated``).
live = {"schema": SCHEMA, "policies": BASE, "forbids": None, "unloaded": frozenset()}


def _canister_load(schema, policies):
    from ic_basilisk_toolkit import cedar

    try:
        cedar.load(schema, policies)
    except cedar.CedarError as e:
        raise Fail(f"the Cedar policies do not validate: {e}")


def _canister_decide(principal, action, resource, entities, context):
    from ic_basilisk_toolkit import cedar

    if not _canister_decide.loaded:
        load(live["schema"], live["policies"])
        _canister_decide.loaded = True
    return cedar.is_authorized(principal, action, resource, entities, context)


_canister_decide.loaded = False
load = _canister_load  # the engine and its parse, which tests replace along with ``decide``
decide = _canister_decide


def use_forbids(generated=None, unloaded=()):
    """Put the forbids generated for the codex now running (core.legislation's ``generated``), or none, in force.
    The engine parses them once, here, and every decision after this evaluates them without parsing again (§9.4); the
    same forbids again, as when a codex is loaded anew, are not parsed again. Fail when they do not validate: nothing
    changes. ``unloaded`` names the operations whose forbids are unknown because the codex did not load: they are
    refused (``refuse_forbidden``)."""
    if generated is None:
        if live["forbids"] is not None:
            live.update(schema=SCHEMA, policies=BASE, forbids=None)
            _canister_decide.loaded = False  # the realm's own policies are parsed again at the next decision
        live["unloaded"] = frozenset(unloaded)
        return
    policies = BASE + FORBIDS_ONLY + generated["policies"]
    if not (_canister_decide.loaded and live["policies"] == policies and live["schema"] == generated["schema"]):
        load(generated["schema"], policies)
    live.update(schema=generated["schema"], policies=policies, forbids=generated, unloaded=frozenset())
    _canister_decide.loaded = True


def check_forbids(generated):
    """Install step 5: whether the engine accepts the forbids generated for a codex, parsed and validated strictly
    against their schema. The policies in force stay in force."""
    load(generated["schema"], BASE + FORBIDS_ONLY + generated["policies"])
    if _canister_decide.loaded:  # the engine holds the codex just checked: put the running policies back
        load(live["schema"], live["policies"])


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
    entities = [{"uid": {"type": "Realm::User", "id": user},
                 "attrs": {"permissions": sorted(held), "banned": banned}, "parents": []},
                {"uid": {"type": "Realm::Realm", "id": "1"}, "attrs": {}, "parents": []}]
    if not decide(f'Realm::User::"{user}"', 'Realm::Action::"call"', 'Realm::Realm::"1"', entities, context):
        raise Denied(*reason(name, spec, context, held))
    return grant.id if grant else ""


def refuse_forbidden(user, name, spec, args, proposal):
    """Refuse the call with Denied when a forbid of the running codex's legislation fires on its facts (§6, §9.4): one
    request on the operation's action, and one per element of each list a forbid ranges over. It follows ``authorize``
    for every origin, a replay among them, where ``proposal`` is the proposal being executed. With no forbid on
    ``name``, or none may be asked of it, nothing is. A refusal names the forbids that fired, the id and citation of
    each, found only then."""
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
    entities = [{"uid": {"type": "Realm::User", "id": user}, "attrs": {"permissions": [], "banned": False}, "parents": []},
                {"uid": {"type": "Realm::Realm", "id": "1"}, "attrs": {}, "parents": []}]
    for action, label, facts in forbids.requests(name, spec, args, proposal, in_force["targeted"], in_force["types"]):
        context = {**BLANK, "op": name, "origin": "forbids", "facts": facts}
        if not decide(f'Realm::User::"{user}"', f'Realm::Action::"{action}"', 'Realm::Realm::"1"', entities, context):
            raise Denied(f"{name} is forbidden by the legislation: {label}{refused_by(legislation.firing(action, facts))}")


def refuse_forbidden_action(user, action):
    """``refuse_forbidden`` for the call an ``action`` (``{op, args}``) carries to a vote or a replay: asked where it is
    filed or prepared, before it fixes anything, and asked again when it runs. ``action`` names an operation of the
    realm (api.proposals.check_action)."""
    from core.op import ops  # it imports this module

    refuse_forbidden(user, action["op"], ops()[action["op"]], action.get("args") or {}, "")


def refused_by(firing):
    """``: refused by <id> (<citation>)`` for the forbids that fired (core.legislation.firing), or nothing."""
    by = ", ".join(f["id"] + (f" ({f['legislation']})" if f["legislation"] else "") for f in firing)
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
