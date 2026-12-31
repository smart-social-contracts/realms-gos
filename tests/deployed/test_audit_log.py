"""The audit log on the real wasm (realms-gos#672, finding F2): once it holds EVENTS_KEPT events of a kind, every update that
records one drops the oldest of them, and that must cost an update next to nothing. It cost about 20 M instructions, as much as the
cheapest updates (Entity.delete looks through the relations of all 93 entity classes, and the row is loaded first):
profile_update was 26 M at 1,990 events and 47 M at 2,030.

The upgrade runs from the earlier build's own wasm, named by ``REALM_PREVIOUS_BUILD_WASM`` (skipped when unset), and
from this release's, which CI can always build.
"""

import json
import os

import pytest
from pic import CONTROLLER, Canister
from test_delegation_groups import launch, ok

PREVIOUS = os.environ.get("REALM_PREVIOUS_BUILD_WASM")
# The earlier build CI packs (REALM_PREVIOUS_COMMIT) is a5135eb6, which records events without a grant (Event.grant came
# after it, #587): the log the "previous" case starts from, its oldest events those of a grant, cannot be made on it.
# That build's events are read back after the upgrade by test_upgrade_chain; the cost of dropping events after an
# upgrade is the "current" case (realms-gos#792).
FROM_A5135EB6 = os.environ.get("REALM_PREVIOUS_COMMIT", "").startswith("a5135eb6")
KEPT = 2000
BELOW, ABOVE, FAR_ABOVE = 1900, 2030, 3020  # events recorded when an update is measured
# What an update may cost more in a full log than in one that is not, in instructions. Measured: 2.8 M, of which 2.0 M drop
# the event (Event.forget); 3.9 M when that names a grant, and 5.9 M when it also comes from a release that named no kind.
# Entity.delete made it 21 M.
MARGIN = 7_000_000
FILL_BATCH = 500  # events one shell message records: it may spend 40 B instructions, an event costs about 15 M

FILL = """
from core import op
for i in range({count}):
    op.audit("profile_update", "{user}", "{user}", "replay", {{"nickname": "Ali"}}, {{}}, grant="{grant}")
"""
SPENT = """
import json
from core.op import call
spent = []
for i in range(5):
    start = ic.performance_counter(0)
    out = call("profile_update", {{"nickname": "Ali" + str(i)}}, user="{user}", origin="replay")
    spent.append(ic.performance_counter(0) - start)
    assert out["ok"], out
print(json.dumps(sorted(spent)[2]))  # the median: the first call of a message pays for what the others find loaded
"""
FORGET = """
import json
from core import op
from ggg import Event
start = ic.performance_counter(0)
Event.forget(str(Event.max_id() - op.EVENTS_KEPT + 1))
print(json.dumps(ic.performance_counter(0) - start))
"""
HELD = """
import json
from ggg import Event
print(json.dumps({{"recorded": Event.max_id(), "held": Event.count(), "granted": Event.count_by("grant", "D-1")}}))
"""
LEFT = """
import json
from ic_python_db import Database
from ggg import Event
db = Database.get_instance()
print(json.dumps([i for i in range({first}, {last}) if db.load("Event", str(i)) or db.load(Event._alias_key(), str(i))]))
"""


def shell(realm, code, **names):
    out = realm.shell(code.format(**names))
    assert "Traceback" not in out, out
    return json.loads(out.strip().splitlines()[-1]) if out.strip() else None


def held(realm):
    return shell(realm, HELD)


def record_until(realm, recorded, user, grant=""):
    """Record events, by the audit log's own function, until ``recorded`` have been: a vote's, which count with those of a
    release that names no kind."""
    while (missing := recorded - held(realm)["recorded"]) > 0:
        shell(realm, FILL, count=min(missing, FILL_BATCH), user=user, grant=grant)


def update_cost(realm, user):
    return shell(realm, SPENT, user=user)


def older_ones_left(realm, listed):
    """Whether the events ``listed`` after the last KEPT are of another kind, and no row or alias of any other is left."""
    older = [int(e["id"]) for e in listed[KEPT:]]
    return (all(e["origin"] != "replay" for e in listed[KEPT:])
            and shell(realm, LEFT, first=1, last=int(listed[KEPT - 1]["id"])) == older[::-1])


def events_newest_first(realm):
    """Every event the ``events`` operation lists, a page at a time."""
    listed, start = [], None
    while True:
        page = ok(realm, "events", CONTROLLER, query=True, count=500, **({"from": start} if start else {}))
        listed += page["events"]
        if not page["next"]:
            return listed
        start = page["next"]


@pytest.fixture(scope="module")
def realm(wasm_of, people):
    """A launched realm of this release whose audit log is filled up in steps, the cost of an update measured on the way."""
    realm = Canister(wasm_of("production"), installer=people["installer"])
    launch(realm, people)
    realm.cost = {}
    for recorded in (BELOW, ABOVE, FAR_ABOVE):
        record_until(realm, recorded, people["alice"])
        realm.cost[recorded] = update_cost(realm, people["alice"])
    return realm


def test_an_update_costs_the_same_in_a_full_log_as_in_one_that_is_not(realm, costs):
    for recorded, spent in realm.cost.items():
        costs.report(f"profile_update with {recorded:,} events recorded", spent)
    assert realm.cost[ABOVE] <= realm.cost[BELOW] + MARGIN, realm.cost
    assert realm.cost[FAR_ABOVE] <= realm.cost[BELOW] + MARGIN, realm.cost


def test_the_log_holds_its_last_events_in_order_and_nothing_of_the_older_ones(realm):
    state = held(realm)
    listed = events_newest_first(realm)
    assert state["held"] == len(listed)
    assert [int(e["id"]) for e in listed[:KEPT]] == list(range(state["recorded"], state["recorded"] - KEPT, -1))
    assert listed[0]["op"] == "profile_update" and listed[0]["at"] >= listed[-1]["at"]
    assert older_ones_left(realm, listed)


def test_dropping_an_event_from_a_full_log_costs_a_fraction_of_an_update(realm, costs):
    spent = shell(realm, FORGET)  # the last test of the realm: the log is one event short after it
    costs.report("an event dropped from a full audit log (Event.forget)", spent)
    assert spent < MARGIN


@pytest.fixture(scope="module", params=[
    pytest.param("previous", marks=[
        pytest.mark.skipif(not PREVIOUS, reason="REALM_PREVIOUS_BUILD_WASM names no wasm"),
        pytest.mark.skipif(FROM_A5135EB6, reason="the earlier build, a5135eb6, records no grant on events")]),
    "current"])
def upgraded(request, wasm_of, people):
    """A realm of the previous release, or of this one, whose log is full, the oldest rows of it three events of a grant,
    and the cost of an update before it was; then upgraded to this release, which drops those rows as the log moves on."""
    current = wasm_of("production")
    realm = Canister(PREVIOUS if request.param == "previous" else current, installer=people["installer"])
    launch(realm, people)
    alice = people["alice"]
    shell(realm, FILL, count=3, user=alice, grant="D-1")
    oldest = held(realm)["recorded"] - 2
    record_until(realm, BELOW, alice)
    realm.before = update_cost(realm, alice)
    record_until(realm, oldest + KEPT - 1, alice)
    realm.state = held(realm)
    realm.wait(600)  # PocketIC refuses an upgrade right after the install of a wasm this big
    realm.upgrade(current)
    return realm


def test_the_log_of_the_previous_release_is_read_as_before_after_the_upgrade(upgraded):
    before = upgraded.state
    listed = events_newest_first(upgraded)
    assert before["held"] == len(listed) and before["granted"] == 3
    assert [int(e["id"]) for e in listed[:KEPT]] == list(range(before["recorded"], before["recorded"] - KEPT, -1))
    assert [e["grant"] for e in listed[KEPT - 3:KEPT]] == ["D-1"] * 3


def test_updates_after_the_upgrade_drop_its_events_cheaply_and_leave_nothing_of_them(upgraded, people, costs):
    spent = update_cost(upgraded, people["alice"])  # five updates: the three events of the grant and two more are dropped
    costs.report("profile_update in a full log, after an upgrade", spent)
    assert spent <= upgraded.before + MARGIN, (spent, upgraded.before)
    state, listed = held(upgraded), events_newest_first(upgraded)
    assert state["held"] == len(listed) and state["granted"] == 0
    assert older_ones_left(upgraded, listed)
