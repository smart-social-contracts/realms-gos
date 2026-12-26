"""The running example of docs/ggg/spec.md, as test data.

Agora: departments Civil Registry, Infrastructure, Finance, Health and Justice under the root
(Administration); members Alice, Bob, Dana, Carla, Dr. Ana, Judge Elena and Mallory; external
organizations Clinic B and BuildCo; agents `claude-conn` (Alice's AI connection, no seat) and
`records-bot` (Clinic B's records agent, supervised by Dr. Ana).
"""

import fake_chain
from api import setup
from core.ratio import PERCENT
from kit import ok
from ggg import (Appointment, Department, Fund, Member, Organization, Permission, Position, Token, User,
                 UserProfile)

PEOPLE = ("alice", "bob", "dana", "carla", "dr-ana", "elena", "mallory")
DEPARTMENTS = ("Civil Registry", "Infrastructure", "Finance", "Health", "Justice")


def person(principal, *profiles):
    user = User[principal] or User(id=principal, nickname=principal.title())
    user.profiles = [UserProfile[p] for p in ("member",) + profiles]
    Member[principal] or Member(id=principal, joined_at=fake_chain.now())
    return user


def profile(name, *perms):
    return UserProfile[name] or UserProfile(id=name, allowed_to=list(perms))


def seat(key, holder, owner, *perms, agent=False, supervisor="", title=""):
    """Give ``holder`` an active appointment to the position ``key`` of ``owner`` (department or organization).
    Seating them again returns the appointment they hold: one seat, not two. An ended one is not a seat they hold, and a
    test handed it would assert against a seat nobody holds, so that is refused."""
    appointment = Appointment[f"{key}:{holder}"]
    if appointment is not None:
        assert appointment.status == "active", f"{appointment.id} has ended: seat() cannot hand it back as a seat"
        return appointment
    pos = Position[key]
    if pos is None:
        pos = Position(id=key, title=title or key.split(".")[-1], profile=profile(key, *perms))
        if isinstance(owner, Department):
            pos.department = owner
        else:
            pos.organization = owner
    pos.headcount = max(pos.headcount, len([a for a in pos.appointments if a.status == "active"]) + 1)
    return Appointment(id=f"{key}:{holder}", position=pos, user=holder, agent=agent, supervisor=supervisor,
                       started_at=fake_chain.now())


def grant(department, *perms):
    for key in perms:
        p = Permission[key] or Permission(id=key)
        p.departments = list(p.departments) + [department]


def build():
    """Agora. A test may build it twice, through an autouse fixture and a helper of its own: the second build finds
    every row the first made, so the world still holds one of each (realms-gos#770)."""
    setup.start()
    root = Department["Administration"]
    depts = {name: Department[name] or Department(id=name, parent=root) for name in DEPARTMENTS}
    for p in PEOPLE:
        person(p)
    depts["Civil Registry"].head = "dana"
    seat("civil-registry.head", "dana", depts["Civil Registry"], "user.add", "user.edit", "user.update_status",
         "user.view", "identity.review", "invite.manage")
    seat("civil-registry.clerk", "bob", depts["Civil Registry"], "user.view", "invite.manage")
    seat("infrastructure.planning_officer", "carla", depts["Infrastructure"], "bid.evaluate", "tender.manage")
    seat("justice.judge", "elena", depts["Justice"], "dispute.accept", "dispute.reject", "evidence.evaluate",
         "resolution.draft", "resolution.issue", "resolution.finalize", "appeal.allow")
    clinic = Organization["clinic-b"] or Organization(id="clinic-b", description="Clinic B, health provider",
                                                      admins=["dr-ana"])
    Organization["buildco"] or Organization(id="buildco", description="BuildCo, contractor", admins=["bob"])
    seat("clinic-b.physician", "dr-ana", clinic, "credential.sign")
    seat("clinic-b.records_agent", "records-bot", clinic, agent=True, supervisor="dr-ana")
    Fund["ROADS"] or Fund(id="ROADS", name="Roads", kind="special_revenue", department=depts["Infrastructure"])
    Token["REALM"] or Token(id="REALM", ledger="realm-ledger", indexer="realm-indexer", decimals=8, fee=10)
    return depts


QUORUM = 20 * PERCENT  # the realm-wide quorum the shipped codices declare


def launch(founder="frank", empty_root=True):
    """Give the realm a realm-wide quorum, as a codex installed in setup does, take the root department's policy as
    it stands as decided, and launch it as ``founder``: a realm with no quorum or whose root policy nobody decided
    does not launch (api.setup.setup_launch). Returns setup_launch's reply.
    In this world nobody holds a seat in the root or every permission, so a root that decides by one officer is one
    nobody but the controller ``ctl`` acts for, and launches only when the call says so (``empty_root``)."""
    from api import orgs

    ok("governance_update", founder, voting_quorum=QUORUM)
    if not orgs.policy_decided(Department["Administration"]):
        orgs.choose(Department["Administration"], "governance")  # what department_set_policy records of its call
    return ok("setup_launch", founder, **({"empty_root": True} if empty_root else {}))


def policy(department, m, n, quorum=0, veto=()):
    department.policy = {"m": m, "n": n, "quorum": quorum, "veto": list(veto)}
