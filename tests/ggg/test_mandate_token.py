"""A mandate's cap (GGG I-GOV-4) is an amount in one token, the realm's currency unless its scope names another: a
contract under it in another token is refused, when it is filed and when the member approves it alike."""
from api import proposals
from ggg import Contract, Mandate, Realm
from kit import call, ok
from test_delegation_affairs import lend, mandate_for_carla


def test_a_contract_in_another_token_than_its_mandates_cap_is_refused_when_filed():
    m = mandate_for_carla()
    Realm["1"].accounting_currency = "REALM"
    out = call("contract_create", "carla", title="Bike lane", mandate=m, value=50000, symbol="ckBTC")
    assert not out["ok"] and "a contract in ckBTC is not within it" in out["error"] and Contract.count() == 0
    ok("contract_create", "carla", title="Bike lane", mandate=m, value=50000)  # in the realm's currency, the cap's
    Mandate[m].scope = {"max_value": 200000, "symbol": "ckBTC"}
    ok("contract_create", "carla", title="Bridge", mandate=m, value=50000, symbol="ckBTC")


def test_a_contract_in_another_token_than_its_mandates_cap_is_refused_when_the_member_approves_it():
    m = mandate_for_carla()
    Realm["1"].accounting_currency = "REALM"
    lend("carla", "money")
    out = call("contract_create", "claude-conn", on_behalf_of="carla", title="Bike lane", mandate=m, value=50000,
               symbol="ckBTC")
    assert not out["ok"] and "is not within it" in out["error"]
    try:
        proposals.contracting("carla", {"title": "Bike lane", "mandate": m, "value": 50000, "symbol": "ckBTC"}, None)
        raise AssertionError("the member's approval of a contract outside its mandate's cap was not refused")
    except proposals.Fail as e:
        assert "is not within it" in str(e)
