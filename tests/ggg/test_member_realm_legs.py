"""A member realm's leg of a vote of member realms: its counts add up, as a quarter's do (federation.record_leg): yes,
no and abstain are no more than its eligible. The population and eligible are the member realm's own word: eligible is
not bounded by the population it reported, which may be old."""

import pytest
from ggg import FederalVoteLeg
from test_member_realms import ES, TERMS, leg, propose, realm, union  # noqa: F401  the realm fixture


@pytest.fixture
def vote():
    union({**TERMS, "more_than": {"realms": 0}}, es=48, fr=68)
    return propose()


@pytest.mark.parametrize("counts", [dict(yes=3, no=2, eligible=4), dict(yes=1, no=0, abstain=5, eligible=5)])
def test_a_leg_whose_counts_add_up_to_more_than_its_eligible_is_refused(vote, counts):
    out = leg(ES, vote, "passed", **counts)
    assert not out["ok"] and "add up to no more than its eligible" in out["error"]
    assert FederalVoteLeg["id", f"{vote}:{ES}"].status == "open"


def test_a_leg_that_adds_up_is_cast_though_it_counts_more_than_the_population_last_reported(vote):
    out = leg(ES, vote, "passed", yes=60, no=10, abstain=5, eligible=75)  # Spain reported 48 before the vote
    assert out["ok"], out
    assert FederalVoteLeg["id", f"{vote}:{ES}"].status == "reported"
