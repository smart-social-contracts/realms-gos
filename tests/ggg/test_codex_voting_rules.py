"""A codex installed while the realm is in setup brings the voting rules its manifest declares (``governance``:
``voting_window_days``, ``approval_threshold``, ``quorum_percent``), which the founder may change until the launch;
the launch refuses a realm whose quorum nobody has decided, and takes an explicit 0. A codex installed after the launch
leaves the realm's rule as it is, and a realm that launched before the launch asked keeps its rule and grows; for any
realm with no quorum realm_monitor notes it, as a choice and not a fault."""

import pytest

import world
from api import codex, orgs, proposals
from core.db import Fail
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
    ok("department_set_policy", "frank", department="Administration", m=1, n=1)  # the root's, which the launch asks for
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
    assert ok("setup_launch", "frank", empty_root=True)["status"] == "alpha"
    assert rule() == (50 * PERCENT, 20 * PERCENT, 3 * DAY)


def governance(**declared):
    """Agora's governance block with ``declared`` over it."""
    return {**package("agora")["manifest"]["governance"], **declared}


def test_a_rule_the_founder_set_before_the_codex_was_installed_stands():
    set_up()
    ok("governance_update", "frank", voting_threshold=60 * PERCENT, voting_window=3 * DAY)
    ok("codex_install", "frank", **package("agora"))
    assert rule() == (60 * PERCENT, 20 * PERCENT, 3 * DAY)  # the codex fills in the quorum, which nobody had set
    ok("codex_install", "frank", **package("dominion", governance=governance(quorum_percent=35)))
    assert rule() == (60 * PERCENT, 35 * PERCENT, 3 * DAY)  # and the next codex replaces what the first brought


def test_a_second_codex_in_setup_brings_its_own_rules_and_what_only_the_first_declared_goes():
    set_up("agora")
    ok("codex_install", "frank", **package("dominion", governance=governance(quorum_percent=35)))
    assert rule() == (50 * PERCENT, 35 * PERCENT, 7 * DAY)
    ok("codex_install", "frank", **package("syntropia", governance={"voting_window_days": 3}))
    assert rule() == (50 * PERCENT, 0, 3 * DAY) and not proposals.quorum_decided()
    assert "nobody has decided the quorum" in call("setup_launch", "frank", empty_root=True)["error"]


def test_a_codex_restored_in_setup_brings_its_rules_back_and_the_founders_stand():
    set_up("agora")
    ok("governance_update", "frank", voting_window=3 * DAY)
    ok("codex_install", "frank", **package("dominion", governance=governance(quorum_percent=35, approval_threshold=0.6)))
    assert rule() == (60 * PERCENT, 35 * PERCENT, 3 * DAY)
    ok("codex_revert", "ctl")
    assert ok("codex_status", "alice")["codex"]["id"].startswith("agora@")
    assert rule() == (50 * PERCENT, 20 * PERCENT, 3 * DAY)


def test_an_upgrade_in_setup_brings_the_new_versions_rules():
    set_up("agora")
    ok("codex_install", "frank", **package("agora", version="9.9.9", governance=governance(quorum_percent=25)))
    assert rule()[1] == 25 * PERCENT


def test_a_codex_uninstalled_in_setup_takes_what_it_brought_and_leaves_what_the_founder_set():
    set_up()
    ok("governance_update", "frank", voting_threshold=60 * PERCENT)
    ok("codex_install", "frank", **package("agora"))
    ok("codex_uninstall", "ctl")
    assert rule() == (60 * PERCENT, 0, 7 * DAY) and not proposals.quorum_decided()
    assert "nobody has decided the quorum" in call("setup_launch", "frank", empty_root=True)["error"]


def test_after_a_launch_with_the_codex_one_yes_alone_does_not_pass_a_proposal():
    set_up("agora")
    ok("setup_launch", "frank", empty_root=True)
    alone = ok("proposal_create", "mallory", title="Housekeeping")["proposal"]
    ok("proposal_vote", "mallory", proposal=alone, choice="yes")
    heard = ok("proposal_create", "alice", title="Bike lane on Main St")["proposal"]
    for member in ("alice", "bob"):
        ok("proposal_vote", member, proposal=heard, choice="yes")
    later(8 * DAY)
    assert ok("proposal_finalize", "ctl", proposal=alone)["status"] == "rejected"  # 1 of 7 votes, under 20 %
    assert ok("proposal_finalize", "ctl", proposal=heard)["status"] == "accepted"  # 2 of 7 votes


def test_a_realm_whose_quorum_nobody_has_decided_does_not_launch_until_someone_does():
    set_up()
    out = call("setup_launch", "frank", empty_root=True)
    assert out["kind"] == "conflict" and "nobody has decided the quorum" in out["error"], out
    assert Realm["1"].status == "setup"
    ok("governance_update", "frank", voting_quorum=10 * PERCENT)
    assert ok("setup_launch", "frank", empty_root=True)["status"] == "alpha"
    assert proposals.NO_QUORUM not in ok("realm_monitor", "ctl")["notes"]


def test_a_founder_who_chooses_no_quorum_launches_and_realm_monitor_notes_it_as_a_choice():
    set_up()
    ok("governance_update", "frank", voting_quorum=0)
    assert ok("setup_launch", "frank", empty_root=True)["status"] == "alpha"
    monitor = ok("realm_monitor", "ctl")
    assert proposals.NO_QUORUM in monitor["notes"] and proposals.NO_QUORUM not in monitor["problems"]


def test_a_codex_that_declares_a_quorum_of_0_launches_with_it():
    set_up("agora", governance={"voting_window_days": 7, "quorum_percent": 0, "approval_threshold": 0.5})
    assert rule()[1] == 0
    assert ok("setup_launch", "frank", empty_root=True)["status"] == "alpha"


@pytest.mark.parametrize("governance, refused", [
    ({"quorum_percent": "twenty"}, "governance.quorum_percent is a number"),
    ({"approval_threshold": True}, "governance.approval_threshold is a number"),
    ({"quorum_percent": 150}, "between 0 and"),
    ({"approval_threshold": 1}, "a voting_threshold of 100 % can never be met"),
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
    ok("setup_launch", "frank", empty_root=True)
    ok("codex_install", "ctl", **package("agora"))
    assert rule() == (60 * PERCENT, 30 * PERCENT, 7 * DAY)


def test_a_realm_that_launched_before_the_launch_asked_keeps_its_rule_and_realm_monitor_notes_it():
    set_up()
    Realm["1"].status = "alpha"  # launched by a release that did not ask for a quorum
    assert not proposals.quorum_decided() and rule()[1] == 0
    assert proposals.NO_QUORUM in ok("realm_monitor", "ctl")["notes"]
    p = ok("proposal_create", "alice", title="x")["proposal"]
    assert Proposal[p].quorum == 0  # nothing changed its rule
    ok("governance_update", "ctl", voting_quorum=20 * PERCENT)
    assert proposals.NO_QUORUM not in ok("realm_monitor", "ctl")["notes"]


def test_a_quarter_given_its_capitals_quorum_of_0_launches(monkeypatch):
    from test_quarter_settings import SETTINGS, push
    from test_quarters import quarter

    quarter(monkeypatch, "south")
    Realm["1"].status = "setup"
    push(SETTINGS)  # the capital's stage, beta
    ok("governance_update", "ctl", voting_quorum=0)  # what furnish() sends from a capital whose quorum is 0
    ok("department_set_policy", "ctl", department="Administration", m=1, n=1)  # and the capital's root policy
    assert ok("setup_launch", "ctl", empty_root=True)["status"] == "beta"


def test_a_quarter_keeps_the_quorum_its_capital_gave_it_when_its_codex_is_installed(monkeypatch):
    from test_quarter_settings import SETTINGS, push
    from test_quarters import quarter

    quarter(monkeypatch, "south")
    Realm["1"].status, Realm["1"].require_marketplace_approval = "setup", False
    push(SETTINGS)
    ok("governance_update", "ctl", voting_quorum=0)  # what furnish() sends from a capital whose quorum is 0
    notice = ok("codex_install", "ctl", **package("agora"))["governance"]
    assert rule()[1] == 0 and proposals.chosen_by()["voting_quorum"] == "governance"
    quorum = {a["key"]: a for a in notice["applied"]}["quorum_percent"]
    assert quorum["note"] == "the codex declares 20 %, the realm keeps the 0 % its capital set"


def test_codex_install_says_which_governance_keys_the_core_applied_and_which_it_leaves_to_the_codex():
    set_up()
    notice = ok("codex_install", "frank", **package("agora", governance=governance(stage="beta")))["governance"]
    assert [(a["key"], a["rule"], a["in_force"], a["chosen_by"]) for a in notice["applied"]] == [
        ("approval_threshold", "voting_threshold", 50 * PERCENT, "codex"),
        ("quorum_percent", "voting_quorum", 20 * PERCENT, "codex"),
        ("voting_window_days", "voting_window", 7 * DAY, "codex")]
    assert not any("note" in a for a in notice["applied"])  # the realm runs what the codex declares
    assert notice["unused"] == ["stage"]  # for the codex's own hooks, if any read them
    assert ok("codex_status", "alice")["governance"] == notice


def test_a_rule_the_founder_set_stands_and_the_notice_says_so():
    set_up()
    ok("governance_update", "frank", voting_threshold=60 * PERCENT)
    notice = ok("codex_install", "frank", **package("agora"))["governance"]
    kept = {a["key"]: a for a in notice["applied"]}["approval_threshold"]
    assert (kept["declares"], kept["in_force"], kept["chosen_by"]) == (0.5, 60 * PERCENT, "governance")
    assert kept["note"] == "the codex declares 50 %, the realm keeps the 60 % its founder set"


def test_after_the_launch_the_notice_says_that_a_rule_changes_by_governance_update():
    set_up()
    ok("governance_update", "frank", voting_quorum=30 * PERCENT, voting_window=3 * DAY)
    ok("setup_launch", "frank", empty_root=True)
    notice = ok("codex_install", "ctl", **package("agora"))["governance"]
    assert {a["key"]: a.get("note") for a in notice["applied"]} == {
        "approval_threshold": None,  # the realm's default is the 50 % the codex declares
        "quorum_percent": "the codex declares 20 %, the realm keeps the 30 % that governance set: after the launch a "
                          "voting rule changes by governance_update",
        "voting_window_days": "the codex declares 7 days, the realm keeps the 3 days that governance set: after the "
                              "launch a voting rule changes by governance_update"}


def test_codex_status_shows_the_voting_rules_in_force_and_who_chose_each():
    set_up()
    assert ok("codex_status", "alice")["governance"] == {"applied": [], "unused": [], "notes": [], "rules": {
        "voting_window": {"value": 7 * DAY, "chosen_by": ""},
        "voting_threshold": {"value": 50 * PERCENT, "chosen_by": ""},
        "voting_quorum": {"value": None, "chosen_by": ""}}}
    ok("governance_update", "frank", voting_quorum=30 * PERCENT)
    ok("codex_install", "frank", **package("agora"))
    rules = ok("codex_status", "alice")["governance"]["rules"]
    assert rules["voting_quorum"] == {"value": 30 * PERCENT, "chosen_by": "governance"}
    assert rules["voting_threshold"] == {"value": 50 * PERCENT, "chosen_by": "codex"}


def test_the_ggg_reply_of_codex_status_stays_the_standards_codex_view():
    import ggg_did
    import ggg_methods

    set_up()
    ok("governance_update", "frank", voting_quorum=30 * PERCENT)
    ok("codex_install", "frank", **package("agora"))
    reply = ggg_methods.ggg_codex_status({"cursor": None, "limit": None, "on_behalf_of": None})["Ok"]
    assert set(reply) == set(ggg_did.SCHEMA["CodexView"][1])  # the realm's own reply alone carries ``governance``
    assert "governance" in ok("codex_status", "alice")


def seeding_root(quorum):
    """Agora's seed with a policy for Administration, the root, of ``quorum`` hundred-millionths."""
    return {"departments": [{"name": "Administration",
                             "policy": {"m": 1, "n": 1, "threshold_of": "cast", "quorum": quorum}}]}


def test_a_codex_whose_root_quorum_is_not_the_realm_wide_one_is_told_that_the_realm_wide_one_applies():
    set_up()
    out = ok("codex_install", "frank", **package("agora", governance=governance(quorum_percent=10),
                                                 seed=seeding_root(40 * PERCENT)))
    assert out["governance"]["notes"] == [
        "the codex declares a quorum of 40 % for Administration, the root department; its votes are realm-wide and use "
        "the realm-wide quorum, 10 %"]
    assert proposals.realm_rule()["quorum"] == 10 * PERCENT  # a note, and nothing else changes


def test_a_codex_whose_root_quorum_is_the_realm_wide_one_gets_no_note():
    set_up()
    out = ok("codex_install", "frank", **package("agora", seed=seeding_root(20 * PERCENT)))
    assert out["governance"]["notes"] == []


UNREADABLE = [float("inf"), float("-inf"), float("nan"), 10**400, 1e300]


@pytest.mark.parametrize("days", UNREADABLE, ids=["infinite", "minus infinite", "NaN", "a huge integer", "1e300"])
def test_a_voting_window_that_is_no_number_a_rule_holds_is_refused_in_setup_and_changes_nothing(days):
    set_up()
    out = call("codex_install", "frank", **package("agora", governance=governance(voting_window_days=days)))
    assert not out["ok"] and out["kind"] != "trap" and "voting_window" in out["error"], out
    assert Codex.count() == 0  # nothing installed, so no rule brought


@pytest.mark.parametrize("value", UNREADABLE, ids=["infinite", "minus infinite", "NaN", "a huge integer", "1e300"])
def test_codex_status_reads_a_codex_installed_with_a_rule_no_realm_holds_and_says_it_keeps_its_own(value):
    """A codex installed already is read, never refused: codex_status leaves the value out, and the note says so."""
    set_up("agora")
    ok("setup_launch", "frank", empty_root=True)
    installed = package("agora")["manifest"]
    row = Codex[f"{installed['id']}@{installed['version']}"]
    row.manifest = {**row.manifest, "governance": governance(voting_window_days=value, quorum_percent=value)}
    status = ok("codex_status", "frank", query=True)
    notes = {entry["key"]: entry.get("note", "") for entry in status["governance"]["applied"]}
    assert "which is no voting_window the realm takes" in notes["voting_window_days"], notes
    assert "which is no voting_quorum the realm takes" in notes["quorum_percent"], notes


@pytest.mark.parametrize("m", [float("inf"), float("nan")], ids=["infinite", "NaN"])
def test_a_root_policy_that_is_no_number_is_refused_in_setup(m):
    """Given in the call, the number is refused with its arguments (core.op.refuse_non_finite); in a manifest the
    install reads from the registry, by the policy's own check."""
    set_up()
    seed = {"departments": [{"name": "Administration", "policy": {"m": m, "n": 2}}]}
    out = call("codex_install", "frank", **package("agora", seed=seed))
    assert not out["ok"] and out["kind"] != "trap" and "policy.m" in out["error"], out
    with pytest.raises(Fail, match="no policy"):
        orgs.declared_policies({"seed": seed})


@pytest.mark.parametrize("days", [float("inf"), float("-inf"), float("nan")], ids=["infinite", "minus infinite", "NaN"])
def test_a_manifest_read_from_the_registry_with_a_rule_that_is_no_finite_number_is_refused(days):
    with pytest.raises(Fail, match="not a finite number"):
        codex.declared_voting_rules({"governance": governance(voting_window_days=days)})
