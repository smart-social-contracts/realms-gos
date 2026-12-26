"""What an operation keeps secret (``secret=``), such as an invite's code, is in its caller's own reply alone: a
proposal that carries the call, the audit log, a task's runs and an export keep and show none of it (GGG, Private
content: "the audit log leaves out secrets such as invite codes"; an invite's code "is returned only this once")."""
import json

import fake_chain
import world
from api.members import digest, handle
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
        for entity in ("Proposal", "Event", "Invite"):
            assert secret not in json.dumps(ok("realm_export", "ctl", entity=entity, count=500))
    exported = ok("realm_export", "ctl", entity="Invite", count=500)["rows"]
    assert handle(Invite["id", digest(CODE)]) in [row["id"] for row in exported]  # by its handle, as invite_list
    listed = ok("invite_list", "dana")
    assert handle(Invite["id", digest(CODE)]) in [i["id"] for i in listed["invites"]]  # managers find it
    assert digest(CODE) not in json.dumps(listed)  # by its handle: nothing a guess of the code can be tried against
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


def test_nothing_an_invite_manager_reads_names_the_digest_of_a_code():
    """An invite is shown, revoked and mailed by its handle: invite_create's reply, invite_list, invite_revoke's reply,
    GGG's Invite records and a registration letter's census record name it so, and a code chosen by a person cannot be
    tried against what they show. A caller that kept the digest from before still revokes by it."""
    import ggg_api
    import ggg_methods as g

    world.build()
    made = ok("invite_create", "dana", code="WINTER-CLERKS-2027-XYZ", max_uses=2)["invite"]
    secret = digest("WINTER-CLERKS-2027-XYZ")
    assert made["id"] == handle(Invite["id", secret]) and made["id"].startswith("IN-")
    shown = [json.dumps(ok("invite_list", "dana")), json.dumps(ggg_api.to_ggg(secret, "Invite")),
             json.dumps(ggg_api.to_ggg({"id": made["id"]}, "InvitePage"))]
    fake_chain.state["caller"] = "dana"
    shown.append(repr(g.ggg_invite_list({"cursor": None, "limit": None})))
    assert all(secret not in text for text in shown), shown
    assert ok("invite_revoke", "dana", invite=made["id"]) == {"ok": True, "invite": made["id"]}
    assert Invite["id", secret].revoked
    other = ok("invite_create", "dana", code="SPRING-CLERKS-2027-XYZ")["invite"]
    assert ok("invite_revoke", "dana", invite=digest("SPRING-CLERKS-2027-XYZ"))["invite"] == other["id"]
    assert "unknown Invite" in call("invite_revoke", "dana", invite="IN-999")["error"]

