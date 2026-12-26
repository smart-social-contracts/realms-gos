"""The revert floor and the IT admin team (docs/codices/layered-codex.md §10, realms-gos#490), in process: a member's
revert restores any earlier codex by its checksum and is decided by the rule recorded with that codex; the IT admin team
is a department the admins designate, and reverts to the previous codex under its own policy; no codex can change the
team; the team is told when a codex method fails. tests/deployed/test_revert.py runs the floor on the real wasm."""

import json

import pytest

import fake_chain
import world
from core import auth, op
from core import it_team as it_team_module
from core.db import Fail, Forbidden, view
from core.ratio import PERCENT
from ggg import (Appointment, Authority, Case, Codex, Department, Event, Invite, LayeredCodex, Member, Penalty, Position,
                 Proposal, Realm, User, UserProfile, Verdict)
from kit import call, denied, later, ok, rows
from test_codex import SOURCE, build, manifest, vote_through
from test_legislation_runtime import (BROKEN_GUARD, DENY_ALL, TOWN, activate, failures, fresh_realm, layered,  # noqa: F401
                                      town)

DAY = 86400


def installed(*versions):
    """The legacy codices ``test@<version>``, installed in this order: each replaces the one before."""
    for version in versions:
        ok("codex_install", "ctl", manifest=manifest(version), source=SOURCE)
    return [Codex[f"test@{v}"] for v in versions]


def installed_by_vote_result(version):
    """Install ``test@<version>`` as the replay of an accepted proposal of the root department would, whatever the root's
    policy is: the replay names its proposal, as proposals.run and federation.execute do."""
    from api.proposals import root

    accepted = Proposal(id=f"P-install-{version}", title=f"install {version}", department=root(), status="accepted",
                        tally={"yes": 1, "eligible": 1})
    out = op.run(op.dispatch("codex_install", json.dumps({"manifest": manifest(version), "source": SOURCE}),
                             origin="replay", signer="ctl", proposal=accepted.id))
    assert json.loads(out)["ok"], out


def statuses(*versions):
    return [Codex[f"test@{v}"].status for v in versions]


def it_team(holders=("bob", "carla", "alice"), policy=None):
    """The department ``IT`` with a seat for each of ``holders``, designated as the IT admin team."""
    team = Department["IT"] or Department(id="IT", parent=Department["Administration"])
    for holder in holders:
        world.seat(f"it.{holder}", holder, team, "user.view")
    if policy:
        world.policy(team, *policy)
    ok("it_team_set", "ctl", department="IT")
    return team


# ── A member's revert: any earlier codex, by its checksum ───────────────────────────────────────────────────────────


def test_a_revert_restores_the_previous_codex_or_any_earlier_one_named_by_its_checksum():
    build()
    one, two, three = installed("1.0.0", "1.1.0", "1.2.0")
    assert ok("codex_revert", "ctl", codex=one.checksum)["codex"] == "test@1.0.0"  # two codices back, nothing downloaded
    assert statuses("1.0.0", "1.1.0", "1.2.0") == ["active", "inactive", "reverted"]
    ok("codex_install", "ctl", manifest=manifest("1.3.0"), source=SOURCE)
    assert ok("codex_revert", "ctl")["codex"] == "test@1.0.0"  # none named: the one the active codex replaced
    assert call("codex_revert", "ctl")["kind"] == "conflict"  # the first codex replaced none
    assert ok("codex_revert", "ctl", codex="sha256:" + three.checksum)["codex"] == "test@1.2.0"  # as GGG writes a checksum
    assert ok("codex_revert", "ctl", codex="test@1.1.0")["codex"] == "test@1.1.0"  # or as the history lists it


def test_a_revert_refuses_a_codex_that_is_not_an_earlier_one():
    build()
    one, two = installed("1.0.0", "1.1.0")
    assert call("codex_revert", "ctl", codex="0" * 64)["kind"] == "not_found"
    assert call("codex_revert", "ctl", codex=two.checksum)["kind"] == "conflict"  # the active codex
    waiting = LayeredCodex(id="sha256:" + "a" * 64, status="pending")
    assert "codex_activate activates it" in call("codex_revert", "ctl", codex=waiting.id)["error"]
    assert call("codex_revert", "ctl", codex=7)["kind"] == "invalid_argument"
    assert statuses("1.0.0", "1.1.0") + [LayeredCodex[waiting.id].status] == ["inactive", "active", "pending"]  # never activated
    ok("codex_uninstall", "ctl")
    assert call("codex_revert", "ctl")["error"] == "no codex is active"


def test_a_revert_filed_as_a_proposal_names_the_codex_it_restores():
    build()
    one, two, three = installed("1.0.0", "1.1.0", "1.2.0")
    world.policy(Department["Administration"], 2, 3)
    Realm["1"].status = "alpha"  # launched: the root decides by its policy, which in setup it does not
    filed = ok("codex_revert", "ctl")  # none named: resolved now, so what is voted on is what runs
    assert Proposal[filed["proposal"]].action == {"op": "codex_revert", "args": {"codex": "test@1.1.0"}}
    installed_by_vote_result("1.3.0")  # the codex the call would now restore is another one
    vote_through(filed["proposal"])
    assert statuses("1.1.0", "1.3.0") == ["active", "reverted"]
    refused = call("proposal_create", "alice", title="revert", action={"op": "codex_revert", "args": {}})
    assert refused["kind"] == "invalid_argument" and "names the codex it restores" in refused["error"]
    unknown = call("proposal_create", "alice", title="revert", action={"op": "codex_revert", "args": {"codex": "0" * 64}})
    assert unknown["kind"] == "not_found"
    active = call("proposal_create", "alice", title="revert", action={"op": "codex_revert", "args": {"codex": "test@1.1.0"}})
    assert active["kind"] == "conflict"


# ── Its vote follows the rule recorded with the codex restored (rule 15, D-14) ──────────────────────────────────────


def settings(threshold, quorum=0, casting=""):
    ok("governance_update", "ctl", voting_threshold=threshold, voting_quorum=quorum, casting_vote=casting)


def rule_of(proposal):
    p = Proposal[proposal]
    return p.threshold, p.quorum, p.casting_vote


def test_a_revert_vote_follows_the_rule_recorded_with_the_codex_restored_whatever_the_settings_are_now():
    build()
    settings(60 * PERCENT, 25 * PERCENT, "dana")
    one, = installed("1.0.0")
    assert one.voting_rule["threshold"] == 60 * PERCENT  # recorded when the codex became active
    settings(50 * PERCENT)
    two, = installed("1.1.0")
    assert two.voting_rule == {"threshold": 50 * PERCENT, "quorum": 0, "threshold_of": "cast", "casting_vote": "",
                               "window": 7 * DAY}
    settings(100 * PERCENT - 1, 100 * PERCENT)  # the rules the codex now running left behind
    revert = ok("proposal_create", "alice", title="back", action={"op": "codex_revert", "args": {"codex": "test@1.0.0"}})
    assert rule_of(revert["proposal"]) == (60 * PERCENT, 25 * PERCENT, "dana")
    other = ok("proposal_create", "alice", title="other")
    assert rule_of(other["proposal"]) == (100 * PERCENT - 1, 100 * PERCENT, "")
    stricter = ok("proposal_create", "alice", title="back", threshold=80 * PERCENT,
                  action={"op": "codex_revert", "args": {"codex": "test@1.0.0"}})
    assert rule_of(stricter["proposal"])[0] == 80 * PERCENT
    weaker = call("proposal_create", "alice", title="back", threshold=10 * PERCENT,
                  action={"op": "codex_revert", "args": {"codex": "test@1.0.0"}})
    assert "weaker" in weaker["error"]


def test_a_rule_recorded_at_100_percent_counts_a_unit_less_so_that_a_revert_vote_can_pass():
    build()
    one, _ = installed("1.0.0", "1.1.0")
    one.voting_rule = {**one.voting_rule, "threshold": 100 * PERCENT}  # as an earlier release recorded it
    world.policy(Department["Administration"], 2, 3)
    Realm["1"].status = "alpha"  # launched: the root decides by its policy, which in setup it does not
    revert = ok("codex_revert", "ctl", codex="test@1.0.0")["proposal"]
    assert rule_of(revert)[0] == 100 * PERCENT - 1
    vote_through(revert)
    assert statuses("1.0.0", "1.1.0") == ["active", "reverted"]


def test_a_revert_vote_runs_under_the_window_recorded_with_the_codex_restored():
    build()
    ok("governance_update", "ctl", voting_window=2 * DAY)
    one, = installed("1.0.0")
    assert one.voting_rule["window"] == 2 * DAY
    ok("governance_update", "ctl", voting_window=400 * DAY)  # what a codex that would stall its own revert leaves behind
    installed("1.1.0")
    revert = ok("proposal_create", "alice", title="back", action={"op": "codex_revert", "args": {"codex": "test@1.0.0"}})
    other = ok("proposal_create", "alice", title="other")
    assert Proposal[revert["proposal"]].deadline - Proposal[revert["proposal"]].opens_at == 2 * DAY
    assert Proposal[other["proposal"]].deadline - Proposal[other["proposal"]].opens_at == 400 * DAY


def test_a_window_of_no_deadline_is_recorded_too():
    build()
    ok("governance_update", "ctl", voting_window=0)
    installed("1.0.0")
    ok("governance_update", "ctl", voting_window=3 * DAY)
    installed("1.1.0")
    revert = ok("proposal_create", "alice", title="back", action={"op": "codex_revert", "args": {"codex": "test@1.0.0"}})
    assert Proposal[revert["proposal"]].deadline == 0  # it ends once its outcome is certain


def test_a_fast_revert_runs_under_the_window_recorded_with_the_codex_it_restores():
    build()
    ok("governance_update", "ctl", voting_window=2 * DAY)
    installed("1.0.0")
    ok("governance_update", "ctl", voting_window=1)  # a codex that shortens the window to expire the team's vote
    installed("1.1.0")
    it_team(("bob", "carla"), policy=(2, 2))
    filed = ok("codex_revert_fast", "bob")
    assert Proposal[filed["proposal"]].deadline - Proposal[filed["proposal"]].opens_at == 2 * DAY


def test_a_codex_that_became_active_before_rules_were_recorded_gets_the_rule_in_force_when_it_is_replaced():
    build()
    settings(60 * PERCENT)
    one, = installed("1.0.0")
    one.voting_rule = {}  # as the realm found it after the upgrade
    settings(70 * PERCENT)
    installed("1.1.0")
    assert Codex["test@1.0.0"].voting_rule["threshold"] == 70 * PERCENT  # the rule in force until the new codex ran
    settings(80 * PERCENT)
    installed("1.2.0")
    assert Codex["test@1.0.0"].voting_rule["threshold"] == 70 * PERCENT  # a record is never replaced
    assert Codex["test@1.1.0"].voting_rule["threshold"] == 70 * PERCENT
    revert = ok("proposal_create", "alice", title="back", action={"op": "codex_revert", "args": {"codex": "test@1.0.0"}})
    assert rule_of(revert["proposal"])[0] == 70 * PERCENT


def test_a_codex_keeps_the_rule_it_was_recorded_with_when_it_is_restored():
    build()
    settings(60 * PERCENT)
    installed("1.0.0")
    settings(70 * PERCENT)
    installed("1.1.0")
    ok("codex_revert", "ctl")  # restored under settings that are not the ones it was recorded with
    assert Codex["test@1.0.0"].voting_rule["threshold"] == 60 * PERCENT
    settings(90 * PERCENT)
    installed("1.2.0")
    revert = ok("proposal_create", "alice", title="back", action={"op": "codex_revert", "args": {"codex": "test@1.0.0"}})
    assert rule_of(revert["proposal"])[0] == 60 * PERCENT


def test_a_codex_with_no_recorded_rule_is_restored_under_the_rule_and_window_in_force():
    build()
    one, two = installed("1.0.0", "1.1.0")
    one.voting_rule = {}  # it became active before the realm recorded rules
    settings(70 * PERCENT)
    ok("governance_update", "ctl", voting_window=5 * DAY)
    revert = ok("proposal_create", "alice", title="back", action={"op": "codex_revert", "args": {"codex": one.id}})
    assert rule_of(revert["proposal"])[0] == 70 * PERCENT
    assert Proposal[revert["proposal"]].deadline - Proposal[revert["proposal"]].opens_at == 5 * DAY


# ── The IT admin team: a department the admins designate ─────────────────────────────────────────────────────────────


def test_the_admins_designate_the_team_directly_in_setup_and_the_realm_votes_after_launch():
    build()
    Department(id="IT", parent=Department["Administration"])
    assert "it_team.set" in denied("it_team_set", "alice", department="IT")
    assert call("it_team_set", "ctl", department="Nowhere")["kind"] == "not_found"
    assert ok("it_team_set", "ctl", department="IT")["department"] == "IT" and Realm["1"].it_team == "IT"
    assert ok("codex_status", "alice", query=True)["it_team"] == "IT"
    Realm["1"].status = "beta"
    world.policy(Department["Administration"], 2, 3)
    filed = ok("it_team_set", "ctl", department="Civil Registry")  # a realm-wide vote
    assert Realm["1"].it_team == "IT"
    vote_through(filed["proposal"])
    assert Realm["1"].it_team == "Civil Registry"
    vote_through(ok("it_team_set", "ctl", department="")["proposal"])
    assert Realm["1"].it_team == ""


@pytest.mark.parametrize("naming", ["by internal id", "by an integer"])
def test_designating_the_team_by_its_internal_id_names_no_department(naming):
    build()
    team = it_team(("bob",), policy=(2, 2))
    ok("it_team_set", "ctl", department="")
    assert call("it_team_set", "ctl", department=NAMINGS[naming](team))["kind"] == "not_found"
    assert Realm["1"].it_team == "" and "codex.revert_fast" not in auth.permissions("bob")
    out = ok("it_team_set", "ctl", department="IT")
    assert (out["department"], Realm["1"].it_team) == ("IT", "IT")
    assert "codex.revert_fast" in auth.permissions("bob")  # the seat holders hold it
    assert call("department_delete", "ctl", department="IT")["kind"] == "conflict"  # and the team is not deleted
    refused = as_codex("department_set_policy", {"department": "IT", "m": 1, "n": 1})
    assert refused["kind"] == "forbidden" and Department["IT"].policy["m"] == 2


def test_the_department_that_is_the_team_cannot_be_deleted_until_another_is_designated():
    build()
    Department(id="Spare", parent=Department["Administration"])
    ok("it_team_set", "ctl", department="Spare")
    assert call("department_delete", "ctl", department="Spare")["kind"] == "conflict"
    ok("it_team_set", "ctl", department="")
    ok("department_delete", "ctl", department="Spare")
    assert Department["Spare"] is None


def test_there_is_no_fast_revert_without_a_team():
    build()
    installed("1.0.0", "1.1.0")
    out = call("codex_revert_fast", "ctl")
    assert out["kind"] == "conflict" and "no IT admin team" in out["error"]
    assert Codex["test@1.1.0"].status == "active"


def test_the_team_reverts_fast_to_the_previous_codex_and_only_to_it():
    build()
    one, two, three = installed("1.0.0", "1.1.0", "1.2.0")
    it_team(("bob",))  # a policy of one: the team decides directly
    assert "codex.revert_fast" in denied("codex_revert_fast", "alice")  # not a seat of the team
    assert call("codex_revert_fast", "bob", codex=one.checksum)["kind"] == "conflict"  # not the previous one
    assert ok("codex_revert_fast", "bob")["codex"] == "test@1.1.0"
    assert statuses("1.0.0", "1.1.0", "1.2.0") == ["inactive", "active", "reverted"]
    assert ok("codex_revert_fast", "bob")["codex"] == "test@1.0.0"
    assert call("codex_revert_fast", "bob")["kind"] == "conflict"  # the first codex replaced none


def test_a_fast_revert_is_decided_by_the_teams_own_policy():
    build()
    one, two = installed("1.0.0", "1.1.0")
    team = it_team(("bob", "carla", "alice"), policy=(2, 3, 0, ["carla"]))
    filed = ok("codex_revert_fast", "bob")  # two of the three seats, and carla's veto
    assert Proposal[filed["proposal"]].department.id == team.id
    assert Proposal[filed["proposal"]].action == {"op": "codex_revert_fast", "args": {"codex": "test@1.0.0"}}
    assert "not eligible" in denied("proposal_vote", "dana", proposal=filed["proposal"], choice="yes")
    ok("proposal_vote", "bob", proposal=filed["proposal"], choice="yes")
    ok("proposal_vote", "alice", proposal=filed["proposal"], choice="yes")
    assert statuses("1.0.0", "1.1.0") == ["inactive", "active"]  # carla holds a veto and has not voted
    ok("proposal_vote", "carla", proposal=filed["proposal"], choice="yes")
    assert Proposal[filed["proposal"]].status == "executed" and statuses("1.0.0", "1.1.0") == ["active", "reverted"]


def test_a_fast_revert_is_recorded_with_an_event():
    build()
    installed("1.0.0", "1.1.0")
    it_team(("bob",))
    ok("codex_revert_fast", "bob")
    event = max(rows(Event), key=lambda e: int(e.id))
    assert (event.op, event.user, event.result["codex"]) == ("codex_revert_fast", "bob", "test@1.0.0")


def test_whatever_carries_a_fast_revert_it_is_refused_while_no_team_is_designated():
    build()
    one, two = installed("1.0.0", "1.1.0")
    revert = {"op": "codex_revert_fast", "args": {"codex": one.id}}
    refused = call("proposal_create", "alice", title="fast", action=revert)  # the realm may carry any action
    assert refused["kind"] == "conflict" and "no IT admin team" in refused["error"]
    it_team(("bob",))
    filed = ok("proposal_create", "alice", title="fast", action=revert)["proposal"]
    ok("it_team_set", "ctl", department="")  # the team is gone by the time the vote ends
    for voter in world.PEOPLE:
        ok("proposal_vote", voter, proposal=filed, choice="yes")
    assert Proposal[filed].status == "failed" and "no IT admin team" in Proposal[filed].result["error"]
    assert statuses("1.0.0", "1.1.0") == ["inactive", "active"]


def test_only_the_seats_of_the_team_give_the_permission_and_no_profile_may_list_it():
    build()
    it_team(("bob",))
    assert "codex.revert_fast" in auth.permissions("bob")
    for allowed_to in (["codex.revert_fast"], ["user.view", "codex.revert_fast"]):
        refused = call("profile_create", "ctl", profile="reverter", allowed_to=allowed_to)  # not even the controller
        assert refused["kind"] == "invalid_argument" and "no profile lists it" in refused["error"]
    ok("profile_create", "ctl", profile="reverter", allowed_to=["user.view"])
    assert call("profile_edit", "ctl", profile="reverter", allowed_to=["codex.revert_fast"])["kind"] == "invalid_argument"
    assert UserProfile["reverter"].allowed_to == ["user.view"]
    ok("role_assign", "ctl", user="alice", profile="reverter")
    assert "codex.revert_fast" not in auth.permissions("alice")


def test_the_teams_seat_holders_hold_the_permission_only_while_the_department_is_the_team():
    build()
    it_team(("bob",))
    assert "codex.revert_fast" in auth.permissions("bob") and "codex.revert_fast" not in auth.permissions("alice")
    ok("it_team_set", "ctl", department="")
    assert "codex.revert_fast" not in auth.permissions("bob")


# ── No codex may change the team ────────────────────────────────────────────────────────────────────────────────────

CHANGES = [
    ("department_set_policy", {"department": "IT", "m": 1, "n": 1}),
    ("department_edit", {"department": "IT", "description": "mine"}),
    ("department_delete", {"department": "IT"}),
    ("department_expel", {"department": "IT", "user": "bob"}),
    ("position_create", {"department": "IT", "position": "it.extra"}),
    ("position_edit", {"position": "it.bob", "headcount": 3}),
    ("position_close", {"position": "it.bob"}),
    ("appoint", {"position": "it.bob", "user": "dana"}),
    ("appoint_acting", {"position": "it.bob", "user": "dana"}),
    ("appointment_end", {"appointment": "it.bob:bob"}),
    ("invite_create", {"position": "it.bob"}),
    ("user_set_status", {"user": "bob", "status": "banned"}),
    ("user_remove", {"user": "bob"}),
    ("role_revoke", {"user": "bob", "profile": "member"}),
    ("profile_edit", {"profile": "member", "allowed_to": []}),
    ("profile_edit", {"profile": "it.bob", "allowed_to": []}),
    ("authority_revoke", {"authority": "AUTH-1"}),
    ("it_team_set", {"department": "Health"}),
]
KINDS = {"department": Department, "position": Position, "appointment": Appointment, "user": User, "profile": UserProfile,
         "authority": Authority}
# How a call may name a row: by its key, by its internal id as text, or as an integer. A row is found by its key alone
# (core.db.named), so only the first names it: the internal id names no row here, since no row has it as its key.
NAMINGS = {"by key": lambda row: row.id, "by internal id": lambda row: str(row._id), "by an integer": lambda row: row._id}
BY_ROW_NUMBER = ("by internal id", "by an integer")


def renamed(args, naming):
    """``args`` with each row it names (a department, a position, a user...) named as ``naming`` says."""
    rows = {key: KINDS[key][value] for key, value in args.items() if key in KINDS and isinstance(value, str)}
    return {key: NAMINGS[naming](rows[key]) if rows.get(key) is not None else value for key, value in args.items()}


def with_authority_to_the_team():
    Authority(id="AUTH-1", grantor=Department["Administration"], target="Department:IT", operations=["user.view"])


def as_codex(name, args):
    """What a codex's effect does: the call, as the codex, naming the operation it declares."""
    return json.loads(op.run(op.dispatch(name, json.dumps(args), origin="codex", signer=fake_chain.self_id(),
                                         declared=(name, "proposal_create", "federal_vote_propose"))))


CHANGE_IDS = [f"{name}-{'-'.join(map(str, args.values()))}" for name, args in CHANGES]


@pytest.mark.parametrize("name,args", CHANGES, ids=CHANGE_IDS)
def test_a_codex_cannot_change_the_team_nor_carry_a_change_to_a_vote(name, args):
    build()
    it_team(("bob",))
    with_authority_to_the_team()
    refused = as_codex(name, args)
    assert (refused["ok"], refused["kind"]) == (False, "forbidden") and "no codex may" in refused["error"]
    carried = as_codex("proposal_create", {"title": "x", "action": {"op": name, "args": args}})
    assert (carried["ok"], carried["kind"]) == (False, "forbidden") and "no codex may" in carried["error"]
    nested = {"op": "proposal_create", "args": {"title": "inner", "action": {"op": name, "args": args}}}
    deeper = as_codex("proposal_create", {"title": "x", "action": nested})  # filed on replay, so checked at every depth
    assert (deeper["ok"], deeper["kind"]) == (False, "forbidden") and "no codex may" in deeper["error"]
    assert Proposal.max_id() == 0 and Department["IT"] is not None and Invite.max_id() == 0


@pytest.mark.parametrize("origin", ["shell", "extension"])
def test_a_call_that_comes_from_a_codex_cannot_change_the_team_whatever_runs_it(origin):
    """A codex's call that another operation runs (the shell, an extension) still comes from the codex: its root."""
    build()
    it_team(("bob",))
    out = json.loads(op.run(op.dispatch("appointment_end", json.dumps({"appointment": "it.bob:bob"}), origin=origin,
                                        root="codex", signer=fake_chain.self_id(), declared=("appointment_end",))))
    assert (out["ok"], out["kind"]) == (False, "forbidden") and "no codex may" in out["error"]


def the_team():
    """What the team is made of, for a test that nothing of it changed."""
    held = [rows(Department), rows(Position), rows(Appointment), rows(Member), rows(User), rows(UserProfile),
            rows(Authority)]
    return json.dumps([[view(r) for r in table] for table in held], sort_keys=True, default=str), Realm["1"].it_team


@pytest.mark.parametrize("naming", BY_ROW_NUMBER)
@pytest.mark.parametrize("name,args", CHANGES, ids=CHANGE_IDS)
def test_a_row_named_by_its_internal_id_is_no_row_so_the_team_stays_as_it_was(name, args, naming):
    """The internal id of a row of the team names no row: the codex's call finds nothing to change, and a proposal
    that carries it fails when it runs."""
    build()
    it_team(("bob",))
    with_authority_to_the_team()
    before = the_team()
    args = renamed(args, naming)
    assert not as_codex(name, args)["ok"]
    carried = as_codex("proposal_create", {"title": "x", "action": {"op": name, "args": args}})
    if carried["ok"]:
        for v in world.PEOPLE:
            call("proposal_vote", v, proposal=carried["proposal"], choice="yes")
        assert Proposal[carried["proposal"]].status != "executed", Proposal[carried["proposal"]].result
    assert the_team() == before


@pytest.mark.parametrize("naming", BY_ROW_NUMBER)
def test_a_member_named_by_the_internal_id_of_their_row_is_not_found(naming):
    build()
    it_team(("bob",))
    Member["bob"].delete()  # a quarter move deletes a member's row and makes it again: the ids of User and Member drift
    Member(id="bob", joined_at=fake_chain.now())
    assert Member["bob"]._id != User["bob"]._id
    by_member = str(Member["bob"]._id) if naming == "by internal id" else Member["bob"]._id
    banned = as_codex("user_set_status", {"user": by_member, "status": "banned"})  # user_set_status finds a Member
    assert (banned["ok"], banned["kind"]) == (False, "not_found")
    by_user = str(User["bob"]._id) if naming == "by internal id" else User["bob"]._id
    removed = as_codex("user_remove", {"user": by_user})  # user_remove and role_revoke find a User
    assert (removed["ok"], removed["kind"]) == (False, "not_found")
    assert Member["bob"].status == "active" and User["bob"] is not None


def suspension_of(user, n):
    """A pending suspension of ``user`` on a final verdict, which penalty_execute carries out."""
    case = Case(id=f"CASE-{n}", plaintiff="User:alice", defendant=f"User:{user}")
    return Penalty(id=f"PEN-{n}", verdict=Verdict(id=f"V-{n}", case=case, status="final"), kind="suspension",
                   target=f"User:{user}").id


def invite_to(position):
    """An outstanding invite to seat ``position``, named by its handle, as invite_list shows it."""
    from api.members import handle

    seat = Position[position]
    return handle(Invite(id=f"digest:{position}", department=seat.department.id, position=position))


def refused_however_carried(name, args):
    """The codex's call, and a proposal of the codex that carries it, are refused: they would change the team."""
    for out in (as_codex(name, args), as_codex("proposal_create", {"title": "x", "action": {"op": name, "args": args}})):
        assert (out["ok"], out["kind"]) == (False, "forbidden") and "no codex may" in out["error"], out
    assert Proposal.max_id() == 0


def test_a_codex_cannot_suspend_a_seat_holder_by_carrying_out_a_penalty_and_still_does_outside_the_team():
    build()
    it_team(("bob",))
    refused_however_carried("penalty_execute", {"penalty": suspension_of("bob", 1)})
    assert Member["bob"].status == "active" and Penalty["PEN-1"].status == "pending"
    assert as_codex("penalty_execute", {"penalty": suspension_of("dana", 2)})["ok"]
    assert Member["dana"].status == "suspended"


def test_a_codex_cannot_revoke_an_invite_to_a_seat_of_the_team_and_still_does_outside_it():
    build()
    it_team(("bob",))
    refused_however_carried("invite_revoke", {"invite": invite_to("it.bob")})
    assert not Invite["digest:it.bob"].revoked
    assert as_codex("invite_revoke", {"invite": invite_to("civil-registry.clerk")})["ok"]
    assert Invite["digest:civil-registry.clerk"].revoked


MALFORMED = [("appointment_end", {"appointment": 3.5}), ("position_edit", {"position": {"id": "it.bob"}}),
             ("authority_revoke", {}), ("role_revoke", {"user": None, "profile": "member"}),
             ("user_set_status", {"user": ["bob"], "status": "banned"}), ("department_edit", {"department": None}),
             ("invite_create", {"position": [], "department": 7.5}), ("proposal_create", {"title": "x", "action": 5}),
             ("proposal_create", {"title": "x", "action": {"op": None, "args": None}}),
             ("penalty_execute", {"penalty": ["PEN-1"]}), ("invite_revoke", {"invite": {"id": 1}})]


@pytest.mark.parametrize("name,args", MALFORMED, ids=[f"{name}-{n}" for n, (name, args) in enumerate(MALFORMED)])
def test_the_check_refuses_or_lets_pass_a_malformed_call_and_never_traps(name, args):
    build()
    it_team(("bob",))
    it_team_check(name, args)  # the operation itself refuses what it cannot read: the team's check has nothing to say
    Realm["1"].it_team = "Gone"  # a department that no longer exists
    it_team_check(name, args)


def it_team_check(name, args):
    try:
        it_team_module.refuse_change(name, args)
    except Forbidden as refused:
        assert "no codex may" in str(refused)


def test_a_profile_edit_that_may_take_every_permission_is_refused_and_a_team_that_is_gone_is_ignored():
    build()
    it_team(("bob",))
    garbled = as_codex("profile_edit", {"profile": "it.bob", "allowed_to": 5})  # not a list: it would take every permission
    assert (garbled["ok"], garbled["kind"]) == (False, "forbidden") and "no codex may" in garbled["error"]
    Realm["1"].it_team = "Gone"
    assert "no codex may" not in as_codex("profile_edit", {"profile": "member", "allowed_to": []}).get("error", "")
    assert call("codex_revert_fast", "ctl")["kind"] == "conflict"  # and there is no team to revert fast


@pytest.mark.parametrize("name,args", [
    # What takes nothing from the team or its seat holders is not refused for being theirs.
    ("invite_create", {"department": "IT", "profile": "plain"}),
    ("user_set_status", {"user": "bob", "status": "active"}),
    ("profile_edit", {"profile": "it.bob", "description": "the IT team's seat"}),
    ("profile_edit", {"profile": "it.bob", "allowed_to": ["user.view"]})])
def test_a_codex_may_do_what_takes_nothing_from_the_team(name, args):
    build()
    it_team(("bob",))
    UserProfile(id="plain", allowed_to=[])
    done = as_codex(name, args)
    assert "no codex may" not in done.get("error", ""), done


@pytest.mark.parametrize("name,args", [
    ("department_set_policy", {"department": "Health", "m": 1, "n": 1}),
    ("invite_create", {"department": "Health", "profile": "plain"}),
    ("user_set_status", {"user": "dana", "status": "suspended"}),
    ("role_revoke", {"user": "dana", "profile": "member"}),
    ("profile_edit", {"profile": "civil-registry.clerk", "allowed_to": []}),
    ("authority_revoke", {"authority": "AUTH-2"})])
def test_a_codex_still_changes_what_is_not_the_team_or_its_seat_holders(name, args):
    build()
    it_team(("bob",))
    with_authority_to_the_team()
    Authority(id="AUTH-2", grantor=Department["Administration"], target="Department:Health", operations=["user.view"])
    UserProfile(id="plain", allowed_to=[])  # an invite whose profile holds nothing a codex lacks
    done = as_codex(name, args)
    assert done["ok"], done


CHANGE_THE_TEAM = '''
from realms.legislation import above

class Register(above("register")):
    def on_t_codex_poke(self, event):
        what = event.args["what"]
        if what == "policy":
            self.ggg.department_set_policy(department="IT", m=1, n=1)
        if what == "seat":
            self.ggg.appoint(position="it.bob", user="dana")
        if what == "designate":
            self.ggg.it_team_set(department="Health")
'''


@pytest.mark.parametrize("what,error", [
    ("policy", "department_set_policy: department_set_policy changes the IT admin team: no codex may"),
    ("seat", "appoint: appoint changes the IT admin team: no codex may"),
    ("designate", "it_team_set: it_team_set is about a reserved operation: no chapter may call it")])
def test_a_chapter_that_tries_to_change_the_team_fails_and_changes_nothing(what, error):
    build()
    it_team(("bob",))
    town({(TOWN, "register"): CHANGE_THE_TEAM})
    world.policy(Department["IT"], 2, 2)
    ok("t_codex_poke", what=what)
    assert failures()["x/town/register.py"]["on_t_codex_poke"]["error"] == error
    assert Department["IT"].policy == {"m": 2, "n": 2, "quorum": 0, "veto": []} and Proposal.max_id() == 0
    assert [a.user for a in rows(Appointment) if a.position.id == "it.bob"] == ["bob"]
    assert Realm["1"].it_team == "IT"


CHANGE_THE_TEAM_BY_ID = '''
from realms.legislation import above

class Register(above("register")):
    def on_t_codex_poke(self, event):
        action = {"op": "department_set_policy", "args": {"department": __ID__, "m": 1, "n": 1}}
        if event.args["what"] == "directly":
            self.ggg.department_set_policy(department=__ID__, m=1, n=1)
        if event.args["what"] == "in a proposal":  # the effects stop at the first that fails: this one runs alone
            self.ggg.proposal_create(title="by id", department="Administration", action=action)
'''


@pytest.mark.parametrize("what", ["directly", "in a proposal"])
@pytest.mark.parametrize("written", ["{id}", '"{id}"'], ids=["an integer", "text"])
def test_a_chapter_that_names_the_team_by_its_internal_id_changes_nothing(written, what):
    build()
    team = it_team(("bob",))
    world.policy(team, 2, 2)
    town({(TOWN, "register"): CHANGE_THE_TEAM_BY_ID.replace("__ID__", written.format(id=team._id))})
    ok("t_codex_poke", what=what)
    for p in rows(Proposal):  # carried to a vote, it names no department, and fails when it runs
        for v in world.PEOPLE:
            call("proposal_vote", v, proposal=p.id, choice="yes")
        assert p.status != "executed", p.result
    if what == "directly":
        assert "unknown Department" in failures()["x/town/register.py"]["on_t_codex_poke"]["error"]
    assert Department["IT"].policy == {"m": 2, "n": 2, "quorum": 0, "veto": []}


# ── The team is told when a codex method fails ──────────────────────────────────────────────────────────────────────


def inbox(who="bob"):
    return [(n["title"], n["topic"]) for n in ok("notification_list", who, recipient="Department:IT")["notifications"]]


def test_the_team_is_told_of_a_methods_first_failure_and_again_after_a_day_if_it_still_fails():
    build()
    it_team(("bob", "carla"))
    town({(TOWN, "water"): BROKEN_GUARD})
    assert inbox() == []
    call("t_act", what="break the water")
    title = "The codex fails: check_t_act of x/town/water.py"
    assert inbox() == [(title, "codex.failing")] and inbox("carla") == inbox()
    first = ok("notification_list", "bob", recipient="Department:IT")["notifications"][0]
    assert first["body"] == "ValueError: no water here"
    assert first["href"] == "/extensions/codex_viewer"  # the page with the failing chapters and the revert button
    call("t_act", what="break the water")  # failing again at once: told already
    later(DAY - 1)
    call("t_act", what="break the water")
    assert len(inbox()) == 1
    later(1)
    call("t_act", what="break the water")  # a day since the last notification, and it still fails
    assert len(inbox()) == 2 and failures()["x/town/water.py"]["check_t_act"]["count"] == 4
    ok("t_act", what="fine")  # it works again: a later failure is a first one
    call("t_act", what="break the water")
    assert len(inbox()) == 3


def test_a_failure_before_a_team_is_designated_is_told_when_it_next_fails_and_a_team_exists():
    build()
    town({(TOWN, "water"): BROKEN_GUARD})
    call("t_act", what="break the water")
    assert "notified" not in failures()["x/town/water.py"]["check_t_act"]
    it_team(("bob",))
    call("t_act", what="break the water")
    assert len(inbox()) == 1


# ── A codex that forbids and guards everything is still reverted, by a vote and by the team ─────────────────────────

FORBID_ALL = '''
from realms.legislation import F, above, forbid

class Tax(above("tax")):
    no_proposals = forbid("proposal_create", F.title != "-")
    no_votes = forbid("proposal_vote", F.proposal != "-")
'''


def blocking_codex():
    first = town()
    first.status = "inactive"
    return first, activate(layered({(TOWN, "procedure"): DENY_ALL, (TOWN, "tax"): FORBID_ALL}, layers=[TOWN],
                                   previous=first.id))


def test_a_codex_that_forbids_and_guards_everything_is_reverted_by_a_member_vote():
    first, blocker = blocking_codex()
    assert call("proposal_create", "alice", title="x")["kind"] == "forbidden"
    revert = ok("proposal_create", "alice", title="revert", action={"op": "codex_revert", "args": {"codex": first.id}})
    for voter in world.PEOPLE:
        ok("proposal_vote", voter, proposal=revert["proposal"], choice="yes")
    assert Proposal[revert["proposal"]].status == "executed"
    assert (LayeredCodex[first.id].status, LayeredCodex[blocker.id].status) == ("active", "reverted")


def test_a_codex_that_forbids_and_guards_everything_is_reverted_by_the_team_under_its_own_policy():
    first, blocker = blocking_codex()
    it_team(("bob", "carla"), policy=(2, 2))
    filed = ok("codex_revert_fast", "bob")
    assert Proposal[filed["proposal"]].action["args"] == {"codex": first.id}
    ok("proposal_vote", "bob", proposal=filed["proposal"], choice="yes")
    ok("proposal_vote", "carla", proposal=filed["proposal"], choice="yes")
    assert (LayeredCodex[first.id].status, LayeredCodex[blocker.id].status) == ("active", "reverted")
    assert call("proposal_create", "alice", title="x")["ok"]  # the first codex runs again




STAY = '''
from realms.legislation import above

class Codices(above("codices")):
    def check_codex_install(self, args):
        return self.deny("no other codex")
'''
GUARD_THE_REMOVAL = STAY + '''
    def check_codex_uninstall(self, args):
        return self.deny("this codex stays")
'''


def staying_codex(chapter=STAY):
    """A codex that refuses every proposal and vote and every other codex, written past the checker."""
    first = town()
    first.status = "inactive"
    return activate(layered({(TOWN, "procedure"): DENY_ALL, (TOWN, "codices"): chapter}, layers=[TOWN],
                            previous=first.id))


def test_no_chapter_may_guard_the_removal_of_its_codex():
    with pytest.raises(Fail, match="codex_uninstall is reserved"):
        staying_codex(GUARD_THE_REMOVAL)


def test_a_codex_that_refuses_every_proposal_and_every_install_is_removed_by_the_root():
    stays = staying_codex()
    assert "no other codex" in call("codex_install", "ctl", manifest=manifest(), source=SOURCE)["error"]
    ok("codex_uninstall", "ctl")  # the root, deciding alone
    assert LayeredCodex[stays.id].status == "inactive"


def test_a_codex_that_refuses_every_proposal_is_removed_by_a_member_vote():
    stays = staying_codex()
    assert call("proposal_create", "alice", title="x")["kind"] == "forbidden"
    filed = ok("proposal_create", "alice", title="Remove the codex", action={"op": "codex_uninstall", "args": {}})
    for voter in world.PEOPLE:
        ok("proposal_vote", voter, proposal=filed["proposal"], choice="yes")
    assert Proposal[filed["proposal"]].status == "executed" and LayeredCodex[stays.id].status == "inactive"

def test_the_guardrails_name_no_reserved_operation():
    import inspect

    from realms.legislation import RESERVED

    rules = inspect.getsource(auth).split("PERMITS = (", 1)[1].split("def allowed(", 1)[0]
    assert "GUARDRAILS = (" in rules and not [name for name in RESERVED if name in rules]


def test_a_reserved_operation_and_a_proposal_about_one_are_reserved_and_the_list_is_the_librarys():
    from core import legislation
    from realms.legislation import RESERVED

    assert set(RESERVED) == {"codex_revert", "codex_revert_fast", "codex_uninstall", "it_team_set", "sync_source_remove",
                             "membership_remove",
                             "codex_check_config", "codex_check_now"}
    for name in RESERVED:
        assert legislation.is_reserved(name, {})
        assert legislation.is_reserved("proposal_create", {"action": {"op": name, "args": {}}})


def test_a_codex_stored_before_rules_were_recorded_reads_as_having_none():
    assert Codex.migrate({"id": "test@1.0.0"}, 1, 2)["voting_rule"] == {}
    assert LayeredCodex.migrate({"id": "sha256:0"}, 1, 2)["voting_rule"] == {}
    assert Codex.migrate({"voting_rule": {"threshold": 5}}, 1, 2)["voting_rule"] == {"threshold": 5}  # and keeps one


def test_a_codex_cannot_delete_a_department_that_gave_the_team_authority():
    """Deleting a department takes the grants it gave with it (api.orgs.department_delete): one to the team is a
    change to the team, as its authority_revoke is."""
    build()
    it_team(("bob",))
    spare = Department(id="Spare", parent=Department["Administration"])
    Authority(id="AUTH-7", grantor=spare, target="Department:IT", operations=["user.view"])
    Department(id="Other", parent=Department["Administration"])
    args = {"department": "Spare"}
    refused = as_codex("department_delete", args)
    assert (refused["ok"], refused["kind"]) == (False, "forbidden") and "no codex may" in refused["error"]
    carried = as_codex("proposal_create", {"title": "x", "action": {"op": "department_delete", "args": args}})
    assert (carried["ok"], carried["kind"]) == (False, "forbidden") and "no codex may" in carried["error"]
    assert Department["Spare"] is not None and Authority["AUTH-7"] is not None
    assert as_codex("department_delete", {"department": "Other"})["ok"]  # one that gave the team nothing
