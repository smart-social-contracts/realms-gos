"""A department that decides 1 of 1 decides through its own seats (GGG I-ORG-10, I-ORG-15). A call it governs runs at
once for a holder of the call's permission through one of its seats, through a seat of a department above it that
decides 1 of 1 as well, the root included (I-ORG-14, I-GOV-13), or through a seat of a department it granted the
authority to use the permission (I-ORG-1). A holder through any other seat files the call as a proposal of the
department, as under a vote. A profile, a direct grant and the controller still decide at once in this release, as
`admin` does until it ends (core.op.decides)."""

import world
from core import legislation, op, pending
from ggg import Department, Position, Proposal, Realm, User, UserProfile
from kit import denied, ok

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
    assert filed_in(post("carla", "Roads", "roads.inspector"), "Infrastructure")  # nobody sits in Roads to vote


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


def test_a_call_for_a_department_where_nobody_sits_is_filed_for_the_first_above_it_that_can_vote():
    depts = launched()
    world.seat("health.staff", "alice", depts["Health"], PERM)
    ok("department_create", "ctl", department="Works")
    ok("department_create", "ctl", department="Bridges", parent="Works")
    assert filed_in(post("alice", "Bridges", "bridges.surveyor"), "Administration")  # nobody sits in either
    assert pending.consequence(Department["Bridges"], "position_create", "alice", PERM).startswith(
        "Files a proposal under Administration;")
    world.seat("works.staff", "carla", Department["Works"])
    assert filed_in(post("alice", "Bridges", "bridges.surveyor"), "Works")
    world.seat("bridges.staff", "bob", Department["Bridges"])
    assert filed_in(post("alice", "Bridges", "bridges.surveyor"), "Bridges")


def test_a_department_that_votes_is_decided_from_above_while_nobody_sits_in_it():
    depts = launched()
    world.policy(depts["Health"], 2, 3)
    world.seat("administration.staff", "mallory", Department["Administration"], PERM)
    assert pending.consequence(depts["Health"], "position_create", "mallory", PERM) == "Runs at once when you approve"
    assert "proposal" not in post("mallory", "Health", "health.surveyor")  # the root decides alone
    world.seat("health.staff", "alice", depts["Health"])
    assert filed_in(post("mallory", "Health", "health.inspector"), "Health")


def test_what_a_chapter_proposes_for_a_department_where_nobody_sits_is_for_the_members_to_vote():
    launched()
    out = op.run(legislation._effect("position_create", {"department": "Health", "position": "health.surveyor"}))
    assert Proposal[out["proposal"]].department.id == "Administration"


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


# ---- a department decides on the filings it has, whatever its policy (no vote exists there)

def building_permit(depts):
    """Alice applies for a building permit, which goes to Infrastructure. Hector sits in Infrastructure and carla in
    Health, both holding license.issue and license.revoke."""
    ok("procedure_define", "ctl", kind="building_permit", initiated_by="the applicant", department="Infrastructure",
       decision_deadline={"count": 3, "unit": "month"}, silence="negative")
    world.person("hector")
    world.seat("infrastructure.permits", "hector", depts["Infrastructure"], "license.issue", "license.revoke")
    world.seat("health.permits", "carla", depts["Health"], "license.issue", "license.revoke")
    return ok("entitlement_apply", "alice", kind="building_permit", subject="Garage on plot 12")["entitlement"]


def test_the_department_an_entitlement_is_with_decides_it():
    depts = launched()
    permit = building_permit(depts)
    assert "is with Infrastructure" in denied("entitlement_decide", "carla", entitlement=permit, approve=True)
    assert "which decides it" in denied("entitlement_decide", "carla", entitlement=permit, approve=True,
                                        department="Health")
    assert ok("entitlement_decide", "hector", entitlement=permit, approve=True)["status"] == "active"
    assert "is with Infrastructure" in denied("entitlement_suspend", "carla", entitlement=permit)
    assert "is with Infrastructure" in denied("entitlement_revoke", "carla", entitlement=permit)
    assert ok("entitlement_suspend", "hector", entitlement=permit)["status"] == "suspended"


def test_a_seat_of_the_root_decides_on_any_departments_filing():
    depts = launched()
    permit = building_permit(depts)
    world.seat("administration.permits", "mallory", Department["Administration"], "license.issue")
    world.policy(Department["Administration"], 2, 3)  # whatever the root's policy: a filing is not put to a vote
    assert ok("entitlement_decide", "mallory", entitlement=permit, approve=False)["status"] == "rejected"


def requests(depts):
    """A petition alice filed with Civil Registry, and one no department has yet; bob sits in Civil Registry and carla
    in Health, both holding request.decide."""
    world.grant(depts["Civil Registry"], "request.decide")
    world.seat("health.requests", "carla", depts["Health"], "request.decide")
    routed = ok("request_file", "alice", kind="petition", subject="Street lighting", body="DOC-1",
                department="Civil Registry")["request"]
    waiting = ok("request_file", "alice", kind="complaint", subject="Noise at night", body="DOC-2")["request"]
    return routed, waiting


def test_the_department_a_request_is_with_decides_it_and_anyone_who_may_sorts_one_not_routed():
    depts = launched()
    routed, waiting = requests(depts)
    assert "is with Civil Registry" in denied("request_decide", "carla", request=routed, decision="granted")
    assert "is with Civil Registry" in denied("request_set_due", "carla", request=routed, due_at="2027-03-01")
    ok("request_decide", "bob", request=routed, decision="granted")
    ok("request_decide", "carla", request=waiting, decision="refused")


def test_a_list_of_requests_holds_the_callers_departments_and_those_not_routed():
    depts = launched()
    routed, waiting = requests(depts)
    assert [r["id"] for r in ok("request_list", "bob")["requests"]] == [routed, waiting]
    assert [r["id"] for r in ok("request_list", "carla")["requests"]] == [waiting]
    assert "Civil Registry" in denied("request_list", "carla", department="Civil Registry")
