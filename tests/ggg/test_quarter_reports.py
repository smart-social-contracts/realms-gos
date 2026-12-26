"""What the capital takes of what a quarter reports: the legs of a federal vote, who proposes one and the census record a
move carries. A quarter's canister is run by its controllers: the capital checks what it can know itself, from its
directory of homes, its own records and the vote's published rule."""

import pytest

import json

import fake_chain
import world
from api import federation, quarters
from fake_chain import Peer
from ggg import CensusRecord, FederalVote, FederalVoteLeg, HomeQuarter, Identity, Member, Quarter
from kit import call, later, ok
from test_federation import ACTION, leg, local_vote, open_fv
from test_letters import identities, letter
from test_quarter_moves import arrival, federation as homes, home, opened, wire  # noqa: F401
from test_quarters import CAPITAL, capital, quarter, reply


def report(q, vote, **figures):
    """``q`` reports its leg of ``vote`` with ``figures`` over a passed leg of 2 yes, 1 no and 3 voters."""
    data = {"vote": vote, "outcome": "passed", "yes": 2, "no": 1, "abstain": 0, "eligible": 3,
            "hash": FederalVote[vote].hash, **figures}
    return call("quarter_report", q, leg=data)


# ---- The legs of a federal vote


def test_a_leg_counts_no_more_voters_than_its_quarter_named_when_it_opened_the_vote():
    v = open_fv("north", population=3)
    ok("quarter_report", "north", population=1_000_000_000)  # a population reported later raises nothing
    refused = report("north", v, yes=1_000_000_000, no=0, eligible=1_000_000_000)
    assert "knows of 3 people in north" in refused["error"]
    assert FederalVoteLeg[f"{v}:north"].status == "open" and FederalVoteLeg[f"{v}:north"].bound == 3
    assert report("north", v)["ok"]


def test_before_a_quarter_has_listed_its_members_its_legs_are_held_to_what_one_quarter_takes():
    v = open_fv("north", population=10 ** 9)
    assert FederalVoteLeg[f"{v}:north"].bound == quarters.capacity() < 10 ** 9


def test_a_quarter_that_has_grown_since_it_last_reported_counts_the_voters_it_names_when_it_opens_its_leg():
    capital("north")
    ok("quarter_report", "north", population=3)
    reply("north", "federation_message", proposal="P-1", voters=5)  # two joined since its last report
    v = ok("federal_vote_propose", "alice", title="Adopt tax policy 3", action=ACTION)["vote"]
    assert report("north", v, yes=3, no=2, eligible=5)["ok"]


def test_a_quarter_of_the_release_before_names_no_voters_and_is_held_to_what_one_quarter_takes():
    capital("north")
    ok("quarter_report", "north", population=3)
    reply("north", "federation_message", proposal="P-1")
    v = ok("federal_vote_propose", "alice", title="Adopt tax policy 3", action=ACTION)["vote"]
    assert FederalVoteLeg[f"{v}:north"].bound == quarters.capacity()


def test_once_a_quarter_has_listed_its_members_its_legs_are_held_to_the_people_the_directory_has_there():
    capital("north", "south")
    Quarter["north"].homes_listed = 1
    for who in ("zoe", "pau"):
        HomeQuarter(id=who, quarter="north")
    quarters.note_also(HomeQuarter(id="ana", quarter="south"), ["north"])  # held by both, from before the directory
    ok("quarter_report", "north", population=500)
    assert quarters.known_people("north") == 3
    for q in ("north", "south"):
        reply(q, "federation_message", proposal="P-1", voters=500)
    v = ok("federal_vote_propose", "alice", title="Adopt tax policy 3", action=ACTION)["vote"]
    assert FederalVoteLeg[f"{v}:north"].bound == 3 and FederalVoteLeg[f"{v}:south"].bound == 500  # south has not listed
    assert "knows of 3 people" in report("north", v, eligible=4)["error"]
    assert report("north", v)["ok"]


def test_one_who_leaves_and_one_who_comes_while_the_quarters_open_their_legs_are_both_in_the_bound():
    capital("north")
    Quarter["north"].homes_listed = 1
    for who in ("zoe", "pau", "ana"):
        quarters.claim("north", [who])

    def opening(arg):  # north fixes its electorate of zoe, pau, ana and eve; then ana leaves before the capital counts
        quarters.claim("north", ["eve"])
        quarters.release("north", ["ana"])
        return json.dumps({"ok": True, "proposal": "P-1", "voters": 4})
    fake_chain.state["peers"]["north"] = Peer("north", {"federation_message": opening})
    v = ok("federal_vote_propose", "alice", title="Adopt tax policy 3", action=ACTION)["vote"]
    assert quarters.known_people("north") == 3 and FederalVoteLeg[f"{v}:north"].bound == 4
    assert report("north", v, yes=2, no=2, eligible=4)["ok"]


@pytest.mark.parametrize("figures,why", [
    ({"yes": 3, "no": 1}, "more votes than the 3 voters"),
    ({"no": -1}, "between 0"),
    ({"yes": "2"}, "whole numbers"),
    ({"abstain": True}, "whole numbers"),
    ({"outcome": "maybe"}, "passed or failed"),
])
def test_the_numbers_of_a_leg_add_up(figures, why):
    v = open_fv("north")
    refused = report("north", v, **figures)
    assert refused["kind"] == "invalid_argument" and why in refused["error"]
    assert FederalVoteLeg[f"{v}:north"].status == "open"


def test_a_leg_is_reported_once():
    v = open_fv("north")
    assert report("north", v)["ok"] and report("north", v)["ok"]  # the same again changes nothing
    refused = report("north", v, yes=3, no=0)
    assert refused["kind"] == "conflict" and "with other figures" in refused["error"]
    assert (FederalVoteLeg[f"{v}:north"].yes, FederalVoteLeg[f"{v}:north"].no) == (2, 1)


def test_a_leg_is_taken_until_the_deadline_and_its_grace_and_not_after():
    v, w = open_fv("north", "south"), None
    later(FederalVote[v].deadline - fake_chain.now() + federation.GRACE)
    assert report("north", v)["ok"]
    later(1)
    refused = report("south", v)
    assert refused["kind"] == "conflict" and "were taken until" in refused["error"]
    assert FederalVoteLeg[f"{v}:south"].status == "open" and w is None


def test_a_vote_whose_rule_gives_another_grace_takes_legs_for_that_long():
    v = open_fv("north")
    FederalVote[v].rule = {**FederalVote[v].rule, "grace": 60}
    later(FederalVote[v].deadline - fake_chain.now() + 61)
    assert "were taken until" in report("north", v)["error"]


def test_a_leg_of_a_vote_opened_before_the_capital_kept_its_bound_is_held_to_what_one_quarter_takes():
    v = open_fv("north", population=3)
    FederalVoteLeg[f"{v}:north"].bound = -1  # as a leg written by the release before
    most = quarters.capacity()
    assert f"knows of {most} people" in report("north", v, yes=most + 1, no=0, eligible=most + 1)["error"]
    assert report("north", v, yes=4, no=0, eligible=4)["ok"]


def test_the_capitals_own_leg_and_the_count_are_as_before():
    v = open_fv("north", "south")
    later(8 * 86400)
    assert leg("north", v, "passed", 10, 1)["ok"] and leg("south", v, "failed", 1, 10)["ok"]
    assert FederalVoteLeg[f"{v}:{fake_chain.SELF}"].bound == -1
    out = ok("federal_vote_finalize", fake_chain.ANONYMOUS, vote=v)
    assert (out["yes"], out["no"], out["quarters"]) == (1, 2, 3)  # the capital's leg: nobody voted there


# ---- Who proposes a federal vote


def proposed(capital_site, sender, proposer, **more):
    with capital_site.here():
        return call("federation_message", sender, topic="federal_vote.propose",
                    body={"action": ACTION, "proposer": proposer, **more})


def test_a_quarter_proposes_a_federal_vote_for_its_own_members_alone(homes):
    capital, north, south = homes
    opened(north)
    with north.here():
        ok("realm_join", "zoe")
    for sender, proposer in (("south", "zoe"), ("north", "eve")):  # zoe lives in north; nobody knows eve
        refused = proposed(capital, sender, proposer)
        assert refused["kind"] == "forbidden" and "a quarter proposes for its own members" in refused["error"]
    with capital.here():
        assert FederalVote.count() == 0


def test_the_delegate_a_quarter_names_is_no_member_of_another_quarter(homes):
    capital, north, south = homes
    opened(north), opened(south)
    with north.here():
        ok("realm_join", "zoe")
    with south.here():
        ok("realm_join", "pau")
    refused = proposed(capital, "north", "zoe", prepared_by="pau")
    assert refused["kind"] == "forbidden" and "a member of another quarter" in refused["error"]


def test_a_quarter_proposes_for_a_member_the_directory_does_not_know_yet_through_a_delegate_who_is_no_member():
    capital("north")
    reply("north", "federation_message", proposal="P-2")
    out = ok("federation_message", "north", topic="federal_vote.propose",
             body={"action": ACTION, "proposer": "zoe", "prepared_by": "claude-conn"})
    assert FederalVote[out["vote"]].origin_quarter == "north"


# ---- The census record a move carries


def test_a_move_carries_a_census_record_only_when_the_capital_has_it_as_the_persons_own(homes):
    capital, north, south = homes
    opened(north)
    with capital.here():
        code = letter(by="dana")["code"]
    with north.here():
        ok("realm_join", "maria", code=code)
        maria = Identity["ID-1"].subject
        ok("realm_join", "zoe")
    with capital.here():
        assert CensusRecord[maria].user == "maria"
        quarters.let_go("north", "zoe", "south")
    with south.here():
        body = arrival("zoe", "north", "south")
        assert ok("federation_message", "north", topic="user.arrive", body=body,
                  census={"record": maria, "verified_at": 1})["member"] == "zoe"
        assert Member["zoe"].status == "active" and identities("zoe") == []  # she arrives, without maria's record
    with capital.here():
        assert CensusRecord[maria].quarter == "north"
    assert home(capital, "zoe") == ("south", "", [])


def test_a_member_of_a_realm_whose_capital_keeps_no_directory_arrives_with_the_record_as_before(homes):
    capital, north, south = homes
    with south.here():
        world.person("eve")
        Member["eve"].delete()
    fake_chain.state["peers"]["capital"].answer("quarter_home", {"ok": False, "error": "unknown operation "
                                                                 "'quarter_home'", "kind": "invalid_argument"})
    with south.here():
        ok("federation_message", "north", topic="user.arrive", body=arrival("eve", "north", "south"),
           census={"record": "ab" * 32, "verified_at": 1})
        assert identities("eve") == [("registry", "capital", "verified")]


# ---- The end of a federal vote: the quarters have the grace to report, and a vote that waits has an end


def past(v, seconds):
    """The clock ``seconds`` after the deadline of vote ``v``."""
    later(FederalVote[v].deadline + seconds - fake_chain.now())


def finalize(v):
    return call("federal_vote_finalize", fake_chain.ANONYMOUS, vote=v)


def test_the_vote_is_decided_the_same_whoever_calls_and_however_early():
    v = open_fv("north", "south", "harbor", rule={"absent": "ignore"})
    past(v, 1)
    assert "takes until" in finalize(v)["error"] and FederalVote[v].status == "open"
    assert report("north", v)["ok"] and report("south", v, outcome="failed", yes=0, no=3)["ok"]
    past(v, quarters.GRACE)
    assert "takes until" in finalize(v)["error"]
    assert report("harbor", v)["ok"]  # the last second a leg is taken
    past(v, quarters.GRACE + 1)
    out = ok("federal_vote_finalize", fake_chain.ANONYMOUS, vote=v)
    assert (out["yes"], out["no"], out["absent"]) == (2, 2, 0)  # harbor's leg came in time; the capital's failed


def test_a_vote_every_quarter_has_reported_is_decided_before_its_deadline():
    v = open_fv("north", rule={"absent": "ignore"})
    local_vote(v, "yes", *world.PEOPLE)  # the capital's own leg is decided once everyone there has voted
    assert report("north", v)["ok"]
    assert ok("federal_vote_finalize", fake_chain.ANONYMOUS, vote=v)["status"] == "passed"


def test_a_vote_that_waits_for_absent_quarters_waits_a_week_after_the_grace_then_counts_them_as_no():
    v = open_fv("north", "south")
    assert report("north", v)["ok"]
    end = quarters.GRACE + quarters.WAIT_AT_MOST
    past(v, end)
    assert "waiting for legs from south, until" in finalize(v)["error"]
    past(v, end + 1)
    out = ok("federal_vote_finalize", fake_chain.ANONYMOUS, vote=v)
    assert (out["yes"], out["no"], out["absent"]) == (1, 2, 1)  # north yes; the capital's own leg, and south, no


def test_a_rule_chosen_to_wait_for_as_long_as_it_takes_does():
    v = open_fv("north", "south", rule={"wait_at_most": None})
    past(v, quarters.GRACE + 10 * quarters.WAIT_AT_MOST)
    refused = finalize(v)
    assert "waiting for legs from north, south" in refused["error"] and "until" not in refused["error"]


@pytest.mark.parametrize("absent", ["wait", "no"])
def test_a_vote_opened_before_the_grace_keeps_its_rule_and_gains_the_grace(absent):
    v = open_fv("north", rule={"absent": absent})
    FederalVote[v].rule = {k: x for k, x in FederalVote[v].rule.items() if k not in ("grace", "wait_at_most")}
    past(v, quarters.GRACE)
    assert "takes until" in finalize(v)["error"]
    past(v, quarters.GRACE + 10 * quarters.WAIT_AT_MOST)
    out = finalize(v)
    assert ("waiting for legs from north" in out["error"]) if absent == "wait" else out["ok"]


def test_the_realm_sets_the_grace_and_the_wait_and_a_new_vote_keeps_what_it_opened_with():
    capital("north")
    assert {k: quarters.published_rule()[k] for k in ("grace", "wait_at_most")} == {
        "grace": quarters.GRACE, "wait_at_most": quarters.WAIT_AT_MOST}
    for rule in ({"grace": -1}, {"grace": 2 * 365 * 86400}, {"wait_at_most": "soon"}, {"grace": None}):
        assert "number of seconds" in call("quarter_configure", "ctl", rule=rule)["error"]
    ok("quarter_configure", "ctl", rule={"grace": 3600, "wait_at_most": None})
    reply("north", "federation_message", proposal="P-1", voters=3)
    v = ok("federal_vote_propose", "alice", title="Adopt tax policy 3", action=ACTION)["vote"]
    assert (FederalVote[v].rule["grace"], FederalVote[v].rule["wait_at_most"]) == (3600, None)
    ok("quarter_configure", "ctl", rule={"grace": 60})
    assert FederalVote[v].rule["grace"] == 3600 and federation.reporting_ends(FederalVote[v]) == FederalVote[v].deadline + 3600
    ok("quarter_configure", "ctl", rule={"voters": "quarters", "grace": 120, "wait_at_most": 86400})
    assert (quarters.published_rule()["grace"], quarters.published_rule()["wait_at_most"]) == (120, 86400)
    member_rule = {"voters": "member_realms", "window": 86400, "absent": "no", "at_least": {"realms": 50_000_000}}
    assert "has no grace" in call("quarter_configure", "ctl", rule={**member_rule, "grace": 120})["error"]


def opened_here(monkeypatch):
    """South, a quarter, with federal vote FV-1 open as its capital opened it."""
    quarter(monkeypatch, "south")
    body = {"vote": "FV-1", "action": ACTION, "rule": {**quarters.RULE, "grace": quarters.GRACE}, "proposer": "bob",
            "origin": CAPITAL, "deadline": fake_chain.now() + 7 * 86400}
    body["hash"] = federation.freeze(body["action"], body["rule"], body["deadline"])
    ok("federation_message", CAPITAL, topic="federal_vote.open", body=body)
    return body


def result(body, status="passed"):
    return call("federation_message", CAPITAL, topic="federal_vote.result",
                body={"vote": body["vote"], "status": status, "hash": body["hash"]})


def test_a_quarter_takes_a_result_only_once_it_has_reported_its_leg_or_the_time_to_report_has_ended(monkeypatch):
    body = opened_here(monkeypatch)
    refused = result(body)
    assert refused["kind"] == "conflict" and "has not reported its leg" in refused["error"]
    assert FederalVote["FV-1"].status == "open"
    later(body["deadline"] + quarters.GRACE + 1 - fake_chain.now())
    assert result(body, "failed")["ok"] and FederalVote["FV-1"].status == "failed"


def test_a_quarter_that_has_reported_its_leg_takes_the_result_before_the_deadline(monkeypatch):
    body = opened_here(monkeypatch)
    FederalVoteLeg[f"FV-1:{fake_chain.SELF}"].status = "reported"  # as federal_vote_finalize leaves it here
    assert result(body, "failed")["ok"] and FederalVote["FV-1"].status == "failed"


@pytest.mark.parametrize("window", [0, -5, "3600", True, 2 * 365 * 86400])
def test_a_federal_rule_gives_a_vote_a_window_it_can_be_voted_in(window):
    capital("north")
    refused = call("quarter_configure", "ctl", rule={"window": window})
    assert refused["kind"] == "invalid_argument" and "window" in refused["error"]
    assert ok("quarter_configure", "ctl", rule={"window": 3600})["rule"]["window"] == 3600
