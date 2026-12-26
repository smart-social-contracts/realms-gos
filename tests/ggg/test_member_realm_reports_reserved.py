"""A member realm's leg of a vote of member realms (member_realm_report) is about that vote, as a quarter's leg
(quarter_report) is: when the vote's action is reserved (codex_revert, codex_uninstall), no guard or forbid of the codex
judges it, so a codex cannot stop the vote that would replace it. On any other vote both judge it as before."""

import pytest
from core import legislation
from test_legislation_runtime import activate, layered
from test_member_realms import ES, TERMS, leg, propose, realm, union  # noqa: F401  the realm fixture
from kit import ok

TOWN = "x/town"
GUARDED = '''
from realms.legislation import above

class Foreign(above("foreign")):
    def check_member_realm_report(self, args):
        if args.leg is not None:
            return self.deny("this realm takes no member realm's leg")
'''
FORBIDDING = '''
from realms.legislation import F, above, forbid

class Foreign(above("foreign")):
    no_legs = forbid("member_realm_report", F.leg.is_some(), legislation="no member realm's leg counts here")
'''


@pytest.fixture(autouse=True)
def no_codex_loaded():
    legislation._state.update(codex=legislation.UNKNOWN, box=None, failing=False)
    yield
    legislation.load(None)


def votes():
    """A vote of the member realms on going back to the codex before, and one on an ordinary act."""
    union({**TERMS, "more_than": {"realms": 0}}, es=48, fr=68)
    back = ok("federal_vote_propose", "alice", title="Back to the codex before", voters="member_realms",
              action={"op": "codex_revert", "args": {}})["vote"]
    return back, propose()


@pytest.mark.parametrize("chapter", [GUARDED, FORBIDDING], ids=["guard", "forbid"])
def test_a_codex_cannot_refuse_a_member_realms_leg_of_the_vote_that_would_replace_it(chapter):
    back, ordinary = votes()
    activate(layered({(TOWN, "foreign"): chapter}, layers=[TOWN]))
    refused = leg(ES, ordinary, "passed")  # an ordinary vote: the codex judges the leg, as before
    assert not refused["ok"] and ("no member realm's leg" in refused["error"] or "forbid" in refused["error"])
    assert ok("member_realm_report", ES, population=48, leg=leg_data(back))  # a reserved one: neither judges it
    assert legislation.is_reserved("member_realm_report", {"population": 48, "leg": {"vote": back}})


def test_a_report_without_a_leg_or_of_an_ordinary_vote_is_no_reserved_act():
    back, ordinary = votes()
    assert not legislation.is_reserved("member_realm_report", {"population": 48})
    assert not legislation.is_reserved("member_realm_report", {"population": 48, "leg": {"vote": ordinary}})
    assert not legislation.is_reserved("member_realm_report", {"population": 48, "leg": "not a leg"})


def leg_data(vote):
    from ggg import FederalVote

    return {"vote": vote, "outcome": "passed", "yes": 1, "no": 0, "abstain": 0, "eligible": 1,
            "hash": FederalVote["id", vote].hash}
