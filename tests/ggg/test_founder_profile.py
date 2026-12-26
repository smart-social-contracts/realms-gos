"""The founder profile holds the setup permissions (codex.install, realm.configure.trust_policy and the rest) only while
the realm is in setup (I-ADM-2): the launch takes it from whoever holds it, the recorded founder and anyone else it was
given to, and keeps their other profiles; after the launch nobody is given it, by role_assign, an invite or user_add."""

from ggg import User
from kit import call, ok
from test_setup import ready_to_launch


def profiles(who):
    return sorted(p.id for p in User["id", who].profiles)


def launched_with_a_second_founder():
    ready_to_launch()
    ok("department_set_policy", "frank", department="Administration", m=1, n=1)
    ok("role_assign", "ctl", user="frank", profile="admin")
    before = profiles("alice")
    ok("role_assign", "frank", user="alice", profile="founder")  # in setup: another holder
    assert "founder" in profiles("alice") and "founder" in profiles("frank")
    ok("setup_launch", "frank")
    return before


def test_the_launch_takes_the_founder_profile_from_everyone_who_holds_it_and_nothing_else():
    before = launched_with_a_second_founder()
    assert "founder" not in profiles("alice") and "founder" not in profiles("frank")
    assert profiles("alice") == before and "admin" in profiles("frank")  # their other profiles stay
    assert "codex.install" in call("codex_install", "alice", manifest={}, source="")["error"]


def test_after_the_launch_nobody_is_given_the_founder_profile():
    launched_with_a_second_founder()
    refused = call("role_assign", "ctl", user="bob", profile="founder")
    assert not refused["ok"] and "only while the realm is in setup" in refused["error"]
    assert "founder" not in profiles("bob")


def founder_invite_then_launch(**seat):
    ready_to_launch()
    ok("department_set_policy", "frank", department="Administration", m=1, n=1)
    ok("role_assign", "ctl", user="frank", profile="admin")
    if seat:
        ok("position_edit", "ctl", position=seat["position"], headcount=2)  # a free seat for the invite to give
    code = ok("invite_create", "ctl", profile="founder", max_uses=1, **seat)["invite"]["code"]
    ok("setup_launch", "frank")
    return code


def test_an_invite_to_the_founder_profile_made_in_setup_admits_nobody_after_the_launch():
    from ggg import Invite, Member

    code = founder_invite_then_launch()
    for who in ("stranger", "stranger2"):
        refused = call("realm_join", who, code=code)
        assert not refused["ok"] and "held only while the realm is in setup" in refused["error"]
        assert Member["id", who] is None and User["id", who] is None  # refused before anything is written
    assert [i.uses for i in Invite.load_some(1, Invite.max_id()) if i.profile == "founder"] == [0]


def test_a_seat_a_founder_invite_carries_stays_empty_after_the_launch():
    from ggg import Position

    code = founder_invite_then_launch(position="civil-registry.clerk")
    before = Position["id", "civil-registry.clerk"].appointments
    refused = call("realm_join", "stranger", code=code)
    assert not refused["ok"] and "held only while the realm is in setup" in refused["error"]
    assert [a.user for a in Position["id", "civil-registry.clerk"].appointments] == [a.user for a in before]
    assert User["id", "stranger"] is None


def test_in_setup_a_founder_invite_still_admits():
    ready_to_launch()
    code = ok("invite_create", "ctl", profile="founder", max_uses=1)["invite"]["code"]
    ok("realm_join", "stranger", code=code)
    assert "founder" in profiles("stranger")
