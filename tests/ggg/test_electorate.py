"""Who may vote is fixed when the vote opens (ggg I-GOV-2, I-GOV-3, I-GOV-7): for a realm-wide proposal, the members
counted then who are still active; for a department's, the holders of the seats filled then. A member who joins, comes
back from inactive or suspended, or takes a seat later votes on the next proposal, and the vote ends early only once
everyone counted has voted."""

import world
from ggg import Appointment, Department, Fund, Member, Proposal, Realm
from ic_python_db import Database
from kit import call, denied, later, ok, rows
from test_department_majority import council, file, vote
from test_treasury import ledger_ok, payouts, receive, setup_finance

DAY = 86400
PAY_MALLORY = {"op": "transfer_create", "args": {"fund": "ROOT", "to": "User:mallory", "amount": 500_000}}


def motion(by="alice"):
    return ok("proposal_create", by, title="Bike lane on Main St")["proposal"]


def everyone_votes(proposal, choice="yes", but=()):
    for member in world.PEOPLE:
        if member not in but:
            ok("proposal_vote", member, proposal=proposal, choice=choice)


def test_members_who_join_after_a_vote_opens_neither_vote_on_it_nor_end_it():
    setup_finance()
    receive(1_000_000)
    ledger_ok()
    paid = len(payouts())
    p = ok("proposal_create", "mallory", title="Roads", action=PAY_MALLORY)["proposal"]
    later(60)
    for n in range(len(world.PEOPLE)):
        world.person(f"newcomer-{n}")
        assert "not eligible" in denied("proposal_vote", f"newcomer-{n}", proposal=p, choice="yes")
    assert (Proposal[p].status, Proposal[p].tally["yes"], len(payouts())) == ("voting", 0, paid)
    assert ok("proposal_vote", "newcomer-0", proposal=motion("newcomer-0"), choice="yes")  # the next vote counts them


def test_members_who_join_in_the_same_second_the_vote_opens_do_not_vote_on_it():
    world.build()
    world.person("before")  # joined in the same second, before the vote opened: counted
    p = motion()
    world.person("after")
    assert Proposal[p].tally["eligible"] == len(world.PEOPLE) + 1
    assert "not eligible" in denied("proposal_vote", "after", proposal=p, choice="yes")
    ok("proposal_vote", "before", proposal=p, choice="yes")


def test_strangers_who_join_an_open_realm_after_a_vote_opens_cannot_pass_it():
    setup_finance()
    receive(1_000_000)
    Realm["1"].open_registration = True
    ledger_ok()
    paid = len(payouts())
    p = ok("proposal_create", "mallory", title="Roads", action=PAY_MALLORY)["proposal"]
    later(60)
    for n in range(2 * len(world.PEOPLE)):
        ok("realm_join", f"fresh-{n}")
        assert "not eligible" in denied("proposal_vote", f"fresh-{n}", proposal=p, choice="yes")
    assert Proposal[p].status == "voting" and len(payouts()) == paid


def test_the_vote_ends_early_once_everyone_counted_when_it_opened_has_voted():
    world.build()
    p = motion()
    world.person("newcomer")
    everyone_votes(p, but=("mallory",))
    assert Proposal[p].status == "voting"
    ok("proposal_vote", "mallory", proposal=p, choice="no")
    assert Proposal[p].status == "accepted"  # every one of the seven counted has voted


def test_a_member_who_leaves_and_joins_again_during_a_vote_does_not_vote_on_it_again():
    world.build()
    p = motion()
    ok("proposal_vote", "mallory", proposal=p, choice="no")
    ok("user_remove", "ctl", user="mallory")
    later(60)
    world.person("mallory")
    assert "not eligible" in denied("proposal_vote", "mallory", proposal=p, choice="yes")
    assert Proposal[p].tally["no"] == 1  # the vote cast while a member stands (I-GOV-2)


def test_a_member_suspended_when_a_vote_opens_and_reinstated_during_it_does_not_vote_on_it():
    world.build()
    ok("user_set_status", "ctl", user="mallory", status="suspended")
    p = motion()
    assert Proposal[p].tally["eligible"] == len(world.PEOPLE) - 1
    ok("user_set_status", "ctl", user="mallory", status="active")
    assert "not eligible" in denied("proposal_vote", "mallory", proposal=p, choice="no")
    everyone_votes(p, but=("mallory",))
    assert Proposal[p].status == "accepted"  # everyone counted has voted
    later(1)
    ok("proposal_vote", "mallory", proposal=motion(), choice="no")  # the next vote counts them


def test_a_member_suspended_during_a_vote_votes_on_it_no_more_once_reinstated():
    world.build()
    p = motion()
    ok("proposal_vote", "mallory", proposal=p, choice="yes")
    ok("user_set_status", "ctl", user="mallory", status="suspended")
    later(60)
    ok("user_set_status", "ctl", user="mallory", status="active")
    assert "not eligible" in denied("proposal_vote", "mallory", proposal=p, choice="no")
    assert Proposal[p].tally["yes"] == 1


def test_a_member_reinstated_before_a_vote_opens_votes_on_it():
    world.build()
    ok("user_set_status", "ctl", user="mallory", status="inactive")
    ok("user_set_status", "ctl", user="mallory", status="active")
    later(1)
    p = motion()
    assert Proposal[p].tally["eligible"] == len(world.PEOPLE)
    ok("proposal_vote", "mallory", proposal=p, choice="yes")


def test_a_delegate_votes_only_for_a_member_counted_when_the_vote_opened():
    world.build()
    p = motion()
    world.person("newcomer")
    for member in ("alice", "newcomer"):
        ok("delegation_grant", member, delegate="claude-conn", groups=["vote"], expires_in=DAY)
    ok("proposal_vote", "claude-conn", on_behalf_of="alice", proposal=p, choice="yes")
    out = call("proposal_vote", "claude-conn", on_behalf_of="newcomer", proposal=p, choice="yes")
    assert not out["ok"] and "not eligible" in out["error"], out


def finance_decides_roads_two_of_three():
    """Finance seats bob, carla and dana as treasurers, decides 2 of 3 and owns ROADS, which holds 1,000."""
    depts = setup_finance()
    finance = depts["Finance"]
    world.grant(finance, "transfer.create")
    Fund["ROADS"].department = finance
    world.seat("finance.treasurer", "carla", finance)
    world.seat("finance.treasurer", "dana", finance)
    world.policy(finance, 2, 3)
    receive(1_000_000)
    Fund["ROADS"].balances = {"REALM": 1_000}
    ledger_ok()
    return finance


def test_a_seat_filled_after_a_department_vote_opens_does_not_vote_on_it():
    finance = finance_decides_roads_two_of_three()
    p = ok("transfer_create", "bob", fund="ROADS", to="alice", amount=5)["proposal"]
    assert Proposal[p].tally["eligible"] == 3
    world.person("eve")
    world.seat("finance.treasurer", "eve", finance)
    assert "not eligible" in denied("proposal_vote", "eve", proposal=p, choice="yes")


def test_a_seat_handed_to_someone_else_during_a_vote_gives_one_approval_not_two():
    finance = finance_decides_roads_two_of_three()
    paid = len(payouts())
    p = ok("transfer_create", "bob", fund="ROADS", to="alice", amount=5)["proposal"]
    ok("proposal_vote", "bob", proposal=p, choice="yes")
    seat = Appointment["finance.treasurer:bob"]
    seat.status, seat.ended_at = "ended", seat.started_at  # as the department's decision to end it would
    world.person("eve")
    world.seat("finance.treasurer", "eve", finance)
    assert "not eligible" in denied("proposal_vote", "eve", proposal=p, choice="yes")
    assert Proposal[p].status == "voting" and len(payouts()) == paid
    ok("proposal_vote", "carla", proposal=p, choice="yes")  # the seats held when it opened decide
    assert Proposal[p].status == "executed" and len(payouts()) == paid + 1


def test_a_second_vote_keeps_the_electorate_of_the_first():
    council()
    p = file()
    world.person("eve")
    world.seat("civil-registry.eve", "eve", Department["Civil Registry"])
    vote(p, alice="yes", carla="no", dana="abstain", bob="abstain")
    assert Proposal[p].first_vote is not None and Proposal[p].status == "voting"  # the tie opened a second vote
    assert "not eligible" in denied("proposal_vote", "eve", proposal=p, choice="yes")
    vote(p, alice="yes")


ELECTORATE = ("next_member_row", "next_seat_row", "electorate_at")


def stored_by_the_release_before(entity, alias, *fields):
    """Save the row of ``entity`` named ``alias`` as the release before this one stored it, without ``fields``, and
    forget the loaded copy: what the realm reads after an upgrade."""
    db = Database.get_instance()
    row = {k: v for k, v in db.load(entity.__name__, entity[alias]._id).items() if k not in fields}
    db.save(entity.__name__, entity[alias]._id, row)
    db.clear_registry()


def test_a_vote_open_when_the_realm_is_upgraded_counts_the_members_who_had_joined_by_the_second_it_opened():
    world.build()
    p = motion()
    stored_by_the_release_before(Proposal, p, *ELECTORATE)
    for m in rows(Member):
        stored_by_the_release_before(Member, m.id, "active_since")
    assert (Proposal[p].next_member_row, Proposal[p].electorate_at, Member["alice"].active_since) == (0, 0, 0)
    later(60)
    world.person("newcomer")
    assert "not eligible" in denied("proposal_vote", "newcomer", proposal=p, choice="yes")
    ok("user_set_status", "ctl", user="mallory", status="suspended")
    ok("user_set_status", "ctl", user="mallory", status="active")
    assert "not eligible" in denied("proposal_vote", "mallory", proposal=p, choice="yes")
    everyone_votes(p, but=("mallory",))
    assert Proposal[p].status == "voting"  # mallory was counted when it opened, and votes no more
    later(8 * DAY)
    assert ok("proposal_finalize", "ctl", proposal=p)["status"] == "accepted"


def test_a_department_vote_open_when_the_realm_is_upgraded_counts_the_seats_filled_by_the_second_it_opened():
    finance = finance_decides_roads_two_of_three()
    paid = len(payouts())
    p = ok("transfer_create", "bob", fund="ROADS", to="alice", amount=5)["proposal"]
    stored_by_the_release_before(Proposal, p, *ELECTORATE)
    later(60)
    world.person("eve")
    world.seat("finance.treasurer", "eve", finance)
    assert "not eligible" in denied("proposal_vote", "eve", proposal=p, choice="yes")
    ok("proposal_vote", "bob", proposal=p, choice="yes")
    ok("proposal_vote", "carla", proposal=p, choice="yes")
    assert Proposal[p].status == "executed" and len(payouts()) == paid + 1


def test_a_vote_carried_over_an_upgrade_keeps_its_electorate_in_its_second_vote():
    council()
    p = file()
    stored_by_the_release_before(Proposal, p, *ELECTORATE)
    later(60)
    world.person("eve")
    world.seat("civil-registry.eve", "eve", Department["Civil Registry"])
    assert "not eligible" in denied("proposal_vote", "eve", proposal=p, choice="yes")
    vote(p, alice="yes", carla="no", dana="abstain", bob="abstain")
    assert Proposal[p].first_vote is not None and Proposal[p].status == "voting"  # the tie opened a second vote
    assert Proposal[p].next_member_row == 0  # still carried over: it goes by the second its first vote opened
    assert "not eligible" in denied("proposal_vote", "eve", proposal=p, choice="yes")
    vote(p, alice="yes")


def test_a_second_vote_open_when_the_realm_is_upgraded_counts_the_seats_filled_by_the_second_it_opened():
    council()
    p = file()
    vote(p, alice="yes", carla="no", dana="abstain", bob="abstain")
    later(60)
    vote(p, alice="yes")
    stored_by_the_release_before(Proposal, p, *ELECTORATE)  # its first vote's opening is not kept: only the second's
    later(60)
    world.person("eve")
    world.seat("civil-registry.eve", "eve", Department["Civil Registry"])
    assert "not eligible" in denied("proposal_vote", "eve", proposal=p, choice="yes")
    vote(p, carla="yes")
