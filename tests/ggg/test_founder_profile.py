"""A realm has one founder, who holds the setup permissions (codex.install, realm.configure.trust_policy and the rest) in
the founder profile while the realm is in setup (I-ADM-2). The realm's host alone names another, in place of the one
before; no invite does, and after the launch the profile gives nobody anything. What the founder is from the launch on is
in test_setup.py."""

import json

import pytest

import world
from api import members, setup
from core import op
from ggg import Invite, Member, Realm, User, UserProfile
from kit import call, denied, ok, rows
from test_setup import at_the_root, profiles, ready_to_launch


def founders():
    return [u.id for u in rows(User) if "founder" in profiles(u.id)]


def test_the_host_names_another_founder_in_setup_who_takes_the_place_of_the_one_before():
    ready_to_launch()
    assert (founders(), ok("setup_state", "ctl")["founder"]) == (["frank"], "frank")
    ok("role_assign", "ctl", user="alice", profile="founder")
    assert (founders(), ok("setup_state", "ctl")["founder"]) == (["alice"], "alice")
    denied("setup_step", "frank", step="realm", name="Mine")
    ok("setup_step", "alice", step="realm", name="Hers")
    assert "already has founder" in call("role_assign", "ctl", user="alice", profile="founder")["error"]


def test_the_installer_is_a_host_too():
    ready_to_launch()
    Realm["1"].installer_canister_id = "installer"
    ok("role_assign", "installer", user="alice", profile="founder")
    assert founders() == ["alice"]


def test_an_administrator_who_is_not_the_host_names_no_founder():
    ready_to_launch()
    ok("role_assign", "ctl", user="frank", profile="admin")
    assert "only its host names another" in call("role_assign", "frank", user="alice", profile="founder")["error"]
    assert founders() == ["frank"]


@pytest.mark.parametrize("origin", ["codex", "extension", "task"])
def test_code_that_runs_for_the_host_names_no_founder(origin):
    ready_to_launch()
    args = json.dumps({"user": "alice", "profile": "founder"})
    refused = json.loads(op.run(op.dispatch("role_assign", args, origin=origin, signer="ctl", declared=["role_assign"])))
    assert not refused["ok"] and "only its host names another" in refused["error"], refused
    assert founders() == ["frank"]


def test_after_the_launch_nobody_is_given_the_founder_profile_and_it_gives_nothing():
    ready_to_launch()
    ok("setup_launch", "frank")
    refused = call("role_assign", "ctl", user="bob", profile="founder")
    assert not refused["ok"] and "only while the realm is in setup" in refused["error"]
    assert founders() == [] and UserProfile["founder"].allowed_to == []


@pytest.mark.parametrize("held, founder", [
    (["frank", "alice"], "frank"),  # a second one beside the recorded founder
    (["alice"], "alice"),  # the host gave it to alice and took it from frank, whom the record still names
    (["alice", "bob"], ""),  # to two others: the host names one
])
def test_an_upgrade_in_setup_settles_the_one_founder_of_a_realm_an_earlier_release_let_have_others(held, founder):
    ready_to_launch()
    User["frank"].profiles = [UserProfile["member"]]
    for who in held:
        User[who].profiles = [*User[who].profiles, UserProfile["founder"]]
    setup.start()
    assert (founders(), setup.draft()["founder"]) == ([founder] if founder else [], founder)
    if not founder:
        ok("role_assign", "ctl", user="bob", profile="founder")
    ok("setup_launch", founder or "bob")
    assert at_the_root() == [(setup.ROOT_SEAT, founder or "bob")]
    for who in {"frank", "alice", "bob"} - {founder or "bob"}:
        assert profiles(who) == ["member"]
        assert "codex.install" in call("codex_install", who, manifest={}, source="")["error"]


def test_an_upgrade_in_setup_leaves_a_realm_with_one_founder_or_none_as_it_is():
    ready_to_launch()
    before = setup.draft()
    setup.start()
    assert (founders(), setup.draft()) == (["frank"], before)
    ok("role_revoke", "ctl", user="frank", profile="founder")
    setup.start()
    assert (founders(), setup.draft()) == ([], before)


def test_the_host_names_nobody_before_the_install_names_the_first_founder():
    world.build()
    assert "install names its first founder" in call("role_assign", "ctl", user="alice", profile="founder")["error"]
    assert founders() == []


def test_no_seat_makes_a_founder():
    ready_to_launch()
    refused = call("position_create", "ctl", position="administration.founder", department="Administration", title="Founder",
                   profile="founder")
    assert not refused["ok"] and "no seat does" in refused["error"]


def test_a_founder_profile_a_capital_of_an_earlier_release_gives_admits_nobody(monkeypatch):
    ready_to_launch()

    def redeemed(code, principal):
        yield from ()
        return "founder", ""

    monkeypatch.setattr(members, "capitals_code", lambda code: True)
    monkeypatch.setattr(members, "redeemed_at_capital", redeemed)
    refused = call("realm_join", "stranger", code="ABC")
    assert not refused["ok"] and "no invite does" in refused["error"]
    assert Member["id", "stranger"] is None and User["id", "stranger"] is None


def test_no_invite_makes_a_founder():
    ready_to_launch()
    assert "no invite does" in call("invite_create", "ctl", profile="founder", max_uses=1)["error"]
    code = ok("invite_create", "ctl", max_uses=1)["invite"]["code"]
    rows(Invite)[-1].profile = "founder"  # as an earlier release made one
    refused = call("realm_join", "stranger", code=code)
    assert not refused["ok"] and "no invite does" in refused["error"]
    assert Member["id", "stranger"] is None and User["id", "stranger"] is None  # refused before anything is written
    assert rows(Invite)[-1].uses == 0
