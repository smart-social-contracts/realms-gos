"""Member realms in process (GGG's model §10): the links, the votes of member realms on both sides, how they count, and
their invoices. The other realms are scripted peers. tests/deployed/test_member_realms.py runs them between real ones."""

import fake_chain
import ggg_methods as g
import pytest
import world
from api import federation, member_realms, proposals
from core import op
from core.ratio import PERCENT
from fake_chain import peer
from ggg import (Department, FederalVote, FederalVoteLeg, Follower, Fund, Membership, MembershipVote, MemberRealm, Proposal,
                 Realm, SyncSource)
from kit import call, denied, later, ok

ME, EU, ES, FR, MT = fake_chain.SELF, "eu", "es", "fr", "mt"
VOTED = {"ok": True, "status": "active"}
SILENT = {"ok": False, "kind": "forbidden", "error": "the other realm has not voted"}
ACTION = {"op": "governance_update", "args": {"voting_threshold": 60 * PERCENT}}
DAY = 86400
TERMS = {"voters": "member_realms", "absent": "no", "window": 7 * DAY}
QUALIFIED = {**TERMS, "at_least": {"realms": 55 * PERCENT, "population": 65 * PERCENT}}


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
            out = cb()
            if out is not None:  # a timer that is no generator has done its work
                op.run(out) if hasattr(op, "run") else drive(out)
        if not now:
            return


def drive(out):
    if hasattr(out, "send"):
        for _ in out:
            pass


def looked():
    """A look, and the visits it sets, each of one membership in a message of its own (member_realms.visit_alone)."""
    drive(member_realms.look())
    due()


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
    ({"more_than": {"votes": 5}, "absent": None}, "absent is one of"), ({"more_than": {"votes": 5}, "window": None}, "from an hour"),
    ({"more_than": {"votes": 5}, "window": 60}, "from an hour"), ({"more_than": {"votes": 5}, "veto": 1}, "has no veto"),
    ({"more_than": {"votes": 5}, "decided_by": "codex"}, "has no decided_by")])
def test_a_rule_that_says_nothing_or_nonsense_is_refused(rule, reason):
    """``absent`` and ``window`` among it: how long a vote is open and what an absent realm counts as is the realm's to say."""
    stated = {k: v for k, v in {**TERMS, **rule}.items() if v is not None}
    assert reason in denied("quarter_configure", "ctl", rule=stated)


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
    union({**TERMS, "more_than": {"realms": 50 * PERCENT}, "absent": absent}, es=48, fr=68)
    vote = propose()
    leg(ES, vote, "passed")
    later(8 * DAY)
    looked()
    assert FederalVote[vote].status == status


@pytest.mark.parametrize("absent, status", [("no", "failed"), ("ignore", "passed"), ("wait", "passed")])
def test_a_leg_after_the_deadline_counts_only_when_the_rule_waits(absent, status):
    """The vote stays open until the hourly look ends it, and France's word, ten minutes late, comes before."""
    union({**TERMS, "more_than": {"realms": 50 * PERCENT}, "absent": absent}, es=48, fr=68)
    vote = propose()
    assert leg(ES, vote, "passed")["ok"]
    later(7 * DAY + 600)
    late = leg(FR, vote, "failed" if absent == "ignore" else "passed")
    assert late["ok"] if absent == "wait" else "after its deadline" in late["error"]
    looked()
    due()
    assert FederalVote[vote].status == status


# ---- A codex that decides which votes pass

SPAIN_AND_ONE_MORE = '''
from ggg_sdk import hook

@hook
def federal_vote_outcome(asked):
    legs, yes = asked["legs"], [each["realm"] for each in asked["legs"] if each["outcome"] == "passed"]
    assert asked["action"]["op"] == "governance_update" and asked["tally"]["realms"] == len(legs)
    assert [(each["realm"], each["name"], each["population"], each["member"], each["yes"]) for each in legs] == [
        ("es", "es", 48, True, 1), ("fr", "fr", 68, True, 1), ("mt", "mt", 1, True, 1)]
    return "es" in yes and len(yes) > 1 or "it takes Spain and one more"
'''


def governed_by(source=None, chapter=None):
    """The realm of realms runs a codex of one kind or the other, which says which votes of its members pass."""
    from test_installs import change_list, install

    if source:
        Realm["1"].require_marketplace_approval = False
        ok("codex_install", "ctl", manifest={"id": "union", "version": "1.0.0", "codex_api_version": 2, "capabilities": ["fund_create"],
                                             "hooks": ["federal_vote_outcome"]}, source=source)
    else:
        install(change_list({"arcadia/foreign": chapter.encode()}))


CHAPTER = '''
from realms.legislation import above

class Foreign(above("foreign")):
    def compute_federal_vote_finalize(self, vote, action, legs, tally):
        yes = [each.realm for each in legs if each.outcome == "passed"]
        return "es" in yes and len(yes) > 1 or "it takes Spain and one more"
'''


@pytest.mark.parametrize("codex", [{"source": SPAIN_AND_ONE_MORE}, {"chapter": CHAPTER}], ids=["one file", "layered"])
def test_the_codex_decides_which_votes_pass(codex):
    governed_by(**codex)
    union(TERMS, es=48, fr=68, mt=1)
    for words, status in (((ES, MT), "passed"), ((FR, MT), "failed")):
        vote = propose()
        assert FederalVote[vote].rule["decided_by"] == "codex"  # published with the vote, and part of its hash
        for key in (ES, FR, MT):
            assert leg(key, vote, "passed" if key in words else "failed")["ok"]
        due()
        assert FederalVote[vote].status == status
        assert FederalVote[vote].tally.get("reason") == (None if status == "passed" else "it takes Spain and one more")
    assert threshold() == 60 * PERCENT


@pytest.mark.parametrize("body, reason", [
    ("    1 // 0", "ZeroDivisionError"), ("    return {'passed': True}", "did not pass it"), ("    return 1", "did not pass it"),
    ("    realm.effect('fund_create', fund='CHEST', name='Chest')\n    return True", "it only answers")])
def test_a_codex_that_fails_to_decide_passes_nothing(body, reason):
    governed_by("from ggg_sdk import hook, realm\n\n@hook\ndef federal_vote_outcome(asked):\n" + body + "\n")
    union(QUALIFIED, es=48)
    vote = propose()
    leg(ES, vote, "passed")
    due()
    assert (FederalVote[vote].status, threshold(), Fund["CHEST"]) == ("failed", None, None)
    assert reason in FederalVote[vote].tally["reason"]


def test_a_vote_opened_for_the_codex_to_decide_is_never_decided_by_another():
    """The realm published who decides. A codex that no longer has the function passes nothing, and the next vote is the
    rule's, or none when the rule has no shares."""
    governed_by(SPAIN_AND_ONE_MORE)
    union(QUALIFIED, es=48)
    vote = propose()
    ok("codex_uninstall", "ctl")
    leg(ES, vote, "passed")
    due()
    assert FederalVote[vote].status == "failed" and "no function" in FederalVote[vote].tally["reason"]
    assert "decided_by" not in FederalVote[propose()].rule
    data = Realm["1"].manifest_data
    Realm["1"].manifest_data = {**data, "federation": {**data["federation"], "member_rule": TERMS}}
    assert "leaves it to the codex" in denied("federal_vote_propose", "alice", title="x", action=ACTION, voters="member_realms")


def test_no_codex_decides_on_going_back_to_an_earlier_one():
    governed_by(SPAIN_AND_ONE_MORE)
    union(QUALIFIED, es=48)
    vote = ok("federal_vote_propose", "alice", title="Back", action={"op": "codex_revert", "args": {}}, voters="member_realms")["vote"]
    assert "decided_by" not in FederalVote[vote].rule


def test_the_bundesrats_votes_go_by_population():
    rule = {**TERMS, "more_than": {"weight": 50 * PERCENT},
            "weights": [[0, 3], [2_000_000, 4], [6_000_000, 5], [7_000_000, 6]]}
    assert [member_realms.weight(rule, n) for n in (0, 700_000, 2_000_000, 2_000_001, 6_500_000, 18_000_000)] == [
        3, 3, 3, 4, 5, 6]
    union(rule, es=700_000, fr=18_000_000, mt=900_000)
    vote = propose()
    leg(ES, vote, "passed"), leg(MT, vote, "passed"), leg(FR, vote, "failed")
    due()
    assert (FederalVote[vote].status, FederalVote[vote].tally["reached"]["weight"]) == ("failed", [6, 12])  # half is not more


def test_a_realm_that_leaves_withdraws_its_open_leg_and_keeps_the_cast_one():
    union({**TERMS, "more_than": {"realms": 50 * PERCENT}}, es=48, fr=68, mt=1)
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


def test_the_votes_a_member_realm_waits_for_come_in_pages_of_a_size_a_reply_can_carry(monkeypatch):
    union(es=48, fr=68)
    votes = [propose() for _ in range(5)]
    leg(ES, votes[1], "passed")
    first = ok("federal_vote_list", ES, caster=ES, count=3)
    assert [v["id"] for v in first["votes"]] == [votes[0], votes[2]]  # three were looked at, and one is cast
    rest = ok("federal_vote_list", ES, caster=ES, **{"from": first["next"]})
    assert ([v["id"] for v in rest["votes"]], rest["next"]) == (votes[3:], None)
    monkeypatch.setattr(federation, "REPLY_MAX", 10)  # no two votes fit, and one always comes
    found, start = [], 1
    while start:
        page = ok("federal_vote_list", ES, caster=ES, **{"from": start})
        assert len(page["votes"]) <= 1
        found, start = found + [v["id"] for v in page["votes"]], page["next"]
    assert found == [votes[0], *votes[2:]]


# ---- The votes in the member realm


def their_vote(vid="FV-7", window=7 * DAY, **changed):
    action = {**ACTION, "title": "The EU's budget"}
    deadline = fake_chain.now() + window
    rule = {**QUALIFIED, "window": window}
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
    looked()
    sent = [r for r in eu.sent("member_realm_report") if r.get("leg")]
    assert len(sent) == 1 and sent[0]["leg"]["outcome"] == "passed" and sent[0]["leg"]["hash"] == mine.hash
    assert set(sent[0]["leg"]) == {"vote", "hash", "outcome", "yes", "no", "abstain", "eligible"}  # never a name
    assert threshold() is None  # the action is the EU's, not ours
    looked()
    assert len([r for r in eu.sent("member_realm_report") if r.get("leg")]) == 1
    assert ok("membership_vote_list", "alice", status="reported")["votes"][0]["outcome"] == "passed"


def test_neither_legislation_from_above_nor_a_departments_word_decides_a_vote_for_the_realm():
    from ggg import LayeredCodex
    from test_installs import active_id

    governed_by(chapter=CHAPTER)
    codex = LayeredCodex[active_id()]
    assert member_realms.decided_by_codex()
    entry = codex.chapters["arcadia/foreign"]
    codex.chapters = {"arcadia/foreign": {**entry, "decided_by": "Justice"}}
    assert not member_realms.decided_by_codex()
    codex.chapters = {"arcadia/foreign": entry}
    codex.layers = ["eu", "arcadia"]
    for path in (["eu"], ["eu", "arcadia"]):
        codex.layer_paths = {"foreign": path}
        assert not member_realms.decided_by_codex()


def test_the_codex_names_the_department_that_decides(monkeypatch):
    def hook(name, context=None, question=False):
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


def test_every_page_of_the_votes_is_read_and_a_vote_not_reached_is_not_withdrawn(monkeypatch):
    pages = [[their_vote("FV-7")], [], [their_vote("FV-8")]]

    def listed(args):
        at = args["from"] - 1
        return {"ok": True, "votes": pages[at], "next": at + 2 if at + 1 < len(pages) else None}

    eu = member_of_the_eu()
    eu.answer("federal_vote_list", listed)
    looked()
    assert {m.vote for m in MembershipVote.instances()} == {"FV-7", "FV-8"}
    assert [r["from"] for r in eu.sent("federal_vote_list")][-3:] == [1, 2, 3]
    monkeypatch.setattr(member_realms, "PAGES_MAX", 1)
    looked()
    assert MembershipVote[f"{EU}:FV-8"].status == "open"


def test_a_leg_that_is_refused_is_noted_and_the_others_are_reported():
    eu = member_of_the_eu(their_vote("FV-7"), their_vote("FV-8"))
    for vid in ("FV-7", "FV-8"):
        proposals.end(Proposal[MembershipVote[f"{EU}:{vid}"].proposal_id], "rejected")

    def report(args):
        late = (args.get("leg") or {}).get("vote") == "FV-7"
        return {"ok": False, "error": "FV-7 takes no leg after its deadline"} if late else {"ok": True, "member": ME}

    eu.answer("member_realm_report", report)
    looked()
    assert [MembershipVote[f"{EU}:{v}"].status for v in ("FV-7", "FV-8")] == ["open", "reported"]
    assert "after its deadline" in Membership[EU].error


def test_a_vote_that_ended_there_is_withdrawn_here_and_leaving_withdraws_the_rest():
    member_of_the_eu(their_vote(), their_vote("FV-8"))
    first, second = (Proposal[MembershipVote[f"{EU}:{v}"].proposal_id] for v in ("FV-7", "FV-8"))
    member_of_the_eu(their_vote("FV-8"))
    looked()
    assert (Proposal[first.id].status, Proposal[second.id].status) == ("withdrawn", "voting")
    ok("membership_remove", "ctl", realm=EU)
    due()  # the withdrawal follows the ending, in messages of its own
    assert Proposal[second.id].status == "withdrawn"


def test_a_realm_that_cannot_be_reached_is_noted_and_looked_at_again():
    member_of_the_eu()
    peer(EU, federal_vote_list=fake_chain.rejects("stopped"))
    looked()
    assert "stopped" in Membership[EU].error
    member_of_the_eu(their_vote())
    looked()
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
    looked()
    assert Membership[EU].error == ""
    own = MembershipVote[f"{EU}:FV-7"].federal_vote
    assert FederalVote[own].status == "open"
    assert FederalVote[own].action["op"] == "membership_vote_cast"
