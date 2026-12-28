"""Earlier releases gave a realm's founder a profile of their own, ``founder``, until the launch. The founder is an
administrator from the install on now (test_setup.py), and no role, invite or upgrade gives the profile any more
(setup.end_founder_profile)."""

import pytest

from api import members, setup
from ggg import Appointment, Invite, Member, Position, Realm, User, UserProfile
from kit import call, denied, ok, rows
from test_setup import profiles, ready_to_launch

EARLIER = ["realm.configure", "codex.install", "extension.install", "org.set_policy"]


def in_setup_as_before(*holders):
    """A realm in setup as an earlier release left it, with ``holders`` of the founder profile; frank is the founder."""
    ready_to_launch()
    User["frank"].profiles = [UserProfile["member"]]
    UserProfile(id="founder", allowed_to=EARLIER)
    for who in holders:
        User[who].profiles = [*User[who].profiles, UserProfile["founder"]]


def a_seat_with_it(who):
    Appointment(id="A-1", user=who, position=Position(id="setup.helper", department=setup.root(),
                                                      profile=UserProfile["founder"]))


def test_a_new_realm_has_no_founder_profile():
    ready_to_launch()
    assert UserProfile["id", "founder"] is None
    assert "founder" in call("role_assign", "ctl", user="alice", profile="founder")["error"]
    assert "has ended" in call("profile_create", "ctl", profile="founder", allowed_to=["realm.configure"])["error"]


@pytest.mark.parametrize("holders, administrators", [
    (["frank"], ["frank"]),
    (["frank", "alice"], ["frank"]),  # a second one, whom an earlier release let the realm have
    (["alice"], []),  # the host took it from the founder: it names the administrator
    ([], []),
])
def test_an_upgrade_in_setup_makes_the_founder_who_holds_it_an_administrator(holders, administrators):
    in_setup_as_before(*holders)
    setup.start()
    assert [who for who in ("frank", "alice") if "admin" in profiles(who)] == administrators
    assert UserProfile["founder"].allowed_to == [] and ok("setup_state", "ctl")["founder"] == "frank"
    denied("setup_step", "alice", step="realm", name="Hers")


def test_a_founder_the_host_had_made_administrator_is_one_once():
    in_setup_as_before("frank")
    ok("role_assign", "ctl", user="frank", profile="admin")
    setup.start()
    setup.start()
    assert profiles("frank") == ["admin", "member"]


def test_an_upgrade_before_the_install_leaves_nobody_an_administrator():
    UserProfile(id="founder", allowed_to=EARLIER)
    setup.start()
    assert UserProfile["founder"].allowed_to == [] and not list(UserProfile["admin"].users)


def test_a_seat_with_it_gives_nothing_after_an_upgrade_in_setup():
    in_setup_as_before("frank")
    a_seat_with_it("alice")
    ok("setup_step", "alice", step="realm", name="Hers")
    setup.start()
    denied("setup_step", "alice", step="realm", name="Mine")


def test_a_launched_realm_keeps_it_for_the_seats_that_have_it_and_gives_it_to_nobody_else():
    in_setup_as_before()
    Realm["1"].status = "alpha"
    a_seat_with_it("alice")
    code = ok("invite_create", "ctl", max_uses=1)["invite"]["code"]
    rows(Invite)[-1].profile = "founder"
    setup.start()
    assert UserProfile["founder"].allowed_to == EARLIER
    assert "requires_vote" not in ok("realm_configure", "alice", welcome_message="Hello")
    assert "has ended" in call("role_assign", "ctl", user="bob", profile="founder")["error"]
    nobody_joined(call("realm_join", "stranger", code=code))


def nobody_joined(refused):
    assert not refused["ok"] and "founder" in refused["error"], refused
    assert Member["id", "stranger"] is None and User["id", "stranger"] is None  # refused before anything is written


def test_an_invite_to_it_that_an_earlier_release_made_admits_nobody():
    ready_to_launch()
    code = ok("invite_create", "ctl", max_uses=1)["invite"]["code"]
    rows(Invite)[-1].profile = "founder"
    nobody_joined(call("realm_join", "stranger", code=code))
    assert rows(Invite)[-1].uses == 0


def test_one_that_a_capital_of_an_earlier_release_gives_admits_nobody(monkeypatch):
    ready_to_launch()

    def redeemed(code, principal):
        yield from ()
        return "founder", ""

    monkeypatch.setattr(members, "capitals_code", lambda code: True)
    monkeypatch.setattr(members, "redeemed_at_capital", redeemed)
    nobody_joined(call("realm_join", "stranger", code="ABC"))
