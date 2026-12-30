"""ggg_federal_vote_finalize is open to anyone, so its reply holds what anyone may read of the vote: its outcome. Its
action, rule and tally are what federal_vote_list shows, to whoever reads the realm's members' view."""
import fake_chain
import pytest
import ggg_methods as g
from core import auth, op
from kit import later
from test_federation import ANON, QUARTERS, leg, local_vote, open_fv


def finalized(caller):
    v = open_fv(*QUARTERS)
    local_vote(v, "yes", "alice", "bob", "dana", "carla")
    later(8 * 86400)
    for q in QUARTERS:
        assert leg(q, v, "passed", 10, 1)["ok"]
    fake_chain.state["caller"] = caller
    return v, op.run(g.ggg_federal_vote_finalize(v))["Ok"]


@pytest.mark.parametrize("caller", [ANON, "a-stranger"])
def test_anyone_who_finalizes_a_vote_reads_its_outcome(caller):
    v, shown = finalized(caller)
    assert (shown["id"], shown["status"], shown["title"]) == (v, {"Passed": None}, "Adopt tax policy 3")
    assert shown["action"] == {"Motion": None} and shown["rule"] == {"Map": []} and shown["tally"] == {"Map": []}


@pytest.mark.parametrize("caller", ["ctl", "mallory"])
def test_who_reads_the_members_view_reads_the_whole_vote(caller):
    v, shown = finalized(caller)
    assert auth.sees_members_view(caller)
    assert shown["action"]["Call"]["method"] == "ggg_governance_update"
    assert shown["tally"] != {"Map": []} and shown["status"] == {"Passed": None}
