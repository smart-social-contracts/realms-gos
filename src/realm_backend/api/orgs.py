from core import auth, chain
from core import it_team
from core.principal import valid as principal_text
from api import members
from core.db import Conflict, Fail, Forbidden, NotFound, deref, each, find, listed, next_id, page, ref, sized, view
from ggg import (Appointment, Authority, Department, Document, GuestUser, Member, Organization, Position, Proposal, Realm,
                 RetiredDepartment, User, UserProfile)
from ggg.identity.organization import KINDS
from core.op import direct, op
from core.pending import held, principal, principals, quoted
from core.ratio import ONE, PERCENT, refuse_renamed
from api.proposals import BASES, PENDING, acting_holders, holders, launched, realm_wide, root

ORG_MOVES = {"active": {"suspended", "dissolved"}, "suspended": {"active", "dissolved"}, "dissolved": set()}
# Where the realm keeps who chose each department's policy, as it does for the voting rules (proposals.chosen_by):
# ``codex`` for a codex, ``governance`` for department_set_policy called by anyone else (the founder in setup, a vote, a
# capital for its new quarter). A policy nobody chose is the default, which a stored 1 of 1 looks the same as.
CHOSEN_BY = "policies_chosen_by"
DEFAULT_POLICY = {"m": 1, "n": 1, "quorum": 0, "veto": []}
SEAT_FIELDS = ("title", "salary", "salary_period")
LEFT_KEPT = 200


def body(position):
    return position.department or position.organization


def seated(position):
    return [a for a in position.appointments if a.status == "active"]


def human_seat(principal, owner, ignore=()):
    return any(a.status == "active" and not a.agent and a.id not in ignore and ref(body(a.position)) == ref(owner)
               for a in each(Appointment, "user", principal))


def supervised(owner, agent, supervisor):
    """I-ORG-3: an agent's supervisor holds a human seat in the same body."""
    if agent and not (supervisor and human_seat(supervisor, owner)):
        raise Fail(f"an agent needs a supervisor holding a non-agent seat in {owner.id}")


def fill(position, user, kind="substantive", agent=False, supervisor=""):
    held = seated(position)
    if position.status != "open":
        raise Conflict(f"{position.id} is {position.status}")
    if any(a.user == user for a in held):
        raise Conflict(f"{user} already holds {position.id}")
    if len(held) >= position.headcount:
        raise Conflict(f"{position.id} has no free seat ({position.headcount} filled)")
    supervised(body(position), agent, supervisor)
    a = Appointment(id=next_id(Appointment, "A"), position=position, user=user, kind=kind, agent=bool(agent),
                    supervisor=supervisor if agent else "", started_at=chain.now())
    return {"appointment": a.id}


def release(appointments):
    gone = {a.id for a in appointments}
    for a in appointments:
        owner = body(a.position)
        orphans = [x.user for pos in owner.positions for x in seated(pos)
                   if x.agent and x.supervisor == a.user and x.id not in gone]
        if a.status != "active":
            raise Conflict(f"{a.id} is not active")
        if orphans and not a.agent and not human_seat(a.user, owner, gone):
            raise Conflict(f"{a.user} supervises {', '.join(orphans)}; end or reassign them first")
    for a in appointments:
        a.status, a.ended_at = "ended", chain.now()


def office_of(principal):
    """What ``principal`` holds in this canister's departments, which a move to another quarter ends (``end_office_of``):
    their seats, the seats of the agents they supervise there, who would have no supervisor (I-ORG-3), and the
    departments they head. An organization's representatives are not in it."""
    seats = [a for a in each(Appointment, "user", principal)
             if a.status == "active" and a.position is not None and a.position.department is not None]
    departments = {a.position.department.id: a.position.department for a in seats}
    mine = {a.id for a in seats}
    agents = [x for d in departments.values() for pos in d.positions for x in seated(pos)
              if x.agent and x.supervisor == principal and x.id not in mine]
    headed, start = [], 1
    while start is not None:  # a realm has a few departments: they are read a page at a time all the same
        rows, start = page(Department, {"from": start, "count": 100}, lambda d: bool(d.head) and d.head == principal)
        headed += rows
    return seats + agents, headed


def end_office_of(principal):
    """End what ``principal`` holds in this canister's departments (``office_of``): they live in another quarter now,
    and act in this one no more, as a guest of it (ggg I-FED-1). Returns the seats ended, each as ``appointment``,
    ``user``, ``position`` and ``department``, and the departments they no longer head."""
    seats, headed = office_of(principal)
    now = chain.now()
    for a in seats:
        a.status, a.ended_at = "ended", now
    for d in headed:
        d.head = ""
    return ([{"appointment": a.id, "user": a.user, "position": a.position.id, "department": a.position.department.id}
             for a in seats], [d.id for d in headed])


def dept(args):
    return find(Department, args["department"])


def parent_of(args):
    return find(Department, args["parent"]) if args.get("parent") else root()


def dept_seat(args):
    pos = find(Position, args["position"])
    if pos.department is None:
        raise Forbidden(f"{pos.id} is an organization seat; its admins manage it")
    return pos


def dept_appointment(args):
    a = find(Appointment, args["appointment"])
    if a.position.department is None:
        raise Forbidden(f"{a.id} is an organization seat; its admins manage it")
    return a


def profile_of(c, args):
    if not args.get("profile"):
        return None
    p = find(UserProfile, args["profile"])
    members.within(c, p.allowed_to or [])
    return p


def retired(name):
    """Whether ``name`` is a deleted department's: recorded when it was deleted (RetiredDepartment), or, for one deleted
    before the realm recorded it, still named by a grant of authority or a document."""
    if RetiredDepartment["id", name] is not None:
        return True
    return (next(each(Authority, "target", f"Department:{name}"), None) is not None
            or next(each(Document, "department", name), None) is not None)


def retire(name, on):
    """Record ``name`` as a deleted department's (``on``), or as one made again."""
    row = RetiredDepartment["id", name]
    if on and row is None:
        RetiredDepartment(id=name, retired_at=chain.now())
    elif not on and row is not None:
        row.delete()


def with_the_roots_power(c):
    """Whether ``c`` acts with the root department's power: a holder of ``all`` in their own name, a decision of the
    root department or of the whole realm that a vote accepted, or a codex's own code (an install, an upgrade, a hook).
    A delegate does not, whatever its grant: taking over a deleted department's filings and grants is more than a
    grant says."""
    if c.origin == "codex":
        return True
    if c.origin == "replay":
        decided = Proposal["id", c.proposal] if c.proposal else None
        return decided is not None and (decided.department is None or bool(decided.department.is_root))
    return not c.delegated and "all" in auth.permissions(c.user)


@op("org.create", governed=parent_of, returns="department")
def department_create(c, args):
    """Create ``department`` (a new name, with no ``:``, which ends the department's name in the key scopes of its
    documents, ``dept:<department>:doc:<id>``) under ``parent`` (default the root), with an optional ``description`` and
    ``kind`` (what the body is, such as plenary). Returns ``department``. The name of a deleted department is retired:
    what was filed with it, its documents and the grants to it name it by that name. Only the root department's power
    (a holder of ``all``, a decision of the root or of the whole realm, or a codex's own code) makes it again, and the
    new department then takes over all that still names the old one: the reply says so (``took_over``)."""
    name = args["department"]
    if not (isinstance(name, str) and name) or ":" in name:
        raise Fail(f"{quoted(str(name)[:80])} cannot be a department's name: a name is a text with no ':'")
    if Department["id", name]:
        raise Conflict(f"department {name} exists")
    took_over = retired(name)
    if took_over and not with_the_roots_power(c):
        raise Conflict(f"{name} is the name of a deleted department: choose another name, as its filings, documents "
                       "and grants stay the old department's; only the root department can make it again")
    d = Department(id=name, description=args.get("description", ""), kind=args.get("kind", ""), parent=parent_of(args))
    if took_over:
        retire(name, False)
    return {"department": d.id, **({"took_over": True} if took_over else {})}


@op("org.set_policy", governed=dept)
def department_edit(c, args):
    """Edit ``department``: ``description``, ``kind``, ``parent`` (never itself or one of its sub-departments; the
    root has none) and ``head`` (someone holding a seat in it, or "" for nobody); a field you leave out stays."""
    d = dept(args)
    parent = find(Department, args["parent"]) if args.get("parent") else None
    up = parent
    while up is not None:
        if up.id == d.id:
            raise Fail(f"{d.id} cannot sit under itself")
        up = up.parent
    if parent and d.is_root:
        raise Fail("the root department has no parent")
    if args.get("head") and args["head"] not in holders(d):
        raise Fail(f"{args['head']} holds no seat in {d.id}")
    d.description, d.kind = args.get("description", d.description), args.get("kind", d.kind)
    d.head = args.get("head", d.head)
    if parent:
        d.parent = parent


@op("org.set_policy", governed=lambda a: dept(a).parent or root())
def department_delete(c, args):
    """Delete ``department``; it must not be the root and must have no sub-departments, only closed positions and no
    proposal still to be voted on or run (it would lose its department). The grants of authority it gave, and those
    given to it, go with it; its name is retired (department_create)."""
    d = dept(args)
    if d.is_root:
        raise Fail("the root department cannot be deleted")
    if d.id == it_team.department_id():
        raise Conflict(f"{d.id} is the IT admin team: designate another with it_team_set first")
    if list(d.children) or any(p.status != "closed" for p in d.positions):
        raise Conflict(f"{d.id} still has sub-departments or open positions")
    # d.proposals holds every proposal the department ever had, more than a call may load: look at the pending ones.
    if any(p.department and p.department.id == d.id for status in PENDING for p in each(Proposal, "status", status)):
        raise Conflict(f"{d.id} still has proposals to vote on or run")
    choose(d, "")  # a department made again under its name starts with nobody's choice
    grants = {a.id: a for a in [*each(Authority, "target", ref(d)), *d.authorities]}  # given to it, and given by it
    for grant in grants.values():
        grant.delete()
    retire(d.id, True)
    d.delete()


def policy_args(args):
    """``(m, n, quorum, veto, threshold_of)`` of a ``department_set_policy`` call, refused if they make no policy."""
    refuse_renamed(args, {"quorum_percent": "quorum"})
    m, n, quorum, veto = int(args["m"]), int(args["n"]), int(args.get("quorum", 0)), args.get("veto", [])
    if not 1 <= m <= n or not 0 <= quorum <= ONE:
        raise Fail(f"a policy needs 1 <= m <= n and a quorum between 0 and {ONE} (100 %)")
    basis = args.get("threshold_of")
    if basis not in (None, *BASES):
        raise Fail(f"threshold_of is one of {', '.join(BASES)}")
    return m, n, quorum, veto, basis


@op("org.set_policy", governed=dept, check=policy_args)
def department_set_policy(c, args):
    """Set how ``department`` approves: ``m`` of ``n`` approvals (1 ≤ m ≤ n), ``quorum`` (the share of its members who
    must vote, 0 to 100000000 hundred-millionths, so 50 % is 50000000; default 0) and ``veto``, principals holding a
    seat in it who can block (default none). ``threshold_of`` ``cast`` makes it decide by a majority of the votes cast
    instead, as a council does: the yes votes must exceed the no votes, with ``quorum`` of ``n`` voting, a tie goes to a
    second vote, and a tie in that one to its head's casting vote; ``m`` is not used then. Absent or ``eligible``, it
    decides ``m`` of ``n``."""
    set_policy(dept(args), args, "codex" if c.origin == "codex" else "governance")


def checked_policy(d, args):
    """The policy of department ``d`` that ``args`` (as department_set_policy takes them) make, or a Fail."""
    m, n, quorum, veto, basis = policy_args(args)
    outsiders = sorted(set(veto) - holders(d))
    if outsiders:
        raise Fail(f"veto holders must hold a seat in {d.id}: {', '.join(outsiders)}")
    return {"m": m, "n": n, "quorum": quorum, "veto": list(veto), **({"threshold_of": basis} if basis else {})}


def set_policy(d, args, by):
    """Give department ``d`` the policy ``args`` make, as chosen ``by`` a codex or governance."""
    d.policy = checked_policy(d, args)
    choose(d, by)


@op("it_team.set", governed=launched)
def it_team_set(c, args):
    """Designate ``department`` as the IT admin team (docs/codices/layered-codex.md §10), or "" for none: its seat holders
    start ``codex_revert_fast`` and are told when a codex method fails, and its own policy (m of n, quorum, veto) decides
    a fast revert. Direct during setup, a realm-wide vote after launch. No codex can make this call or change the
    department. Returns ``department``."""
    team = find(Department, args["department"]).id if args["department"] else ""  # its alias, however it was named
    Realm["1"].it_team = team
    return {"department": team}


def chosen_policies():
    """Who chose each department's policy that somebody chose, by department id (``CHOSEN_BY``)."""
    return dict((Realm["1"].manifest_data or {}).get(CHOSEN_BY) or {})


def policy_chosen_by(department):
    """Who chose ``department``'s policy: ``codex``, ``governance``, or "" for nobody. A policy other than the default
    that a realm kept before it recorded who chose it counts as governance's: a vote set it."""
    by = chosen_policies().get(department.id)
    if by:
        return by
    return "" if {**DEFAULT_POLICY, **(department.policy or {})} == DEFAULT_POLICY else "governance"


def policy_decided(department):
    """Whether somebody chose ``department``'s policy, 1 of 1 included."""
    return bool(policy_chosen_by(department))


def choose(department, by):
    """Record that ``by`` (``codex`` or ``governance``) chose ``department``'s policy, or with "" that nobody did."""
    record = {k: v for k, v in chosen_policies().items() if k != department.id}
    if by:
        record[department.id] = by
    Realm["1"].manifest_data = {**(Realm["1"].manifest_data or {}), CHOSEN_BY: record}


def declared_policies(manifest):
    """The policies ``manifest`` (its parameter choices applied) declares in ``seed.departments`` for departments that
    exist, each checked as department_set_policy checks it: ``{department id: policy}``. A codex whose policy cannot be
    one is refused before it changes anything."""
    entries = (manifest.get("seed") or {}).get("departments") if isinstance(manifest.get("seed"), dict) else None
    found = {}
    for entry in entries if isinstance(entries, list) else ():
        d = Department["id", entry.get("name")] if isinstance(entry, dict) and isinstance(entry.get("name"), str) else None
        if d is not None and isinstance(entry.get("policy"), dict):
            try:
                found[d.id] = checked_policy(d, entry["policy"])
            except (KeyError, TypeError, ValueError, ArithmeticError) as e:  # int() of an infinite number overflows
                raise Fail(f"the codex's policy for {d.id} is no policy: {e}")
    return found


def bring_policies(declared):
    """What the codex that becomes active brings of the policies it ``declared`` for departments that exist
    (``declared_policies``; the seed sets those of the ones it makes). Each is set where nobody chose that department's
    policy, and in setup also where an earlier codex did: what the founder, a vote or a capital chose stands. In setup,
    the root's policy that an earlier codex chose and this one does not declare goes back to the default, nobody's
    choice; another department an earlier codex made keeps the policy it came with,
    still the codex's, so that a later codex may set its own. Returns the notes on the policies the realm keeps instead
    of the one declared."""
    in_setup, top = Realm["1"].status == "setup", root()
    if in_setup and top.id not in declared and policy_chosen_by(top) == "codex":
        top.policy = dict(DEFAULT_POLICY)
        choose(top, "")
    notes = []
    for name, policy in declared.items():
        d, by = Department["id", name], policy_chosen_by(Department["id", name])
        if not by or (in_setup and by == "codex"):
            d.policy = policy
            choose(d, "codex")
        elif d.policy != policy:
            who = {"codex": "an earlier codex brought"}.get(by, "its founder set" if in_setup else "governance set")
            notes.append(f"the codex declares {shown_policy(policy)} for {name}, the realm keeps the "
                         f"{shown_policy(d.policy)} {who}")
    return notes


def shown_policy(policy):
    """A policy as a notice reads it: ``2 of 3``, or a majority of the votes cast, with its quorum."""
    rule = "a majority of the votes cast" if policy.get("threshold_of") == "cast" else f"{policy['m']} of {policy['n']}"
    return rule + (f", quorum {policy['quorum'] / PERCENT:g} %" if policy.get("quorum") else "")


def seat_view(pos):
    held = seated(pos)
    return {**view(pos, "id", "title", "headcount", "salary", "salary_period", "status", "inherit_from_capital"),
            "department": pos.department.id if pos.department else "",
            "organization": pos.organization.id if pos.organization else "",
            "profile": pos.profile.id if pos.profile else "", "filled": len(held),
            "holders": [{**view(a, "id", "user", "kind", "agent", "supervisor", "started_at", "status", "source_quarter"),
                         "position": pos.id} for a in held]}


def chart(d):
    """Department ``d`` as department_get shows it (``department`` its id), with its seats and filled seats, then each
    sub-department the same way."""
    seats = [seat_view(p) for p in d.positions]
    shown = {k: v for k, v in department_view(d).items() if k != "id"}
    return {**shown, "department": d.id, "positions": seats, "seats": sum(s["headcount"] for s in seats),
            "filled": sum(s["filled"] for s in seats), "children": [chart(x) for x in d.children]}


@op("realm.data_view", read=True)
def department_get(c, args):
    """``department`` with its parent, head and policy, whether somebody set that policy (``policy_decided``), and its
    ``positions`` with their holders."""
    d = dept(args)
    return {"department": department_view(d), "positions": [seat_view(p) for p in d.positions]}


def department_view(d):
    """Department ``d`` as department_get and department_list show it, to whoever reads the realm's departments: its
    parent, head, policy, whether somebody set that policy, and its fund, which budget_view shows them too."""
    return {**view(d, "id", "description", "kind", "is_root", "head", "policy"), "parent": d.parent.id if d.parent else "",
            "policy_decided": policy_decided(d), "fund": d.fund.id if d.fund else ""}


@op("realm.data_view", read=True, returns="departments")
def department_list(c, args):
    """Departments, ``count`` rows at a time (default 100, at most 500) from row ``from`` (default 1), each as
    department_get shows it (``department_view``), without its positions. Returns ``departments`` and ``next``, the
    ``from`` of the next page (null at the end)."""
    rows, nxt = page(Department, args)
    realm = Realm["1"]  # held while the page is read: each department's policy_decided reads it
    shown = [department_view(listed(d)) for d in rows]
    del realm
    return {"departments": shown, "next": nxt}


@op("realm.data_view", read=True)
def department_chart(c, args):
    """The org chart below ``department`` (default the root): head, policy, positions and seats filled, then each
    sub-department the same way."""
    return {"chart": chart(dept(args) if args.get("department") else root())}


def seats_of(department):
    """The seats ``department`` has, filled or not."""
    return sum(p.headcount for p in department.positions if p.status != "closed")


def seats_changed(c, department, before):
    """Tell the codex that ``department`` has another number of seats, for it to say how many decide now
    (``on_seats_change``). Not of a change the codex made itself. A generator."""
    from api import codex  # it imports api.extensions, which imports this module

    seats = seats_of(department)
    if seats != before and c.origin != "codex":
        yield from codex.hook("on_seats_change", {"department": department.id, "before": before, "seats": seats,
                                                  "policy": department.policy or {}})


@op("org.manage_members", governed=dept, returns="position")
def position_create(c, args):
    """Open seat ``position`` (a new key) in ``department``: ``headcount`` (default 1), optional ``title``, ``salary``,
    ``salary_period`` and ``profile`` its holders get (one whose permissions you hold). Returns ``position``."""
    d = dept(args)
    before = seats_of(d)
    if Position["id", args["position"]]:
        raise Conflict(f"position {args['position']} exists")
    if int(args.get("headcount", 1)) < 1:
        raise Fail("headcount must be at least 1")
    pos = Position(id=args["position"], department=d, profile=profile_of(c, args),
                   headcount=int(args.get("headcount", 1)), **{k: args[k] for k in SEAT_FIELDS if k in args})
    yield from seats_changed(c, d, before)
    return {"position": pos.id}


@op("org.manage_members", governed=lambda a: dept_seat(a).department)
def position_edit(c, args):
    """Edit department seat ``position``: ``status`` open or frozen, ``headcount`` (not below its holders), ``profile``,
    ``title``, ``salary`` and ``salary_period``; a field you leave out stays. Closing is position_close."""
    pos = dept_seat(args)
    status, count = args.get("status", pos.status), int(args.get("headcount", pos.headcount))
    if pos.status == "closed" or status not in ("open", "frozen"):
        raise Fail(f"{pos.id} can only move between open and frozen; use position_close to close it")
    if count < max(1, len(seated(pos))):
        raise Conflict(f"{pos.id} has {len(seated(pos))} holders; headcount cannot go below that")
    if args.get("profile"):
        pos.profile = profile_of(c, args)
    before = seats_of(pos.department)
    pos.status, pos.headcount = status, count
    for k in SEAT_FIELDS:
        if k in args:
            setattr(pos, k, args[k])
    yield from seats_changed(c, pos.department, before)


@op("org.manage_members", governed=lambda a: dept_seat(a).department)
def position_close(c, args):
    """Close department seat ``position`` for good; it must have no holders."""
    pos = dept_seat(args)
    if pos.status == "closed" or seated(pos):
        raise Conflict(f"{pos.id} is closed already or still has holders")
    before = seats_of(pos.department)
    pos.status = "closed"
    yield from seats_changed(c, pos.department, before)


def seats_to_decide(department):
    """The fewest seat holders who can pass a vote of ``department`` under its own policy (proposals.default_rule): the
    m approvals of its m of n, or, where it counts the votes cast, its quorum of the n seats, and at least one."""
    p = department.policy or {}
    if p.get("threshold_of") == "cast":
        return max(1, -(-int(p.get("quorum", 0)) * int(p.get("n", 1)) // ONE))
    return int(p.get("m", 1))


def appointing(args):
    """The department that decides an appointment to department seat ``position``: its own, unless it decides by a vote
    it has too few seat holders to pass, as a department seeded with an m of n policy and no one in it does. Then the
    department above it decides, and so on up to the root. That department could already appoint there by a proposal of
    its own (check_scope), so no one gains a power: only where the call goes changes, and only until enough seats are
    filled for the department to decide for itself."""
    d = dept_seat(args).department
    while not d.is_root and not direct(d) and len(acting_holders(d)) < seats_to_decide(d):
        d = d.parent or root()
    return d


def seatable(args):
    """Refuse to seat ``user`` unless they are a member here, or the seat goes to an agent, before a vote is filed. One
    who lives in another quarter is a guest here and holds no seat here (ggg I-FED-1), as an agent neither: the status
    their membership has where they live is then the one that decides whether they act. An agent this canister knows
    nothing of may take a seat."""
    user, agent = args["user"], args.get("agent")
    if not agent and not User["id", user]:
        raise NotFound(f"{user} is not a user of this realm")
    if (not agent and Member["id", user] is None) or (agent and Member["id", user] is None and lives_elsewhere(user)):
        raise Conflict(f"{user} is no member here: a seat is held where its holder is a member, and they are a guest "
                       "here")


def lives_elsewhere(principal):
    """Whether this canister knows ``principal`` to live in another quarter: a guest here whose home is another, or, on
    the capital, someone its directory of homes has living in one of its quarters."""
    from api import quarters  # it imports api.members, which this module imports

    guest = GuestUser["id", principal]
    if guest is not None and guest.home_quarter not in ("", chain.self_id()):
        return True
    return quarters.is_capital() and quarters.home_of(principal) not in ("", chain.self_id())


def appoint_as(args, kind):
    """Seat the user, unless the codex refuses them (``check_appointment``). A hook that fails refuses nobody, so that a
    broken codex cannot keep the realm's seats empty. Nor does a codex refuse a seat of the root department: it would
    keep the root from being filled, and no codex exempts the realm from its root. A generator."""
    from api import codex  # it imports api.extensions, which imports this module

    seatable(args)  # again when a vote runs it: they may have left meanwhile
    member = Member["id", args["user"]]
    of_the_root = bool(dept_seat(args).department and dept_seat(args).department.is_root)
    if member is not None and not args.get("agent") and not of_the_root:
        said = yield from codex.hook("check_appointment", {"user": member.id, "position": dept_seat(args).id,
                                                           "status": member.status, "reason": member.status_reason})
        refusal = said["result"].get("refuse") if said and isinstance(said.get("result"), dict) else None
        if refusal:
            raise Conflict(str(refusal)[:500])
    return fill(dept_seat(args), args["user"], kind, args.get("agent", False), args.get("supervisor", ""))


@op("org.appoint", governed=appointing, returns="appointment", check=seatable)
def appoint(c, args):
    """Seat ``user`` (a member here, unless an agent) in department seat ``position``; ``agent`` true (default
    false) needs a ``supervisor`` holding a non-agent seat in the same department. The department decides, or the one
    above it while it has too few seat holders to pass its own vote (see appointing). Returns ``appointment``."""
    return (yield from appoint_as(args, "substantive"))


@op("org.appoint", governed=appointing, returns="appointment", check=seatable)
def appoint_acting(c, args):
    """Like appoint, but as an acting holder: ``user`` in ``position``, with ``agent`` and ``supervisor`` as there.
    Returns ``appointment``."""
    return (yield from appoint_as(args, "acting"))


@op("org.appoint", governed=lambda a: dept_appointment(a).position.department)
def appointment_end(c, args):
    """End ``appointment``, an active department seat; whoever supervises agents there must keep another non-agent
    seat in that department, or end or reassign those agents first."""
    release([dept_appointment(args)])


@op("org.expel", governed=dept, parties=lambda a: {a["user"]})
def department_expel(c, args):
    """End every seat ``user`` holds in ``department``, and remove them as its head if they are."""
    d = dept(args)
    seats = [a for pos in d.positions for a in seated(pos) if a.user == args["user"]]
    if not seats:
        raise Fail(f"{args['user']} holds no seat in {d.id}")
    release(seats)
    if d.head == args["user"]:
        d.head = ""


@op("org.grant_authority", governed=dept, returns="authority")
def authority_grant(c, args):
    """Let ``target`` ("Department:<id>" or "Quarter:<id>", not ``department`` itself) use ``operations``,
    permissions that ``department`` holds itself or through its positions' profiles. Returns ``authority``."""
    d, target, ops = dept(args), deref(args["target"]), args["operations"]
    if type(target).__name__ not in ("Department", "Quarter") or ref(target) == ref(d):
        raise Fail("authority goes to another department or a quarter")
    lacking = sorted(set(ops) - members.powers(d))
    if not ops or lacking:
        raise Forbidden(f"{d.id} cannot pass on what it does not hold: {', '.join(lacking) or 'nothing named'}")
    a = Authority(id=next_id(Authority, "AUTH"), grantor=d, target=ref(target), operations=ops)
    return {"authority": a.id}


@op("org.revoke_authority", governed=lambda a: find(Authority, a["authority"]).grantor)
def authority_revoke(c, args):
    """Withdraw ``authority``, a department's grant of its permissions to another department or a quarter."""
    find(Authority, args["authority"]).delete()


def administered(user, args):
    """The active organization named in ``args``, which ``user`` administers."""
    org = find(Organization, args["organization"])
    if not auth.acting_admin(org, user):
        raise Forbidden(f"only {org.id}'s admins can do this, and not while suspended")
    if org.status != "active":
        raise Conflict(f"{org.id} is {org.status}")
    return org


def admin_of(c, args):
    return administered(c.user, args)


def kind_of(args, default):
    """The ``kind`` an organization call names, or ``default`` when it names none."""
    kind = args.get("kind", default)
    if kind not in KINDS:
        raise Fail(f"kind is one of {', '.join(KINDS)}")
    return kind


@op("organization.add", returns="organization")
def organization_register(c, args):
    """Register ``organization`` (a new name) with an optional ``description`` and ``kind`` (company, party, union,
    association, or other, the default); you become its only admin. Returns ``organization``. The name is the
    organization's own: never a principal, nor text with a ``:``, which a reference to a user or another kind reads as."""
    name = args["organization"]
    if not isinstance(name, str) or ":" in name or principal_text(name):
        raise Fail(f"{quoted(str(name)[:80])} cannot be an organization's name: it is a principal or holds a ':', "
                   "as a reference to a person or to another kind of record does")
    if Organization["id", args["organization"]]:
        raise Conflict(f"organization {args['organization']} exists")
    Organization(id=args["organization"], description=args.get("description", ""), admins=[c.user],
                 kind=kind_of(args, "other"))
    return {"organization": args["organization"]}


def changing_admins(user, args, grant):
    """The admins of the organisation before and after: whoever is listed acts for it."""
    org = administered(user, args)
    return [{"label": "Admins now", "value": ", ".join(held(a) for a in auth.admins_of(org))},
            {"label": "Admins after", "value": principals(args.get("admins", auth.admins_of(org)), "admins")},
            {"label": "What changes",
             "value": f"Whoever is listed after this can edit {quoted(org.id)} and seat people to act for it; "
                      "those left out lose that power"}]


def admin_list(admins):
    """``admins`` as an organization keeps them: a list of at least one principal, each listed once."""
    if not admins:
        raise Conflict("an organization keeps at least one admin")
    if not isinstance(admins, list):
        raise Fail("admins is a list of principals")
    for a in admins:
        if not isinstance(a, str) or not chain.is_principal(a) or a == chain.ANONYMOUS:
            raise Fail(f"admins lists principals: {quoted(str(a)[:80])} is not one")
    if len(set(admins)) != len(admins):
        raise Fail("admins lists each principal once")
    return admins


def refuse_who_left(org, users):
    """Refuse to list or seat any of ``users`` who left ``org`` until they say themselves that they are back."""
    for user in users:
        row = User["id", user]
        if row and str(org._id) in row.organizations_left:
            raise Conflict(f"{user} left {org.id}: only they come back, by organization_leave with back true")


@op("self.join", returns="organization")
def organization_leave(c, args):
    """Leave ``organization``: you are no longer one of its admins, the last one included, and your seats in it end, with
    those of the agents you supervise there. Its admins cannot list or seat you again until you call this with ``back``
    true. The realm keeps the last LEFT_KEPT organizations you left. Returns ``organization``."""
    org, me = find(Organization, args["organization"]), User["id", c.user]
    if args.get("back"):
        if me:
            me.organizations_left = [o for o in me.organizations_left if o != str(org._id)]
        return {"organization": org.id}
    admins, active = auth.admins_of(org), [a for pos in org.positions for a in seated(pos)]
    if c.user not in admins and all(a.user != c.user for a in active):
        raise Forbidden(f"you are no admin or representative of {org.id}")
    for a in active:
        if c.user in (a.user, a.supervisor):
            a.status, a.ended_at = "ended", chain.now()
    org.admins = [a for a in admins if a != c.user]
    if me:
        left = str(org._id)
        me.organizations_left = ([o for o in me.organizations_left if o != left] + [left])[-LEFT_KEPT:]
    return {"organization": org.id}


@op("organization.edit", returns="organization", summary=changing_admins, title="Change an organisation's admins")
def organization_edit(c, args):
    """As an admin of active ``organization``, change its ``description``, its ``kind`` or replace its ``admins`` (at
    least one); a field you leave out stays."""
    org = admin_of(c, args)
    admins = admin_list(args["admins"]) if "admins" in args else org.admins
    refuse_who_left(org, [a for a in admins if a not in auth.admins_of(org)])
    org.kind = kind_of(args, org.kind)
    org.description, org.admins = args.get("description", org.description), admins
    return {"organization": org.id}


def seat_of(org, name):
    """``org``'s seat ``name`` and its id, which a new one starts with the organization's: it takes no id that a
    department's seat may need."""
    pos = Position["id", name]
    if (pos is None or ref(pos.organization) != ref(org)) and not str(name).startswith(f"{org.id}:"):
        name = f"{org.id}:{name}"
        pos = Position["id", name]
    if pos is not None and ref(pos.organization) != ref(org):
        raise Fail(f"{name} is not a seat of {org.id}")
    return pos, name


def seating(user, args, grant):
    """Who will act for the organisation, and in which seat."""
    org = administered(user, args)
    pos, _ = seat_of(org, args["position"])
    seat = quoted(pos.title or pos.id) if pos else f"a new seat {quoted(args.get('title') or args['position'])}"
    person = principal(args["user"])
    agent = f", as an agent supervised by {principal(args.get('supervisor'))}" if args.get("agent") else ""
    return [{"label": "Person seated", "value": person}, {"label": "Seat to fill", "value": seat},
            {"label": "What changes", "value": f"{person} will act for {quoted(org.id)} in {seat}{agent}"}]


@op("organization.edit", returns="appointment", summary=seating, title="Seat someone to act for an organisation")
def representative_add(c, args):
    """As an admin of ``organization``, seat ``user`` in its seat ``position``, created if new with ``title``,
    ``profile`` and ``headcount`` (default 1), under the id ``<organization>:<position>``; ``agent`` true needs a
    ``supervisor`` holding a non-agent seat there. Returns ``appointment``."""
    org = admin_of(c, args)
    pos, seat = seat_of(org, args["position"])
    refuse_who_left(org, [args["user"]])
    if pos is None:
        supervised(org, args.get("agent"), args.get("supervisor", ""))
        pos = Position(id=seat, organization=org, profile=profile_of(c, args),
                       title=args.get("title", ""), headcount=max(1, int(args.get("headcount", 1))))
    return fill(pos, args["user"], "substantive", args.get("agent", False), args.get("supervisor", ""))


@op("organization.edit", returns="appointment")
def representative_remove(c, args):
    """As an admin of ``organization``, end ``appointment``, one of its active seats; whoever supervises agents there
    must keep another non-agent seat in it, or end or reassign those agents first."""
    org, a = admin_of(c, args), find(Appointment, args["appointment"])
    if ref(a.position.organization) != ref(org):
        raise Fail(f"{a.id} is not a seat of {org.id}")
    release([a])
    return {"appointment": a.id}


@op("organization.delete", governed=realm_wide)
def organization_set_status(c, args):
    """Set ``organization``'s ``status``: active, suspended, or dissolved, which is final and ends all its seats.
    Returns ``status``."""
    org = find(Organization, args["organization"])
    change_status(org, args["status"])
    return {"status": org.status}


def change_status(org, status):
    """Organization ``org``'s status moved to ``status`` as ORG_MOVES allows, whoever moves it (organization_set_status,
    a penalty): dissolved is final and ends all its seats. Conflict otherwise."""
    if status not in ORG_MOVES[org.status]:
        raise Conflict(f"a {org.status} organization cannot become {status}")
    if status == "dissolved":
        release([a for pos in org.positions for a in seated(pos)])
    org.status = status


def organization_view(org):
    return {**view(org, "id", "description", "status", "kind"), "admins": auth.admins_of(org)}


@op("realm.data_view", read=True)
def organization_get(c, args):
    """``organization`` with its status and admins, and its ``positions`` with their holders."""
    org = find(Organization, args["organization"])
    return {"organization": organization_view(org), "positions": [seat_view(p) for p in org.positions]}


@op("realm.data_view", read=True, returns="organizations")
def organization_list(c, args):
    """Organizations, ``count`` rows at a time (default 100, at most 500) from row ``from``, optionally only those with
    ``status`` or ``kind``. Returns ``organizations`` and ``next``; a filtered page can be short or empty, so follow
    ``next``. A page also ends by size (core.db.sized)."""
    wanted = {f: args[f] for f in ("status", "kind") if args.get(f)}
    rows, nxt = page(Organization, args, lambda o: all(getattr(o, f) == v for f, v in wanted.items()))
    orgs, nxt = sized(rows, organization_view, nxt)
    return {"organizations": orgs, "next": nxt}
