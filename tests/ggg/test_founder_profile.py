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
