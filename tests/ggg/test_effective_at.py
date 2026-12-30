"""A proposal with an ``effective_at`` runs its action then, not when the vote closes (realms-gos#504)."""

import fake_chain
import ggg_api
import ggg_methods
import pytest
import world
from api import setup, tasks
from core import op
from ggg import Department, Mandate, Proposal, Task, TaskSchedule, Realm
from kit import call, fire_timers, later, ok

HOUR = 3600
WEEK = 7 * 86400  # the realm's voting window until it is changed
NS = 1_000_000_000
FOUR = ("alice", "bob", "dana", "carla")  # more than half of the seven members: enough to carry a vote
ROAD_WORKS = {"op": "mandate_create", "args": {"title": "Road works"}}


def vote_yes(proposal, voters=FOUR):
    for voter in voters:
        ok("proposal_vote", voter, proposal=proposal, choice="yes")


def scheduled_proposal(effective_in=HOUR):
    """A realm-wide proposal for the road works, accepted now, to take effect ``effective_in`` seconds from now."""
    ok("governance_update", "ctl", voting_window=0)
    p = ok("proposal_create", "alice", title="Road works", action=ROAD_WORKS,
           effective_at=fake_chain.now() + effective_in)["proposal"]
    vote_yes(p)
    return p


def test_an_accepted_proposal_waits_for_its_effective_time_then_runs():
    world.build()
    p = scheduled_proposal()
    assert Proposal[p].status == "execution_scheduled" and Mandate.count() == 0
    # The run's timer, and its second one, which runs it once more if its run trapped (api.tasks.arm)
    assert [secs for secs, _ in fake_chain.state["timers"][-2:]] == [HOUR, HOUR + tasks.STUCK]
    assert "takes effect at" in call("proposal_run_scheduled", "bob", proposal=p)["error"]
    assert "no accepted action" in call("proposal_execute", "ctl", proposal=p)["error"]
    assert Mandate.count() == 0
    later(HOUR)
    fire_timers()
    assert Proposal[p].status == "executed" and Mandate.count() == 1
    assert Task[f"proposal {p}"].status == "completed"


def test_a_proposal_without_effective_at_runs_when_the_vote_closes():
    world.build()
    ok("governance_update", "ctl", voting_window=0)
    p = ok("proposal_create", "alice", title="Road works", action=ROAD_WORKS)["proposal"]
    vote_yes(p)
    assert Proposal[p].status == "executed" and Mandate.count() == 1 and Task.count() == 0


def test_the_schedule_is_armed_again_after_an_upgrade_and_runs_once():
    world.build()
    p = scheduled_proposal()
    before_upgrade = fake_chain.state["timers"]
    fake_chain.state["timers"] = []  # timers do not survive an upgrade
    later(HOUR - 60)
    setup.start()  # post_upgrade
    assert [secs for secs, _ in fake_chain.state["timers"]] == [60, 60 + tasks.STUCK]
    later(60)
    fake_chain.state["timers"] += before_upgrade  # the same step due twice
    fire_timers()
    assert Proposal[p].status == "executed" and Mandate.count() == 1
    assert call("proposal_run_scheduled", "bob", proposal=p)["status"] == "executed" and Mandate.count() == 1


def test_a_schedule_missed_during_an_upgrade_runs_at_the_next_start():
    world.build()
    p = scheduled_proposal()
    fake_chain.state["timers"] = []
    later(2 * HOUR)
    setup.start()
    fire_timers()
    assert Proposal[p].status == "executed" and Mandate.count() == 1


def test_another_proposal_stops_a_scheduled_one():
    world.build()
    p = scheduled_proposal()
    stop = ok("proposal_create", "bob", title="Stop the road works",
              action={"op": "proposal_stop", "args": {"proposal": p}})["proposal"]
    vote_yes(stop)
    assert Proposal[stop].status == "executed" and Proposal[p].status == "withdrawn"
    assert Task[f"proposal {p}"].status == "cancelled" and TaskSchedule[f"proposal {p}@1"].disabled
    later(HOUR)
    fire_timers()
    assert Mandate.count() == 0 and Proposal[p].status == "withdrawn"
    assert "withdrawn" in call("proposal_stop", "ctl", proposal=p)["error"]


def test_a_departments_proposal_cannot_stop_a_realm_wide_scheduled_one():
    """The vote of a few seats must not undo the realm's: the stop is governed by the department the stopped proposal
    is scoped to (ggg I-GOV-8), which here is the root."""
    world.build()
    p = scheduled_proposal()
    out = call("proposal_create", "carla", title="Stop it", department="Infrastructure",
               action={"op": "proposal_stop", "args": {"proposal": p}})
    assert not out["ok"] and out["kind"] == "forbidden" and "only a realm-wide proposal" in out["error"]
    assert Proposal.count() == 1 and Proposal[p].status == "execution_scheduled"


def test_a_realm_wide_proposal_stops_a_departments_scheduled_one():
    world.build()
    ok("governance_update", "ctl", voting_window=0)
    crew = {"op": "department_create", "args": {"department": "Crew", "parent": "Infrastructure"}}
    scheduled = ok("proposal_create", "carla", title="Crew", department="Infrastructure", action=crew,
                   effective_at=fake_chain.now() + HOUR)["proposal"]
    ok("proposal_vote", "carla", proposal=scheduled, choice="yes")
    assert Proposal[scheduled].status == "execution_scheduled"
    stop = ok("proposal_create", "alice", title="Stop it",
              action={"op": "proposal_stop", "args": {"proposal": scheduled}})["proposal"]
    vote_yes(stop)
    assert Proposal[stop].status == "executed" and Proposal[scheduled].status == "withdrawn"
    later(HOUR)
    fire_timers()
    assert Department["Crew"] is None


@pytest.mark.parametrize("effective_at", [1_790_003_600.5, "1790003600", True, [1_790_003_600]],
                         ids=["a fraction", "a string", "a bool", "a list"])
def test_effective_at_is_whole_seconds_or_the_proposal_is_refused(effective_at):
    world.build()
    out = call("proposal_create", "alice", title="Road works", action=ROAD_WORKS, effective_at=effective_at)
    assert not out["ok"] and out["kind"] == "invalid_argument" and "whole seconds" in out["error"]
    assert Proposal.count() == 0


def test_a_past_effective_at_is_refused_at_creation_but_the_present_second_is_not():
    world.build()
    now = fake_chain.now()
    for past in (now - 1, now - HOUR):
        out = call("proposal_create", "alice", title="Road works", action=ROAD_WORKS, effective_at=past)
        assert not out["ok"] and out["kind"] == "invalid_argument" and "in the past" in out["error"]
    out = call("proposal_create", "alice", title="Road works", action=ROAD_WORKS, effective_at=-1)  # no time at all
    assert not out["ok"] and out["kind"] == "invalid_argument" and "between 0 and" in out["error"]
    assert Proposal.count() == 0
    ok("proposal_create", "alice", title="Road works", action=ROAD_WORKS, effective_at=now)
    ok("proposal_create", "alice", title="Road works", action=ROAD_WORKS, effective_at=0)  # 0: no time stated
    assert Proposal.count() == 2


def test_a_motion_with_an_effective_at_stays_accepted():
    world.build()
    ok("governance_update", "ctl", voting_window=0)
    p = ok("proposal_create", "alice", title="A resolution", effective_at=fake_chain.now() + HOUR)["proposal"]
    vote_yes(p)
    assert Proposal[p].status == "accepted" and Task.count() == 0


def test_an_action_that_cannot_be_scheduled_is_recorded_failed_and_the_deciding_vote_counts():
    world.build()
    ok("governance_update", "ctl", voting_window=0)
    p = ok("proposal_create", "alice", title="Road works", action=ROAD_WORKS,
           effective_at=fake_chain.now() + HOUR)["proposal"]
    Task(name=f"proposal {p}", metadata='{"creator": "somebody"}', status="pending")  # as no operation can make it
    vote_yes(p, FOUR[:3])
    assert ok("proposal_vote", "carla", proposal=p, choice="yes")["ok"]  # the deciding vote is counted, and said so
    assert Proposal[p].status == "failed" and TaskSchedule.count() == 0
    assert "the action cannot be scheduled" in Proposal[p].result["error"]
    assert "carla" in [v.voter for v in Proposal[p].votes]
    assert "no accepted action" in call("proposal_execute", "ctl", proposal=p)["error"]
    assert Mandate.count() == 0


def test_a_stop_passes_even_when_the_task_is_gone():
    world.build()
    p = scheduled_proposal()
    Task[f"proposal {p}"].delete()
    assert ok("proposal_stop", "ctl", proposal=p)["status"] == "withdrawn"
    assert Proposal[p].status == "withdrawn"


def test_nobody_creates_a_task_named_like_the_realms_own():
    world.build()
    scheduled_proposal()
    steps = [{"op": "notification_send", "args": {"recipient": "Department:Finance", "title": "x"}}]
    for name in ("proposal P-1", "proposal P-99", "proposal "):
        assert "realm's own" in call("task_create", "ctl", name=name, steps=steps)["error"]
    assert Task["proposal P-99"] is None


@pytest.mark.parametrize("name, args", [
    ("task_edit", {"steps": []}),
    ("task_cancel", {}),
    ("task_delete", {}),
    ("task_run", {}),
    ("task_add_schedule", {"run_at": 1}),
    ("task_reschedule", {"at": 1}),
], ids=lambda value: value if isinstance(value, str) else "")
def test_nobody_changes_the_realms_own_task_not_even_an_admin(name, args):
    world.build()
    p = scheduled_proposal()
    out = call(name, "ctl", task=f"proposal {p}", **args)
    assert not out["ok"] and out["kind"] == "forbidden" and "realm's own" in out["error"]
    assert Task[f"proposal {p}"].status == "pending" and not TaskSchedule[f"proposal {p}@1"].disabled
    later(HOUR)
    fire_timers()
    assert Proposal[p].status == "executed" and Mandate.count() == 1


def test_only_a_proposal_waiting_for_its_time_can_be_stopped():
    world.build()
    p = ok("proposal_create", "alice", title="x")["proposal"]
    assert "only a proposal waiting" in call("proposal_stop", "ctl", proposal=p)["error"]


def test_a_vote_that_ends_after_effective_at_expires_and_runs_nothing():
    world.build()
    p = ok("proposal_create", "alice", title="Road works", action=ROAD_WORKS,
           effective_at=fake_chain.now() + HOUR)["proposal"]
    vote_yes(p)
    assert Proposal[p].status == "voting"  # the realm's voting window is a week long
    later(8 * 86400)
    assert ok("proposal_finalize", "ctl", proposal=p)["status"] == "expired"
    assert Mandate.count() == 0 and Task.count() == 0
    assert "no accepted action" in call("proposal_execute", "ctl", proposal=p)["error"]


def test_a_deciding_vote_after_effective_at_expires_the_proposal():
    world.build()
    ok("governance_update", "ctl", voting_window=0)
    p = ok("proposal_create", "alice", title="Road works", action=ROAD_WORKS,
           effective_at=fake_chain.now() + HOUR)["proposal"]
    vote_yes(p, FOUR[:3])
    later(HOUR + 1)
    assert ok("proposal_vote", "carla", proposal=p, choice="yes")["status"] == "expired"
    fire_timers()
    assert Mandate.count() == 0 and Task.count() == 0


def carried_week_long_vote(effective_in):
    """A proposal for the road works that four voters carry; the realm's week-long vote stays open to its deadline."""
    p = ok("proposal_create", "alice", title="Road works", action=ROAD_WORKS,
           effective_at=fake_chain.now() + effective_in)["proposal"]
    vote_yes(p)
    assert Proposal[p].status == "voting"
    return p


def close_late(how):
    """The realm closes a vote after its deadline: its timer fires, or an upgrade arms it again, whenever it can."""
    if how == "upgrade":
        fake_chain.state["timers"] = []
        setup.start()
    fire_timers()


@pytest.mark.parametrize("how", ["timer", "upgrade"])
def test_a_vote_that_ended_before_effective_at_is_accepted_and_runs_at_once_when_closed_after_it(how):
    world.build()
    p = carried_week_long_vote(WEEK + HOUR)  # the vote ends an hour before the action is due
    later(WEEK + 2 * HOUR)  # and the realm closes it an hour after
    close_late(how)
    assert Proposal[p].status == "executed" and Mandate.count() == 1 and Task.count() == 0


def test_a_vote_that_ended_before_effective_at_and_is_finalized_after_it_runs_at_once():
    world.build()
    p = carried_week_long_vote(WEEK + HOUR)
    later(WEEK + 2 * HOUR)
    out = ok("proposal_finalize", "ctl", proposal=p)  # as GGG does (I-GOV-7): the time has come, nothing to wait for
    assert out["status"] == "executed" and out["result"]["ok"]
    assert Mandate.count() == 1 and Task.count() == 0
    assert "no accepted action" in call("proposal_execute", "ctl", proposal=p)["error"]


def test_a_vote_that_ended_before_effective_at_and_is_finalized_before_it_is_scheduled():
    world.build()
    p = carried_week_long_vote(WEEK + 2 * HOUR)
    later(WEEK + HOUR)  # the deadline has passed, the time has not come
    assert ok("proposal_finalize", "ctl", proposal=p)["status"] == "execution_scheduled"
    assert Mandate.count() == 0
    later(HOUR)
    fire_timers()
    assert Proposal[p].status == "executed" and Mandate.count() == 1


def test_a_vote_that_everyone_has_voted_in_ends_then_even_when_a_week_was_open():
    world.build()
    p = ok("proposal_create", "alice", title="Road works", action=ROAD_WORKS)["proposal"]
    assert Proposal[p].deadline - Proposal[p].opens_at == WEEK
    vote_yes(p, ("alice", "bob", "dana", "carla", "dr-ana", "elena"))
    assert Proposal[p].status == "voting" and Mandate.count() == 0
    assert ok("proposal_vote", "mallory", proposal=p, choice="no")["status"] == "executed"  # the seventh vote ends it
    assert Mandate.count() == 1
    for voter in ("alice", "mallory"):  # no vote is accepted or replaced after the end
        out = call("proposal_vote", voter, proposal=p, choice="no")
        assert not out["ok"] and out["kind"] == "conflict" and "not open for voting" in out["error"], out
    assert Proposal[p].tally["yes"] == 6 and Proposal[p].tally["no"] == 1


def test_a_vote_that_everyone_has_voted_against_is_rejected_at_the_last_vote():
    world.build()
    p = ok("proposal_create", "alice", title="Road works", action=ROAD_WORKS)["proposal"]
    for voter in world.PEOPLE:
        ok("proposal_vote", voter, proposal=p, choice="no")
    assert Proposal[p].status == "rejected" and Mandate.count() == 0


def test_a_department_vote_everyone_has_voted_in_ends_though_its_outcome_was_never_certain():
    world.build()
    world.policy(Department["Civil Registry"], 2, 3)  # two approvals; its two members are dana and bob
    action = {"op": "department_set_policy", "args": {"department": "Civil Registry", "m": 1, "n": 1}}
    p = ok("proposal_create", "dana", title="One approval", department="Civil Registry", action=action)["proposal"]
    ok("proposal_vote", "dana", proposal=p, choice="yes")
    assert Proposal[p].status == "voting"
    # A second approval is still within reach (bob could have said yes), but nobody is left to vote: the vote ends
    # as everyone has voted, where it used to stay open to its deadline.
    ok("proposal_vote", "bob", proposal=p, choice="abstain")
    assert Proposal[p].status == "rejected" and Department["Civil Registry"].policy["m"] == 2


def test_a_vote_everyone_has_voted_in_after_effective_at_expires():
    world.build()
    p = ok("proposal_create", "alice", title="Road works", action=ROAD_WORKS, effective_at=fake_chain.now() + HOUR)["proposal"]
    vote_yes(p, ("alice", "bob", "dana", "carla", "dr-ana", "elena"))
    later(2 * HOUR)  # the time the action was due has passed
    assert ok("proposal_vote", "mallory", proposal=p, choice="yes")["status"] == "expired"
    assert Mandate.count() == 0


@pytest.mark.parametrize("how", ["timer", "upgrade"])
def test_a_vote_that_ends_after_effective_at_expires_however_late_it_is_closed(how):
    world.build()
    p = carried_week_long_vote(HOUR)  # the vote ends six days after the action is due
    later(WEEK + 2 * HOUR)
    close_late(how)
    assert Proposal[p].status == "expired" and Mandate.count() == 0 and Task.count() == 0


def test_a_vote_that_ends_at_effective_at_is_in_time_even_when_closed_after_it():
    world.build()
    p = carried_week_long_vote(WEEK)  # the deadline and effective_at are the same second
    later(WEEK + 1)  # the deadline timer fires a second late
    fire_timers()
    assert Proposal[p].status == "executed" and Mandate.count() == 1


def test_a_departments_early_close_before_effective_at_is_scheduled_though_its_deadline_comes_later():
    world.build()
    crew = {"op": "department_create", "args": {"department": "Infrastructure crew", "parent": "Infrastructure"}}
    p = ok("proposal_create", "carla", title="crew", department="Infrastructure", action=crew,
           effective_at=fake_chain.now() + HOUR)["proposal"]
    assert Proposal[p].deadline > Proposal[p].effective_at
    assert ok("proposal_vote", "carla", proposal=p, choice="yes")["status"] == "execution_scheduled"
    assert Department["Infrastructure crew"] is None
    later(HOUR)
    fire_timers()  # the proposal's deadline timer does nothing: it is settled
    assert Proposal[p].status == "executed" and Department["Infrastructure crew"].parent.id == "Infrastructure"


def test_a_proposal_voted_down_stays_rejected_after_effective_at():
    world.build()
    p = ok("proposal_create", "alice", title="Road works", action=ROAD_WORKS,
           effective_at=fake_chain.now() + HOUR)["proposal"]
    later(8 * 86400)
    assert ok("proposal_finalize", "ctl", proposal=p)["status"] == "rejected"


def test_a_time_with_a_fraction_of_a_second_is_rounded_up_so_it_never_runs_early():
    world.build()
    ok("governance_update", "ctl", voting_window=0)
    at = fake_chain.now() + HOUR

    def seconds(ns):
        args = ggg_api.to_realms({"title": "x", "description": "", "effective_at": ns}, "ProposalCreateArgs")
        return args["effective_at"]

    assert (seconds(at * NS), seconds(at * NS + 1), seconds(at * NS + NS // 2)) == (at, at + 1, at + 1)
    half_past = seconds(at * NS + NS // 2)
    p = ok("proposal_create", "alice", title="Road works", action=ROAD_WORKS, effective_at=half_past)["proposal"]
    vote_yes(p)
    later(HOUR)  # the second the time falls in
    assert "takes effect at" in call("proposal_run_scheduled", "bob", proposal=p)["error"] and Mandate.count() == 0
    later(1)
    assert ok("proposal_run_scheduled", "bob", proposal=p)["status"] == "executed" and Mandate.count() == 1


def test_other_times_are_still_rounded_down():
    """A time something must not outlast, an expiry, would be stretched by a second if rounded up."""
    assert ggg_api.to_realms({"expires_at": 5 * NS + NS // 2}, "Invite")["expires_at"] == 5


def test_the_listing_and_the_proposal_show_effective_at():
    world.build()
    p = scheduled_proposal()
    at = Proposal[p].effective_at
    assert ok("proposal_list", "alice", status="execution_scheduled")["proposals"][0]["effective_at"] == at
    assert ok("proposal_get", "alice", proposal=p)["proposal"]["effective_at"] == at


def stop_by_ggg(proposal, caller="ctl"):
    """``ggg_proposal_stop``, run to its reply as the canister drives its generator."""
    fake_chain.state["caller"] = caller
    return op.run(ggg_methods.ggg_proposal_stop(proposal))


def test_ggg_proposal_stop_replies_done_without_an_id_when_it_applies_at_once():
    world.build()
    p = scheduled_proposal()
    assert stop_by_ggg(p) == {"Ok": {"Done": None}}  # it creates no record, so there is no id to give
    assert Proposal[p].status == "withdrawn"
    assert "Conflict" in stop_by_ggg(p)["Err"]  # only a proposal waiting for its time can be stopped


def test_ggg_proposal_stop_replies_proposed_with_the_new_proposals_id_under_a_voting_policy():
    world.build()
    p = scheduled_proposal()
    world.policy(Department["Administration"], 2, 3)
    Realm["1"].status = "alpha"  # launched: the root decides by its policy, which in setup it does not
    out = stop_by_ggg(p)
    stop = out["Ok"]["Proposed"]
    assert stop != p and Proposal[stop].action == {"op": "proposal_stop", "args": {"proposal": p}}
    assert Proposal[stop].department.id == "Administration" and Proposal[p].status == "execution_scheduled"
    for voter in FOUR:
        ok("proposal_vote", voter, proposal=stop, choice="yes")
    assert Proposal[stop].status == "executed" and Proposal[p].status == "withdrawn"


def test_a_stop_proposal_that_runs_after_its_target_is_no_longer_scheduled_fails():
    world.build()
    p = scheduled_proposal()
    world.policy(Department["Administration"], 2, 3)
    Realm["1"].status = "alpha"  # launched: the root decides by its policy, which in setup it does not
    stop = stop_by_ggg(p)["Ok"]["Proposed"]
    later(HOUR)
    fire_timers()  # the scheduled proposal runs first
    assert Proposal[p].status == "executed"
    for voter in FOUR:
        ok("proposal_vote", voter, proposal=stop, choice="yes")
    assert Proposal[stop].status == "failed" and "only a proposal waiting" in Proposal[stop].result["error"]
