"""Realms that are members of another, on the real wasm (GGG's model §10): Spain, and France with a quarter of its own, join
the EU; the EU puts a budget rule to them; each decides by its own vote and the EU counts realms and people. In process:
tests/ggg/test_member_realms.py. The realms are built once and the tests below use them in order."""

import pytest
from network import Network

HOUR, DAY = 3600, 86400
LOOK_PAUSE = 5 * 60  # api.member_realms.LOOK_PAUSE: a member realm told to look does so once that long since its last look
QUALIFIED = {"voters": "member_realms", "at_least": {"realms": 55_000_000, "population": 65_000_000}, "absent": "no",
             "window": 7 * DAY}


@pytest.fixture(scope="module")
def net(wasm_of, people):
    return Network(wasm_of("production"), people)


@pytest.fixture(scope="module")
def eu(net):
    return net.realm("The EU")


@pytest.fixture(scope="module")
def spain(net):
    return net.realm("Spain")


@pytest.fixture(scope="module")
def france(net):
    return net.realm("France")


@pytest.fixture(scope="module")
def corsica(net, france):
    quarter = net.realm("Corsica", members=("alice",))
    net.register_quarters(france, quarter)
    return quarter


def settle(net, *realms):
    """Two looks: the first asks the realm of realms, the second reports what was decided since."""
    net.wait(HOUR + 60, rounds=25)


def mine(realm):
    out = realm.ok("membership_vote_list", "founder", query=True)
    assert all(m["error"] == "" for m in out["memberships"]), out["memberships"]
    return out["votes"]


def ask(eu, threshold):
    return eu.ok("federal_vote_propose", "founder", title=f"A threshold of {threshold}", voters="member_realms",
                 action={"op": "governance_update", "args": {"voting_threshold": threshold}})["vote"]


def federal(realm, vote):
    return next(v for v in realm.ok("federal_vote_list", "founder", query=True)["votes"] if v["id"] == vote)


def decide(realm, proposal, choice):
    for name in realm.members:
        if realm.proposal(proposal)["status"] == "voting":
            realm.ok("proposal_vote", name, proposal=proposal, choice=choice)
    if realm.proposal(proposal)["status"] == "voting":
        realm.ok("proposal_finalize", "ctl", proposal=proposal)


def test_two_realms_join_the_eu_by_votes_on_both_sides(net, eu, spain, france, corsica):
    for realm in (spain, france):
        realm.govern("membership_add", {"realm": eu.cid, "name": "The EU"})
        eu.govern("member_realm_accept", {"member": realm.cid})
    net.wait(5)
    members = eu.ok("member_realm_list", "founder", query=True)["members"]
    assert [(m["name"], m["status"], m["population"]) for m in members] == [("Spain", "active", 3), ("France", "active", 5)]
    assert spain.ok("realm_info", None, query=True)["memberships"] == [{"realm": eu.cid, "name": "The EU", "status": "active"}]


def test_the_eus_vote_passes_with_both_and_runs_in_the_eu_alone(net, eu, spain, france, corsica):
    eu.govern("quarter_configure", {"rule": QUALIFIED})
    vote = ask(eu, 60_000_000)
    net.wait(LOOK_PAUSE + 5, rounds=25)  # each is told at once, and looks after the pause, not at its hourly look
    decide(spain, mine(spain)[0]["proposal_id"], "yes")
    own = mine(france)[0]["federal_vote"]  # France has quarters: all of them vote
    for realm in (france, corsica):
        listed = realm.ok("proposal_list", "founder", query=True, status="voting")["proposals"]
        decide(realm, next(p["id"] for p in listed if p["title"].startswith(own)), "yes")
    settle(net)
    settle(net)
    done = federal(eu, vote)
    assert done["status"] == "passed", (done, mine(spain), mine(france))
    assert done["tally"]["reached"]["realms"] == [2, 2] and done["tally"]["reached"]["population"] == [8, 8]
    assert [(v["outcome"], v["yes"]) for v in mine(france)] == [("passed", 5)]
    rules = {r.name: r.shell(
        "from ggg import Realm\nprint(Realm['1'].manifest_data.get('governance', {}).get('voting_threshold'))").strip()
        for r in (eu, spain, france)}
    assert rules == {"The EU": "60000000", "Spain": "None", "France": "None"}


def test_one_realm_is_not_enough_and_the_look_goes_on_after_an_upgrade(net, eu, spain, france, corsica):
    vote = ask(eu, 70_000_000)
    net.wait(LOOK_PAUSE + 5, rounds=25)
    spain.upgrade()
    eu.upgrade()
    decide(spain, mine(spain)[-1]["proposal_id"], "yes")
    settle(net)
    assert mine(spain)[-1]["status"] == "reported" and federal(eu, vote)["status"] == "open"
    net.wait(7 * DAY)
    settle(net)
    done = federal(eu, vote)
    assert done["status"] == "failed" and done["tally"]["reached"]["realms"][0] == 1


def test_the_eu_bills_spain_which_sees_the_invoice(net, eu, spain):
    eu.ok("token_register", "ctl", symbol="TEST", ledger="ryjl3-tyaaa-aaaaa-aaaba-cai", decimals=8)
    bill = eu.ok("invoice_create", "ctl", payer=f"MemberRealm:{spain.cid}", symbol="TEST", amount=500, reason="budget",
                 items=[{"concept": "own resources", "amount": 500}])
    net.wait(5)
    settle(net)
    out = spain.ok("membership_vote_list", "founder", query=True)["memberships"][0]
    assert [(i["id"], i["pay_to"]) for i in out["invoices"]] == [(bill["invoice"], bill["pay_to"])]


def test_a_realm_leaves_by_its_own_vote_and_its_open_leg_goes_with_it(net, eu, spain):
    vote = ask(eu, 80_000_000)
    net.wait(LOOK_PAUSE + 5, rounds=25)
    pending = mine(spain)[-1]["proposal_id"]
    spain.govern("membership_remove", {"realm": eu.cid})
    net.wait(5)
    assert spain.proposal(pending)["status"] == "withdrawn"
    status = {m["name"]: m["status"] for m in eu.ok("member_realm_list", "founder", query=True)["members"]}
    assert status["Spain"]["Ended"]["by"] == spain.cid and status["France"] == "active"
    assert federal(eu, vote)["status"] == "open"  # it waits for France
