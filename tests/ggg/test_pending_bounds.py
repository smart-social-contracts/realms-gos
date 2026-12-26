"""A delegate who is banned or suspended acts for nobody, so it prepares nothing for anyone either. What one delegate
files for one member is bounded: OPEN_MAX actions waiting at once, and FILED_MAX in a day, those it took back
included, with the notices they leave."""
import pytest

import world
from core import pending
from ggg import Notification, PendingAction
from kit import denied, later, ok
from test_pending_actions import ACCOUNT, DAY, file, grant


@pytest.mark.parametrize("status", ["banned", "suspended"])
def test_a_banned_or_suspended_delegate_prepares_nothing(status):
    world.build()
    ok("delegation_accept", "bob", delegation=grant("payout", delegate="bob"))
    ok("user_set_status", "ctl", user="bob", status=status)
    notices = Notification.count()
    assert f"bob is {status}: they act for nobody" in denied("payment_account_add", "bob", on_behalf_of="alice",
                                                              **ACCOUNT)
    assert PendingAction.count() == 0 and Notification.count() == notices


def test_a_delegate_that_takes_back_what_it_files_files_at_most_FILED_MAX_in_a_day():
    world.build()
    grant("payout")
    notices = Notification.count()
    for _ in range(pending.FILED_MAX):
        ok("action_withdraw", "claude-conn", action=file())
    refused = denied("payment_account_add", "claude-conn", on_behalf_of="alice", **ACCOUNT)
    assert f"has filed {pending.FILED_MAX} actions for alice in a day" in refused
    assert PendingAction.count() == pending.FILED_MAX and Notification.count() == notices + pending.FILED_MAX
    later(DAY)  # the first of them is a day old
    assert file()


def test_what_the_member_declines_makes_room_for_the_delegate_the_same_day():
    world.build()
    grant("payout")
    for _ in range(pending.FILED_MAX + 5):
        ok("action_decline", "alice", action=file())
    assert PendingAction.count() == pending.FILED_MAX + 5
