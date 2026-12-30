"""The action of a vote of member realms is checked as a proposal's is (proposals.check_action), whether the vote is
opened here or a quarter of this realm passes it on (a proposer the directory of homes does not know counts as the
quarter's own): an operation the realm does not know, arguments that are no record, an on_behalf_of, or a number out
of its range opens no vote."""

import pytest
from api import member_realms
from core.db import Fail
from core.ratio import PERCENT
from ggg import FederalVote
from kit import call
from test_member_realms import realm, union  # noqa: F401  the realm fixture

WRONG = [
    {"op": "no_such_operation", "args": {}},
    {"op": "governance_update", "args": "voting_threshold"},
    {"op": "governance_update", "args": {"voting_threshold": 60 * PERCENT, "on_behalf_of": "alice"}},
    {"op": "governance_update", "args": {"voting_threshold": 10 ** 30}},
]


@pytest.mark.parametrize("action", WRONG)
def test_a_vote_opened_here_with_an_action_the_realm_would_refuse_does_not_open(action):
    union(es=48, fr=68)
    with pytest.raises(Fail):
        member_realms.open_vote({**action, "title": "x"}, "")
    assert FederalVote.count() == 0


@pytest.mark.parametrize("action", WRONG)
def test_a_vote_a_quarter_passes_on_is_checked_before_it_is_kept(action):
    from test_quarters import capital

    union(es=48, fr=68)
    capital("north")
    body = {"action": {**action, "title": "x"}, "voters": "member_realms", "proposer": "zoe"}
    out = call("federation_message", "north", topic="federal_vote.propose", body=body)
    assert not out["ok"] and FederalVote.count() == 0


def test_a_right_action_from_a_quarter_still_opens_the_vote():
    from test_quarters import capital
    from test_member_realms import ACTION

    union(es=48, fr=68)
    capital("north")
    body = {"action": {**ACTION, "title": "A threshold of 60 %"}, "voters": "member_realms", "proposer": "zoe"}
    out = call("federation_message", "north", topic="federal_vote.propose", body=body)
    assert out["ok"], out
    assert FederalVote.count() == 1 and next(iter(FederalVote.instances())).voters == "member_realms"
