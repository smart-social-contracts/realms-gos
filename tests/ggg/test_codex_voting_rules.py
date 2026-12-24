"""A codex installed while the realm is in setup brings the voting rules its manifest declares (``governance``:
``voting_window_days``, ``approval_threshold``, ``quorum_percent``), which the founder may change until the launch;
the launch refuses a realm-wide quorum of 0. A codex installed after the launch leaves the realm's rule as it is, and a
realm that launched without a quorum keeps its rule, which realm_monitor names as a problem."""

import pytest

import world
from api import proposals
from core.ratio import PERCENT
from ggg import Calendar, Codex, Proposal, Realm
from kit import call, later, ok
from test_codex import package

DAY = 86400


def set_up(codex=None, **changes):
    """Agora's world in setup, its founder frank, with ``codex`` installed as the wizard installs it."""
    world.build()
    Realm["1"].require_marketplace_approval = False
    ok("setup_step", "ctl", step="install", network="ic", founder="frank")
    ok("setup_step", "frank", step="realm", name="Agora")
    if codex:
        ok("codex_install", "frank", **package(codex, **changes))


def rule():
    r = proposals.realm_rule()
    return r["threshold"], r["quorum"], Calendar["1"].voting_window


@pytest.mark.parametrize("codex", ["agora", "dominion", "syntropia"])
def test_a_codex_installed_in_setup_brings_the_voting_rules_it_declares(codex):
    set_up(codex)
    assert rule() == (50 * PERCENT, 20 * PERCENT, 7 * DAY)
    installed = package(codex)["manifest"]
    recorded = Codex[f"{installed['id']}@{installed['version']}"].voting_rule
    assert (recorded["quorum"], recorded["window"]) == (20 * PERCENT, 7 * DAY)  # what a vote to revert to it follows


def test_the_founder_may_change_them_before_the_launch_and_the_launch_keeps_them():
    set_up("agora")
    ok("governance_update", "frank", voting_window=3 * DAY)  # as the wizard does after installing the codex
    assert ok("setup_launch", "frank")["status"] == "alpha"
    assert rule() == (50 * PERCENT, 20 * PERCENT, 3 * DAY)


def test_after_a_launch_with_the_codex_one_yes_alone_does_not_pass_a_proposal():
    set_up("agora")
    ok("setup_launch", "frank")
    alone = ok("proposal_create", "mallory", title="Housekeeping")["proposal"]
    ok("proposal_vote", "mallory", proposal=alone, choice="yes")
    heard = ok("proposal_create", "alice", title="Bike lane on Main St")["proposal"]
    for member in ("alice", "bob"):
        ok("proposal_vote", member, proposal=heard, choice="yes")
    later(8 * DAY)
    assert ok("proposal_finalize", "ctl", proposal=alone)["status"] == "rejected"  # 1 of 7 votes, under 20 %
    assert ok("proposal_finalize", "ctl", proposal=heard)["status"] == "accepted"  # 2 of 7 votes


def test_a_realm_without_a_quorum_does_not_launch_until_it_sets_one():
    set_up()
    out = call("setup_launch", "frank")
    assert out["kind"] == "conflict" and "set a quorum before the launch" in out["error"], out
    assert Realm["1"].status == "setup"
    ok("governance_update", "frank", voting_quorum=10 * PERCENT)
    assert ok("setup_launch", "frank")["status"] == "alpha"


def test_a_codex_that_declares_a_quorum_of_0_does_not_launch_until_the_founder_sets_one():
    set_up("agora", governance={"voting_window_days": 7, "quorum_percent": 0, "approval_threshold": 0.5})
    assert rule()[1] == 0
    assert "set a quorum before the launch" in call("setup_launch", "frank")["error"]


@pytest.mark.parametrize("governance, refused", [
    ({"quorum_percent": "twenty"}, "governance.quorum_percent is a number"),
    ({"approval_threshold": True}, "governance.approval_threshold is a number"),
    ({"quorum_percent": 150}, "between 0 and"),
    ({"voting_window_days": -1}, "voting_window"),
])
def test_a_codex_whose_voting_values_cannot_be_rules_is_not_installed(governance, refused):
    set_up()
    out = call("codex_install", "frank", **package("agora", governance=governance))
    assert not out["ok"] and refused in out["error"], out
    assert Codex.count() == 0 and rule()[1] == 0


def test_a_codex_installed_after_the_launch_leaves_the_rule_as_it_is():
    set_up()
    ok("governance_update", "frank", voting_quorum=30 * PERCENT, voting_threshold=60 * PERCENT)
    ok("setup_launch", "frank")
    ok("codex_install", "ctl", **package("agora"))
    assert rule() == (60 * PERCENT, 30 * PERCENT, 7 * DAY)


def test_a_realm_that_launched_without_a_quorum_keeps_its_rule_and_realm_monitor_names_it():
    set_up()
    Realm["1"].status = "alpha"  # launched by a release that did not ask for a quorum
    assert rule()[1] == 0 and proposals.NO_QUORUM in ok("realm_monitor", "ctl")["problems"]
    p = ok("proposal_create", "alice", title="x")["proposal"]
    assert Proposal[p].quorum == 0  # nothing changed its rule
    ok("governance_update", "ctl", voting_quorum=20 * PERCENT)
    assert proposals.NO_QUORUM not in ok("realm_monitor", "ctl")["problems"]
