"""codex_task_run is public, and runs only as the realm's scheduler: origin task, the realm as caller. No other way in
makes it: a member's own task, a vote, a power of attorney, an extension's backend, a layered chapter or a codex's
effect, nor an edit of the realm's own task of a codex function."""

import json

import fake_chain
import pytest
from core import legislation, op, poa
from kit import call, denied, fire_timers, ok
from test_codex import build
from test_codex_tasks import NAME, install, titles


def direct(origin, user, declared=()):
    fake_chain.state["caller"] = user
    return json.loads(op.run(op.dispatch("codex_task_run", json.dumps({"hook": "tick"}), origin=origin, signer=user,
                                         declared=declared)))


@pytest.mark.parametrize("origin, user, declared", [("extension", "alice", ("codex_task_run",)),
                                                    ("extension", fake_chain.SELF, ("codex_task_run",)),
                                                    ("codex", fake_chain.SELF, ("codex_task_run",)),
                                                    ("replay", fake_chain.SELF, ()),
                                                    ("task", "alice", ())])
def test_no_caller_but_the_realms_scheduler_runs_a_codex_function(origin, user, declared):
    build()
    install()
    out = direct(origin, user, declared)
    assert not out["ok"], out
    assert titles() == []  # the function did not run


def test_a_vote_carrying_it_runs_nothing():
    from test_codex import vote_through

    build()
    install()
    filed = ok("proposal_create", "alice", title="Run it", action={"op": "codex_task_run", "args": {"hook": "tick"}})
    if filed.get("proposal"):
        try:
            vote_through(filed["proposal"])
        except AssertionError:
            pass  # the replay refused it: the proposal did not execute
    assert titles() == []


def test_no_chapter_nor_codex_makes_it_and_no_delegate_holds_it():
    assert "no codex makes it" in legislation.refused_effect("codex_task_run", {"hook": "tick"})
    assert poa.row("codex_task_run")[0] == "none"  # no tier: no power of attorney covers it


@pytest.mark.parametrize("name, args", [("task_edit", {"steps": [{"op": "user_list", "args": {}}]}),
                                        ("task_run", {}), ("task_delete", {}), ("task_cancel", {}),
                                        ("task_reschedule", {"every": 3600})])
def test_nobody_edits_or_runs_the_realms_own_task_of_a_codex_function(name, args):
    build()
    install()
    fire_timers()
    before = titles()
    assert "the realm's own" in denied(name, "ctl", task=NAME, **args)
    assert titles() == before
