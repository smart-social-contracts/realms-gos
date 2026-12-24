"""What an operation keeps secret (``secret=``), such as an invite's code, is in its caller's own reply alone: a
proposal that carries the call, the audit log, a task's runs and an export keep and show none of it (GGG, Private
content: "the audit log leaves out secrets such as invite codes"; an invite's code "is returned only this once")."""
import json

import fake_chain
import world
from api.members import digest
from ggg import Event, Invite, Proposal, Realm
from kit import call, fire_timers, later, ok

CODE = "CLRK-2027-Q9XT-04HB"  # as many letters and digits as a code the realm draws
VOTERS = ("alice", "bob", "carla", "dana", "dr-ana", "elena", "mallory")


def voted_invite(code=CODE):
    """A launched realm votes an invite for 50 newcomers, filed by Dana with the code she chose. Returns the
    proposal."""
    world.build()
    Realm["1"].status = "beta"
    p = ok("proposal_create", "dana", title="Invite the new clerks",
           action={"op": "invite_create", "args": {"profile": "member", "max_uses": 50, "code": code}})["proposal"]
    for voter in VOTERS:
        ok("proposal_vote", voter, proposal=p, choice="yes")
    later(8 * 86400)
    fire_timers()
    return p


def test_a_voted_invite_shows_its_code_to_nobody_and_works_for_whom_its_proposer_gives_it():
    p = voted_invite()
    assert Proposal[p].status == "executed"
    shown = ok("proposal_get", fake_chain.ANONYMOUS, proposal=p)["proposal"]
    assert shown["action"]["args"] == {"profile": "member", "max_uses": 50}
    assert shown["result"] == {"ok": True, "invite": {}}  # neither the code nor its digest, the invite's id
    for secret in (CODE, digest(CODE)):
        assert secret not in json.dumps(Proposal[p].result) and secret not in json.dumps(shown)
        assert secret not in json.dumps(ok("proposal_run_scheduled", fake_chain.ANONYMOUS, proposal=p))
        assert secret not in json.dumps(ok("events", "ctl"))
        for entity in ("Proposal", "Event"):
            assert secret not in json.dumps(ok("realm_export", "ctl", entity=entity, count=500))
    assert Invite[digest(CODE)] in [Invite[i["id"]] for i in ok("invite_list", "dana")["invites"]]  # managers find it
    assert ok("realm_join", "newcomer", code=CODE)  # the code Dana hands on still opens the realm


def test_a_proposal_carries_an_invite_only_with_a_code_as_long_as_one_the_realm_draws():
    world.build()
    Realm["1"].status = "beta"
    for args in ({}, {"code": "CLERK-2027"}, {"code": "----------------------"}):
        refused = call("proposal_create", "dana", title="Invite the new clerks",
                       action={"op": "invite_create", "args": {"profile": "member", "max_uses": 50, **args}})
        assert not refused["ok"] and "at least 16 letters and digits" in refused["error"]
    assert Proposal.count() == 0
    assert ok("invite_create", "dana", code="CLERK-2027")  # in person, the code is the caller's own choice


def test_an_invite_made_in_person_still_returns_its_code_once():
    world.build()
    made = ok("invite_create", "dana", profile="member")["invite"]
    assert made["code"] and made["code"] not in json.dumps(ok("events", "ctl"))


def test_a_proposal_or_event_stored_by_an_earlier_release_shows_no_secret():
    p = voted_invite()
    row = Proposal[p]
    row.result = {**row.result, "invite": {"id": digest(CODE), "code": CODE}}  # as an earlier release kept it
    Event(id=str(Event.max_id() + 1), op="proposal_create", user="dana", by="dana", origin="user",
          args={"title": "Invite", "action": row.action}, result={"proposal": p}, at=fake_chain.now())
    for secret in (CODE, digest(CODE)):
        assert secret not in json.dumps(ok("proposal_get", fake_chain.ANONYMOUS, proposal=p))
        assert secret not in json.dumps(ok("events", "ctl"))
        for entity in ("Proposal", "Event"):
            assert secret not in json.dumps(ok("realm_export", "ctl", entity=entity, count=500))


def test_a_task_that_makes_an_invite_keeps_no_code_in_its_runs():
    world.build()
    ok("task_create", "ctl", name="welcome", steps=[{"op": "invite_create", "args": {"code": "TASK-CODE"}}])
    ok("task_run", "ctl", task="welcome")
    runs = ok("task_logs", "ctl", task="welcome")["runs"]
    assert runs[0]["status"] == "completed" and "TASK-CODE" not in json.dumps(runs)
    assert "TASK-CODE" not in json.dumps(ok("task_list", "ctl"))
