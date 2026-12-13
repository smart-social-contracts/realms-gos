"""A registration letter on the real wasm (core.letters): its code and the realm's key come from raw_rand, and whoever
joins with it is verified. The person and the census id are invented."""

import pytest

from network import Network
from test_canister import refused

RATE_LIMIT = 600  # seconds the replica wants between install_code messages as dear as installing this wasm
RECORD = "46-000001-X"


@pytest.fixture(scope="module")
def net(wasm_of, people):
    return Network(wasm_of("production"), people)


def test_a_letter_verifies_who_joins_with_it(net, people):
    realm = net.realm("agora", members=())
    alice, bob = people["alice"], people["bob"]
    ordinary = realm.ok("invite_create", "ctl")["invite"]["code"]
    lost = realm.ok("identity_invite_create", "ctl", record=RECORD)["invite"]
    letter = realm.ok("identity_invite_create", "ctl", record=RECORD, replace=True)["invite"]
    assert len({ordinary, lost["code"], letter["code"]}) == 3
    realm.wait(RATE_LIMIT)
    realm.upgrade()  # the letters, and the key their fingerprints need, outlive an upgrade
    assert "not valid" in refused(realm, "realm_join", alice, code=lost["code"])
    realm.ok("realm_join", alice, code=letter["code"])
    assert [(i["kind"], i["status"]) for i in realm.ok("me", alice, query=True)["identities"]] == [("registry", "verified")]
    assert realm.ok("census_record_get", "ctl", query=True, record=RECORD)["user"] == alice
    assert "already joined" in refused(realm, "identity_invite_create", people["ctl"], record=RECORD)
    realm.ok("realm_join", bob, code=ordinary)
    assert realm.ok("me", bob, query=True)["identities"] == []


def test_the_capital_s_letter_verifies_who_joins_a_quarter(net, people):
    capital, north = net.realm("capital"), net.realm("north", members=())
    net.register_quarters(capital, north)
    code = capital.ok("identity_invite_create", "ctl", record=RECORD)["invite"]["code"]
    maria = people["claude-conn"]  # a principal that is a member of neither
    north.ok("realm_join", maria, code=code)
    (proof,) = north.ok("me", maria, query=True)["identities"]
    assert (proof["kind"], proof["issuer"], proof["status"]) == ("registry", capital.cid, "verified")
    found = capital.ok("census_record_get", "ctl", query=True, record=RECORD)
    assert (found["status"], found["user"], found["quarter"]) == ("joined", maria, north.cid)
