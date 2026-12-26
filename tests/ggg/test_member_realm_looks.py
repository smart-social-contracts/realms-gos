"""When a member realm looks at the realms it is a member of: once an hour, and when one of them tells it to look now
(link_notify with "active", as the realm of realms does when a vote opens or ends). A notice starts at most one look at a
time, and one every LOOK_PAUSE: whoever can send notices cannot make this realm call the others over and over. A notice
that comes meanwhile is not lost: its look runs after the pause."""

import fake_chain
from api import member_realms
from core import op
from fake_chain import peer
from ggg import Membership, MembershipVote
from kit import later, ok
from test_member_realms import EU, VOTED, info, realm, their_vote  # noqa: F401  the realm fixture

FIRST = {"ok": True, "votes": [], "next": None}


def run_timers(elapsed=0):
    """Run the timers due once ``elapsed`` seconds have passed, and those they set for now; the later ones wait, with
    what is left of their delay."""
    later(elapsed)
    for _ in range(20):
        timers, fake_chain.state["timers"][:] = list(fake_chain.state["timers"]), []
        now = [cb for secs, cb in timers if secs <= elapsed]
        fake_chain.state["timers"] += [(secs - elapsed, cb) for secs, cb in timers if secs > elapsed]
        elapsed = 0
        for cb in now:
            out = cb()
            if hasattr(out, "send"):
                op.run(out)
        if not now:
            return


def member_of_the_eu(votes=FIRST):
    eu = peer(EU, realm_info=info(), link_notify=VOTED, federal_vote_list=lambda args: votes,
              member_realm_report={"ok": True, "member": fake_chain.SELF},
              my_invoices={"ok": True, "invoices": [], "next": None})
    ok("membership_add", "ctl", realm=EU, name="The EU")
    run_timers()
    assert Membership["id", EU].status == "active"
    return eu


def looks(eu):
    return len(eu.sent("federal_vote_list"))


def test_notices_start_one_look_at_a_time_and_one_every_few_minutes():
    eu = member_of_the_eu()
    first = looks(eu)
    assert first == 1  # the link became active: the first look
    for _ in range(25):
        ok("link_notify", EU, side="membership", status="active")
    run_timers()
    assert looks(eu) == first  # within the pause after the last look: none at once
    run_timers(member_realms.LOOK_PAUSE)
    assert looks(eu) == first + 1  # one look for the 25 notices, after the pause
    run_timers(member_realms.LOOK_PAUSE)
    assert looks(eu) == first + 1  # and nothing more while no notice comes


def test_a_notice_during_the_pause_is_not_lost_its_look_runs_after_it():
    listed = dict(FIRST)
    eu = member_of_the_eu(listed)
    run_timers(member_realms.LOOK_PAUSE // 2)
    listed["votes"] = [their_vote("FV-8")]  # a vote opens there, and the EU says so
    ok("link_notify", EU, side="membership", status="active")
    run_timers()
    assert MembershipVote["id", f"{EU}:FV-8"] is None and looks(eu) == 1
    run_timers(member_realms.LOOK_PAUSE)
    assert MembershipVote["id", f"{EU}:FV-8"] is not None and looks(eu) == 2


def test_the_hourly_look_still_comes_and_a_notice_after_a_pause_looks_at_once():
    eu = member_of_the_eu()
    run_timers(member_realms.HOUR)
    assert looks(eu) == 2  # the hour's look
    run_timers(member_realms.LOOK_PAUSE)
    ok("link_notify", EU, side="membership", status="active")
    run_timers()
    assert looks(eu) == 3  # the last look was a pause ago: this notice looks at once
