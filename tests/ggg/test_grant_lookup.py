"""The grant a delegate acts under for a member is looked up by the pair: only the grants from that member to that
delegate not yet closed are read, however many grants other members gave the delegate and ended."""
import world
from core import auth
from ggg import Delegation
from kit import denied, later, ok

DAY = 86400


def grant(grantor, delegate="claude-conn", days=30):
    return ok("delegation_grant", grantor, delegate=delegate, groups=["see"], expires_in=days * DAY)["delegation"]


def reads(monkeypatch):
    """The grants active_grant reads, counted."""
    seen = []
    each = auth.each

    def counted(entity, field, value):
        for row in each(entity, field, value):
            if entity is Delegation:
                seen.append(row.id)
            yield row
    monkeypatch.setattr(auth, "each", counted)
    return seen


def test_a_delegate_s_ended_grants_from_others_are_not_read(monkeypatch):
    world.build()
    for _ in range(40):  # grants a member gave the delegate and ended, again and again
        ok("delegation_revoke", "mallory", delegation=grant("mallory"))
    mine = grant("alice")
    seen = reads(monkeypatch)
    assert auth.active_grant("alice", "claude-conn").id == mine
    assert seen == [mine]
    assert ok("me", "claude-conn", on_behalf_of="alice")


def test_the_grant_of_the_pair_is_the_open_one_and_a_lapsed_one_is_refused():
    world.build()
    first = grant("alice")
    ok("delegation_revoke", "alice", delegation=first)
    assert "no active power of attorney" in denied("me", "claude-conn", on_behalf_of="alice")
    second = grant("alice", days=1)
    assert auth.active_grant("alice", "claude-conn").id == second
    later(DAY + 1)
    assert "no active power of attorney" in denied("me", "claude-conn", on_behalf_of="alice")
    assert Delegation[second].status == "expired"


def test_a_grant_made_before_its_pair_was_recorded_is_not_read_and_the_refusal_says_to_grant_again():
    """A grant stored by a release before 0.8.0 has no link: it is no longer read, and the member grants it again."""
    world.build()
    Delegation(id="D-old", grantor="alice", delegate="claude-conn", status="active", scope={"groups": ["see"]},
               expires_at=2_000_000_000, accepted_at=1)
    refused = denied("me", "claude-conn", on_behalf_of="alice")
    assert "no active power of attorney" in refused and "before release 0.8.0" in refused and "grants it again" in refused
    grant("alice")
    assert ok("me", "claude-conn", on_behalf_of="alice")
