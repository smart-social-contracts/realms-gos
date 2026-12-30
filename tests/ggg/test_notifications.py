import fake_chain
import world
from world import seat
from core import op
from api.notifications import notify
from ggg import Delegation, Event, Follower, Notification, Quarter, Realm, SyncSource, User
from kit import call, denied, ok


def test_story_justice_notifies_mallory_of_her_fine():
    world.build()
    n = ok("notification_send", "ctl", recipient="User:mallory", topic="fine", title="Fine of 500 REALM",
           body="Spam in the forum", href="/justice/CASE-1")["notification"]
    ok("notification_send", "ctl", recipient="User:alice", title="P-7 passed", href="/proposals/P-7")
    mine = ok("notification_list", "mallory")["notifications"]
    assert [(x["title"], x["sender"], x["read"]) for x in mine] == [("Fine of 500 REALM", "ctl", False)]
    assert "not addressed to you" in call("notification_read", "alice", notification=n)["error"]
    assert ok("notification_read", "mallory", notification=n)["read"] == 1
    assert ok("notification_list", "mallory", unread=True) == {"ok": True, "notifications": [], "next": None}


def test_department_notifications_reach_its_staff():
    world.build()
    ok("notification_send", "ctl", recipient="Department:Civil Registry", title="Office closed Friday")
    ok("notification_send", "ctl", recipient="User:bob", title="Your shift")
    assert [n["title"] for n in ok("notification_list", "bob")["notifications"]] == ["Your shift"]
    staff = ok("notification_list", "bob", recipient="Department:Civil Registry")["notifications"]
    assert [n["title"] for n in staff] == ["Office closed Friday"]
    assert ok("notification_list", "alice")["notifications"] == []
    assert "do not read" in call("notification_list", "alice", recipient="Department:Civil Registry")["error"]
    assert "do not read" in call("notification_read", "alice", all=True, recipient="User:bob")["error"]
    ok("notification_read", "bob", all=True, recipient="Department:Civil Registry")
    assert ok("notification_list", "bob", recipient="Department:Civil Registry", unread=True)["notifications"] == []
    assert ok("notification_list", "dana", recipient="Department:Civil Registry", unread=True)["notifications"]


def test_inbox_pages_and_read_all_runs_in_batches():
    world.build()
    for i in range(5):
        ok("notification_send", "ctl", recipient="User:alice", title=f"n{i}")
    first = ok("notification_list", "alice", count=3)
    rest = ok("notification_list", "alice", count=3, **{"from": first["next"]})
    assert [n["title"] for n in first["notifications"] + rest["notifications"]] == [f"n{i}" for i in range(5)]
    assert rest["next"] is None
    ok("notification_read", "alice", notification=first["notifications"][1]["id"])
    batch = ok("notification_read", "alice", all=True, count=3)
    assert batch["read"] == 2 and batch["next"]
    again = ok("notification_read", "alice", all=True, count=3)
    assert again == {"ok": True, "read": 0, "next": batch["next"]}
    last = ok("notification_read", "alice", all=True, count=3, **{"from": batch["next"]})
    assert last == {"ok": True, "read": 2, "next": None}
    assert ok("notification_list", "alice", unread=True)["notifications"] == []
    assert all(n.read_by == ["alice"] for n in Notification.load_some(1, 10))


def test_notifications_are_delegable_and_sending_needs_the_permission():
    world.build()
    ok("notification_send", "ctl", recipient="User:alice", title="P-7 passed")
    Delegation(id="d1", grantor="alice", delegate="claude-conn", link="alice|claude-conn", status="active",
               scope={"operations": ["self.data_view", "self.data_manage"]}, expires_at=fake_chain.now() + 3600)
    assert len(ok("notification_list", "claude-conn", on_behalf_of="alice", unread=True)["notifications"]) == 1
    ok("notification_read", "claude-conn", on_behalf_of="alice", all=True)
    assert ok("notification_list", "alice", unread=True)["notifications"] == []
    denied("notification_list", fake_chain.ANONYMOUS)
    denied("notification_send", "alice", recipient="User:bob", title="hi")
    assert "unknown" in call("notification_send", "ctl", recipient="User:nobody", title="hi")["error"]


def test_a_delegate_reads_only_the_members_own_inbox():
    world.build()
    ok("notification_send", "ctl", recipient="User:bob", title="Your shift")
    office = ok("notification_send", "ctl", recipient="Department:Civil Registry",
                title="Office closed")["notification"]
    Delegation(id="d1", grantor="bob", delegate="claude-conn", link="bob|claude-conn", status="active",
               scope={"operations": ["self.data_view", "self.data_manage"]}, expires_at=fake_chain.now() + 3600)
    acting = dict(on_behalf_of="bob")
    assert [n["title"] for n in ok("notification_list", "claude-conn", **acting)["notifications"]] == ["Your shift"]
    assert "do not read" in denied("notification_list", "claude-conn", recipient="Department:Civil Registry", **acting)
    assert "do not read" in denied("notification_read", "claude-conn", all=True, recipient="Department:Civil Registry",
                                   **acting)
    assert "not addressed to you" in denied("notification_read", "claude-conn", notification=office, **acting)
    assert [n["title"] for n in ok("notification_list", "bob", recipient="Department:Civil Registry")
            ["notifications"]] == ["Office closed"]


def test_events_newest_first_and_paginated():
    world.build()
    for i in range(5):
        ok("notification_send", "ctl", recipient="User:alice", title=f"n{i}")
    page = ok("events", "ctl", count=3)
    assert [e["args"]["title"] for e in page["events"]] == ["n4", "n3", "n2"]
    rest = ok("events", "ctl", **{"from": page["next"], "count": 3})
    assert [e["args"]["title"] for e in rest["events"]] == ["n1", "n0"] and rest["next"] is None
    denied("events", "alice")


def test_I_EXT_4_the_event_log_is_append_only():
    world.build()
    ok("notification_send", "ctl", recipient="User:alice", title="first")
    before = [(e["id"], e["op"], e["args"]) for e in ok("events", "ctl")["events"]]
    ok("notification_send", "ctl", recipient="User:bob", title="second")
    ok("notification_read", "alice", all=True)
    after = [(e["id"], e["op"], e["args"]) for e in ok("events", "ctl")["events"]]
    assert after[2:] == before and [e[1] for e in after[:2]] == ["notification_read", "notification_send"]
    assert not [n for n, s in op.OPS.items() if "event" in n and not s["read"]]
    assert Event.count() == 3


def test_ops_list_is_public_and_complete():
    out = ok("ops_list", fake_chain.ANONYMOUS)["operations"]
    by_name = {o["name"]: o for o in out}
    assert set(by_name) == set(op.OPS)
    assert by_name["notification_list"] == {"name": "notification_list", "perm": "self.data_view", "read": True,
                                            "delegable": True, "governed": False, "signing": False, "public": False,
                                            "doc": by_name["notification_list"]["doc"]}
    assert "``recipient``" in by_name["notification_list"]["doc"] and by_name["ops_list"]["public"]


def test_a_notice_says_who_sent_it_by_name_and_seat():
    """The user, 2 Dec 2026, reviewing the demo: "the 'from' should have an alias". A reader sees the sender's name and
    the seats they hold, without user.view; a sender the realm has no user for has none."""
    depts = world.build()
    seat("civil-registry.notices", "dana", depts["Civil Registry"], "notification.send", title="Registrar")
    User["dana"].nickname = "Dana Puig"
    ok("notification_send", "dana", recipient="User:alice", title="Your certificate is ready")
    ok("notification_send", "ctl", recipient="User:alice", title="P-7 passed")
    got = {n["title"]: n["from"] for n in ok("notification_list", "alice")["notifications"]}
    assert got["Your certificate is ready"] == {"kind": "user", "name": "Dana Puig", "seats": ["Registrar", "head"]}
    assert got["P-7 passed"] is None     # ctl, the controller, is no user of the realm


def test_a_notice_from_an_office_names_the_office_and_who_sent_it_and_only_from_a_seat_one_holds():
    """The user, 3 Dec 2026: "what if the sender is a department or organization or another realm or quarter?"."""
    depts = world.build()
    seat("civil-registry.notices", "dana", depts["Civil Registry"], "notification.send", title="Registrar")
    User["dana"].nickname = "Dana Puig"
    ok("notification_send", "dana", recipient="User:alice", title="Office closed Friday",
       office="Department:Civil Registry")
    assert "no seat in Department:Justice" in call("notification_send", "dana", recipient="User:alice", title="x",
                                                   office="Department:Justice")["error"]
    [n] = ok("notification_list", "alice")["notifications"]
    assert n["from"] == {"kind": "office", "name": "Civil Registry", "by": "Dana Puig"}


def test_the_realm_a_quarter_and_a_linked_realm_are_named_as_senders():
    world.build()
    Realm["1"].name = "Agora"
    notify("User:alice", "Your bill is ready")  # the realm's own notice: no sender
    Quarter(id="qqqqq-cai", name="Russafa", index=3)
    SyncSource(id="sssss-cai", name="Comunitat Valenciana", status="active")
    Follower(id="fffff-cai", name="Russafa Youth Council", status="active")
    for sender in ("qqqqq-cai", "sssss-cai", "fffff-cai", "zzzzz-cai"):
        notify("User:alice", f"from {sender}", sender=sender)
    got = {n["title"]: n["from"] for n in ok("notification_list", "alice")["notifications"]}
    assert got["Your bill is ready"] == {"kind": "realm", "name": "Agora"}
    assert got["from qqqqq-cai"] == {"kind": "quarter", "name": "Russafa"}
    assert got["from sssss-cai"] == {"kind": "realm", "name": "Comunitat Valenciana"}
    assert got["from fffff-cai"] == {"kind": "realm", "name": "Russafa Youth Council"}
    assert got["from zzzzz-cai"] is None  # a canister the realm does not know
