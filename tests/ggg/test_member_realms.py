"""Member realms in process (GGG's model §10): the links, the votes of member realms on both sides, how they count, and
their invoices. The other realms are scripted peers. tests/deployed/test_member_realms.py runs them between real ones."""

import fake_chain
import ggg_methods as g
import pytest
import world
from api import federation, member_realms
from core import op
from core.ratio import PERCENT
from fake_chain import peer
from ggg import (Department, FederalVote, FederalVoteLeg, Follower, Membership, MembershipVote, MemberRealm, Proposal,
                 Realm, SyncSource)
from kit import call, denied, later, ok

ME, EU, ES, FR, MT = fake_chain.SELF, "eu", "es", "fr", "mt"
VOTED = {"ok": True, "status": "active"}
SILENT = {"ok": False, "kind": "forbidden", "error": "the other realm has not voted"}
ACTION = {"op": "governance_update", "args": {"voting_threshold": 60 * PERCENT}}
QUALIFIED = {"voters": "member_realms", "at_least": {"realms": 55 * PERCENT, "population": 65 * PERCENT}}
DAY = 86400


@pytest.fixture(autouse=True)
def realm():
    world.build()
    member_realms._timer["armed"] = False


def info(*memberships, name="A realm"):
    return {"ok": True, "realm": {"name": name}, "sync_sources": [],
            "memberships": [{"realm": m, "name": m, "status": "active"} for m in memberships]}


def due():
    """Run the timers that are due now, and those they set for now; the later ones stay."""
    for _ in range(10):
        timers, fake_chain.state["timers"][:] = list(fake_chain.state["timers"]), []
        now = [cb for secs, cb in timers if secs == 0]
        fake_chain.state["timers"] += [t for t in timers if t[0] != 0]
        for cb in now:
            op.run(cb()) if hasattr(op, "run") else drive(cb())
        if not now:
            return


def drive(out):
    if hasattr(out, "send"):
        for _ in out:
            pass


# ---- The links


def test_a_membership_is_active_once_both_realms_have_voted_and_is_no_legislation_link():
    union = peer(EU, realm_info=info(), link_notify=SILENT)
    ok("membership_add", "ctl", realm=EU, name="The EU")
    assert Membership[EU].status == "requested" and SyncSource[EU] is None
    assert union.sent("link_notify") == [{"side": "member_realm", "status": "requested"}]
    assert ok("link_notify", EU, side="membership", status="requested")["status"] == "active"
    assert ok("realm_info", "alice")["memberships"] == [{"realm": EU, "name": "The EU", "status": "active"}]
    assert "already" in denied("membership_add", "ctl", realm=EU, name="Again")
    ok("membership_remove", "ctl", realm=EU)
    assert Membership[EU].status == "ended" and union.sent("link_notify")[-1]["status"]["Ended"]["by"] == ME


def test_a_realm_accepts_a_member_and_reads_its_name():
    peer(ES, realm_info=info(name="Spain"), link_notify=VOTED)
    ok("member_realm_accept", "ctl", member=ES)
    assert (MemberRealm[ES].status, MemberRealm[ES].name, Follower[ES]) == ("active", "Spain", None)
    listed = g.ggg_member_realm_list({"cursor": None, "limit": None})["Ok"]["items"]
    assert [(m["id"], m["name"], m["status"]) for m in listed] == [(ES, "Spain", {"Active": None})]
    assert "itself" in denied("member_realm_accept", "ctl", member=ME)


def test_no_realm_is_a_member_of_its_own_member():
    peer(EU, realm_info=info("hop"))
    peer("hop", realm_info=info(ME))
    assert "a cycle" in denied("membership_add", "ctl", realm=EU, name="EU") and Membership[EU] is None
    peer(EU, realm_info=info(), link_notify=SILENT)
    ok("membership_add", "ctl", realm=EU, name="EU")
    assert "a cycle" in denied("member_realm_accept", "ctl", member=EU) and MemberRealm[EU] is None


def test_only_the_capital_of_a_member_realm_reports_and_only_while_it_is_one():
    assert "link.sync" in denied("member_realm_report", "mallory", population=3)
    peer(ES, realm_info=info(), link_notify=SILENT)
    ok("member_realm_accept", "ctl", member=ES)
    assert "not active" in denied("member_realm_report", ES, population=3)
    assert "realm.data_view" in denied("federal_vote_list", ES, status="open")
    ok("link_notify", ES, side="member_realm", status="requested")
    ok("member_realm_report", ES, population=48)
    assert MemberRealm[ES].population == 48
    assert "between 0 and" in denied("member_realm_report", ES, population=-1)


# ---- The votes in the realm of realms


def union(rule=QUALIFIED, **populations):
    for key, n in populations.items():
        peer(key, realm_info=info(name=key), link_notify=VOTED)
        ok("member_realm_accept", "ctl", member=key)
        ok("member_realm_report", key, population=n)
    if rule:
        ok("quarter_configure", "ctl", rule=rule)


def propose():
    return ok("federal_vote_propose", "alice", title="A threshold of 60 %", action=ACTION, voters="member_realms")["vote"]


def leg(key, vote, outcome, yes=1, no=0, **extra):
    data = {"vote": vote, "outcome": outcome, "yes": yes, "no": no, "abstain": 0, "eligible": yes + no,
            "hash": FederalVote[vote].hash, **extra}
    return call("member_realm_report", key, population=MemberRealm[key].population, leg=data)


def threshold():
    return Realm["1"].manifest_data.get("governance", {}).get("voting_threshold")


def test_no_vote_of_member_realms_opens_before_the_realm_votes_how_it_counts():
    args = dict(title="x", action=ACTION, voters="member_realms")
    assert "no realm is an active member" in denied("federal_vote_propose", "alice", **args)
    union(rule=None, es=48)
    assert "has not voted how" in denied("federal_vote_propose", "alice", **args)
    assert "voters is" in denied("federal_vote_propose", "alice", **{**args, "voters": "everyone"})
    assert FederalVote.count() == 0


@pytest.mark.parametrize("rule, reason", [
    ({}, "must reach"), ({"at_least": {"realms": 0}}, "a share between"), ({"at_least": {"cats": 5}}, "a share between"),
    ({"more_than": {"realms": 0.5}}, "a share between"), ({"more_than": {"weight": 5}}, "needs the weights"),
    ({"more_than": {"weight": 5}, "weights": [[5, 1], [0, 2]]}, "ascending"),
    ({"more_than": {"votes": 5}, "absent": "maybe"}, "absent is one of"),
    ({"more_than": {"votes": 5}, "window": 60}, "from an hour"), ({"more_than": {"votes": 5}, "veto": 1}, "has no veto")])
def test_a_rule_that_says_nothing_or_nonsense_is_refused(rule, reason):
    assert reason in denied("quarter_configure", "ctl", rule={"voters": "member_realms", **rule})


def test_the_eus_qualified_majority_needs_the_realms_and_the_people():
    union(es=48, fr=68, mt=1)
    vote = propose()
    assert [r["id"] for r in ok("federal_vote_list", ES, caster=ES)["votes"]] == [vote]
    assert leg(ES, vote, "passed")["ok"] and leg(MT, vote, "passed")["ok"]
    assert ok("federal_vote_list", ES, caster=ES)["votes"] == []
    assert "waiting for legs from fr" in denied("federal_vote_finalize", "alice", vote=vote)
    assert leg(FR, vote, "failed")["ok"]
    due()
    assert FederalVote[vote].status == "failed" and threshold() is None  # 2 of 3 realms, with 49 of 117 people
    assert FederalVote[vote].tally["reached"]["population"] == [49, 117]

    vote = propose()
    for key, word in ((ES, "passed"), (FR, "passed"), (MT, "failed")):
        assert leg(key, vote, word)["ok"]
    due()
    assert FederalVote[vote].status == "passed" and threshold() == 60 * PERCENT
    ran = Proposal[FederalVote[vote].tally["result"]["proposal"]]
    assert (ran.status, ran.proposer, ran.tally["voters"]) == ("executed", ME, "member_realms")


def test_a_leg_is_cast_once_by_its_realm_on_the_published_vote():
    union(es=48, fr=68)
    vote = propose()
    assert "does not match" in leg(ES, vote, "passed", hash="sha256:forged")["error"]
    assert "outcome" in leg(ES, vote, "perhaps")["error"]
    assert leg(ES, vote, "failed")["ok"]
    assert "already reported" in leg(ES, vote, "passed")["error"]
    assert "no leg of FV-99" in call("member_realm_report", ES, population=1, leg={
        "vote": "FV-99", "outcome": "passed", "yes": 1, "no": 0, "abstain": 0, "eligible": 1})["error"]


def test_a_population_reported_while_a_vote_is_open_does_not_count_in_it():
    union(es=48, fr=68)
    vote = propose()
    ok("member_realm_report", ES, population=10_000)
    leg(ES, vote, "passed"), leg(FR, vote, "failed")
    due()
    assert FederalVote[vote].status == "failed" and FederalVote[vote].tally["reached"]["population"] == [48, 116]


@pytest.mark.parametrize("absent, status", [("no", "failed"), ("ignore", "passed")])
def test_a_realm_that_does_not_answer_counts_as_the_rule_says(absent, status):
    union({"voters": "member_realms", "more_than": {"realms": 50 * PERCENT}, "absent": absent}, es=48, fr=68)
    vote = propose()
    leg(ES, vote, "passed")
    later(8 * DAY)
    drive(member_realms.look())
    assert FederalVote[vote].status == status


def test_the_bundesrats_votes_go_by_population():
    rule = {"voters": "member_realms", "more_than": {"weight": 50 * PERCENT},
            "weights": [[0, 3], [2_000_000, 4], [6_000_000, 5], [7_000_000, 6]]}
    assert [member_realms.weight(rule, n) for n in (0, 700_000, 2_000_000, 2_000_001, 6_500_000, 18_000_000)] == [
        3, 3, 3, 4, 5, 6]
    union(rule, es=700_000, fr=18_000_000, mt=900_000)
    vote = propose()
    leg(ES, vote, "passed"), leg(MT, vote, "passed"), leg(FR, vote, "failed")
    due()
    assert (FederalVote[vote].status, FederalVote[vote].tally["reached"]["weight"]) == ("failed", [6, 12])  # half is not more


def test_a_realm_that_leaves_withdraws_its_open_leg_and_keeps_the_cast_one():
    union({"voters": "member_realms", "more_than": {"realms": 50 * PERCENT}}, es=48, fr=68, mt=1)
    vote = propose()
    leg(ES, vote, "passed"), leg(MT, vote, "passed")
    ended = {"Ended": {"by": FR, "at": fake_chain.now()}}
    ok("link_notify", FR, side="member_realm", status=ended)
    due()
    assert FederalVoteLeg[f"{vote}:{FR}"].status == "cancelled"
    assert (FederalVote[vote].status, FederalVote[vote].tally["realms"]) == ("passed", 2)


def test_a_cancelled_vote_is_no_longer_listed():
    union(es=48)
    vote = propose()
    ok("federal_vote_cancel", "ctl", vote=vote)
    assert ok("federal_vote_list", ES, caster=ES)["votes"] == [] and "closed" in leg(ES, vote, "passed")["error"]


# ---- The votes in the member realm


def their_vote(vid="FV-7", window=7 * DAY, **changed):
    action = {**ACTION, "title": "The EU's budget"}
    deadline = fake_chain.now() + window
    rule = {**QUALIFIED, "absent": "no", "window": window}
    return {"id": vid, "action": action, "rule": rule, "deadline": deadline, "status": "open",
            "hash": federation.freeze(action, rule, deadline), **changed}


def member_of_the_eu(*votes, **more):
    eu = peer(EU, realm_info=info(), link_notify=VOTED, federal_vote_list={"ok": True, "votes": list(votes), "next": None},
              member_realm_report={"ok": True, "member": ME}, my_invoices={"ok": True, "invoices": [], "next": None}, **more)
    if Membership[EU] is None:
        ok("membership_add", "ctl", realm=EU, name="The EU")
    due()
    return eu


def test_a_member_realm_puts_the_vote_to_its_members_and_reports_counts():
    eu = member_of_the_eu(their_vote())
    mine = MembershipVote[f"{EU}:FV-7"]
    p = Proposal[mine.proposal_id]
    assert p.title == "The EU, FV-7: The EU's budget" and p.department.is_root and "governance_update" in p.description
    assert p.deadline == mine.deadline - 2 * 3600 and p.action is None
    for who, choice in (("alice", "yes"), ("bob", "yes"), ("carla", "yes"), ("dana", "yes"), ("mallory", "no")):
        if Proposal[p.id].status == "voting":
            ok("proposal_vote", who, proposal=p.id, choice=choice)
    later(8 * DAY)
    if Proposal[p.id].status == "voting":
        ok("proposal_finalize", "ctl", proposal=p.id)
    drive(member_realms.look())
    sent = [r for r in eu.sent("member_realm_report") if r.get("leg")]
    assert len(sent) == 1 and sent[0]["leg"]["outcome"] == "passed" and sent[0]["leg"]["hash"] == mine.hash
    assert set(sent[0]["leg"]) == {"vote", "hash", "outcome", "yes", "no", "abstain", "eligible"}  # never a name
    assert threshold() is None  # the action is the EU's, not ours
    drive(member_realms.look())
    assert len([r for r in eu.sent("member_realm_report") if r.get("leg")]) == 1
    assert ok("membership_vote_list", "alice", status="reported")["votes"][0]["outcome"] == "passed"


def test_the_codex_names_the_department_that_decides(monkeypatch):
    def hook(name, context=None):
        assert (name, context["realm"], context["vote"]) == ("member_realm_vote", EU, "FV-7")
        return {"ok": True, "result": {"department": chosen[0]}}
        yield

    department = next(d for d in Department.instances() if not d.is_root)
    chosen = [department.id]
    monkeypatch.setattr(member_realms.codex, "hook", hook)
    member_of_the_eu(their_vote())
    assert Proposal[MembershipVote[f"{EU}:FV-7"].proposal_id].department.id == department.id


def test_a_vote_whose_hash_is_not_its_own_is_never_put_to_the_members():
    member_of_the_eu(their_vote(hash="sha256:other"), {"id": 5}, "nonsense", their_vote("FV-8", action={"op": 3}))
    assert MembershipVote.count() == 0 and Membership[EU].error == ""


def test_a_vote_that_ended_there_is_withdrawn_here_and_leaving_withdraws_the_rest():
    member_of_the_eu(their_vote(), their_vote("FV-8"))
    first, second = (Proposal[MembershipVote[f"{EU}:{v}"].proposal_id] for v in ("FV-7", "FV-8"))
    member_of_the_eu(their_vote("FV-8"))
    drive(member_realms.look())
    assert (Proposal[first.id].status, Proposal[second.id].status) == ("withdrawn", "voting")
    ok("membership_remove", "ctl", realm=EU)
    assert Proposal[second.id].status == "withdrawn"


def test_a_realm_that_cannot_be_reached_is_noted_and_looked_at_again():
    member_of_the_eu()
    peer(EU, federal_vote_list=fake_chain.rejects("stopped"))
    drive(member_realms.look())
    assert "stopped" in Membership[EU].error
    member_of_the_eu(their_vote())
    drive(member_realms.look())
    assert Membership[EU].error == "" and MembershipVote.count() == 1


def test_a_member_realm_reads_its_invoices_and_nobody_elses():
    union(es=48, fr=68)
    bill = dict(amount=100, items=[{"concept": "own resources", "amount": 100}], reason="budget")
    made = call("invoice_create", "ctl", payer=f"MemberRealm:{ES}", **bill)
    assert made["ok"], made
    assert [i["id"] for i in ok("my_invoices", ES)["invoices"]] == [made["invoice"]]
    assert ok("my_invoices", FR)["invoices"] == []
    assert "not yours" in denied("invoice_check", FR, invoice=made["invoice"])


def test_the_hourly_look_is_one_chain_and_starts_again_after_an_upgrade():
    hourly = lambda: [t for t in fake_chain.state["timers"] if t[1] is member_realms.tick]  # noqa: E731
    assert not hourly()
    member_realms.arm()
    assert not hourly()  # nothing to look at
    member_of_the_eu()
    member_realms.arm()
    assert len(hourly()) == 1
    fake_chain.state["timers"].clear()
    member_realms.resume()
    assert len(hourly()) == 1


def test_a_vote_that_a_quarter_could_not_open_is_put_to_all_of_them_at_the_next_look():
    from test_quarters import capital

    capital("north")
    peer("north", federation_message=fake_chain.rejects("stopped"))
    member_of_the_eu(their_vote())
    assert "stopped" in Membership[EU].error and MembershipVote.count() == 0
    peer("north", federation_message={"ok": True, "proposal": "P-1"})
    drive(member_realms.look())
    assert Membership[EU].error == ""
    own = MembershipVote[f"{EU}:FV-7"].federal_vote
    assert FederalVote[own].status == "open"
    assert FederalVote[own].action["op"] == "membership_vote_cast"
