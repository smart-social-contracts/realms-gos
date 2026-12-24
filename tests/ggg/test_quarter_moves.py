"""A member moves from one quarter to another: two quarters and their capital, each a canister of its own, the move
sent by the quarter left and handled by the one entered."""

import pytest

import fake_chain
import world
from api import quarters
from fake_chain import Peer
from ggg import GuestUser, Member, Quarter, User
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
    capital = Site("capital")
    north, south = Site("north", capital), Site("south", capital)
    for quarter in (north, south):
        capital.register(quarter)
        assert quarter.catch_up() == ""
    wire(north, south)
    return capital, north, south


def profiles(who):
    return [p.id for p in User[who].profiles]


def arrival(who, sender, to, moved_at=1, **over):
    signature = quarters.digest({"subject": f"User:{who}", "from": sender, "to": to, "moved_at": moved_at})
    return {"user": who, "from": sender, "moved_at": moved_at, "signature": signature, **over}


def test_a_newcomer_arrives_as_an_active_member_with_the_member_profile(federation):
    _, north, south = federation
    with north.here():
        world.person("zoe", "admin")  # what she holds in the quarter she leaves stays there
        ok("self_change_quarter", "zoe", quarter="south")
        assert Member["zoe"] is None and GuestUser["zoe"].home_quarter == "south"
    with south.here():
        assert Member["zoe"].status == "active" and profiles("zoe") == ["member"] and GuestUser["zoe"] is None
        assert User["zoe"].home_quarter == "south"


def test_a_move_to_a_quarter_where_they_are_a_member_changes_nothing_there(federation):
    _, north, south = federation
    with south.here():
        world.person("alice", "admin")
        Member["mallory"].status = "suspended"
        Member["carla"].status = "inactive"
        before = {who: (Member[who].status, Member[who].joined_at, Member[who].active_since, profiles(who))
                  for who in ("alice", "mallory", "carla")}
    with north.here():
        for who in ("alice", "mallory", "carla"):  # active here
            ok("self_change_quarter", who, quarter="south")
            assert Member[who] is None
    with south.here():
        assert {who: (Member[who].status, Member[who].joined_at, Member[who].active_since, profiles(who))
                for who in ("alice", "mallory", "carla")} == before


def test_a_member_banned_in_the_quarter_entered_cannot_move_there(federation):
    _, north, south = federation
    with south.here():
        Member["bob"].status = "banned"
    with north.here():
        assert "banned here" in denied("self_change_quarter", "bob", quarter="south")
        assert Member["bob"].status == "active" and GuestUser["bob"] is None
    with south.here():
        assert Member["bob"].status == "banned"


def test_a_member_who_is_not_active_does_not_move(federation):
    _, north, south = federation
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
