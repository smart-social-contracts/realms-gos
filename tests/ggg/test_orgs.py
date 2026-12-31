import json
import pytest

from core import auth
from core.ratio import PERCENT
import fake_chain
import world
from ggg import (Appointment, Authority, Department, Document, License, Organization, Position, Proposal, Realm,
                 User)
from kit import call, denied, later, ok

DAY = 86400


def pass_proposal(p, *voters):
    """The deciding vote settles a department's proposal and runs its action; a timed realm-wide one waits for its
    deadline, and then ``proposal_finalize`` closes it and runs it."""
    for v in voters:
        ok("proposal_vote", v, proposal=p, choice="yes")
    if Proposal[p].status == "voting":
        later(8 * DAY)
        ok("proposal_finalize", "ctl", proposal=p)
    assert Proposal[p].status == "executed", Proposal[p].result


def org_admin(principal):
    world.profile("org-admin", "organization.add", "organization.edit")
    world.person(principal, "org-admin")


def test_story_agora_departments_and_clinics():
    depts = world.build()
    world.policy(Department["Administration"], 2, 3)
    Realm["1"].status = "alpha"  # launched: the root decides by its policy, which in setup it does not
    p = ok("department_create", "ctl", department="Roads", description="Roads and bridges")["proposal"]
    assert Department["Roads"] is None
    pass_proposal(p, "alice", "bob")
    world.policy(Department["Administration"], 1, 1)
    ok("department_edit", "ctl", department="Roads", parent="Infrastructure")
    assert Department["Roads"].parent.id == "Infrastructure"
    ok("position_create", "ctl", department="Infrastructure", position="infrastructure.inspector", title="Inspector",
       headcount=2, salary=2400)
    ok("appoint", "ctl", position="infrastructure.inspector", user="alice")
    ok("department_set_policy", "ctl", department="Infrastructure", m=2, n=3, quorum=50 * PERCENT)
    p = ok("appoint", "ctl", position="infrastructure.inspector", user="bob")["proposal"]
    pass_proposal(p, "carla", "alice")
    assert len([a for a in Position["infrastructure.inspector"].appointments if a.status == "active"]) == 2
    ok("position_edit", "ctl", position="civil-registry.head", headcount=2)
    ok("appoint_acting", "ctl", position="civil-registry.head", user="bob")
    ok("department_edit", "ctl", department="Civil Registry", head="dana")
    chart = ok("department_chart", "alice", department="Civil Registry")["chart"]
    assert (len(chart["positions"]), chart["seats"], chart["filled"]) == (2, 3, 3)
    assert ok("department_chart", "alice")["chart"]["children"]
    assert ok("department_get", "alice", department="Infrastructure")["department"]["policy"]["m"] == 2
    assert len(ok("department_list", "alice")["departments"]) == 7
    world.grant(depts["Finance"], "transfer.create")
    a = ok("authority_grant", "ctl", department="Finance", target="Department:Infrastructure",
           operations=["transfer.create"])["authority"]
    ok("authority_revoke", "ctl", authority=a)
    assert Authority.count() == 0
    org_admin("dr-ana")
    ok("organization_register", "dr-ana", organization="clinic-n", description="Clinic North")
    ok("representative_add", "dr-ana", organization="clinic-n", position="clinic-n.physician", user="dr-ana")
    rep = ok("representative_add", "dr-ana", organization="clinic-n", position="clinic-n.records_agent",
             user="records-bot-n", agent=True, supervisor="dr-ana")["appointment"]
    ok("organization_edit", "dr-ana", organization="clinic-n", admins=["dr-ana", "alice"])
    org_admin("alice")
    ok("representative_remove", "alice", organization="clinic-n", appointment=rep)
    ok("organization_set_status", "ctl", organization="buildco", status="suspended")
    assert ok("organization_list", "alice", status="suspended")["organizations"][0]["id"] == "buildco"
    assert ok("organization_get", "alice", organization="clinic-b")["positions"][1]["holders"][0]["agent"]


def test_I_ORG_1_department_permissions_only_through_an_active_seat():
    world.build()
    assert "bid.evaluate" in auth.permissions("carla")
    ok("appointment_end", "ctl", appointment="infrastructure.planning_officer:carla")
    assert "bid.evaluate" not in auth.permissions("carla")
    assert "not active" in denied("appointment_end", "ctl", appointment="infrastructure.planning_officer:carla")


def test_I_ORG_2_headcount():
    world.build()
    assert "no free seat" in denied("appoint", "ctl", position="civil-registry.clerk", user="alice")
    assert "below" in denied("position_edit", "ctl", position="civil-registry.clerk", headcount=0)
    ok("position_edit", "ctl", position="civil-registry.clerk", headcount=2)
    ok("appoint", "ctl", position="civil-registry.clerk", user="alice")
    assert "already holds" in denied("appoint_acting", "ctl", position="civil-registry.clerk", user="alice")


def test_an_organizations_seats_take_no_id_a_department_needs():
    world.build()
    org_admin("dr-ana")
    seat = dict(organization="clinic-b", headcount=2)
    for name in ("finance.auditor", "civil-registry.clerk"):  # one a department may want, and one it has
        a = ok("representative_add", "dr-ana", position=name, user="alice", **seat)["appointment"]
        b = ok("representative_add", "dr-ana", position=f"clinic-b:{name}", user="bob", **seat)["appointment"]
        assert Appointment[a].position.id == Appointment[b].position.id == f"clinic-b:{name}"
    ok("position_create", "ctl", department="Finance", position="finance.auditor")
    assert Position["finance.auditor"].department.id == "Finance"
    a = ok("representative_add", "dr-ana", position="clinic-b:board", user="alice", **seat)["appointment"]  # its full id
    assert Appointment[a].position.id == "clinic-b:board"
    ok("position_create", "ctl", department="Finance", position="clinic-b:treasurer")
    for name in ("treasurer", "clinic-b:treasurer"):
        assert "is not a seat of clinic-b" in call("representative_add", "dr-ana", position=name, user="bob", **seat)["error"]
    assert seats("clinic-b:treasurer") == []
    call("representative_add", "dr-ana", position="clinic-b.physician", user="bob", **seat)
    assert Position["clinic-b:clinic-b.physician"] is None  # a seat made under another id keeps it


def test_I_ORG_3_agents_have_a_seated_human_supervisor():
    world.build()
    org_admin("dr-ana")
    add = dict(organization="clinic-b", position="clinic-b.scheduler", user="sched-bot", agent=True)
    assert "supervisor" in denied("representative_add", "dr-ana", **add)
    assert "supervisor" in denied("representative_add", "dr-ana", supervisor="bob", **add)
    assert Position["clinic-b.scheduler"] is None
    assert "supervises records-bot" in denied("representative_remove", "dr-ana", organization="clinic-b",
                                              appointment="clinic-b.physician:dr-ana")
    ok("position_edit", "ctl", position="civil-registry.clerk", headcount=2)
    assert "supervisor" in denied("appoint", "ctl", position="civil-registry.clerk", user="bot", agent=True,
                                  supervisor="alice")


def test_I_ORG_4_agent_never_signs():
    world.build()
    org_admin("dr-ana")
    i = ok("identity_submit", "alice", kind="passport")["identity"]
    world.seat("civil-registry.reviewer-bot", "review-bot", Department["Civil Registry"], "identity.review",
               agent=True, supervisor="dana")
    assert "human" in denied("identity_review", "review-bot", identity=i, status="verified")


def test_I_ORG_5_policy_bounds_and_veto_holders():
    world.build()
    assert "1 <= m <= n" in denied("department_set_policy", "ctl", department="Civil Registry", m=3, n=2)
    assert "1 <= m <= n" in denied("department_set_policy", "ctl", department="Civil Registry", m=0, n=2)
    assert "veto" in denied("department_set_policy", "ctl", department="Civil Registry", m=2, n=3, veto=["alice"])
    ok("department_set_policy", "ctl", department="Civil Registry", m=2, n=3, veto=["dana"])


def test_I_ORG_6_root_cannot_be_deleted():
    world.build()
    assert "root" in denied("department_delete", "ctl", department="Administration")
    assert "open positions" in denied("department_delete", "ctl", department="Justice")
    ok("department_create", "ctl", department="Roads", parent="Infrastructure")
    ok("department_delete", "ctl", department="Roads")
    assert Department["Roads"] is None


def test_I_ORG_7_seats_change_under_the_rules_and_reps_under_the_admins():
    world.build()
    world.policy(Department["Civil Registry"], 2, 3)
    out = ok("position_create", "ctl", department="Civil Registry", position="civil-registry.archivist")
    assert out["requires_vote"] and Proposal[out["proposal"]].department.id == "Civil Registry"
    assert Position["civil-registry.archivist"] is None
    org_admin("bob")
    assert "admins" in denied("representative_add", "bob", organization="clinic-b", position="clinic-b.physician",
                              user="bob")
    assert "admins" in denied("organization_edit", "bob", organization="clinic-b", description="mine")
    assert "organization seat" in denied("appoint", "ctl", position="clinic-b.physician", user="alice")


def treasury(m=2, n=3, **policy):
    """A department under the root with an m of n policy and two open positions, nobody seated."""
    ok("department_create", "ctl", department="Treasury")
    ok("position_create", "ctl", department="Treasury", position="treasury.treasurer")
    ok("position_create", "ctl", department="Treasury", position="treasury.officer", headcount=4)
    ok("department_set_policy", "ctl", department="Treasury", m=m, n=n, **policy)


def seats(position):
    return sorted(a.user for a in Position[position].appointments if a.status == "active")


def test_a_department_too_few_to_pass_its_vote_is_staffed_from_above():
    """An m of n department with fewer than m seat holders cannot pass its own vote: the department above it decides
    its appointments, until enough seats are filled for it to decide them itself."""
    world.build()
    treasury()
    assert "appointment" in ok("appoint", "ctl", position="treasury.treasurer", user="alice")
    assert "appointment" in ok("appoint", "ctl", position="treasury.officer", user="bob")
    out = ok("appoint", "ctl", position="treasury.officer", user="dana")
    assert out["requires_vote"] and Proposal[out["proposal"]].department.id == "Treasury"
    pass_proposal(out["proposal"], "alice", "bob")
    assert seats("treasury.officer") == ["bob", "dana"]


def test_staffing_from_above_follows_the_rule_above():
    """Where the root decides by a vote, the appointment is a realm-wide proposal, not a vote nobody may cast; a filled
    department's own vote is untouched, and so is a department that decides directly."""
    world.build()
    treasury()
    world.policy(Department["Administration"], 2, 3)
    Realm["1"].status = "alpha"  # launched: the root decides by its policy, which in setup it does not
    out = ok("appoint", "ctl", position="treasury.treasurer", user="alice")
    assert Proposal[out["proposal"]].department.is_root
    pass_proposal(out["proposal"], *world.PEOPLE)
    assert seats("treasury.treasurer") == ["alice"]
    ok("position_create", "ctl", department="Finance", position="finance.clerk")  # Finance decides directly, unseated
    assert "appointment" in ok("appoint", "ctl", position="finance.clerk", user="carla")


def test_staffing_from_above_skips_a_parent_that_cannot_vote_either():
    world.build()
    ok("department_create", "ctl", department="Treasury")
    ok("department_create", "ctl", department="Audit", parent="Treasury")
    ok("position_create", "ctl", department="Audit", position="audit.auditor", headcount=3)
    for d in ("Audit", "Treasury"):
        ok("department_set_policy", "ctl", department=d, m=2, n=3)
    assert "appointment" in ok("appoint", "ctl", position="audit.auditor", user="carla")
    assert seats("audit.auditor") == ["carla"]


def test_a_department_counting_votes_cast_needs_its_quorum_of_seats():
    world.build()
    treasury(m=1, n=3, quorum=50 * PERCENT, threshold_of="cast")  # at least 2 of the 3 seats must vote
    assert "appointment" in ok("appoint", "ctl", position="treasury.treasurer", user="alice")
    assert "appointment" in ok("appoint", "ctl", position="treasury.officer", user="bob")
    assert ok("appoint", "ctl", position="treasury.officer", user="dana")["requires_vote"]


def test_I_ORG_8_nobody_acts_for_a_suspended_or_dissolved_organization():
    world.build()
    org_admin("dr-ana")
    ok("organization_set_status", "ctl", organization="clinic-b", status="suspended")
    assert "suspended" in denied("organization_edit", "dr-ana", organization="clinic-b", description="x")
    assert "suspended" in denied("representative_add", "dr-ana", organization="clinic-b",
                                 position="clinic-b.physician", user="alice")
    ok("organization_set_status", "ctl", organization="clinic-b", status="dissolved")
    assert all(a.status == "ended" for p in Organization["clinic-b"].positions for a in p.appointments)
    assert "cannot become" in denied("organization_set_status", "ctl", organization="clinic-b", status="active")


def test_positions_and_expulsion():
    world.build()
    ok("position_edit", "ctl", position="civil-registry.clerk", status="frozen", salary=2000)
    assert "frozen" in denied("appoint", "ctl", position="civil-registry.clerk", user="alice")
    assert "holders" in denied("position_close", "ctl", position="civil-registry.clerk")
    ok("department_expel", "ctl", department="Civil Registry", user="bob")
    assert "party" in denied("department_expel", "dana", department="Civil Registry", user="dana")
    ok("position_close", "ctl", position="civil-registry.clerk")
    assert "use position_close" in denied("position_edit", "ctl", position="civil-registry.clerk", status="open")
    assert "holds no seat" in denied("department_expel", "ctl", department="Civil Registry", user="bob")
    assert "cannot pass on" in denied("authority_grant", "ctl", department="Finance",
                                      target="Department:Infrastructure", operations=["transfer.create"])
    assert Appointment["civil-registry.clerk:bob"].status == "ended"


def test_auth():
    world.build()
    world.person("mallory")
    for name, args in [("department_create", {"department": "X"}), ("department_edit", {"department": "Health"}),
                       ("department_delete", {"department": "Health"}),
                       ("department_set_policy", {"department": "Health", "m": 1, "n": 1}),
                       ("position_create", {"department": "Health", "position": "x"}),
                       ("position_edit", {"position": "civil-registry.clerk"}),
                       ("position_close", {"position": "civil-registry.clerk"}),
                       ("appoint", {"position": "civil-registry.clerk", "user": "alice"}),
                       ("appoint_acting", {"position": "civil-registry.clerk", "user": "alice"}),
                       ("appointment_end", {"appointment": "civil-registry.clerk:bob"}),
                       ("department_expel", {"department": "Health", "user": "bob"}),
                       ("authority_grant", {"department": "Health", "target": "Department:Finance", "operations": []}),
                       ("authority_revoke", {"authority": "x"}),
                       ("organization_register", {"organization": "x"}),
                       ("organization_edit", {"organization": "clinic-b"}),
                       ("representative_add", {"organization": "clinic-b"}),
                       ("representative_remove", {"organization": "clinic-b"}),
                       ("organization_set_status", {"organization": "buildco", "status": "suspended"})]:
        assert "needs" in denied(name, "mallory", **args), name
    for name in ("department_get", "department_list", "department_chart", "organization_get", "organization_list"):
        assert "sign in" in denied(name, fake_chain.ANONYMOUS, department="Health", organization="clinic-b")
        ok(name, "mallory", department="Health", organization="clinic-b")


def test_a_department_has_a_kind_that_legislation_can_address():
    depts = world.build()
    ok("department_create", "ctl", department="Council", kind="plenary")
    assert Department["Council"].kind == "plenary" and depts["Finance"].kind == ""
    ok("department_edit", "ctl", department="Finance", kind="committee")
    ok("department_edit", "ctl", department="Finance", description="Money")
    assert Department["Finance"].kind == "committee" and Department["Finance"].description == "Money"
    assert ok("department_get", "ctl", department="Council")["department"]["kind"] == "plenary"
    assert {d["id"]: d["kind"] for d in ok("department_list", "ctl")["departments"]}["Finance"] == "committee"


def test_an_organization_has_a_kind_that_tells_a_party_from_a_company():
    world.build()
    org_admin("dr-ana")
    assert Organization["clinic-b"].kind == "other"  # registered without one
    ok("organization_register", "dr-ana", organization="harbour-party", kind="party")
    ok("organization_register", "dr-ana", organization="harbour-union", kind="union")
    assert Organization["harbour-party"].kind == "party"
    assert "kind is one of" in call("organization_register", "dr-ana", organization="x", kind="club")["error"]
    ok("organization_edit", "dr-ana", organization="harbour-party", kind="association")
    ok("organization_edit", "dr-ana", organization="harbour-party", description="Harbour")  # a field left out stays
    assert Organization["harbour-party"].kind == "association"
    assert "kind is one of" in call("organization_edit", "dr-ana", organization="harbour-party", kind="club")["error"]
    org_admin("bob")
    assert "admins" in denied("organization_edit", "bob", organization="harbour-party", kind="party")
    assert ok("organization_get", "bob", organization="harbour-party")["organization"]["kind"] == "association"
    listed = ok("organization_list", "bob", kind="union")["organizations"]
    assert [(o["id"], o["kind"]) for o in listed] == [("harbour-union", "union")]


@pytest.mark.parametrize("admins", ["dr-ana", ["dr-ana", []], ["dr-ana", "dr-ana"], ["dr-ana", "Not A Principal"],
                                    ["dr-ana", fake_chain.ANONYMOUS], {"dr-ana": 1}])
def test_an_organization_lists_its_admins_as_distinct_principals(admins):
    world.build()
    org_admin("dr-ana")
    out = call("organization_edit", "dr-ana", organization="clinic-b", admins=admins)
    assert not out["ok"] and "admins" in out["error"], out
    assert Organization["clinic-b"].admins == ["dr-ana"]
    ok("organization_edit", "dr-ana", organization="clinic-b", admins=["dr-ana", "carla"])
    assert Organization["clinic-b"].admins == ["dr-ana", "carla"]


@pytest.mark.parametrize("stored", ["dr-ana", ["dr-ana", []], ["dr-ana", None]])
def test_admins_stored_otherwise_count_for_the_principals_they_name(stored):
    """Stored before organization_edit checked them: an admin listed as a bare text, or among values that are no
    principal, administers the organization and answers for it as a party; nobody else does."""
    depts = world.build()
    world.person("hector")
    world.seat("health.officer", "hector", depts["Health"], "license.issue")
    world.seat("health.officer", "dr-ana", depts["Health"], "license.issue")
    lic = ok("entitlement_apply", "dr-ana", kind="health", holder="Organization:clinic-b", department="Health")[
        "entitlement"]
    Organization["clinic-b"].admins = stored
    assert auth.acting_admin(Organization["clinic-b"], "dr-ana") and not auth.acting_admin(Organization["clinic-b"], "d")
    assert "party" in denied("entitlement_decide", "dr-ana", entitlement=lic, approve=True)
    assert ok("organization_get", "alice", organization="clinic-b")["organization"]["admins"] == ["dr-ana"]
    ok("entitlement_decide", "hector", entitlement=lic, approve=True)


def deleted_parks():
    """Parks, under Infrastructure, with a grant of authority from the root and one it gave, deleted by the root; Carla
    may create departments through her seat in Infrastructure, which decides at 1 of 1."""
    depts = world.build()
    world.seat("infrastructure.organiser", "carla", depts["Infrastructure"], "org.create")
    world.policy(depts["Infrastructure"], 1, 1)
    ok("department_create", "ctl", department="Parks", parent="Infrastructure")
    Authority(id="AUTH-1", grantor=Department["Administration"], target="Department:Parks", operations=["user.view"])
    Authority(id="AUTH-2", grantor=Department["Parks"], target="Department:Infrastructure", operations=["user.view"])
    ok("department_delete", "ctl", department="Parks")
    return depts


def test_a_deleted_department_leaves_no_grant_of_authority_and_its_name_is_retired():
    deleted_parks()
    assert Authority["AUTH-1"] is None and Authority["AUTH-2"] is None
    refused = call("department_create", "carla", department="Parks", parent="Infrastructure")
    assert refused["kind"] == "conflict" and "only the root department can make it again" in refused["error"]
    assert Department["Parks"] is None
    assert ok("department_create", "carla", department="Gardens", parent="Infrastructure").get("took_over") is None


def test_the_root_makes_a_retired_name_again_and_the_new_department_takes_over_what_names_it():
    deleted_parks()
    out = ok("department_create", "ctl", department="Parks", parent="Infrastructure")
    assert out["department"] == "Parks" and out["took_over"] is True
    ok("department_delete", "ctl", department="Parks")
    assert "only the root" in call("department_create", "carla", department="Parks", parent="Infrastructure")["error"]


def test_a_codex_s_own_code_makes_a_retired_name_again():
    from test_revert import as_codex

    deleted_parks()
    out = as_codex("department_create", {"department": "Parks", "parent": "Infrastructure"})
    assert out["ok"] and out["took_over"] is True and Department["Parks"] is not None


def test_a_codex_installed_again_makes_the_department_it_seeds_again_after_it_was_deleted_and_pays_salaries():
    from test_codex import hook, manifest
    from test_codex_voting_rules import set_up

    source = ("from ggg_sdk import hook, realm\n\n\n@hook\ndef init(args):\n"
              "    realm.seed()\n\n\n@hook\ndef pay(args):\n    realm.run_payroll('beta')\n")
    works = {"name": "Works", "fund": "WORKS", "positions": [{"title": "gardener", "salary": 0.00002}]}
    seeds = {"hooks": ["init", "pay"], "seed": {"departments": [{"name": "Parks", "description": "Parks and gardens"}, works]},
             "capabilities": ["department_create", "department_list", "fund_create", "profile_create", "position_create",
                              "payroll_run"]}
    set_up()
    ok("codex_install", "frank", manifest=manifest(**seeds), source=source)
    ok("department_delete", "ctl", department="Parks")
    world.seat("infrastructure.organiser", "carla", Department["Infrastructure"], "org.create")
    world.policy(Department["Infrastructure"], 1, 1)
    assert "only the root" in call("department_create", "carla", department="Parks", parent="Infrastructure")["error"]
    ok("codex_install", "frank", manifest=manifest("1.1.0", **seeds), source=source)
    assert Department["Parks"].description == "Parks and gardens"
    assert Position["works.gardener"].salary == 2_000 and Department["Works"].fund.id == "WORKS"
    assert [(e["op"], e["ok"]) for e in hook("pay")["effects"]] == [("payroll_run", True)]  # Works alone has a fund and salaries


@pytest.mark.parametrize("left", ["authority", "document"])
def test_a_department_deleted_before_names_were_retired_is_retired_by_what_still_names_it(left):
    depts = world.build()
    world.seat("infrastructure.organiser", "carla", depts["Infrastructure"], "org.create")
    world.policy(depts["Infrastructure"], 1, 1)
    if left == "authority":
        Authority(id="AUTH-9", grantor=Department["Administration"], target="Department:Archive", operations=["user.view"])
    else:
        Document(id="DOC-9", department="Archive", title="Minutes")
    refused = call("department_create", "carla", department="Archive", parent="Infrastructure")
    assert refused["kind"] == "conflict" and "deleted department" in refused["error"]
    assert ok("department_create", "ctl", department="Archive", parent="Infrastructure")["took_over"] is True


def test_two_thousand_retired_names_crowd_out_nothing_the_realm_keeps():
    from api import orgs
    from core import signing

    world.build()
    for n in range(2000):
        orgs.retire(f"Department number {n:04d} with a long name", True)
    assert orgs.retired("Department number 1999 with a long name")
    ok("setup_step", "ctl", step="realm", name="Agora")  # setup's record
    ok("governance_update", "ctl", voting_window=3 * DAY)  # the proposal rules
    signing.keep("journal", first_day="2026-12-25")  # the signing state
    data = Realm["1"].manifest_data
    assert "realm" in data["setup"]["done"] and signing.state("journal")["first_day"] == "2026-12-25"
    assert "retired" not in json.dumps(data)


def test_a_delegate_of_a_root_holder_does_not_make_a_retired_name_again():
    """No grant reaches department_create in this release (poa.ENABLED); were one to, the root's power to take over a
    deleted department's filings and grants is still not the delegate's."""
    from api import orgs
    from core.op import Call

    deleted_parks()
    ok("delegation_grant", "ctl", delegate="claude-conn", groups=["*"], expires_in=30 * DAY)  # everything
    assert call("department_create", "claude-conn", department="Parks", parent="Infrastructure",
                on_behalf_of="ctl").get("denied") and Department["Parks"] is None
    assert orgs.with_the_roots_power(Call("ctl", "ctl", "user"))
    assert not orgs.with_the_roots_power(Call("ctl", "claude-conn", "user"))


@pytest.mark.parametrize("name", ["Parks:North", ":", "Parks:", 7])
def test_a_new_department_takes_no_colon_in_its_name_however_it_is_made(name):
    from test_revert import as_codex

    world.build()
    refused = call("department_create", "ctl", department=name, parent="Infrastructure")
    assert refused["kind"] == "invalid_argument" and "cannot be a department's name" in refused["error"], refused
    by_codex = as_codex("department_create", {"department": name, "parent": "Infrastructure"})
    assert not by_codex["ok"] and "cannot be a department's name" in by_codex["error"]
    assert Department["id", name] is None if isinstance(name, str) else True
    assert ok("department_create", "ctl", department="Parks North", parent="Infrastructure")["department"]


def test_a_department_stored_with_a_colon_in_its_name_keeps_its_key_scopes_as_before():
    """Made before names were checked: its key scopes, ``dept:<name>``, are read up to the first ':', so the staff of
    the department its name begins with manage them, as they did."""
    from api import crypto

    depts = world.build()
    Department(id="Parks", parent=depts["Infrastructure"])
    Department(id="Parks:North", parent=depts["Infrastructure"])
    world.seat("parks.keeper", "carla", Department["Parks"], "document.manage")
    assert "carla" in crypto.managers("dept:Parks:North:doc:DOC-1")
    assert "carla" in crypto.managers("dept:Parks")


def test_whoever_an_organization_lists_leaves_it_and_only_they_come_back():
    d = world.build()
    org_admin("dr-ana")
    world.seat("finance.licences", "carla", d["Finance"], "license.revoke")
    License(id="E-1", kind="building", holder="Organization:clinic-b", status="active", issued_by=d["Finance"])
    suspend = dict(entitlement="E-1", reason="unsafe site")
    assert "no admin or representative" in denied("organization_leave", "carla", organization="clinic-b")
    ok("representative_add", "dr-ana", organization="clinic-b", position="board", user="carla")
    ok("representative_add", "dr-ana", organization="clinic-b", position="bot", user="board-bot", agent=True,
       supervisor="carla")
    ok("organization_edit", "dr-ana", organization="clinic-b", admins=["carla"])  # its last admin too
    assert "party" in denied("entitlement_suspend", "carla", **suspend)
    ok("organization_leave", "carla", organization="clinic-b")
    assert Organization["clinic-b"].admins == [] and seats("clinic-b:board") == seats("clinic-b:bot") == []
    assert User["carla"].organizations_left == [str(Organization["clinic-b"]._id)]
    ok("entitlement_suspend", "carla", **suspend)
    Organization["clinic-b"].admins = ["dr-ana"]
    again = [("organization_edit", dict(admins=["dr-ana", "carla"])),
             ("representative_add", dict(position="board", user="carla")),
             ("representative_add", dict(position="other", user="carla"))]
    for name, args in again:
        assert "only they come back" in denied(name, "dr-ana", organization="clinic-b", **args)
    assert Position["clinic-b:other"] is None
    ok("organization_leave", "carla", organization="clinic-b", back=True)
    assert User["carla"].organizations_left == []
    for name, args in again:
        ok(name, "dr-ana", organization="clinic-b", **args)
    ok("organization_edit", "dr-ana", organization="clinic-b", admins=["dr-ana", "dana"])
