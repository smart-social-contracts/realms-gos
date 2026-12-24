"""A member joins, moves between and leaves the quarters of a realm: two quarters and their capital, each a canister
of its own. The capital keeps the realm's directory of homes; a move is sent by the quarter left and taken by the one
entered."""

import pytest

import fake_chain
import world
from api import quarters
from fake_chain import Peer, rejects
from core.db import each
from ggg import Appointment, GuestUser, HomeQuarter, Invite, Member, Quarter, Realm, User
from kit import call, denied, ok
from sites import Site


def wire(sender, receiver):
    """Calls of ``sender`` to ``receiver``'s federation_message run in ``receiver``, from ``sender``."""
    def deliver(args):
        with receiver.here():
            return call("federation_message", sender.cid, **args)

    for here, there in ((sender, receiver), (receiver, sender)):
        with here.here():
            Quarter[there.cid] or Quarter(id=there.cid, name=there.cid.title(), index=3, status="active")
    fake_chain.state["peers"][receiver.cid] = Peer(receiver.cid, {"federation_message": deliver})


@pytest.fixture
def federation():
    """The test world's people are members of both quarters, as a realm from before the directory may have them, and
    of no capital: north lists them first, so the directory has them living there."""
    capital = Site("capital")
    with capital.here():
        for who in world.PEOPLE:
            Member[who].delete()
    north, south = Site("north", capital), Site("south", capital)
    for quarter in (north, south):
        capital.register(quarter)
        assert quarter.catch_up() == ""
    wire(north, south)
    return capital, north, south


def profiles(who):
    return [p.id for p in User[who].profiles]


def home(capital, who):
    with capital.here():
        row = HomeQuarter[who]
        return (row.quarter, row.moving_to, list(row.also)) if row else None


def opened(site):
    with site.here():
        Realm["1"].open_registration = True


def seatless():
    """One of the test world's people who holds no seat here, and so can be removed."""
    return next(p for p in world.PEOPLE if not any(a.status == "active" for a in each(Appointment, "user", p)))


def meanwhile(site, action):
    """The capital answers ``site``'s next call of quarter_home only after ``action`` has run on ``site``, as another
    call that comes in while the first waits for the capital. Returns what ``action`` gave."""
    answer, seen = site.ask_capital("quarter_home"), {}

    def later(args):
        if not seen:
            seen["out"] = None  # the action's own calls are answered at once
            with site.here():
                seen["out"] = action()
        return answer(args)
    fake_chain.state["peers"]["capital"].answer("quarter_home", later)
    return seen


def arrival(who, sender, to, moved_at=1, **over):
    signature = quarters.digest({"subject": f"User:{who}", "from": sender, "to": to, "moved_at": moved_at})
    return {"user": who, "from": sender, "moved_at": moved_at, "signature": signature, **over}


# ---- The directory of homes


def test_the_members_a_realm_had_before_are_listed_and_those_in_two_quarters_shown_to_its_people(federation):
    capital, north, south = federation
    assert home(capital, "alice") == ("north", "", ["south"])
    with capital.here():
        listed = ok("home_conflicts", "ctl")["homes"]
        assert {h["id"] for h in listed} == set(world.PEOPLE)
        assert Quarter["north"].homes_listed and Quarter["south"].homes_listed
    for site in (north, south):  # nobody is removed
        with site.here():
            assert all(Member[who].status == "active" for who in world.PEOPLE)


def test_a_newcomer_joins_one_quarter_and_not_a_second(federation):
    capital, north, south = federation
    opened(north), opened(south)
    with north.here():
        ok("realm_join", "zoe")
    assert home(capital, "zoe") == ("north", "", [])
    with south.here():
        refused = denied("realm_join", "zoe")
        assert "member of the quarter north already" in refused and Member["zoe"] is None


def test_a_join_the_capital_refuses_or_misses_leaves_the_invite_unused(federation):
    capital, north, south = federation
    opened(north)
    with north.here():
        ok("realm_join", "zoe")
    with capital.here():
        code = ok("invite_create", "ctl")["invite"]["code"]
    with south.here():
        assert "member of the quarter north already" in denied("realm_join", "zoe", code=code)
    with capital.here():
        assert Invite[quarters.members.digest(code)].uses == 0
    with south.here():
        Invite(id=quarters.members.digest("SOUTH-1"), profile="member", max_uses=1)
        fake_chain.state["peers"]["capital"].answer("quarter_home", rejects("the capital is upgrading"))
        assert "try again" in denied("realm_join", "pau", code="SOUTH-1")
        assert Invite[quarters.members.digest("SOUTH-1")].uses == 0 and Member["pau"] is None


def test_a_move_changes_the_home_and_a_removal_ends_it(federation):
    capital, north, south = federation
    opened(north)
    with north.here():
        ok("realm_join", "zoe")
        ok("self_change_quarter", "zoe", quarter="south")
    assert home(capital, "zoe") == ("south", "", [])
    with south.here():
        Member["zoe"].status = "suspended"  # a suspension or a ban keeps the home
    assert home(capital, "zoe") == ("south", "", [])
    with south.here():
        ok("user_remove", "ctl", user="zoe")
    assert home(capital, "zoe") is None


def test_a_removal_the_capital_misses_reaches_it_at_the_next_catch_up(federation):
    capital, north, _ = federation
    opened(north)
    with north.here():
        ok("realm_join", "zoe")
    fake_chain.state["peers"]["capital"].answer("quarter_home", rejects("the capital is upgrading"))
    with north.here():
        ok("user_remove", "ctl", user="zoe")  # leaving does not wait for the capital
        assert Member["zoe"] is None
    assert home(capital, "zoe") == ("north", "", [])
    fake_chain.state["peers"]["capital"].answer("quarter_home", north.ask_capital("quarter_home"))
    assert north.catch_up() == ""
    assert home(capital, "zoe") is None


def test_a_one_use_code_of_the_quarter_takes_one_join_while_the_capital_answers_another(federation):
    capital, _, south = federation
    with south.here():
        Invite(id=quarters.members.digest("SOUTH-1"), profile="member", max_uses=1)
    other = meanwhile(south, lambda: call("realm_join", "pau", code="SOUTH-1"))
    with south.here():
        refused = call("realm_join", "zoe", code="SOUTH-1")
        assert other["out"]["ok"] and not refused["ok"] and "not valid" in refused["error"]
        assert Invite[quarters.members.digest("SOUTH-1")].uses == 1 and Member["zoe"] is None
    assert home(capital, "pau") == ("south", "", []) and home(capital, "zoe") is None  # the refused join let go


@pytest.mark.parametrize("name,args", [("user_add", {"user": "zoe"}), ("user_import", {"users": [{"user": "zoe"}]})])
def test_an_addition_made_while_the_capital_answers_another_is_refused_and_keeps_the_home(federation, name, args):
    capital, _, south = federation
    other = meanwhile(south, lambda: call(name, "ctl", **args))
    with south.here():
        refused = call(name, "ctl", **args)
        assert other["out"]["ok"] and refused["kind"] == "conflict" and Member["zoe"].status == "active"
    assert home(capital, "zoe") == ("south", "", [])


@pytest.mark.parametrize("where,left", [("south", "north"), ("north", "south")])
def test_a_removal_from_one_of_two_quarters_settles_the_conflict(federation, where, left):
    capital, north, south = federation
    with {"north": north, "south": south}[where].here():
        who = seatless()
        ok("user_remove", "ctl", user=who)
    assert home(capital, who) == (left, "", [])
    with capital.here():
        assert who not in {h["id"] for h in ok("home_conflicts", "ctl")["homes"]}


def test_a_move_to_the_capital_keeps_the_other_membership_noted(federation):
    capital, *_ = federation
    with capital.here():
        quarters.let_go("north", "alice", capital.cid)
        quarters.come_in(capital.cid, "alice", "north")
    assert home(capital, "alice") == (capital.cid, "", ["south"])


def test_someone_removed_while_the_capital_was_down_and_back_before_the_catch_up_keeps_the_home(federation):
    capital, north, _ = federation
    opened(north)
    with north.here():
        ok("realm_join", "zoe")
    fake_chain.state["peers"]["capital"].answer("quarter_home", rejects("the capital is upgrading"))
    with north.here():
        ok("user_remove", "ctl", user="zoe")
    fake_chain.state["peers"]["capital"].answer("quarter_home", north.ask_capital("quarter_home"))
    with north.here():
        ok("realm_join", "zoe")
    assert north.catch_up() == ""
    assert home(capital, "zoe") == ("north", "", [])
    with north.here():
        assert (Realm["1"].sync_state or {}).get("released") == []


def test_the_members_of_a_quarter_that_was_deregistered_can_join_another(federation):
    capital, north, south = federation
    opened(north), opened(south)
    with north.here():
        ok("realm_join", "zoe")
    with capital.here():
        ok("quarter_deregister", "ctl", quarter="north")
    assert home(capital, "alice") == ("north", "", ["south"])
    with south.here():
        ok("realm_join", "zoe")
    assert home(capital, "zoe") == ("south", "", [])
    with capital.here():
        assert quarters.home_of("alice") == "south"  # the other membership is the home now


def test_the_people_two_quarters_hold_leave_out_a_quarter_that_was_deregistered(federation):
    capital, *_ = federation
    with capital.here():
        assert len(ok("home_conflicts", "ctl")["homes"]) == len(world.PEOPLE)
        ok("quarter_deregister", "ctl", quarter="south")
        assert ok("home_conflicts", "ctl")["homes"] == []


def test_a_removal_that_misses_the_capital_while_a_catch_up_tells_it_of_another_waits_for_the_next(federation):
    capital, north, _ = federation
    opened(north)
    with north.here():
        ok("realm_join", "zoe")
        ok("realm_join", "pau")
    peer, answer = fake_chain.state["peers"]["capital"], north.ask_capital("quarter_home")
    peer.answer("quarter_home", rejects("the capital is upgrading"))
    with north.here():
        ok("user_remove", "ctl", user="zoe")

    def later(args):  # the catch-up tells the capital of zoe; pau is removed meanwhile, and misses it
        peer.answer("quarter_home", rejects("the capital is upgrading"))
        with north.here():
            ok("user_remove", "ctl", user="pau")
        peer.answer("quarter_home", answer)
        return answer(args)
    peer.answer("quarter_home", later)
    assert north.catch_up() == ""
    with north.here():
        assert Realm["1"].sync_state["released"] == ["pau"]
    assert home(capital, "zoe") is None and home(capital, "pau") == ("north", "", [])
    assert north.catch_up() == ""
    assert home(capital, "pau") is None


def test_a_removal_the_capital_refuses_stands_and_the_quarter_tells_it_again(federation):
    capital, north, _ = federation
    opened(north)
    with north.here():
        ok("realm_join", "zoe")
    with capital.here():
        ok("quarter_deregister", "ctl", quarter="north")
    with north.here():
        removed = ok("user_remove", "ctl", user="zoe")
        assert Member["zoe"] is None and User["zoe"] is None
        assert "has not let go of the home yet" in removed["note"]
        assert Realm["1"].sync_state["released"] == ["zoe"]


def test_a_quarter_registered_again_lists_its_members_again(federation):
    capital, north, _ = federation
    with capital.here():
        ok("quarter_deregister", "ctl", quarter="north")
    capital.register(north)
    with capital.here():
        assert not Quarter["north"].homes_listed
    assert north.catch_up() == ""
    with capital.here():
        assert Quarter["north"].homes_listed
        rows = [HomeQuarter[p] for p in world.PEOPLE]
        assert all(r.quarter == "north" or "north" in r.also for r in rows)


def test_a_member_suspended_while_the_capital_lets_them_go_does_not_move(federation):
    capital, north, south = federation

    def suspend():
        Member["bob"].status = "suspended"
    meanwhile(north, suspend)
    sent = len(fake_chain.state["calls"])
    with north.here():
        assert "only an active member" in denied("self_change_quarter", "bob", quarter="south")
        assert Member["bob"].status == "suspended" and GuestUser["bob"] is None
    assert home(capital, "bob") == ("north", "", ["south"])  # the move was taken back
    assert not [c for c in fake_chain.state["calls"][sent:] if c[0] == "south"]


def test_an_arrival_counts_only_when_the_directory_has_the_person_moving_from_the_sender(federation):
    capital, north, south = federation
    with south.here():
        world.person("eve")  # unknown to the directory
        Member["eve"].delete()
        refused = call("federation_message", "north", topic="user.arrive", body=arrival("eve", "north", "south"))
        assert refused["kind"] == "forbidden" and "no move of eve from north to south" in refused["error"]
        assert "no move of alice" in call("federation_message", "north", topic="user.arrive",
                                          body=arrival("alice", "north", "south"))["error"]


def test_a_realm_without_quarters_asks_nobody_and_keeps_no_directory():
    world.build()
    Realm["1"].open_registration = True
    sent = len(fake_chain.state["calls"])
    ok("realm_join", "zoe")
    ok("user_remove", "ctl", user="zoe")
    assert fake_chain.state["calls"][sent:] == [] and HomeQuarter.count() == 0


def test_a_quarter_whose_capital_keeps_no_directory_works_as_before(federation):
    capital, north, south = federation
    opened(north)
    old = {"ok": False, "error": "unknown operation 'quarter_home'", "kind": "invalid_argument"}
    fake_chain.state["peers"]["capital"].answer("quarter_home", old)
    with north.here():
        ok("realm_join", "zoe")
        ok("self_change_quarter", "zoe", quarter="south")
    with south.here():
        assert Member["zoe"].status == "active"


# ---- What an arrival does to someone who is a member of the quarter entered already


def test_a_newcomer_arrives_as_an_active_member_with_the_member_profile(federation):
    _, north, south = federation
    opened(north)
    with north.here():
        ok("realm_join", "zoe")
        User["zoe"].profiles = list(User["zoe"].profiles) + [world.profile("admin")]  # what she holds there stays there
        ok("self_change_quarter", "zoe", quarter="south")
        assert Member["zoe"] is None and GuestUser["zoe"].home_quarter == "south"
    with south.here():
        assert Member["zoe"].status == "active" and profiles("zoe") == ["member"] and GuestUser["zoe"] is None
        assert User["zoe"].home_quarter == "south"


def test_an_active_member_of_the_quarter_entered_stays_as_they_are(federation):
    capital, north, south = federation
    with south.here():
        world.person("alice", "admin")
        before = (Member["alice"].status, Member["alice"].joined_at, Member["alice"].active_since, profiles("alice"))
    with north.here():
        ok("self_change_quarter", "alice", quarter="south")
        assert Member["alice"] is None
    with south.here():
        assert (Member["alice"].status, Member["alice"].joined_at, Member["alice"].active_since,
                profiles("alice")) == before
    assert home(capital, "alice") == ("south", "", [])


def test_an_inactive_member_of_the_quarter_entered_is_active_again_from_the_move(federation):
    _, north, south = federation
    with south.here():
        Member["carla"].status = "inactive"
        joined = Member["carla"].joined_at
    fake_chain.state["now"] += 60
    with north.here():
        ok("self_change_quarter", "carla", quarter="south")
    with south.here():
        m = Member["carla"]
        assert (m.status, m.joined_at, m.active_since) == ("active", joined, fake_chain.now())


@pytest.mark.parametrize("status", ["suspended", "banned"])
def test_a_suspended_or_banned_member_of_the_quarter_entered_cannot_move_there(federation, status):
    capital, north, south = federation
    with south.here():
        Member["bob"].status = status
    with north.here():
        assert f"bob is {status} here" in denied("self_change_quarter", "bob", quarter="south")
        assert Member["bob"].status == "active" and GuestUser["bob"] is None
    with south.here():
        assert Member["bob"].status == status
    assert home(capital, "bob") == ("north", "", ["south"])  # the move was taken back


def test_a_member_who_is_not_active_does_not_move(federation):
    _, north, _ = federation
    with north.here():
        for status, why in (("suspended", "only an active member"), ("inactive", "only an active member"),
                            ("banned", "a banned member can only read")):
            Member["dana"].status = status
            assert why in denied("self_change_quarter", "dana", quarter="south")
            assert Member["dana"].status == status and GuestUser["dana"] is None


def test_a_move_counts_only_from_the_quarter_it_names_and_for_someone_who_lives_there(federation):
    _, _, south = federation
    with south.here():
        assert "signature does not match" in call("federation_message", "north", topic="user.arrive",
                                                  body=arrival("eve", "harbor", "south"))["error"]
        GuestUser(id="pau", home_quarter="harbor")
        refused = call("federation_message", "north", topic="user.arrive", body=arrival("pau", "north", "south"))
        assert refused["kind"] == "forbidden" and "lives in harbor" in refused["error"]
        assert Member["eve"] is None and Member["pau"] is None
