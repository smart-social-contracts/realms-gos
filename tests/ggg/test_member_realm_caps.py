"""The votes of member realms a realm holds open at once are capped as its federal votes are (federation.OPEN_MOST). And a
look whose message traps, which takes the end of its wait with it (the IC undoes the message, its heap included), does
not end the looks: the next request sets one again, the hourly tick's at the latest."""

import copy

import fake_chain
from api import federation, member_realms
from kit import call, later
from test_member_realm_looks import member_of_the_eu, run_timers
from test_member_realms import ACTION, TERMS, propose, realm, union  # noqa: F401  the realm fixture
from test_task_traps import message


def test_no_more_votes_of_member_realms_are_open_at_once_than_OPEN_MOST(monkeypatch):
    monkeypatch.setattr(federation, "OPEN_MOST", 3)
    union({**TERMS, "more_than": {"realms": 0}}, es=48)
    for _ in range(3):
        propose()
    out = call("federal_vote_propose", "alice", title="One more", action=ACTION, voters="member_realms")
    assert not out["ok"] and "the most it holds at once" in out["error"]


def as_a_message_that_may_trap(cb):
    """One message: when it traps, the IC undoes it, its heap too (test_task_traps.message undoes the rows)."""
    heap = copy.deepcopy(member_realms._looks)
    if not message(cb):
        member_realms._looks.clear()
        member_realms._looks.update(heap)


def test_a_look_whose_message_traps_does_not_end_the_looks(monkeypatch):
    eu = member_of_the_eu()
    looked = len(eu.sent("federal_vote_list"))
    real = member_realms.look
    monkeypatch.setattr(member_realms, "look", lambda: fake_chain.trap("the look traps"))
    later(member_realms.LOOK_PAUSE)
    member_realms.request_look()
    timers, fake_chain.state["timers"][:] = list(fake_chain.state["timers"]), []
    for secs, cb in timers:
        if secs == 0:
            as_a_message_that_may_trap(cb)
        else:
            fake_chain.state["timers"].append((secs, cb))
    assert member_realms._looks["set"]  # the trap took the end of its wait with it
    monkeypatch.setattr(member_realms, "look", real)
    run_timers(member_realms.HOUR)  # the hourly tick asks again, and the lost look is set once more
    assert len(eu.sent("federal_vote_list")) == looked + 1
