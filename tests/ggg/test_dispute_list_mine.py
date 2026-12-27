"""dispute_list_mine: the disputes a member filed or answers for, as dispute_get shows them, with or without a
description. It reads nothing dispute_get does not give the same caller."""
import fake_chain
import world
from core import auth
from ggg import Delegation
from kit import call, denied, ok
from test_justice import agora


def mine(user, count=1):
    out, start = [], 1
    while start:
        page = ok("dispute_list_mine", user, **{"from": start, "count": count})
        out, start = out + page["disputes"], page["next"]
    return out


def ids(user, count=1):
    return {d["id"] for d in mine(user, count)}


def filed():
    """Disputes against a member and an organization without a description, and against a department with one."""
    agora()
    return {"mallory": ok("dispute_file", "alice", respondent="mallory", title="Fence on the boundary")["dispute"],
            "infra": ok("dispute_file", "bob", respondent="Department:Infrastructure", title="Permit refused",
                        description_ref="vetkey:bob:d1")["dispute"],
            "buildco": ok("dispute_file", "alice", respondent="Organization:buildco", title="Late works")["dispute"]}


def test_each_person_lists_exactly_the_disputes_dispute_get_shows_them():
    d = filed()
    for user in world.PEOPLE + ("ruth", "dana"):
        readable = {i for i in d.values() if call("dispute_get", user, dispute=i)["ok"]}
        assert ids(user) == ids(user, count=500) == readable, user
    assert ids("alice") == {d["mallory"], d["buildco"]}
    assert ids("mallory") == {d["mallory"]}  # the defendant, of a dispute filed without a description
    assert ids("carla") == {d["infra"]}  # a seat in Infrastructure
    assert ids("bob") == {d["infra"], d["buildco"]}  # its claimant, and BuildCo's admin
    assert ids("elena") == set()


def test_each_dispute_is_listed_in_full_as_dispute_get_gives_it():
    d = filed()
    for row in mine("bob"):
        assert row == ok("dispute_get", "bob", dispute=row["id"])["dispute"]
    assert {r["id"]: r["description_ref"] for r in mine("carla")} == {d["infra"]: "vetkey:bob:d1"}


def test_a_page_of_someone_else_s_disputes_is_empty_and_goes_on():
    d = filed()
    page = ok("dispute_list_mine", "mallory", **{"from": 2, "count": 1})
    assert page["disputes"] == [] and page["next"] == 3
    assert ok("dispute_list_mine", "mallory", **{"from": 3})["next"] is None
    assert ids("mallory") == {d["mallory"]}


def test_a_banned_member_lists_their_own_disputes_and_not_their_organization_s():
    d = filed()
    ok("user_set_status", "ctl", user="bob", status="banned")
    assert ids("bob") == {d["infra"]}


def test_it_is_refused_without_the_permission_to_read_ones_disputes():
    filed()
    assert "dispute.view" in denied("dispute_list_mine", "eve")


def test_a_dispute_the_legislation_keeps_from_dispute_get_is_left_out():
    d = filed()
    auth.use_forbids(None, unloaded=("dispute_get",))
    try:
        assert "forbidden by the legislation" in denied("dispute_get", "alice", dispute=d["mallory"])
        assert ids("alice") == set()
    finally:
        auth.use_forbids(None)
    assert ids("alice") == {d["mallory"], d["buildco"]}


def test_a_delegate_with_a_see_grant_lists_the_member_s_disputes():
    d = filed()
    Delegation(id="d1", grantor="mallory", delegate="claude-conn", link="mallory|claude-conn", status="active",
               scope={"groups": ["see"]}, starts_at=fake_chain.now(), expires_at=fake_chain.now() + 86400)
    listed = ok("dispute_list_mine", "claude-conn", on_behalf_of="mallory")["disputes"]
    assert [x["id"] for x in listed] == [d["mallory"]]
