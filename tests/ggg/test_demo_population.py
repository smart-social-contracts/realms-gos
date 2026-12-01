"""A demo realm's head count (``Realm.demo_population``): a demo of a city shows the city's people, who are no rows.

Only a test build shows it, and only where test settings are allowed (a local, test or demo network, or a realm whose
installer allowed test mode). A production build refuses the setting and never reads it.
"""

import importlib.util
from pathlib import Path

import pytest

import fake_chain
import world
from api import listing, quarters, setup
from ggg import Realm
from kit import call, ok

CITY = 850_000


@pytest.fixture
def test_build(monkeypatch):
    """The realm as built by ``pack_realm_backend.py --variant test``; the checked-in variant is production."""
    source = Path(__file__).parents[2] / "scripts" / "build_variants" / "test.py"
    spec = importlib.util.spec_from_file_location("test_build_variant", source)
    variant = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(variant)
    monkeypatch.setattr(setup, "build_variant", variant)
    monkeypatch.setattr(listing, "build_variant", variant)


def on(network, can_test_mode=False):
    world.build()
    Realm["1"].network, Realm["1"].can_test_mode = network, can_test_mode


def numbers():
    return call("realm_numbers", fake_chain.ANONYMOUS)


def test_a_demo_realm_of_a_test_build_shows_its_head_count_and_says_it_is_simulated(test_build):
    on("demo")
    ok("realm_configure", "ctl", demo_population=CITY)
    counted = quarters.population()
    out = numbers()
    assert (out["members"], out["members_counted"], out["members_simulated"]) == (CITY, counted, True)
    assert listing.figures()["users_count"] == CITY  # the registry's listing, which the globe shows
    assert not Realm["1"].test_mode  # no test mode, so none of its banners


@pytest.mark.parametrize("network", ["local", "test"])
def test_a_local_or_test_realm_may_show_one_too(test_build, network):
    on(network)
    ok("realm_configure", "ctl", demo_population=CITY)
    assert numbers()["members"] == CITY


def test_a_realm_whose_installer_allowed_test_mode_may_show_one_on_any_network(test_build):
    on("ic", can_test_mode=True)
    ok("realm_configure", "ctl", demo_population=CITY)
    assert numbers()["members"] == CITY


@pytest.mark.parametrize("network", ["", "ic", "staging", "production"])
def test_a_test_build_refuses_it_on_a_production_network(test_build, network):
    on(network)
    assert "demo_population needs a test build" in call("realm_configure", "ctl", demo_population=CITY)["error"]
    assert Realm["1"].demo_population == 0


def test_a_production_build_refuses_it_on_any_network():
    for network, can_test_mode in (("demo", False), ("local", True), ("test", True), ("ic", True)):
        on(network, can_test_mode)
        assert "demo_population needs a test build" in call("realm_configure", "ctl", demo_population=CITY)["error"]
        assert Realm["1"].demo_population == 0


def test_a_production_build_never_shows_one_that_a_row_holds():
    """Say a test build set it and a production build replaced the wasm, or a row was written by hand."""
    on("demo", can_test_mode=True)
    Realm["1"].demo_population = CITY
    out = numbers()
    assert out["members"] == quarters.population() and "members_simulated" not in out
    assert listing.figures()["users_count"] == quarters.population()


def test_a_test_build_stops_showing_it_where_test_settings_are_not_allowed(test_build):
    on("ic")
    Realm["1"].demo_population = CITY
    assert numbers()["members"] == quarters.population()


def test_more_members_than_the_head_count_shows_the_members(test_build):
    on("demo")
    counted = quarters.population()
    ok("realm_configure", "ctl", demo_population=max(counted - 1, 1))
    out = numbers()
    assert out["members"] == counted and "members_simulated" not in out


def test_zero_turns_it_off_and_any_build_takes_it():
    on("ic")
    ok("realm_configure", "ctl", demo_population=0)
    assert numbers()["members"] == quarters.population()


@pytest.mark.parametrize("value", [-1, 1.5, "850000", True, None, setup.POPULATION_MAX + 1])
def test_it_is_a_whole_number_up_to_the_worlds_people(test_build, value):
    on("demo")
    assert "whole number" in call("realm_configure", "ctl", demo_population=value)["error"]
    ok("realm_configure", "ctl", demo_population=setup.POPULATION_MAX)


@pytest.mark.parametrize("network, size", [("demo", quarters.CAPACITY), ("ic", quarters.CAPACITY),
                                           ("test", quarters.TEST_CAPACITY), ("local", quarters.TEST_CAPACITY)])
def test_a_demo_realms_quarters_are_full_size_by_default(network, size):
    """A demo runs on mainnet, where each quarter is a canister paid in cycles: not the test networks' small quarters."""
    on(network)
    assert quarters.capacity() == size
