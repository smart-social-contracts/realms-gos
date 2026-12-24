"""A department that decides 1 of 1 decides through its own seats (GGG I-ORG-10, I-ORG-15). A call it governs runs at
once for a holder of the call's permission through one of its seats, through a seat of a department above it that
decides 1 of 1 as well, the root included (I-ORG-14, I-GOV-13), or through a seat of a department it granted the
authority to use the permission (I-ORG-1). A holder through any other seat files the call as a proposal of the
department, as under a vote. A profile, a direct grant and the controller still decide at once in this release, as
`admin` does until it ends (core.op.decides)."""

import world
from core import pending
from ggg import Department, Position, Proposal, Realm, User, UserProfile
from kit import ok

PERM = "org.manage_members"  # position_create's permission: the department it names governs the call


def launched():
    depts = world.build()
    Realm["1"].status = "alpha"  # launched: in setup the root decides for whoever holds the permission
    return depts


def post(who, department, name):
    """``who`` creates the position ``name`` in ``department``; returns the reply."""
    return ok("position_create", who, department=department, position=name, title=name.title())


def filed_in(out, department):
    return out.get("requires_vote") and Proposal[out["proposal"]].department.id == department


def test_a_seat_of_the_department_decides_for_it():
    depts = launched()
    world.seat("infrastructure.staff", "carla", depts["Infrastructure"], PERM)
    assert "proposal" not in post("carla", "Infrastructure", "infrastructure.surveyor")
    assert Position["infrastructure.surveyor"]


def test_a_seat_of_another_department_files_a_proposal_of_the_department():
    depts = launched()
    world.seat("health.staff", "alice", depts["Health"], PERM)
    assert filed_in(post("alice", "Infrastructure", "infrastructure.surveyor"), "Infrastructure")
    assert Position["infrastructure.surveyor"] is None


def test_a_seat_of_the_root_decides_while_the_root_decides_1_of_1_and_files_once_the_root_votes():
    launched()
    world.seat("administration.staff", "mallory", Department["Administration"], PERM)
    assert "proposal" not in post("mallory", "Infrastructure", "infrastructure.surveyor")
    world.policy(Department["Administration"], 2, 3)
    assert filed_in(post("mallory", "Infrastructure", "infrastructure.inspector"), "Infrastructure")


def test_a_seat_of_the_department_above_decides_for_the_one_below_while_it_decides_1_of_1():
    depts = launched()
    Department(id="Roads", parent=depts["Infrastructure"])
    world.seat("infrastructure.staff", "carla", depts["Infrastructure"], PERM)
    assert "proposal" not in post("carla", "Roads", "roads.surveyor")
    world.policy(depts["Infrastructure"], 2, 3)
    assert filed_in(post("carla", "Roads", "roads.inspector"), "Roads")


def test_a_seat_of_a_department_granted_the_authority_decides():
    depts = launched()
    world.grant(depts["Infrastructure"], PERM)
    world.seat("health.staff", "alice", depts["Health"], PERM)
    assert filed_in(post("alice", "Infrastructure", "infrastructure.surveyor"), "Infrastructure")
    ok("authority_grant", "ctl", department="Infrastructure", target="Department:Health", operations=[PERM])
    assert "proposal" not in post("alice", "Infrastructure", "infrastructure.inspector")


def test_a_profile_decides_at_once_in_this_release():
    launched()
    UserProfile(id="planner", allowed_to=[PERM])
    User["mallory"].profiles = [UserProfile["member"], UserProfile["planner"]]
    assert "proposal" not in post("mallory", "Infrastructure", "infrastructure.surveyor")


def test_a_department_that_votes_files_every_holders_call():
    depts = launched()
    world.seat("infrastructure.staff", "carla", depts["Infrastructure"], PERM)
    world.policy(depts["Infrastructure"], 2, 3)
    assert filed_in(post("carla", "Infrastructure", "infrastructure.surveyor"), "Infrastructure")


def test_the_root_in_setup_decides_for_whoever_holds_the_permission():
    depts = world.build()
    assert Realm["1"].status == "setup"
    world.seat("health.staff", "alice", depts["Health"], "realm.configure")
    assert "proposal" not in ok("zone_define", "alice", zone="riverside", name="Riverside", kind="district")


def test_what_a_member_is_told_approving_a_call_is_what_it_does_for_them():
    depts = launched()
    world.seat("infrastructure.staff", "carla", depts["Infrastructure"], PERM)
    world.seat("health.staff", "alice", depts["Health"], PERM)
    infrastructure = depts["Infrastructure"]
    assert pending.consequence(infrastructure, "position_create", "carla", PERM) == "Runs at once when you approve"
    assert pending.consequence(infrastructure, "position_create", "alice", PERM) == \
        "Files a proposal under Infrastructure; the realm votes"
