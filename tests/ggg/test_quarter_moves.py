"""A member joins, moves between and leaves the quarters of a realm: two quarters and their capital, each a canister
of its own. The capital keeps the realm's directory of homes; a move is sent by the quarter left and taken by the one
entered."""

import hashlib

import pytest

import fake_chain
import world
from api import members, proposals, quarters
from fake_chain import Peer, rejects
from core.db import each
from ggg import (Appointment, Department, Forward, GuestUser, HomeQuarter, Human, Identity, Invite, Member, Penalty,
                 Position, Proposal, Quarter, Realm, User, Verdict)
from kit import call, denied, fire_timers, later, ok, rows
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
        row = HomeQuarter["id", who]
        return (row.quarter, row.moving_to, list(row.also)) if row else None


def opened(site):
    with site.here():
        Realm["1"].open_registration = True


def seatless():
    """One of the test world's people who holds no seat here, and so can be removed."""
    return next(p for p in world.PEOPLE if not any(a.status == "active" for a in each(Appointment, "user", p)))


def meanwhile(site, action, op="quarter_home"):
    """The capital answers ``site``'s next call of ``op`` only after ``action`` has run on ``site``, as another
    call that comes in while the first waits for the capital. Returns what ``action`` gave."""
    answer, seen = site.ask_capital(op), {}

    def later(args):
        if not seen:
            seen["out"] = None  # the action's own calls are answered at once
            with site.here():
                seen["out"] = action()
        return answer(args)
    fake_chain.state["peers"]["capital"].answer(op, later)
    return seen


def hold(sender, receiver, meanwhile=None, taken=True, after=None, answer=None):
    """Calls of ``sender`` to ``receiver``'s federation_message wait: ``meanwhile`` runs on ``sender`` while the call is
    out, then ``receiver`` takes the message unless not ``taken``, then ``after`` runs on ``sender``; ``answer`` (such as
    a lost one, ``rejects(...)``) replaces what ``receiver`` answered."""
    def deliver(args):
        if meanwhile:
            with sender.here():
                meanwhile()
        out = None
        if taken:
            with receiver.here():
                out = call("federation_message", sender.cid, **args)
        if after:
            with sender.here():
                after()
        return out if answer is None else answer
    fake_chain.state["peers"][receiver.cid] = Peer(receiver.cid, {"federation_message": deliver})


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


@pytest.mark.parametrize("there, text", [("Be kind.", "Be kind."), ("Be quiet.", "")])
def test_a_move_carries_the_terms_the_member_accepted(federation, there, text):
    _, north, south = federation
    opened(north)
    accepted = hashlib.sha256(b"Be kind.").hexdigest()
    with north.here():
        Realm["1"].terms = "Be kind."
        ok("realm_join", "zoe", terms_sha256=accepted)
        at = Member["zoe"].joined_at
    with south.here():
        Realm["1"].terms = there
    later(60)
    with north.here():
        ok("self_change_quarter", "zoe", quarter="south")
    with south.here():
        got = ok("terms_accepted", "zoe", user="zoe")
        assert (got["sha256"], got["accepted_at"], got["text"]) == (accepted, at, text)


def test_terms_changed_while_the_capital_redeems_the_code_do_not_cost_the_person_their_code(federation):
    capital, _, south = federation
    with capital.here():
        code = ok("invite_create", "ctl")["invite"]["code"]
    with south.here():
        Realm["1"].terms = "Be kind."
    meanwhile(south, lambda: setattr(Realm["1"], "terms", "Be quiet."), "quarter_invite_redeem")
    with south.here():
        ok("realm_join", "zoe", code=code, terms_sha256=hashlib.sha256(b"Be kind.").hexdigest())
        assert Realm["1"].terms == "Be quiet." and ok("terms_accepted", "zoe", user="zoe")["text"] == "Be kind."


def test_someone_from_a_quarter_that_records_no_terms_arrives_without_any(federation):
    capital, north, south = federation
    letting_zoe_go(capital, north)
    with south.here():
        ok("federation_message", "north", topic="user.arrive", body=arrival("zoe", "north", "south"))
        assert (Member["zoe"].terms_sha256, Member["zoe"].terms_accepted_at) == ("", 0)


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


# ---- One person, one quarter, one vote: a member on the move acts nowhere until the move ends, as the directory says


def test_a_member_on_the_move_moves_no_further_until_the_move_ends(federation):
    capital, north, south = federation
    opened(north)
    with north.here():
        ok("realm_join", "zoe")
    second = {}
    hold(north, south, meanwhile=lambda: second.update(out=call("self_change_quarter", "zoe", quarter=capital.cid)))
    with north.here():
        assert ok("self_change_quarter", "zoe", quarter="south")["home_quarter"] == "south"
        assert second["out"]["kind"] == "conflict" and "move to south is under way" in second["out"]["error"]
        assert [(f.origin, f.destination) for f in rows(Forward)] == [("north", "south")]
    assert home(capital, "zoe") == ("south", "", [])


def test_a_member_on_the_move_votes_nowhere_and_a_vote_cast_before_stays_where_it_was_cast(federation):
    _, north, south = federation
    opened(north)
    with north.here():
        ok("realm_join", "zoe")
        cast = ok("proposal_create", "alice", title="Bike lane")["proposal"]
        still_open = ok("proposal_create", "alice", title="Trees")["proposal"]
        ok("proposal_vote", "zoe", proposal=cast, choice="yes")
        counted = quarters.population()
    with south.here():
        there = ok("proposal_create", "alice", title="Benches")["proposal"]
    during = {}

    def meanwhile():
        during.update(vote=call("proposal_vote", "zoe", proposal=still_open, choice="yes"),
                      population=quarters.population(), acts=members.may_act_now("zoe"),
                      waited_for=proposals.eligible(Proposal[still_open], "zoe"))
    hold(north, south, meanwhile=meanwhile)
    with north.here():
        ok("self_change_quarter", "zoe", quarter="south")
        assert Proposal[cast].tally["yes"] == 1 and Proposal[still_open].tally["yes"] == 0
    assert "on the move" in during["vote"]["error"] and during["population"] == counted - 1 and not during["acts"]
    assert during["waited_for"]  # still one of the electorate: a veto or casting vote of theirs counts as before
    with south.here():
        assert "not eligible" in denied("proposal_vote", "zoe", proposal=there, choice="yes")


@pytest.mark.parametrize("taken", [False, True])
def test_a_move_whose_answer_is_lost_ends_at_once_as_the_directory_says(federation, taken):
    capital, north, south = federation
    opened(north)
    with north.here():
        ok("realm_join", "zoe")
    hold(north, south, taken=taken, answer=rejects("the answer was lost"))
    with north.here():
        out = call("self_change_quarter", "zoe", quarter="south")
        if taken:
            assert out["ok"] and out["home_quarter"] == "south" and Member["zoe"] is None
            assert GuestUser["zoe"].home_quarter == "south" and len(rows(Forward)) == 1
        else:
            assert "south did not answer" in out["error"] and "you live here still" in out["error"]
            assert Member["zoe"].status == "active" and members.may_act_now("zoe") and not rows(Forward)
        assert (Realm["1"].sync_state or {}).get("moves_to") == []
    assert home(capital, "zoe") == ("south" if taken else "north", "", [])
    with south.here():
        assert (Member["zoe"] is not None) == taken


@pytest.mark.parametrize("ending", ["move_cancel", "catch_up"])
def test_a_move_neither_the_destination_nor_the_capital_answers_ends_with_move_cancel_or_a_catch_up(federation,
                                                                                                    ending):
    capital, north, south = federation
    opened(north)
    with north.here():
        ok("realm_join", "zoe")
    peer, capital_answers = fake_chain.state["peers"]["capital"], north.ask_capital("quarter_home")
    hold(north, south, taken=False, answer=rejects("south is stopped"),
         meanwhile=lambda: peer.answer("quarter_home", rejects("the capital is upgrading")))
    with north.here():
        assert "stays under way" in denied("self_change_quarter", "zoe", quarter="south")
        assert Member["zoe"].moving_to == "south" and not members.may_act_now("zoe")
        assert "under way" in denied("self_change_quarter", "zoe", quarter="south")
    peer.answer("quarter_home", capital_answers)
    if ending == "move_cancel":
        with north.here():
            assert ok("move_cancel", "zoe") == {"ok": True, "home_quarter": "north"}
    else:
        assert north.catch_up() == ""
        with north.here():
            assert Member["zoe"].moving_to == "south"  # it may still have an answer coming
        fake_chain.state["now"] += quarters.MOVE_WAIT
        assert north.catch_up() == ""
    with north.here():
        assert Member["zoe"].status == "active" and members.may_act_now("zoe")
        assert "no move under way" in denied("move_cancel", "zoe")
        assert (Realm["1"].sync_state or {}).get("moves_to") == []
    assert home(capital, "zoe") == ("north", "", [])


@pytest.mark.parametrize("taken", [False, True])
def test_a_move_left_without_its_end_by_a_trap_or_an_upgrade_ends_at_a_catch_up_as_the_directory_says(federation,
                                                                                                     taken):
    capital, north, south = federation
    opened(north)
    with north.here():
        ok("realm_join", "zoe")
        quarters.start_move(Member["zoe"], "south", fake_chain.now())  # what is left of a move whose call never ended
    with capital.here():
        quarters.let_go("north", "zoe", "south")
        if taken:
            quarters.come_in("south", "zoe", "north")
    fake_chain.state["now"] += quarters.MOVE_WAIT
    assert north.catch_up() == ""
    with north.here():
        if taken:
            assert Member["zoe"] is None and GuestUser["zoe"].home_quarter == "south"
            assert [(f.origin, f.destination) for f in rows(Forward)] == [("north", "south")]
        else:
            assert Member["zoe"].status == "active" and members.may_act_now("zoe") and not rows(Forward)
    assert home(capital, "zoe") == ("south" if taken else "north", "", [])


@pytest.mark.parametrize("status", ["suspended", "banned", "inactive"])
def test_a_status_given_during_a_move_wins_over_it_before_the_destination_has_taken_them(federation, status):
    capital, north, south = federation
    opened(north)
    with north.here():
        ok("realm_join", "zoe")
    hold(north, south, meanwhile=lambda: ok("user_set_status", "ctl", user="zoe", status=status))
    with north.here():
        refused = call("self_change_quarter", "zoe", quarter="south")
        assert not refused["ok"] and "you live here still" in refused["error"]
        assert Member["zoe"].status == status and not Member["zoe"].moving_to and not rows(Forward)
    with south.here():
        assert Member["zoe"] is None
    assert home(capital, "zoe") == ("north", "", [])


def test_a_status_given_once_the_destination_has_taken_them_ends_with_the_membership_here(federation):
    capital, north, south = federation
    opened(north)
    with north.here():
        ok("realm_join", "zoe")
    given = {}
    hold(north, south, after=lambda: given.update(out=ok("user_set_status", "ctl", user="zoe", status="banned")))
    with north.here():
        assert ok("self_change_quarter", "zoe", quarter="south")["home_quarter"] == "south"
        assert "zoe lives in south now" in given["out"]["note"] and Member["zoe"] is None
        assert len(rows(Forward)) == 1
    with south.here():
        assert Member["zoe"].status == "active"
    assert home(capital, "zoe") == ("south", "", [])


def judged_suspension(who):
    """On the site this runs in, a final verdict that suspends ``who``, and carla seated to carry it out: the penalty's
    id (test_justice.trial, in a quarter)."""
    world.seat("justice.enforcer", "carla", Department["Justice"], "access.revoke")
    court = ok("court_create", "ctl", name="North Court", operator="Department:Justice")["court"]
    judge = ok("judge_appoint", "ctl", user="elena", court=court, specialization="civil")["judge"]
    dispute = ok("dispute_file", "alice", respondent=who, title="Spam")["dispute"]
    case = ok("dispute_accept", "elena", dispute=dispute, court=court)["case"]
    ok("case_assign", "ctl", case=case, judge=judge)
    verdict = ok("verdict_draft", "elena", case=case, decision="Spam: upheld",
                 penalties=[{"target": who, "kind": "suspension"}])["verdict"]
    ok("verdict_issue", "elena", verdict=verdict)
    later(15 * 86400)
    ok("verdict_finalize", "elena", verdict=verdict)
    return Verdict[verdict].penalties[0].id


def test_a_suspension_by_verdict_once_the_destination_has_taken_them_ends_the_move_as_any_status_does(federation):
    capital, north, south = federation
    opened(north)
    with north.here():
        ok("realm_join", "zoe")
        penalty = judged_suspension("zoe")
    given = {}
    hold(north, south, after=lambda: given.update(out=ok("penalty_execute", "carla", penalty=penalty)))
    with north.here():
        assert ok("self_change_quarter", "zoe", quarter="south")["home_quarter"] == "south"
        assert "zoe lives in south now" in given["out"]["note"] and Member["zoe"] is None
        assert Penalty[penalty].status == "executed"
    with south.here():
        assert Member["zoe"].status == "active"
    assert home(capital, "zoe") == ("south", "", [])


def test_a_member_on_the_move_can_still_be_removed_and_the_move_then_ends(federation):
    capital, north, south = federation
    opened(north)
    with north.here():
        ok("realm_join", "zoe")
    hold(north, south, meanwhile=lambda: ok("user_remove", "ctl", user="zoe"))
    with north.here():
        refused = call("self_change_quarter", "zoe", quarter="south")
        assert "membership here ended" in refused["error"] and Member["zoe"] is None and User["zoe"] is None
    with south.here():
        assert Member["zoe"] is None
    assert home(capital, "zoe") is None


def test_with_a_capital_that_keeps_no_directory_a_move_without_an_answer_leaves_the_member_here(federation):
    _, north, south = federation
    opened(north)
    old = {"ok": False, "error": "unknown operation 'quarter_home'", "kind": "invalid_argument"}
    fake_chain.state["peers"]["capital"].answer("quarter_home", old)
    with north.here():
        ok("realm_join", "zoe")
    hold(north, south, taken=False, answer=rejects("south is stopped"))
    with north.here():
        assert "south did not answer" in denied("self_change_quarter", "zoe", quarter="south")
        assert Member["zoe"].status == "active" and members.may_act_now("zoe")


def test_a_move_to_a_quarter_of_the_release_before_gives_the_home_there_on_the_word_of_the_quarter_left(federation):
    capital, north, south = federation
    opened(north)
    with north.here():
        ok("realm_join", "zoe")
    hold(north, south, taken=False, answer={"ok": True, "message": "FM-1", "member": "zoe"})  # no directory there
    with north.here():
        assert ok("self_change_quarter", "zoe", quarter="south")["home_quarter"] == "south"
    assert home(capital, "zoe") == ("south", "", [])


def letting_zoe_go(capital, north, to="south"):
    """zoe joins north, which lets her go ``to``: the directory has her on the move."""
    opened(north)
    with north.here():
        ok("realm_join", "zoe")
    with capital.here():
        quarters.let_go("north", "zoe", to)


def moved(capital, caller, to="south", who="zoe"):
    with capital.here():
        return call("quarter_home", caller, step="moved", user=who, to=to)


@pytest.mark.parametrize("caller", ["south", "eve", "harbor"])
def test_the_capital_takes_moved_only_from_the_quarter_the_member_lives_in(federation, caller):
    capital, north, _ = federation
    letting_zoe_go(capital, north)
    capital.register(Site("harbor", capital))
    with capital.here():
        ok("quarter_deregister", "ctl", quarter="harbor")
    assert not moved(capital, caller)["ok"]
    assert home(capital, "zoe") == ("north", "south", [])


@pytest.mark.parametrize("to", ["south", "harbor", "capital"])
def test_the_capital_takes_moved_only_to_a_registered_quarter(federation, to):
    capital, north, _ = federation
    letting_zoe_go(capital, north)
    if to == "south":
        with capital.here():
            ok("quarter_deregister", "ctl", quarter="south")
    refused = moved(capital, "north", to=capital.cid if to == "capital" else to)
    assert refused["kind"] == "forbidden" and "not a registered quarter" in refused["error"]
    assert home(capital, "zoe") == ("north", "south", [])


def test_moved_said_twice_or_after_the_destination_took_them_in_changes_nothing(federation):
    capital, north, _ = federation
    letting_zoe_go(capital, north)
    for _ in range(2):
        assert moved(capital, "north")["ok"]
        assert home(capital, "zoe") == ("south", "", [])
    with north.here():
        ok("realm_join", "pau")
    with capital.here():
        quarters.let_go("north", "pau", "south")
        quarters.come_in("south", "pau", "north")  # the destination's own word
    assert moved(capital, "north", who="pau")["ok"]
    assert home(capital, "pau") == ("south", "", [])


def test_a_moved_the_capital_misses_is_told_again_at_the_next_catch_up(federation):
    capital, north, south = federation
    opened(north)
    with north.here():
        ok("realm_join", "zoe")
    peer, capital_answers = fake_chain.state["peers"]["capital"], north.ask_capital("quarter_home")
    hold(north, south, taken=False, answer={"ok": True, "message": "FM-1", "member": "zoe"},
         after=lambda: peer.answer("quarter_home", rejects("the capital is upgrading")))
    with north.here():
        assert ok("self_change_quarter", "zoe", quarter="south")["home_quarter"] == "south"
        assert Realm["1"].sync_state["moved"] == [["zoe", "south"]]
    assert home(capital, "zoe") == ("north", "south", [])
    peer.answer("quarter_home", capital_answers)
    assert north.catch_up() == ""
    assert home(capital, "zoe") == ("south", "", [])
    with north.here():
        assert Realm["1"].sync_state["moved"] == []


def test_the_move_tells_a_member_with_a_passport_proof_that_it_stays_with_the_quarter(federation):
    _, north, _ = federation
    with north.here():
        labels = [line["label"] for line in quarters.moving("bob", {"quarter": "south"}, None)]
        assert "Your passport proof" not in labels
        Identity(id="ID-1", human=Human(id="H-1", user="bob"), kind="passport", issuer="ic-passport-proof",
                 status="verified", subject="ab12")
        lines = {line["label"]: line["value"] for line in quarters.moving("bob", {"quarter": "south"}, None)}
        assert "does not give it again" in lines["Your passport proof"]


# ---- A move ends the mover's office in the quarter left: they act there no more, as a guest of it


def test_a_move_ends_the_movers_department_seats_headship_and_supervised_agents_and_says_which(federation):
    _, north, _ = federation
    with north.here():
        world.seat("civil-registry.bot", "bot-1", Department["Civil Registry"], agent=True, supervisor="dana")
        lines = {line["label"]: line["value"] for line in quarters.moving("dana", {"quarter": "south"}, None)}
        assert "Civil Registry" in lines["Your seats here"] and "bot-1" in lines["Agents you supervise"]
        assert "Civil Registry" in lines["Departments you head"]
        moved = ok("self_change_quarter", "dana", quarter="south")
        assert sorted(seat["appointment"] for seat in moved["seats_ended"]) == ["civil-registry.bot:bot-1",
                                                                               "civil-registry.head:dana"]
        assert Appointment["civil-registry.head:dana"].status == Appointment["civil-registry.bot:bot-1"].status == "ended"
        assert Department["Civil Registry"].head == "" and Appointment["civil-registry.clerk:bob"].status == "active"


def test_a_move_leaves_an_organizations_representatives_as_they_are(federation):
    _, north, _ = federation
    with north.here():
        assert "Your seats here" not in [line["label"] for line in quarters.moving("dr-ana", {"quarter": "south"}, None)]
        assert ok("self_change_quarter", "dr-ana", quarter="south")["seats_ended"] == []
        assert Appointment["clinic-b.physician:dr-ana"].status == "active"
        assert Appointment["clinic-b.records_agent:records-bot"].status == "active"


def test_a_move_that_ends_here_changes_no_seat(federation):
    _, north, south = federation
    hold(north, south, taken=False, answer=rejects("south is stopped"))
    with north.here():
        assert "did not answer" in denied("self_change_quarter", "dana", quarter="south")
        assert Appointment["civil-registry.head:dana"].status == "active" and Department["Civil Registry"].head == "dana"


def test_the_offices_of_those_who_moved_away_under_an_earlier_release_end_at_a_catch_up(federation):
    _, north, _ = federation
    with north.here():
        Member["elena"].delete()  # what a move of the release before left: a guest here, with her seat
        Forward(id="FWD-8", subject="User:elena", origin="north", destination="south", moved_at=1)
        Forward(id="FWD-9", subject="User:dana", origin="north", destination="south", moved_at=1)  # and back since
        state = Realm["1"].sync_state  # as the release before left it: nothing of this step
        Realm["1"].sync_state = {k: v for k, v in state.items() if not k.startswith("offices")}
        assert not any("nobody acts" in n for n in ok("realm_monitor", "ctl")["notes"])
    assert north.catch_up() == ""
    with north.here():
        assert Appointment["justice.judge:elena"].status == "ended"
        assert Appointment["civil-registry.head:dana"].status == "active"  # a member here keeps hers
        assert any("nobody acts in the seats of Justice" in n for n in ok("realm_monitor", "ctl")["notes"])
        assert Realm["1"].sync_state["offices_done"]
        world.seat("justice.judge-2", "frank", Department["Justice"])
        assert not any("nobody acts" in n for n in ok("realm_monitor", "ctl")["notes"])


def test_the_capital_ends_them_once_after_the_upgrade(federation):
    capital, *_ = federation
    with capital.here():
        Forward(id="FWD-9", subject="User:carla", origin=capital.cid, destination="north", moved_at=1)
        quarters.resume()
        fire_timers()
        assert Appointment["infrastructure.planning_officer:carla"].status == "ended"
        assert Appointment["civil-registry.clerk:bob"].status == "active"  # no move of his from here


def test_someone_who_moved_away_takes_no_seat_in_the_quarter_left_and_an_agent_or_a_member_does(federation):
    _, north, _ = federation
    opened(north)
    with north.here():
        ok("realm_join", "zoe")
        ok("self_change_quarter", "zoe", quarter="south")
        assert User["zoe"] is not None and Member["zoe"] is None  # a guest here now
        Position["civil-registry.clerk"].headcount = 4
        for name in ("appoint", "appoint_acting"):
            refused = call(name, "ctl", position="civil-registry.clerk", user="zoe")
            assert refused["kind"] == "conflict" and "no member here" in refused["error"]
        assert not [a for a in rows(Appointment) if a.user == "zoe" and a.status == "active"]
        assert call("appoint", "ctl", position="civil-registry.clerk", user="bot-2", agent=True, supervisor="bob")["ok"]
        assert call("appoint", "ctl", position="civil-registry.clerk", user="alice")["ok"]


def test_someone_known_to_live_in_another_quarter_takes_no_seat_here_as_an_agent_either(federation):
    capital, north, _ = federation
    opened(north)
    with north.here():
        ok("realm_join", "zoe")
        ok("self_change_quarter", "zoe", quarter="south")
        Position["civil-registry.clerk"].headcount = 4
        refused = call("appoint", "ctl", position="civil-registry.clerk", user="zoe", agent=True, supervisor="bob")
        assert refused["kind"] == "conflict" and "no member here" in refused["error"]
    assert home(capital, "alice")[0] == "north"
    with capital.here():
        Position["civil-registry.clerk"].headcount = 4
        refused = call("appoint", "ctl", position="civil-registry.clerk", user="alice", agent=True, supervisor="bob")
        assert refused["kind"] == "conflict" and "no member here" in refused["error"]
        assert call("appoint", "ctl", position="civil-registry.clerk", user="bot-9", agent=True, supervisor="bob")["ok"]


# ---- A quarter and a person are named by their ids alone, never by the number of a row


def test_a_move_to_a_quarter_named_by_the_number_of_a_row_goes_nowhere(federation):
    _, north, _ = federation
    with north.here():
        row = str(Quarter.load_some(1, 1)[0]._id)
        assert Quarter["id", row] is None  # no quarter has that id
        refused = call("self_change_quarter", "alice", quarter=row)
        assert "not an active quarter" in refused["error"] and Member["id", "alice"].moving_to == ""


def test_the_directory_reads_a_person_named_by_the_number_of_a_row_as_that_person(federation):
    capital, *_ = federation
    with capital.here():
        row = str(HomeQuarter.load_some(1, 1)[0]._id)
        assert HomeQuarter["id", row] is None
        quarters.claim("south", [row])  # nobody has a home: the row of that number is someone else's
    assert home(capital, row) == ("south", "", [])


@pytest.mark.parametrize("source", ["nowhere", "south"], ids=["a quarter the capital does not know", "the caller"])
def test_an_arrival_the_directory_does_not_have_is_taken_only_from_another_registered_quarter(federation, source):
    """A quarter that has not listed its members yet may have some the directory does not know: an arrival from it is
    taken on its word. Not from a quarter the capital does not know, nor from the quarter that takes them in."""
    capital, _, _ = federation
    with capital.here():
        refused = call("quarter_home", "south", step="arrive", user="newcomer-1", **{"from": source})
        assert refused["kind"] == "forbidden" and HomeQuarter["newcomer-1"] is None
        Quarter["north"].homes_listed = 0
        ok("quarter_home", "south", step="arrive", user="newcomer-2", **{"from": "north"})
    assert home(capital, "newcomer-2") == ("south", "", [])


@pytest.mark.parametrize("value", ["x" * 257, 7, ["a"]], ids=["too long", "a number", "a list"])
def test_a_quarter_reports_its_codex_as_a_short_text(federation, value):
    capital, _, _ = federation
    with capital.here():
        refused = call("quarter_report", "north", population=3, codex_id=value)
        assert refused["kind"] == "invalid_argument" and "codex_id is a text" in refused["error"]
        assert ok("quarter_report", "north", population=3, codex_id="sha256:" + "a" * 64)["ok"]
