"""A realm's stage reaches the registry that lists it and the realm's quarters, on real wasms (realms-gos#925).

A capital and two quarters on one PocketIC instance, and ``mock_registry`` as the registry that lists the capital. The
capital moves through its stages by realm-wide votes. Its listing reaches the registry with each stage at once; its
quarters take the stage from the capital's push, or at their next sync for one that missed the push, and show it where
the portal (``ggg_realm_info``) and the registry's activity feed (the ``status`` read) read a realm's stage. A quarter
calls no registry: its capital's listing is the federation's, with the members of every quarter (api.listing). The
realms are built once for the module and the tests below use them in order.
"""

from types import SimpleNamespace

import mock_registry
import pytest
from ic.candid import Types, decode
from network import Network
from test_listing import listed

# What the portal declares of ggg_realm_info to read a realm's stage (gos-as-a-service,
# realm_registry_frontend/src/lib/realm-gos-client.js): fewer fields than the realm sends, as Candid allows.
PORTAL_STAGES = ("Setup", "Alpha", "Beta", "Production", "Deprecation", "Terminated")
PORTAL_REALM = Types.Record({"name": Types.Text, "status": Types.Variant({s: Types.Null for s in PORTAL_STAGES}),
                             "logo_url": Types.Opt(Types.Text), "federation_realm_id": Types.Opt(Types.Text)})
SYNC_EVERY = 3600  # api.quarters: a quarter's catch-up sync


@pytest.fixture(scope="module")
def net(wasm_of, people):
    return Network(wasm_of("production"), people)


@pytest.fixture(scope="module")
def federation(net):
    """The capital, whose registry has taken its first listing, and its quarters ``north`` and ``south``."""
    capital = net.realm("capital")
    north, south = net.realm("north", members=("alice",)), net.realm("south", members=("alice",))
    net.register_quarters(capital, north, south)
    capital.registry = SimpleNamespace(pic=net.pic, id=mock_registry.install(net.pic))
    capital.ok("host_registry", "ctl", registry=capital.registry.id)
    net.wait(1)
    return capital, north, south


def portal_stage(realm):
    """The stage the portal reads of ``realm``: the tag of ggg_realm_info's status, in lower case."""
    reply = realm.pic.query_call(realm.id, "ggg_realm_info", b"DIDL\x00\x00")
    (tag,) = decode(bytes(reply), PORTAL_REALM)[0]["value"]["status"]
    return tag.lower()


def stages(realm):
    """The stage ``realm`` shows in its realm_info, in the ``status`` read and to the portal."""
    return (realm.ok("realm_info", None, query=True)["realm"]["status"],
            realm.ok("status", None, query=True)["status"], portal_stage(realm))


def test_the_capital_voted_into_beta_tells_its_registry_at_once(net, federation):
    capital, north, south = federation
    calls, first = listed(capital.registry)
    assert first["stage"] == "alpha" and stages(north) == stages(south) == ("alpha",) * 3
    south.stop()  # it misses the push
    capital.govern("realm_stage_set", {"stage": "beta"})
    net.wait(5)
    count, sent = listed(capital.registry)
    assert (count, sent["name"], sent["stage"]) == (calls + 1, "capital", "beta")
    assert sent["users_count"] == capital.ok("realm_numbers", None, query=True)["members"] > 3  # quarters' too
    assert stages(capital) == ("beta",) * 3


def test_a_quarter_takes_the_stage_from_the_capitals_push(federation):
    _, north, _ = federation
    assert stages(north) == ("beta",) * 3


def test_a_quarter_that_missed_the_push_takes_the_stage_at_its_next_sync(net, federation):
    _, _, south = federation
    south.start()
    assert stages(south) == ("alpha",) * 3
    net.wait(SYNC_EVERY)
    assert stages(south) == ("beta",) * 3


def test_production_reaches_the_registry_from_the_capital_alone_and_every_quarter_by_the_push(net, federation):
    """A quarter told of a registry publishes nothing there either: the capital is the listing."""
    capital, north, south = federation
    north.ok("host_registry", "ctl", registry=capital.registry.id)
    net.wait(5)
    calls = listed(capital.registry)[0]
    capital.govern("realm_stage_set", {"stage": "production"})
    net.wait(5)
    count, sent = listed(capital.registry)
    assert (count, sent["stage"]) == (calls + 1, "production")
    assert stages(capital) == stages(north) == stages(south) == ("production",) * 3
