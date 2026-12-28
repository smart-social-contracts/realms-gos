"""What the realm tells the outside: its counts, and its listing in a realm registry (realms-gos#736, #119)."""

import json

import pytest

import fake_chain
import ggg_methods
import world
from api import assets, listing, quarters, setup
from ggg import Case, Department, Member, Proposal, Quarter, Realm, Registry
from core import op
from kit import call, denied, direct, later, ok

REGISTRY = "realm-registry"
TAKEN = {"success": True, "id": fake_chain.SELF, "revision": 0}


@pytest.fixture(autouse=True)
def fresh_heap():
    """The look is armed once per heap: each test is a canister that has just started."""
    listing._timer["armed"] = False


def sent(registry):
    return [json.loads(arg) for arg in registry.sent("listing_publish")]


def fire(picked):
    """Run the timers ``picked`` chooses, and keep the others armed: a test's clock moves by ``later``, not by the timers."""
    timers = fake_chain.state["timers"]
    fake_chain.state["timers"] = [t for t in timers if not picked(t)]
    for _, cb in [t for t in timers if picked(t)]:
        out = cb()
        if out is not None:
            op.run(out)


def publish_now():
    """The publish that a launch or the host's word sets going, which runs at once."""
    fire(lambda timer: timer[1] is listing.publish)


def next_look():
    """A day passes and the daily look runs; it arms the next."""
    later(listing.DAY)
    fire(lambda timer: timer[1] is listing.look)


@pytest.fixture
def registry():
    """A launched realm called Agora, and a registry that takes every listing."""
    world.build()
    ok("setup_step", "ctl", step="realm", name="Agora")
    world.launch("ctl")
    publish_now()  # the launch's own publish: no registry is told yet
    return fake_chain.peer(REGISTRY, listing_publish=TAKEN)


def host_says():
    """The host names the registry; the realm's publish, which it sets going, runs."""
    ok("host_registry", "ctl", registry=REGISTRY)
    publish_now()


# ---- the realm's own counts (realms-gos#119)


def test_the_realm_counts_its_members_its_proposals_and_its_votes_and_anyone_may_ask():
    world.build()
    first = ok("proposal_create", "alice", title="Bike lane")["proposal"]
    ok("proposal_create", "bob", title="Market day")
    for voter, choice in (("alice", "yes"), ("bob", "no"), ("dana", "yes")):
        ok("proposal_vote", voter, proposal=first, choice=choice)
    out = call("realm_numbers", fake_chain.ANONYMOUS)
    assert {k: out[k] for k in ("ok", "members", "proposals", "votes", "proposals_open")} == {
        "ok": True, "members": quarters.population(), "proposals": 2, "votes": 3, "proposals_open": 2}
    assert out["members"] > 0


def test_anyone_sees_who_acted_lately_the_departments_the_zones_and_the_open_calls():
    """The public dashboard's "how active", departments and key figures (#47 of Episode 3) had nothing to read: a
    visitor may not list members, departments or zones. These are counts and names, nothing personal."""
    world.build()
    ok("proposal_create", "alice", title="Bike lane")
    later(listing.ACTIVE_DAYS * listing.DAY + 1)  # alice acted before the window
    market = ok("proposal_create", "bob", title="Market day")["proposal"]
    ok("proposal_vote", "dana", proposal=market, choice="yes")
    ok("zone_define", "ctl", zone="8839540a87fffff", name="Russafa", kind="district")
    out = call("realm_numbers", fake_chain.ANONYMOUS)
    assert out["active"] == 2  # bob and dana: alice's act is older, and ctl is no member
    assert out["active_since"] == fake_chain.now() - listing.ACTIVE_DAYS * listing.DAY
    assert {d["name"] for d in out["departments"]} == {d.id for d in listing.every(Department)} != set()
    assert out["zones"] == [{"h3_index": "8839540a87fffff", "name": "Russafa"}]
    assert (out["tenders_open"], out["cases"]) == (0, Case.count())


def test_the_activity_count_says_how_far_back_the_audit_log_reaches():
    """The log keeps the latest EVENTS_KEPT events: a realm whose log starts after the cut-off says so."""
    world.build()
    later(listing.ACTIVE_DAYS * listing.DAY + 1)
    started = fake_chain.now()
    ok("proposal_create", "bob", title="Market day")
    out = call("realm_numbers", fake_chain.ANONYMOUS)
    assert out["active"] == 1
    assert out["active_since"] >= started - 1 or out["active_since"] == started - listing.ACTIVE_DAYS * listing.DAY



def test_a_busy_realm_s_active_count_stops_short_of_a_query_s_limit_and_says_how_far_back_it_reaches(monkeypatch):
    """A capital of 85 quarters ran out of a query's 5 billion instructions reading its 2,000 latest events, and the
    public page lost every figure of realm_numbers. The count now stops once the message has run ACTIVE_UNTIL
    instructions, and ``active_since`` is the time of the oldest event it read."""
    world.build()  # it writes no event: the log starts at alice's act
    ok("proposal_create", "alice", title="Bike lane")
    later(3600)
    market = ok("proposal_create", "bob", title="Market day")["proposal"]
    later(3600)
    ok("proposal_vote", "dana", proposal=market, choice="yes")
    whole = call("realm_numbers", fake_chain.ANONYMOUS)
    assert (whole["active"], whole["active_since"]) == (3, fake_chain.now() - 7200)
    # The stand-in counter adds a million at every read, and the count reads it once an event: one event is read.
    monkeypatch.setattr(listing, "ACTIVE_UNTIL", 1_000_000)
    fake_chain.state["instructions"] = 0
    short = call("realm_numbers", fake_chain.ANONYMOUS)
    assert short["ok"] and short["departments"] and short["members"] == whole["members"]
    assert (short["active"], short["active_since"]) == (1, fake_chain.now())  # dana's vote, the newest event
    fake_chain.state["instructions"] = listing.ACTIVE_UNTIL  # a message that has run its share already reads nothing
    assert {k: call("realm_numbers", fake_chain.ANONYMOUS)[k] for k in ("active", "active_since")} == {
        "active": 0, "active_since": fake_chain.now()}


def test_the_active_count_finds_a_member_as_member_lookup_does_without_building_one():
    """``is_member`` reads stored keys only; it finds what ``Member[...]`` finds, by a member's principal or row id."""
    world.build()
    for who in ("alice", "bob", "ctl", "nobody", "1", ""):
        assert listing.is_member(who) == (Member[who] is not None), who

def test_the_members_of_a_federation_are_those_of_every_quarter():
    world.build()
    own = quarters.population()
    quarter = Quarter(id="north", index=1, population=40, told_population=40, status="active")
    assert ok("realm_numbers", "ctl")["members"] == own + 40
    quarter.delete()


# ---- publishing


def test_a_realm_told_its_registry_publishes_what_it_holds(registry):
    host_says()
    (first,) = sent(registry)
    assert first == {"name": "Agora", "users_count": quarters.population(), "stage": "alpha", "zones": [],
                     "last_activity_at": fake_chain.now()}
    assert Registry[REGISTRY].principal_id == REGISTRY
    told = listing.kept()[REGISTRY]
    assert {k: told["sent"][k] for k in ("name", "users_count", "stage")} == {
        "name": "Agora", "users_count": quarters.population(), "stage": "alpha"}
    assert told["error"] == ""


def test_an_idle_realm_makes_no_call_however_many_looks_pass(registry):
    host_says()
    for _ in range(5):
        next_look()
    assert len(sent(registry)) == 1


def test_a_realm_whose_members_changed_tells_the_registry_once_at_the_next_look(registry):
    host_says()
    before = quarters.population()
    ok("invite_create", "dana", profile="member", code="X-1", max_uses=1)
    ok("realm_join", "zoe", code="X-1")
    publish_now()
    assert len(sent(registry)) == 1  # a join publishes nothing: the daily look does
    next_look()
    first, second = sent(registry)
    assert (first["users_count"], second["users_count"]) == (before, before + 1)
    assert second["last_activity_at"] > first["last_activity_at"]
    next_look()
    assert len(sent(registry)) == 2


def test_the_clock_alone_never_makes_a_realm_publish(registry):
    """``last_activity_at`` moves only with a change: it is not one of the figures compared."""
    host_says()
    later(30 * listing.DAY)
    next_look()
    assert len(sent(registry)) == 1


def test_a_registry_that_refuses_is_told_again_at_the_next_look_and_what_it_said_is_kept(registry):
    registry.answer("listing_publish", {"success": False, "error": "Register the realm before publishing its listing"})
    host_says()
    assert "Register the realm" in listing.kept()[REGISTRY]["error"] and "sent" not in listing.kept()[REGISTRY]
    registry.answer("listing_publish", TAKEN)
    next_look()
    assert len(sent(registry)) == 2 and listing.kept()[REGISTRY]["error"] == ""
    assert "sent" in listing.kept()[REGISTRY]


def test_a_registry_that_does_not_answer_does_not_stop_the_realm_or_its_next_look():
    world.build()
    ok("setup_step", "ctl", step="realm", name="Agora")
    world.launch("ctl")
    publish_now()
    gone = fake_chain.peer(REGISTRY)  # no listing_publish: the call is rejected
    host_says()
    assert "no method" in listing.kept()[REGISTRY]["error"]
    gone.answer("listing_publish", TAKEN)
    next_look()
    assert listing.kept()[REGISTRY]["error"] == "" and len(sent(gone)) == 2


def test_the_logo_is_published_only_as_an_https_url_the_registry_takes(registry):
    for logo, published in (("data:image/png;base64,AAAA", False), ("https://x.icp0.io/logo.png", True),
                            ("https://x.icp0.io/" + "a" * 600, False), ("http://x.icp0.io/logo.png", False)):
        Realm["1"].logo_url = logo
        assert ("logo" in listing.figures()) is published, logo
    Realm["1"].logo_url = "https://x.icp0.io/logo.png"
    host_says()
    assert sent(registry)[0]["logo"] == "https://x.icp0.io/logo.png"


def test_a_name_longer_than_the_registry_takes_is_cut_to_what_it_takes(registry):
    Realm["1"].name = "A" * 300
    assert len(listing.figures()["name"]) == listing.NAME_MAX


def test_the_registry_named_by_ggg_s_host_install_is_listed_in_too():
    """A host that is not the GaaS installer (Casals) names the registry in ``host_install``, and needs no other call."""
    world.build()
    taken = fake_chain.peer(REGISTRY, listing_publish=TAKEN)
    ok("host_install", "ctl", founder="alice", network="local", registry=REGISTRY, test_mode=False)
    ok("setup_step", "ctl", step="realm", name="Agora")
    world.launch("ctl")
    publish_now()
    assert [row["name"] for row in sent(taken)] == ["Agora"]


def test_a_launch_publishes_to_the_registry_the_host_named_during_setup():
    world.build()
    ok("setup_step", "ctl", step="realm", name="Agora")
    taken = fake_chain.peer(REGISTRY, listing_publish=TAKEN)
    ok("host_registry", "ctl", registry=REGISTRY)
    publish_now()
    assert sent(taken) == [] and listing.kept() == {}  # in setup the registry has no stage to take
    world.launch("ctl")
    publish_now()
    assert [row["stage"] for row in sent(taken)] == ["alpha"]


def test_a_quarter_publishes_nothing_its_capital_is_the_listing(registry, monkeypatch):
    host_says()
    monkeypatch.setattr(quarters, "federated", lambda: True)
    Realm["1"].name = "Agora North"
    next_look()
    assert len(sent(registry)) == 1


def test_a_realm_registered_in_a_registry_keeps_its_listing_there_too():
    world.build()
    ok("setup_step", "ctl", step="realm", name="Agora")
    world.launch("ctl")
    taken = fake_chain.peer(REGISTRY, register_realm='(variant { Ok = "registered" })', listing_publish=TAKEN)
    ok("realm_register", "ctl", registry=REGISTRY)
    publish_now()
    assert len(sent(taken)) == 1


# ---- the stage, which the registry's directory and globe and the portal show

# The stages a registry takes (gos-as-a-service, realm_registry_backend/api/listings.py STAGES). It refuses a whole
# listing whose stage is another one, so a stage it did not know would hold up every figure of the listing.
REGISTRY_STAGES = ("alpha", "beta", "production", "deprecation", "terminated")
# The tags of GGG's RealmStatus that the portal declares, to read a realm's stage from its ggg_realm_info
# (gos-as-a-service, realm_registry_frontend/src/lib/realm-gos-client.js STAGES).
PORTAL_STAGES = ("Setup", "Alpha", "Beta", "Production", "Deprecation", "Terminated")
STAGE_CODEX = '''
from ggg_sdk import hook, realm


@hook
def init(args):
    realm.effect("realm_stage_set", stage="beta")
    return {}
'''


def stages_sent(registry):
    return [row["stage"] for row in sent(registry)]


def voted_into(stage):
    """The realm enters ``stage`` by a vote of its members: no department was given realm.set_stage."""
    filed = ok("realm_stage_set", "ctl", stage=stage)
    assert filed["requires_vote"]
    for voter in world.PEOPLE:
        if Proposal[filed["proposal"]].status != "voting":
            break
        ok("proposal_vote", voter, proposal=filed["proposal"], choice="yes")
    assert Realm["1"].status == stage


def test_a_realm_voted_into_beta_and_then_production_tells_its_registry_each_at_once(registry):
    host_says()
    ok("governance_update", "ctl", voting_window=0)  # a proposal closes when its outcome is certain
    world.policy(Department["Administration"], 2, 3)
    voted_into("beta")
    publish_now()  # the stage's own publish, not the next daily look
    assert stages_sent(registry) == ["alpha", "beta"]
    assert listing.kept()[REGISTRY]["sent"]["stage"] == "beta"
    next_look()
    assert len(sent(registry)) == 2
    voted_into("production")
    publish_now()
    assert stages_sent(registry) == ["alpha", "beta", "production"]


def test_a_stage_the_codex_sets_reaches_the_registry_at_once_too(registry):
    host_says()
    Realm["1"].require_marketplace_approval = False  # the codex below is no marketplace's
    manifest = {"id": "stages", "version": "1.0.0", "codex_api_version": 2, "hooks": ["init"],
                "capabilities": ["realm_stage_set"]}
    effects = ok("codex_install", "ctl", manifest=manifest, source=STAGE_CODEX)["init"]["effects"]
    assert [(e["op"], e["ok"]) for e in effects] == [("realm_stage_set", True)]
    publish_now()
    assert stages_sent(registry) == ["alpha", "beta"]


def test_every_stage_a_launched_realm_can_be_in_is_one_the_registry_takes():
    """A realm in setup publishes nothing (above), so the registry is told a stage of the lifecycle that follows."""
    assert {"alpha", *setup.NEXT_STAGE, *setup.NEXT_STAGE.values()} <= set(REGISTRY_STAGES)
    assert set(quarters.STAGES) - {"setup"} == set(REGISTRY_STAGES)


def test_the_portal_reads_each_stage_as_its_own_tag_of_ggg_s_realm_status():
    """A text that is no tag of RealmStatus would reach a GGG caller as its first tag, Setup."""
    world.build()
    for stage in quarters.STAGES:
        Realm["1"].status = stage
        (tag,) = ggg_methods.ggg_realm_info()["status"]
        assert tag == stage.capitalize() and tag in PORTAL_STAGES, stage


# ---- the zones, which put the realm on the registry's globe

CELLS = ("881f1d4881fffff", "881f1d4887fffff")  # h3 cells of resolution 8, in the order the realm sends them


def zones_sent(registry):
    return sent(registry)[-1]["zones"]


def test_the_zones_the_realm_defined_reach_the_registry_with_their_cell_and_name_and_nothing_else(registry):
    ok("zone_define", "ctl", zone=CELLS[1], name="Riverside", kind="district")
    ok("zone_define", "ctl", zone=CELLS[0], name="Hillside", kind="district")
    ok("user_edit", "ctl", user="alice", home_zone=CELLS[1])  # how many live in a zone is no one else's business
    ok("zone_set", "bob", zone="881f1d488bfffff", name="Flat 4")  # nor is a member's home cell
    host_says()
    assert zones_sent(registry) == [{"h3_index": CELLS[0], "name": "Hillside"},
                                    {"h3_index": CELLS[1], "name": "Riverside"}]


def test_a_zone_defined_or_renamed_reaches_the_registry_at_the_next_look_and_an_unchanged_one_makes_no_call(registry):
    host_says()
    assert zones_sent(registry) == []
    ok("zone_define", "ctl", zone=CELLS[0], name="Hillside", kind="district")
    next_look()
    assert len(sent(registry)) == 2 and zones_sent(registry) == [{"h3_index": CELLS[0], "name": "Hillside"}]
    ok("zone_define", "ctl", zone=CELLS[0], name="Upper Hillside", kind="district")
    next_look()
    assert len(sent(registry)) == 3 and zones_sent(registry)[0]["name"] == "Upper Hillside"
    next_look()
    assert len(sent(registry)) == 3


def test_a_zone_the_registry_would_refuse_is_left_out_since_one_refused_zone_loses_the_whole_listing(registry):
    ok("zone_define", "ctl", zone="harbour", name="Harbour", kind="district")  # a district by name, on no map
    ok("zone_define", "ctl", zone=CELLS[0].upper(), name="Hillside", kind="district")  # the registry takes either case
    host_says()
    assert zones_sent(registry) == [{"h3_index": CELLS[0].upper(), "name": "Hillside"}]


def test_no_more_zones_are_sent_than_a_registry_takes(registry, monkeypatch):
    monkeypatch.setattr(listing, "ZONES_MAX", 2)
    for cell in CELLS + ("881f1d488dfffff",):
        ok("zone_define", "ctl", zone=cell, name="Zone", kind="district")
    host_says()
    assert [z["h3_index"] for z in zones_sent(registry)] == list(CELLS)


def test_what_the_realm_keeps_of_a_thousand_zones_it_sent_is_a_checksum_not_the_zones(registry):
    """The realm keeps what it sent in its ``manifest_data``, one field of at most 64 KiB: the zones in full would fill it."""
    for n in range(listing.ZONES_MAX):
        assets.define_zone(f"88{n:013x}", f"Zone {n}", "district")
    host_says()
    assert len(zones_sent(registry)) == listing.ZONES_MAX
    assert len(json.dumps(Realm["1"].manifest_data)) < 1000


def test_a_realm_publishes_only_as_itself(registry):
    """The registry takes a listing with no ``id`` as the caller's own: a realm's zones are never another's."""
    ok("zone_define", "ctl", zone=CELLS[0], name="Hillside", kind="district")
    host_says()
    assert "id" not in sent(registry)[0]


# ---- who may tell the realm its registry


def test_only_the_host_tells_the_realm_its_registry_and_it_must_be_a_canister_id(registry):
    denied("host_registry", "alice", registry=REGISTRY)
    assert "canister id" in call("host_registry", "ctl", registry="not a canister")["error"]
    Realm["1"].installer_canister_id = "installer"
    denied("host_registry", "installer", registry=REGISTRY)  # launched: the installer's right ended with the setup
    world.person("ada", "admin")  # holds all, and is no host
    refused = denied("host_registry", "ada", registry=REGISTRY)
    assert "only the realm's host does this" in refused and "setup" not in refused  # the host does it at any time
    assert ok("realm_info", fake_chain.ANONYMOUS)["registries"] == []
    ok("host_registry", "ctl", registry=REGISTRY)
    assert ok("realm_info", fake_chain.ANONYMOUS)["registries"] == [REGISTRY]


def test_the_installer_tells_a_realm_in_setup_its_registry():
    world.build()
    Realm["1"].installer_canister_id = "installer"
    ok("host_registry", "installer", registry=REGISTRY)
    assert Registry[REGISTRY] is not None


# ---- timers do not survive an upgrade


def test_the_daily_look_is_armed_when_the_realm_starts_and_only_once_per_start():
    world.build()
    fake_chain.state["timers"].clear()
    listing._timer["armed"] = False
    setup.start()
    setup.start()  # a second start in the same heap arms nothing more
    looks = [secs for secs, cb in fake_chain.state["timers"] if cb is listing.look]
    assert len(looks) == 1 and listing.FIRST <= looks[0] < listing.FIRST + listing.SPREAD


def test_an_upgrade_clears_the_heap_and_the_next_start_arms_the_look_again(registry):
    host_says()
    fake_chain.state["timers"].clear()  # an upgrade: the timers are gone
    listing._timer["armed"] = False  # and so is the heap
    setup.start()
    assert [cb for _, cb in fake_chain.state["timers"] if cb is listing.look]
    # and the look it armed is the one that publishes what changed since
    ok("invite_create", "dana", profile="member", code="X-2", max_uses=1)
    ok("realm_join", "yan", code="X-2")
    fire(lambda timer: timer[1] is listing.look)
    assert sent(registry)[-1]["users_count"] == Member.count_by("status", "active")


def test_each_look_arms_the_next_before_it_publishes(registry):
    host_says()
    fake_chain.state["timers"].clear()
    listing._timer["armed"] = False
    fake_chain.peer(REGISTRY, listing_publish=lambda arg: (_ for _ in ()).throw(Exception("down")))
    listing.arm(1)
    fire(lambda timer: timer[1] is listing.look)  # the look publishes to a registry that is down, which it survives
    assert [secs for secs, cb in fake_chain.state["timers"] if cb is listing.look] == [listing.DAY]


# ---- unlisted: off the registry's directory and globe, still reachable by its address

def launched_by_frank():
    world.build()
    ok("setup_step", "ctl", step="install", network="ic", founder="frank")
    ok("setup_step", "frank", step="realm", name="Agora")
    world.launch("frank")
    publish_now()


def test_a_realm_unlisted_at_deploy_publishes_it_at_launch():
    """The installer's setup step, as the portal's "Unlisted" box asks: the realm says so from its first listing."""
    world.build()
    ok("setup_step", "ctl", step="realm", name="Agora")
    ok("setup_step", "ctl", step="realm", unlisted=True)  # a step of its own: an older release refuses only it
    taken = fake_chain.peer(REGISTRY, listing_publish=TAKEN)
    ok("host_registry", "ctl", registry=REGISTRY)
    publish_now()
    world.launch("ctl")
    publish_now()
    (first,) = sent(taken)
    assert first["unlisted"] is True and first["stage"] == "alpha"


def test_the_admins_unlist_the_realm_and_the_registry_is_told_at_once_not_at_the_next_look(registry):
    host_says()
    ok("realm_configure", "ctl", unlisted=True)
    assert Realm["1"].unlisted is True
    publish_now()
    assert [row.get("unlisted") for row in sent(registry)] == [None, True]


def test_a_realm_listed_again_tells_its_registry_false_once(registry):
    """A registry that took true must be told false, or the realm stays off its directory after its members listed it
    again; and only once, as any figure that does not change."""
    host_says()
    ok("realm_configure", "ctl", unlisted=True)
    publish_now()
    ok("realm_configure", "ctl", unlisted=False)
    publish_now()
    next_look()
    next_look()
    assert [row.get("unlisted") for row in sent(registry)] == [None, True, False]


def test_a_realm_never_unlisted_never_sends_unlisted_and_its_registry_keeps_what_it_holds(registry):
    """What the registry holds may be what its installer registered and the realm never knew (below)."""
    host_says()
    ok("invite_create", "dana", profile="member", code="X-3", max_uses=1)
    ok("realm_join", "zoe", code="X-3")
    next_look()
    assert len(sent(registry)) == 2 and not any("unlisted" in row for row in sent(registry))


def test_a_realm_upgraded_from_a_release_without_unlisted_is_not_listed_by_its_looks(registry):
    """v0.8.1 and earlier refuse the installer's unlisted step, and the registry registers the realm unlisted all the
    same (gos-as-a-service#145). Upgraded onto this release, the realm holds false and what it last sent has no
    ``unlisted``: neither its first look, with nothing new to say, nor one that tells a new member may send that false,
    which would put the realm on the directory and the globe with no vote."""
    host_says()
    as_v081 = {k: v for k, v in listing.kept()[REGISTRY]["sent"].items() if k != "unlisted"}
    listing.keep(REGISTRY, sent=as_v081)  # what v0.8.1 kept of the listing it sent
    fake_chain.state["timers"].clear()  # the upgrade: no timer and an empty heap
    listing._timer["armed"] = False
    setup.start()
    fire(lambda timer: timer[1] is listing.look)  # the first look, minutes after the start
    assert len(sent(registry)) == 1
    ok("invite_create", "dana", profile="member", code="X-4", max_uses=1)
    ok("realm_join", "zoe", code="X-4")
    next_look()
    assert len(sent(registry)) == 2 and "unlisted" not in sent(registry)[-1]


def test_under_a_voting_policy_unlisting_is_a_proposal_the_members_decide():
    """As every realm setting: the realm's policy (its codex) says whether the admins act or the members vote."""
    launched_by_frank()
    taken = fake_chain.peer(REGISTRY, listing_publish=TAKEN)
    host_says()
    ok("governance_update", "ctl", voting_window=0)  # a proposal closes when its outcome is certain
    world.policy(Department["Administration"], 2, 3)
    filed = ok("realm_configure", "ctl", unlisted=True)
    assert filed["requires_vote"] and Realm["1"].unlisted is False
    publish_now()
    assert [row.get("unlisted") for row in sent(taken)] == [None]
    for voter in world.PEOPLE:
        if Proposal[filed["proposal"]].status != "voting":
            break
        ok("proposal_vote", voter, proposal=filed["proposal"], choice="yes")
    assert Realm["1"].unlisted is True
    publish_now()
    assert sent(taken)[-1]["unlisted"] is True


@pytest.mark.parametrize("wrong", ["yes", 1, None])
def test_unlisted_is_true_or_false(registry, wrong):
    # Through ggg.did a null is no argument, which leaves the listing as it is: only read/run can send a null.
    out = (direct if wrong is None else call)("realm_configure", "ctl", unlisted=wrong)
    assert not out["ok"] and out["kind"] == "invalid_argument", out
    assert Realm["1"].unlisted is False


def test_a_quarter_has_no_listing_of_its_own_to_unlist(registry, monkeypatch):
    monkeypatch.setattr(quarters, "federated", lambda: True)
    out = call("realm_configure", "ctl", unlisted=True)
    assert not out["ok"] and "capital" in out["error"], out
    assert Realm["1"].unlisted is False


def test_anyone_may_read_whether_the_realm_is_unlisted(registry):
    ok("realm_configure", "ctl", unlisted=True)
    assert ok("realm_info", "alice")["realm"]["unlisted"] is True
