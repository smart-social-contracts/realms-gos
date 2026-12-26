import json

import fake_chain
import pytest
from ic_python_db import Database
from api import federation
import world
from core import federal_legs, legislation, op
from core.ratio import PERCENT
from api import quarters as quarters_api
from ggg import (Codex, Delegation, Department, FederalVote, FederalVoteLeg, FederationMessage, Member, Proposal, Quarter,
                 Realm, User, UserProfile)
from kit import call, denied, fire_timers, later, ok
from test_electorate import stored_by_the_release_before
from test_quarters import CAPITAL, capital, quarter, reply

ANON = fake_chain.ANONYMOUS
QUARTERS = ("north", "south", "harbor")
ACTION = {"op": "governance_update", "args": {"voting_threshold": 60 * PERCENT}}


@op.op(None)
def t_whoami(c, args):
    return {"user": c.user, "by": c.by}


RAN = []


@op.op(None)
def t_ran(c, args):
    RAN.append(c.user)
    return {"ran": len(RAN)}


def open_fv(*quarters, rule=None, population=1500):
    """A federal vote open in the capital and ``quarters``, each of which reported ``population`` and names as many
    voters when it opens its leg: the most voters the capital takes from its leg, since none of them has listed its
    members."""
    capital(*quarters)
    for q in quarters:
        ok("quarter_report", q, population=population)
    if rule:
        ok("quarter_configure", "ctl", rule=rule)
    for q in quarters:
        reply(q, "federation_message", proposal="P-1", voters=population)
    return ok("federal_vote_propose", "alice", title="Adopt tax policy 3", action=ACTION)["vote"]


def leg(q, vote, outcome, yes=0, no=0, **extra):
    v = FederalVote[vote]
    data = {"vote": vote, "outcome": outcome, "yes": yes, "no": no, "abstain": 0, "eligible": yes + no, "hash": v.hash}
    return call("quarter_report", q, population=yes + no, leg={**data, **extra})


def local_vote(vote, choice, *voters):
    p = FederalVoteLeg[f"{vote}:{fake_chain.SELF}"].proposal_id
    for v in voters:
        ok("proposal_vote", v, proposal=p, choice=choice)


def test_fv3_passes_with_3_of_4_quarters():
    v = open_fv(*QUARTERS)
    fv = FederalVote[v]
    assert fv.status == "open" and len(list(fv.legs)) == 4 and fv.hash == federation.freeze(fv.action, fv.rule, fv.deadline)
    opened = [json.loads(a) for cid, m, a in fake_chain.state["calls"] if a and "federal_vote.open" in a]
    assert len(opened) == 3 and all(o["body"]["hash"] == fv.hash for o in opened)
    local_vote(v, "yes", "alice", "bob", "dana", "carla")
    local_vote(v, "no", "mallory")
    later(8 * 86400)
    assert "waiting for legs from" in call("federal_vote_finalize", ANON, vote=v)["error"]
    assert leg("north", v, "passed", 812, 301)["ok"] and leg("south", v, "passed", 500, 20)["ok"]
    assert leg("harbor", v, "failed", 40, 90)["ok"]
    out = ok("federal_vote_finalize", ANON, vote=v)
    assert (out["status"], out["yes"], out["no"]) == ("passed", 3, 1)
    assert Realm["1"].manifest_data["governance"]["voting_threshold"] == 60 * PERCENT
    fire_timers()  # each quarter is told in a message of its own
    sent = [cid for cid, m, a in fake_chain.state["calls"] if a and "federal_vote.result" in a]
    assert sorted(sent) == sorted(QUARTERS)
    assert "already passed" in call("federal_vote_finalize", ANON, vote=v)["error"]


def test_I_FED_2_rule_and_absence_policy_decide():
    # The test capital has no quorum, so its own leg passes on one yes: this test is about how the legs are counted.
    v = open_fv(*QUARTERS, rule={"absent": "no"})
    assert FederalVote[v].rule["absent"] == "no"
    local_vote(v, "yes", "alice")
    assert "match" in leg("north", v, "passed", 1, 0, hash="sha256:forged")["error"]
    leg("north", v, "passed", 9, 1)
    assert "waiting" in call("federal_vote_finalize", ANON, vote=v)["error"]
    later(8 * 86400 + 1)  # past the deadline and the day the quarters have to report
    out = ok("federal_vote_finalize", ANON, vote=v)
    assert (out["status"], out["yes"], out["no"], out["absent"]) == ("failed", 2, 2, 2)
    assert Realm["1"].manifest_data.get("governance", {}).get("voting_threshold") is None



def test_a_federal_vote_stays_open_a_window_of_its_own_when_the_realms_is_zero_or_less():
    from api.proposals import DEFAULT_WINDOW
    from ggg import Calendar
    capital(*QUARTERS)
    Calendar["1"].voting_window = 0  # the realm's own proposals have no deadline: its choice
    for q in QUARTERS:
        reply(q, "federation_message", proposal="P-1")
    v = ok("federal_vote_propose", "alice", title="x", action=ACTION)["vote"]
    assert FederalVote[v].deadline == fake_chain.now() + DEFAULT_WINDOW == fake_chain.now() + FederalVote[v].rule["window"]
    assert Calendar["1"].voting_window == 0
    assert "window" in call("quarter_configure", "ctl", rule={"window": -5})["error"]  # refused now
    data = Realm["1"].manifest_data  # a rule a release before stored with it
    data["federation"] = {**data.get("federation", {}), "rule": {"window": -5}}
    Realm["1"].manifest_data = data
    v = ok("federal_vote_propose", "alice", title="y", action=ACTION)["vote"]
    assert FederalVote[v].deadline == fake_chain.now() + DEFAULT_WINDOW
    ok("quarter_configure", "ctl", rule={"window": 3600})
    v = ok("federal_vote_propose", "alice", title="z", action=ACTION)["vote"]
    assert FederalVote[v].deadline == fake_chain.now() + 3600

def test_I_FED_2_votes_by_members_when_the_rule_says_so():
    v = open_fv("north", rule={"kind": "majority_of_members"})
    local_vote(v, "yes", "alice", "bob")
    later(8 * 86400)
    leg("north", v, "failed", 10, 30)
    out = ok("federal_vote_finalize", ANON, vote=v)
    assert (out["status"], out["yes"], out["no"]) == ("failed", 12, 30)


def test_I_FED_4_only_the_capital_opens_votes_on_a_quarter(monkeypatch):
    quarter(monkeypatch, "north", "south")
    body = {"vote": "FV-1", "action": ACTION, "rule": {"kind": "majority_of_quarters"}, "deadline": 1, "proposer": "bob",
            "origin": CAPITAL}
    body["hash"] = federation.freeze(body["action"], body["rule"], body["deadline"])
    assert "needs quarter.sync" in denied("federation_message", "mallory", topic="federal_vote.open", body=body)
    assert "capital" in call("federation_message", "south", topic="federal_vote.open", body=body)["error"]
    assert "hash" in call("federation_message", CAPITAL, topic="federal_vote.open",
                          body={**body, "deadline": 2})["error"]
    assert ok("federation_message", CAPITAL, topic="federal_vote.open", body=body)["proposal"]
    assert FederalVote.count() == 1


def test_a_stored_federal_action_naming_a_member_runs_as_the_realm_itself():
    v = open_fv(*QUARTERS)
    FederalVote[v].action = {"op": "t_whoami", "args": {"on_behalf_of": "alice"}}
    local_vote(v, "yes", "alice", "bob", "dana", "carla")
    later(8 * 86400)
    for q in QUARTERS:
        leg(q, v, "passed", 10, 1)
    assert ok("federal_vote_finalize", ANON, vote=v)["status"] == "passed"
    assert FederalVote[v].tally["result"]["user"] == FederalVote[v].tally["result"]["by"] == fake_chain.SELF


def test_quarter_settles_and_reports_its_leg(monkeypatch):
    quarter(monkeypatch, "north")
    deadline = fake_chain.now() + 7 * 86400
    body = {"vote": "FV-3", "action": ACTION, "rule": {"kind": "majority_of_quarters"}, "deadline": deadline,
            "proposer": "bob", "origin": CAPITAL}
    body["hash"] = federation.freeze(ACTION, body["rule"], deadline)
    p = ok("federation_message", CAPITAL, topic="federal_vote.open", body=body)["proposal"]
    assert Proposal[p].deadline == deadline
    local_vote("FV-3", "yes", "alice", "bob")
    assert "still open" in call("federal_vote_finalize", ANON, vote="FV-3")["error"]
    later(8 * 86400)
    reply(CAPITAL, "quarter_report", drifting=False)
    out = ok("federal_vote_finalize", ANON, vote="FV-3")
    assert out["leg"] == "passed" and out["reported"]
    sent = json.loads(fake_chain.state["calls"][-1][2])
    assert sent["leg"] == {"vote": "FV-3", "outcome": "passed", "yes": 2, "no": 0, "abstain": 0, "eligible": 7,
                           "hash": body["hash"], "codex": ""}  # the codex this quarter ran, none here
    assert sent["codex"] == ""  # and the call carries it too
    assert "match" in call("federation_message", CAPITAL, topic="federal_vote.result",
                           body={"vote": "FV-3", "status": "passed", "hash": "x"})["error"]
    ok("federation_message", CAPITAL, topic="federal_vote.result",
       body={"vote": "FV-3", "status": "passed", "hash": body["hash"]})
    assert FederalVote["FV-3"].status == "passed" and Realm["1"].manifest_data["governance"]["voting_threshold"] == 60 * PERCENT


def test_the_capital_tells_the_quarters_how_everybody_voted():
    v = open_fv("north", rule={"absent": "no"})
    local_vote(v, "yes", "alice", "bob")
    leg("north", v, "passed", 9, 1)
    later(8 * 86400)
    assert ok("federal_vote_finalize", ANON, vote=v)["status"] == "passed"
    fire_timers()  # each quarter is told in a message of its own
    sent = json.loads(next(a for cid, m, a in fake_chain.state["calls"] if a and "federal_vote.result" in a))
    assert sent["body"]["votes"] == {"yes": 11, "no": 1, "abstain": 0, "eligible": 17}


@pytest.mark.parametrize("yes, installed", [(6, True), (4, False)])
def test_a_quarter_judges_an_install_by_the_votes_of_every_quarter(monkeypatch, yes, installed):
    """The update rules count the votes, and a quarter holds its own leg alone: one yes here, more elsewhere. Judged by that
    one, the capital would change its codex and the quarter would not."""
    from test_update_rules import solo

    quarter(monkeypatch, "north")
    Realm["1"].require_marketplace_approval = False
    Codex(id="solo@1.0.0", version="1.0.0", status="active", **solo("1.0.0"))
    action = {"op": "codex_install", "args": solo("1.1.0", solo("1.1.0")["source"] + "\n"), "title": "A new codex"}
    rule, deadline = dict(federation.quarters.RULE), fake_chain.now() + 7 * 86400
    body = {"vote": "FV-3", "action": action, "rule": rule, "deadline": deadline, "proposer": "bob", "origin": CAPITAL,
            "hash": federation.freeze(action, rule, deadline)}
    ok("federation_message", CAPITAL, topic="federal_vote.open", body=body)
    local_vote("FV-3", "yes", "alice")
    later(7 * 86400 + federation.GRACE + 1)  # a quarter takes the result once the time to report its leg has ended
    out = ok("federation_message", CAPITAL, topic="federal_vote.result", body={
        "vote": "FV-3", "status": "passed", "hash": body["hash"], "votes": {"yes": yes, "no": 0, "abstain": 0, "eligible": 9}})
    assert out["result"]["ok"] == installed and ("five must agree" in json.dumps(out)) != installed
    assert (Codex["solo@1.1.0"] is not None) == installed


def test_propose_from_a_quarter_goes_to_the_capital(monkeypatch):
    quarter(monkeypatch, "north")
    reply(CAPITAL, "federation_message", vote="FV-7")
    assert ok("federal_vote_propose", "bob", title="x", action=ACTION)["vote"] == "FV-7"
    sent = json.loads(fake_chain.state["calls"][-1][2])
    assert sent["topic"] == "federal_vote.propose" and sent["body"]["proposer"] == "bob"
    assert "needs federal_vote.propose" in denied("federal_vote_propose", "eve", title="x", action=ACTION)


def test_capital_opens_a_vote_proposed_by_a_quarter():
    capital("north")
    reply("north", "federation_message", proposal="P-2")
    out = ok("federation_message", "north", topic="federal_vote.propose", body={"action": ACTION, "proposer": "zoe"})
    assert FederalVote[out["vote"]].origin_quarter == "north"
    assert "unknown operation" in call("federal_vote_propose", "alice", title="x", action={"op": "nope"})["error"]


def test_a_federal_vote_action_cannot_act_on_behalf_of_a_member():
    capital()
    action = {"op": "proposal_vote", "args": {"proposal": "P-1", "choice": "no", "on_behalf_of": "bob"}}
    assert "on_behalf_of" in denied("federal_vote_propose", "alice", title="x", action=action)
    assert FederalVote.count() == 0


def test_a_delegate_cannot_carry_a_federal_vote():
    capital()
    assert "not a delegable" in denied("delegation_grant", "alice", delegate="claude-conn",
                                       operations=["federal_vote.propose"], expires_in=60)
    # A grant made while federal votes were delegable no longer covers them, with or without the right to vote.
    Delegation(id="d1", grantor="alice", delegate="claude-conn", link="alice|claude-conn", status="active", expires_at=fake_chain.now() + 60,
               scope={"operations": ["federal_vote.propose", "proposal.vote"]})
    assert "power of attorney" in denied("federal_vote_propose", "claude-conn", title="x", action=ACTION,
                                         on_behalf_of="alice")
    assert FederalVote.count() == 0 and Proposal.count() == 0


def test_cancel_is_governed_and_withdraws_every_leg():
    v = open_fv("north")
    assert "needs federal_vote.manage" in denied("federal_vote_cancel", "alice", vote=v)
    world.policy(Department["Administration"], 2, 3)
    assert ok("federal_vote_cancel", "ctl", vote=v)["requires_vote"]
    world.policy(Department["Administration"], 1, 1)
    ok("federal_vote_cancel", "ctl", vote=v)
    assert FederalVote[v].status == "cancelled"
    assert Proposal[FederalVoteLeg[f"{v}:{CAPITAL}"].proposal_id].status == "withdrawn"
    fire_timers()
    assert "federal_vote.cancel" in fake_chain.state["calls"][-1][2]
    assert "cancelled" in call("federal_vote_finalize", ANON, vote=v)["error"]


def test_votes_and_messages_go_to_active_quarters_only():
    capital(*QUARTERS)
    ok("quarter_configure", "ctl", quarter="harbor", status="suspended")
    for q in QUARTERS:
        reply(q, "federation_message", proposal="P-1")
    v = ok("federal_vote_propose", "alice", title="x", action=ACTION)["vote"]
    assert {leg.quarter for leg in FederalVote[v].legs} == {CAPITAL, "north", "south"}


# ---- Only the realm's own operations send its messages


FORGED = {"user.arrive": {"user": "eve", "from": "north", "moved_at": 1, "signature": "x"},
          "federal_vote.result": {"vote": "FV-1", "status": "passed", "hash": "x"}}
BY_HAND = sorted(federation.TOPICS) + ["codex", "ping"]


def by_hand(topic):
    """What a holder of quarter.sync here gets when they send ``topic`` themselves, and the calls it made."""
    sent = len(fake_chain.state["calls"])
    refused = call("federation_message", "ctl", topic=topic, body=FORGED.get(topic, {}), to="north")
    return refused, fake_chain.state["calls"][sent:]


@pytest.mark.parametrize("topic", BY_HAND)
def test_nobody_sends_a_federation_message_by_hand_from_the_capital(topic):
    capital(*QUARTERS)
    world.person("alice", "admin")
    refused, sent = by_hand(topic)
    assert refused["kind"] == "forbidden" and "nobody sends one by hand" in refused["error"] and sent == []
    assert "nobody sends one by hand" in denied("federation_message", "alice", topic=topic, body=FORGED.get(topic, {}))
    assert FederationMessage.count() == 0


@pytest.mark.parametrize("topic", BY_HAND)
def test_nobody_sends_a_federation_message_by_hand_from_a_quarter(monkeypatch, topic):
    quarter(monkeypatch, "north", "south")
    world.person("alice", "admin")
    refused, sent = by_hand(topic)
    assert refused["kind"] == "forbidden" and "nobody sends one by hand" in refused["error"] and sent == []
    assert FederationMessage.count() == 0 and Member["eve"] is None


def test_a_topic_this_realm_does_not_handle_is_refused_from_its_own_canisters(monkeypatch):
    capital("north")
    refused = call("federation_message", "north", topic="ping")
    assert "no federation message this realm handles" in refused["error"] and refused["unknown_topic"] == "ping"
    Database.get_instance().clear()
    fake_chain.reset()
    quarter(monkeypatch, "north")
    # A capital of the release before sends its codex as a message too; the quarter takes it from its sync answers.
    assert "no federation message this realm handles" in denied("federation_message", CAPITAL, topic="codex",
                                                               body={"id": "agora", "version": "1.5.0"})
    assert FederationMessage.count() == 0


def test_a_quarter_learns_its_capitals_codex_from_the_sync(monkeypatch):
    quarter(monkeypatch, "north")
    quarters_api.remember(codex={"id": "agora", "version": "1.5.0"})
    assert quarters_api.capital_codex() == {"id": "agora", "version": "1.5.0"}


def test_a_passed_federal_vote_can_assign_a_role():
    v = open_fv(*QUARTERS)
    UserProfile(id="clerk", allowed_to=["user.view"])
    FederalVote[v].action = {"op": "role_assign", "args": {"user": "carla", "profile": "clerk"}}
    local_vote(v, "yes", "alice", "bob", "dana", "carla")
    later(8 * 86400)
    for q in QUARTERS:
        leg(q, v, "passed", 10, 1)
    assert ok("federal_vote_finalize", ANON, vote=v)["status"] == "passed"
    assert "clerk" in [p.id for p in User["carla"].profiles], FederalVote[v].tally


def test_a_vote_opened_while_the_quarters_answer_another_takes_the_next_id():
    """The capital asks every quarter to open a vote before it answers: another vote opened meanwhile must not take the
    same id (realms-gos#753)."""
    capital("north")
    second = {}

    def opens(args):
        if not second:  # while north answers the first vote, another message opens a second one
            second["asked"] = True
            second["vote"] = ok("federal_vote_propose", "alice", title="Second", action=ACTION)["vote"]
        return {"ok": True, "proposal": "P-1"}

    fake_chain.peer("north", federation_message=opens)
    first = ok("federal_vote_propose", "alice", title="First", action=ACTION)["vote"]
    assert first != second["vote"] and [FederalVote[v].status for v in (first, second["vote"])] == ["open", "open"]


def test_a_vote_a_quarter_refuses_is_cancelled_and_keeps_its_id():
    capital("north")
    fake_chain.peer("north", federation_message={"ok": False, "error": "not now"})
    assert "north refused FV-1: not now" in denied("federal_vote_propose", "alice", title="x", action=ACTION)
    assert FederalVote["FV-1"].status == "cancelled"
    reply("north", "federation_message", proposal="P-1")
    fake_chain.state["peers"].clear()
    assert ok("federal_vote_propose", "alice", title="y", action=ACTION)["vote"] == "FV-2"


CODEX_CHANGE = {"op": "codex_uninstall", "args": {}}


def legs_sharing_an_id(first, second):
    """The capital's federal votes ``first`` and ``second``: north names its leg of the first P-2, and the capital's own
    leg of the second is P-2 too. Returns that id."""
    capital("north")
    reply("north", "federation_message", proposal="P-2", voters=9)
    ok("federal_vote_propose", "alice", title="A", action=first)
    reply("north", "federation_message", proposal="P-9", voters=9)
    second_vote = ok("federal_vote_propose", "alice", title="B", action=second)["vote"]
    pid = FederalVoteLeg["id", federation.leg_id(second_vote, fake_chain.SELF)].proposal_id
    assert pid == "P-2" and Proposal["id", pid].action is None
    assert federal_legs.leg_of(pid).vote.id == second_vote
    return pid


def test_the_capitals_own_leg_on_the_codex_is_reserved_when_a_quarters_leg_has_its_id():
    pid = legs_sharing_an_id(ACTION, CODEX_CHANGE)
    assert legislation.is_reserved("proposal_vote", {"proposal": pid, "choice": "yes"})


def test_the_capitals_own_leg_on_no_codex_is_not_reserved_when_a_quarters_leg_on_the_codex_has_its_id():
    pid = legs_sharing_an_id(CODEX_CHANGE, ACTION)
    assert not legislation.is_reserved("proposal_vote", {"proposal": pid, "choice": "yes"})


def test_a_proposal_of_the_capital_with_the_id_of_a_quarters_leg_is_no_leg():
    capital("north")
    reply("north", "federation_message", proposal="P-2", voters=9)
    ok("federal_vote_propose", "alice", title="A", action=CODEX_CHANGE)
    assert ok("proposal_create", "alice", title="A text")["proposal"] == "P-2"
    assert federal_legs.leg_of("P-2") is None
    assert not legislation.is_reserved("proposal_vote", {"proposal": "P-2", "choice": "yes"})


def opened(vote, action):
    """The capital's message that opens federal vote ``vote`` on ``action`` for a week."""
    body = {"vote": vote, "action": action, "rule": {"kind": "majority_of_quarters"},
            "deadline": fake_chain.now() + 7 * 86400, "proposer": "bob", "origin": CAPITAL}
    return {**body, "hash": federation.freeze(action, body["rule"], body["deadline"])}


def test_a_quarter_finds_its_own_leg_by_its_proposal(monkeypatch):
    quarter(monkeypatch, "north")
    out = ok("federation_message", CAPITAL, topic="federal_vote.open", body=opened("FV-7", CODEX_CHANGE))
    assert federal_legs.leg_of(out["proposal"]).id == federation.leg_id("FV-7", "north")
    assert legislation.is_reserved("proposal_vote", {"proposal": out["proposal"], "choice": "yes"})


# ---- The ballot federal_vote_list names for each vote


def test_the_capital_lists_its_own_leg_as_a_votes_ballot_not_a_proposal_titled_like_it():
    capital(*QUARTERS)
    for q in QUARTERS:
        reply(q, "federation_message", proposal="P-1", voters=9)  # each quarter's leg is its own P-1
    titled = ok("proposal_create", "alice", title="FV-1: Adopt tax policy 3")["proposal"]
    v = ok("federal_vote_propose", "alice", title="Adopt tax policy 3", action=ACTION)["vote"]
    own = FederalVoteLeg[federation.leg_id(v, fake_chain.SELF)].proposal_id
    assert titled == "P-1" and v == "FV-1"
    [listed] = ok("federal_vote_list", "alice")["votes"]
    assert (listed["id"], listed["proposal"]) == (v, own) and own != titled


def test_a_quarter_lists_the_leg_the_capitals_message_opened_as_a_votes_ballot(monkeypatch):
    quarter(monkeypatch, "north")
    titled = ok("proposal_create", "alice", title="FV-7: Uninstall the codex")["proposal"]
    out = ok("federation_message", CAPITAL, topic="federal_vote.open", body=opened("FV-7", CODEX_CHANGE))
    [listed] = ok("federal_vote_list", "alice")["votes"]
    assert (listed["id"], listed["proposal"]) == ("FV-7", out["proposal"]) and out["proposal"] != titled


def test_a_vote_whose_leg_is_not_there_yet_names_no_ballot():
    capital("north")
    seen = {}

    def opens(args):  # the vote is recorded before the quarters answer; its legs come after
        seen["votes"] = ok("federal_vote_list", "alice")["votes"]
        return {"ok": True, "proposal": "P-1"}

    fake_chain.peer("north", federation_message=opens)
    v = ok("federal_vote_propose", "alice", title="First", action=ACTION)["vote"]
    assert [(x["id"], x["status"], x["proposal"]) for x in seen["votes"]] == [(v, "open", "")]
    assert ok("federal_vote_list", "alice")["votes"][0]["proposal"] == FederalVoteLeg[f"{v}:{fake_chain.SELF}"].proposal_id


# ---- How the quarters learn that a vote ended


def passed(*quarters):
    """A federal vote that every one of ``quarters`` has passed, for the capital to decide."""
    v = open_fv(*quarters)
    local_vote(v, "yes", "alice", "bob", "dana", "carla")
    later(8 * 86400)
    for q in quarters:
        leg(q, v, "passed", 10, 1)
    return v


def owed(v):
    """The quarters the capital still owes how ``v`` ended."""
    return sorted(leg.quarter for leg in FederalVote[v].legs if leg.owed_to)


def told(topic):
    return sorted(cid for cid, m, a in fake_chain.state["calls"] if a and topic in a)


def test_a_quarter_that_does_not_take_the_result_holds_up_no_other_and_is_told_it_again_at_a_report():
    v = passed(*QUARTERS)
    fake_chain.peer("north", federation_message=fake_chain.rejects("north is stopped"))
    fake_chain.peer("south", federation_message="no JSON")
    assert ok("federal_vote_finalize", ANON, vote=v)["status"] == "passed"
    fire_timers()
    assert told("federal_vote.result") == sorted(QUARTERS) and owed(v) == ["north", "south"]
    fake_chain.state["calls"].clear()
    for q in ("north", "south"):
        fake_chain.peer(q, federation_message={"ok": True, "status": "passed"})
    federation.tell_owed(Quarter["north"])
    fire_timers()
    assert told("federal_vote.result") == []  # told within the hour: not again yet
    later(federation.TELL_AGAIN)
    federation.tell_owed(Quarter["north"])
    fire_timers()
    assert told("federal_vote.result") == ["north"] and owed(v) == ["south"]
    federation.tell_owed(Quarter["south"])
    fire_timers()
    assert owed(v) == []


def test_a_quarter_is_told_the_result_again_while_it_is_not_ready_and_not_once_it_refuses_it_for_good():
    v = passed(*QUARTERS)
    fake_chain.peer("north", federation_message={"ok": False, "error": "not yet", "kind": "conflict"})
    fake_chain.peer("south", federation_message={"ok": False, "error": "no such vote", "kind": "not_found"})
    ok("federal_vote_finalize", ANON, vote=v)
    fire_timers()
    assert owed(v) == ["north"]


def test_a_quarter_is_told_again_a_few_votes_at_a_time(monkeypatch):
    monkeypatch.setattr(federation, "TOLD_AT_ONCE", 1)
    first = passed("north")
    reply("north", "federation_message", proposal="P-1", voters=1500)
    second = ok("federal_vote_propose", "alice", title="Again", action=ACTION)["vote"]
    local_vote(second, "yes", "alice")
    later(8 * 86400)
    leg("north", second, "passed", 10, 1)
    fake_chain.peer("north", federation_message=fake_chain.rejects("north is stopped"))
    for v in (first, second):
        ok("federal_vote_finalize", ANON, vote=v)
    fire_timers()
    assert owed(first) == owed(second) == ["north"]
    fake_chain.peer("north", federation_message={"ok": True, "status": "passed"})
    later(federation.TELL_AGAIN)
    federation.tell_owed(Quarter["north"])
    fire_timers()
    assert (owed(first), owed(second)) == ([], ["north"])
    later(federation.TELL_AGAIN)
    federation.tell_owed(Quarter["north"])
    fire_timers()
    assert owed(second) == []


def test_a_quarter_that_does_not_take_a_cancellation_holds_up_no_other_and_is_told_it_again():
    v = open_fv(*QUARTERS)
    fake_chain.peer("north", federation_message=fake_chain.rejects("north is stopped"))
    ok("federal_vote_cancel", "ctl", vote=v)
    fire_timers()
    assert told("federal_vote.cancel") == sorted(QUARTERS) and owed(v) == ["north"]
    fake_chain.peer("north", federation_message={"ok": True, "status": "cancelled"})
    later(federation.TELL_AGAIN)
    federation.tell_owed(Quarter["north"])
    fire_timers()
    assert owed(v) == []


def test_a_quarter_told_again_how_a_vote_ended_changes_nothing(monkeypatch):
    RAN.clear()
    quarter(monkeypatch, "north")
    body = opened("FV-3", {"op": "t_ran", "args": {}})
    ok("federation_message", CAPITAL, topic="federal_vote.open", body=body)
    later(8 * 86400 + 1)
    result = {"vote": "FV-3", "status": "passed", "hash": body["hash"]}
    assert ok("federation_message", CAPITAL, topic="federal_vote.result", body=result)["result"]["ran"] == 1
    assert ok("federation_message", CAPITAL, topic="federal_vote.result", body=result)["status"] == "passed"
    assert RAN == [fake_chain.SELF] and FederalVote["FV-3"].status == "passed"
    body = opened("FV-4", ACTION)
    ok("federation_message", CAPITAL, topic="federal_vote.open", body=body)
    for _ in range(2):
        cancel = {"vote": "FV-4", "hash": body["hash"]}
        assert ok("federation_message", CAPITAL, topic="federal_vote.cancel", body=cancel)["status"] == "cancelled"
    assert "match" in call("federation_message", CAPITAL, topic="federal_vote.cancel",
                           body={"vote": "FV-4", "hash": "x"})["error"]


def test_the_legs_of_a_vote_open_when_the_realm_is_upgraded_load_and_the_quarters_are_told_how_it_ended():
    v = passed(*QUARTERS)
    for q in QUARTERS + (CAPITAL,):
        stored_by_the_release_before(FederalVoteLeg, federation.leg_id(v, q), "owed_to")
    assert owed(v) == []
    fake_chain.peer("north", federation_message=fake_chain.rejects("north is stopped"))
    ok("federal_vote_finalize", ANON, vote=v)
    fire_timers()
    assert told("federal_vote.result") == sorted(QUARTERS) and owed(v) == ["north"]


def left_the_federation(r):
    """``r``, the realm's row, as a quarter's that has seceded (quarters.quarter_secede)."""
    r.is_quarter, r.is_capital, r.federation_realm_id = False, True, ""


def test_a_quarter_that_leaves_its_federation_ends_the_votes_it_holds_open_and_runs_none_of_them(monkeypatch):
    RAN.clear()
    quarter(monkeypatch, "north")
    body = opened("FV-3", {"op": "t_ran", "args": {}})
    ballot = ok("federation_message", CAPITAL, topic="federal_vote.open", body=body)["proposal"]
    local_vote("FV-3", "yes", "alice", "bob")
    body = opened("FV-4", ACTION)
    ok("federation_message", CAPITAL, topic="federal_vote.open", body=body)
    later(8 * 86400 + 1)
    ok("federation_message", CAPITAL, topic="federal_vote.result", body={"vote": "FV-4", "status": "failed",
                                                                       "hash": body["hash"]})
    federation.end_copies()
    left_the_federation(Realm["1"])
    assert (FederalVote["FV-3"].status, Proposal[ballot].status) == ("cancelled", "withdrawn")
    assert FederalVote["FV-4"].status == "failed"
    assert "already cancelled" in call("federal_vote_finalize", ANON, vote="FV-3")["error"]
    assert RAN == []


def test_a_quarter_is_told_at_its_next_report_how_a_vote_ended_that_it_did_not_take():
    v = passed(*QUARTERS)
    fake_chain.peer("north", federation_message=fake_chain.rejects("north is stopped"))
    ok("federal_vote_finalize", ANON, vote=v)
    fire_timers()
    assert owed(v) == ["north"]
    fake_chain.peer("north", federation_message={"ok": True, "status": "passed"})
    ok("quarter_sync", "north", population=11)
    fire_timers()
    assert owed(v) == ["north"]  # within the hour of the last try
    later(federation.TELL_AGAIN)
    ok("quarter_report", "north", population=11)
    fire_timers()
    assert owed(v) == []


def test_a_quarter_that_secedes_ends_the_votes_it_holds_open(monkeypatch):
    RAN.clear()
    quarter(monkeypatch, "north")
    body = opened("FV-3", {"op": "t_ran", "args": {}})
    ballot = ok("federation_message", CAPITAL, topic="federal_vote.open", body=body)["proposal"]
    local_vote("FV-3", "yes", "alice", "bob")
    ok("quarter_secede", "ctl")
    assert (FederalVote["FV-3"].status, Proposal[ballot].status) == ("cancelled", "withdrawn")
    later(8 * 86400)
    assert "already cancelled" in call("federal_vote_finalize", ANON, vote="FV-3")["error"]
    assert RAN == []


def test_a_federal_vote_the_capitals_codex_filed_does_not_change_a_quarters_it_team(monkeypatch):
    quarter(monkeypatch, "north")
    Realm["1"].it_team = "Administration"
    action = {"op": "it_team_set", "args": {"department": ""}}
    ended = {}
    for vote, proposer in (("FV-3", CAPITAL), ("FV-4", "bob")):  # the capital's codex, then a member
        body = {**opened(vote, action), "proposer": proposer}
        ok("federation_message", CAPITAL, topic="federal_vote.open", body=body)
        later(8 * 86400 + 1)
        ended[vote] = ok("federation_message", CAPITAL, topic="federal_vote.result",
                         body={"vote": vote, "status": "passed", "hash": body["hash"]})["result"]
        if vote == "FV-3":
            assert Realm["1"].it_team == "Administration"
    assert "changes the IT admin team" in ended["FV-3"]["error"] and not ended["FV-3"]["ok"]
    assert ended["FV-4"]["ok"] and Realm["1"].it_team == ""


# ---- What a federal vote shows of the call it carries

CODE = "FEDERAL0INVITE0CODE0X"
INVITE = {"op": "invite_create", "args": {"code": CODE, "profile": "member"}}


def test_a_federal_vote_shows_nobody_the_secret_fields_of_its_action_nor_of_their_result():
    v = open_fv(*QUARTERS)
    FederalVote[v].action = {**INVITE, "title": "Invite the delegates"}
    local_vote(v, "yes", "alice", "bob", "dana", "carla")
    later(8 * 86400)
    for q in QUARTERS:
        leg(q, v, "passed", 10, 1)
    ok("federal_vote_finalize", ANON, vote=v)
    assert FederalVote[v].tally["result"]["ok"] and CODE not in json.dumps(FederalVote[v].tally)
    listed = ok("federal_vote_list", "alice")
    assert CODE not in json.dumps(listed)
    assert [vote["id"] for vote in listed["votes"]] == [v]
    assert FederalVote[v].action["args"]["code"] == CODE  # what the quarters run


def test_a_quarter_keeps_no_secret_field_of_a_federal_vote_in_its_records_nor_in_its_answer(monkeypatch):
    from api.members import digest
    from ggg import Invite

    quarter(monkeypatch, "north")
    body = opened("FV-3", INVITE)
    ok("federation_message", CAPITAL, topic="federal_vote.open", body=body)
    later(8 * 86400 + 1)
    out = ok("federation_message", CAPITAL, topic="federal_vote.result",
             body={"vote": "FV-3", "status": "passed", "hash": body["hash"]})
    assert out["result"]["ok"] and Invite["id", digest(CODE)] is not None
    assert CODE not in json.dumps(out)
    kept = json.dumps([[m.body, m.response] for m in FederationMessage.load_some(1, 10)])
    assert FederationMessage.count() == 2 and CODE not in kept


def test_a_quarter_reports_its_leg_once_the_capital_has_taken_it_and_tries_again_at_most_once_a_minute(monkeypatch):
    quarter(monkeypatch, "north")
    body = opened("FV-3", ACTION)
    ok("federation_message", CAPITAL, topic="federal_vote.open", body=body)
    local_vote("FV-3", "yes", "alice")
    later(8 * 86400)

    def reports():
        return [m for cid, m, a in fake_chain.state["calls"] if (cid, m) == (CAPITAL, "quarter_report")]

    capital_side = fake_chain.peer(CAPITAL, quarter_report=fake_chain.rejects("the capital is upgrading"))
    out = ok("federal_vote_finalize", ANON, vote="FV-3")
    assert not out["reported"] and "upgrading" in out["error"] and len(reports()) == 1
    assert not ok("federal_vote_finalize", ANON, vote="FV-3")["reported"] and len(reports()) == 1
    capital_side.answer("quarter_report", {"ok": True, "quarter": "north", "drifting": False})
    later(federation.REPORT_AGAIN)
    assert ok("federal_vote_finalize", ANON, vote="FV-3")["reported"] and len(reports()) == 2
    later(federation.REPORT_AGAIN)
    assert ok("federal_vote_finalize", ANON, vote="FV-3")["reported"] and len(reports()) == 2


def test_a_capital_holds_a_bounded_number_of_federal_votes_open_at_once(monkeypatch):
    monkeypatch.setattr(federation, "OPEN_MOST", 2)
    first = open_fv("north")
    ok("federal_vote_propose", "alice", title="Second", action=ACTION)
    refused = call("federal_vote_propose", "alice", title="Third", action=ACTION)
    assert refused["kind"] == "conflict" and "2 federal votes open" in refused["error"] and FederalVote.count() == 2
    ok("federal_vote_cancel", "ctl", vote=first)
    assert ok("federal_vote_propose", "alice", title="Third", action=ACTION)["vote"] == "FV-3"
    assert "2 federal votes open" in call("federation_message", "north", topic="federal_vote.propose",
                                          body={"action": ACTION, "proposer": "zoe"})["error"]


def test_a_leg_reported_again_leaves_no_second_audit_event():
    from ggg import Event

    vote = open_fv(*QUARTERS)

    def reports():
        return len([e for e in Event.load_some(1, Event.max_id()) if e.op == "quarter_report" and e.by == "north"])
    assert leg("north", vote, "passed", yes=2)["ok"]
    first = reports()
    for _ in range(3):
        assert leg("north", vote, "passed", yes=2)["ok"]  # the same leg again: nothing new
    assert reports() == first


def test_an_export_shows_no_secret_field_of_a_federal_vote_nor_of_a_federation_message_stored_with_one():
    """Rows an earlier release kept whole: a federal vote's action and the result of running it, and a message whose
    body carries the action."""
    v = open_fv(*QUARTERS)
    FederalVote[v].action = INVITE
    FederalVote[v].tally = {"result": {"ok": True, "invite": {"id": "IN-1", "code": CODE}}}
    FederationMessage(id="FM-99", topic="federal_vote.open", body={"vote": v, "action": INVITE},
                      response={"ok": True, "action": INVITE})
    for entity in ("FederalVote", "FederationMessage"):
        rows = ok("realm_export", "ctl", entity=entity)["rows"]
        assert rows and CODE not in json.dumps(rows), entity
    assert FederalVote[v].action["args"]["code"] == CODE  # what the quarters run stays as it is


def cancels_sent(cid):
    return [json.loads(a)["body"] for c, m, a in fake_chain.state["calls"]
            if c == cid and m == "federation_message" and json.loads(a)["topic"] == "federal_vote.cancel"]


def test_the_quarters_that_opened_a_vote_another_refused_are_told_it_is_cancelled():
    capital("north", "south")
    reply("north", "federation_message", proposal="P-7")
    fake_chain.peer("south", federation_message={"ok": False, "error": "not now"})
    assert "south refused FV-1" in denied("federal_vote_propose", "alice", title="x", action=ACTION)
    assert FederalVote["FV-1"].status == "cancelled" and cancels_sent("north") == []
    fire_timers()
    assert [b["vote"] for b in cancels_sent("north")] == ["FV-1"] and cancels_sent("south") == []


def test_a_quarter_that_cannot_be_reached_ends_the_vote_with_a_refusal_and_is_told_too():
    capital("north", "south")
    reply("north", "federation_message", proposal="P-7")
    fake_chain.peer("south", federation_message=fake_chain.rejects("south is stopped"))
    out = call("federal_vote_propose", "alice", title="x", action=ACTION)
    assert not out["ok"] and out["kind"] != "trap" and "south cannot be reached for FV-1" in out["error"], out
    assert FederalVote["FV-1"].status == "cancelled"
    fake_chain.peer("north", federation_message={"ok": False, "kind": "invalid_argument",
                                                 "error": "'federal_vote.cancel' is no federation message this realm handles"})
    fire_timers()  # north, of an older release, does not know the message: nothing else happens
    assert [b["vote"] for b in cancels_sent("north")] == ["FV-1"] and [b["vote"] for b in cancels_sent("south")] == ["FV-1"]


def test_an_export_shows_no_secret_of_a_federal_votes_result_that_a_message_stored_before_kept_whole():
    """A quarter's answer to federal_vote.result, as an earlier release kept it: the action's raw reply. The export
    keeps it as the vote's operation keeps a result, and leaves it out once the vote's row is gone."""
    v = open_fv(*QUARTERS)
    FederalVote[v].action = INVITE
    raw = {"status": "passed", "result": {"ok": True, "invite": {"id": "IN-1", "code": CODE}}}
    FederationMessage(id="FM-98", topic="federal_vote.result", body={"vote": v}, response=raw)
    FederationMessage(id="FM-97", topic="federal_vote.result", body={"vote": "FV-404"}, response=raw)
    rows = {r["id"]: r for r in ok("realm_export", "ctl", entity="FederationMessage")["rows"]}
    assert CODE not in json.dumps(rows)
    assert rows["FM-98"]["response"] == {"status": "passed", "result": {"ok": True, "invite": {}}}  # invite_create's
    # secret fields are its code and its id
    assert rows["FM-97"]["response"] == {"status": "passed"}
