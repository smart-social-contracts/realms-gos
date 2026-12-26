import json

from core import auth, op
import fake_chain
from api import quarters
from core.ratio import ONE, PERCENT
import world
from ggg import Codex, Department, Extension, Forward, GuestUser, Member, Proposal, Quarter, Realm, User, Zone
from kit import call, denied, later, ok, rows, timers_but_the_look

CAPITAL = fake_chain.SELF


def reply(cid, method, **out):
    fake_chain.state["replies"][(cid, method)] = json.dumps({"ok": True, **out})


def capital(*names):
    """Agora's capital with its quarters registered and reporting."""
    world.build()
    Realm["1"].status = "beta"
    for name in names:
        ok("quarter_register", "ctl", quarter=name, name=name.title())
        ok("quarter_report", name, population=0)


def quarter(monkeypatch, me, *peers):
    """Run as quarter ``me`` of Agora; the capital and ``peers`` are known through sync."""
    monkeypatch.setattr(fake_chain, "SELF", me)
    world.build()
    r = Realm["1"]
    r.status, r.is_quarter, r.is_capital, r.federation_realm_id = "beta", True, False, CAPITAL
    for i, cid in enumerate((CAPITAL,) + peers):
        Quarter(id=cid, name=cid.title(), index=i, status="active")
    reply(CAPITAL, "quarter_home")  # the capital keeps the directory of homes and takes every step


def test_register_south_story():
    capital("north")
    ok("quarter_report", "north", population=1240, codex_version="")
    out = ok("quarter_register", "ctl", quarter="south", name="South")
    assert out["index"] == 2 and Quarter["south"].status == "setup"
    assert "already" in call("quarter_register", "ctl", quarter="south")["error"]
    synced = ok("quarter_sync", "south", population=0)
    assert Quarter["south"].status == "active" and synced["index"] == 2
    assert {q["id"] for q in synced["directory"]} == {CAPITAL, "north", "south"}
    rows = {q["id"]: q for q in ok("quarter_directory", fake_chain.ANONYMOUS)["quarters"]}
    assert rows["north"]["population"] == 1240 and rows[CAPITAL]["capital"]
    assert ok("join_targets", fake_chain.ANONYMOUS)["default"] == "south"


def test_register_deregister_configure_are_governed_and_need_permission():
    capital("north")
    for name, args in (("quarter_register", {"quarter": "south"}), ("quarter_deregister", {"quarter": "north"}),
                       ("quarter_configure", {"quarter": "north", "status": "suspended"})):
        assert "needs quarter." in denied(name, "alice", **args)
    world.policy(Department["Administration"], 2, 3)
    assert ok("quarter_register", "ctl", quarter="south")["requires_vote"] and Quarter["south"] is None


def test_configure_follows_the_quarter_lifecycle():
    capital("north")
    ok("quarter_configure", "ctl", quarter="north", status="suspended", name="North")
    assert "cannot become splitting" in call("quarter_configure", "ctl", quarter="north", status="splitting")["error"]
    ok("quarter_configure", "ctl", quarter="north", status="active")
    assert "threshold" in call("quarter_configure", "ctl", rule={"threshold": ONE})["error"]
    rule = ok("quarter_configure", "ctl", rule={"absent": "no"}, capacity=500)["rule"]
    assert rule["absent"] == "no" and quarters.scale()["capacity"] == 500
    ok("quarter_deregister", "ctl", quarter="north")
    assert Quarter["north"] is None


def test_I_FED_4_only_registered_quarter_canisters_report():
    capital("north")
    assert "needs quarter.sync" in denied("quarter_report", "harbor", population=5)
    assert "needs quarter.sync" in denied("quarter_sync", "alice", population=5)
    assert "not a registered quarter" in denied("quarter_report", "ctl", population=5)
    ok("quarter_report", "north", population=5)
    assert Quarter["north"].population == 5


def test_I_FED_3_quarters_on_another_codex_are_flagged_drifting():
    capital("north", "south")
    Codex(id="agora", version="1.4.2")
    assert not ok("quarter_report", "north", codex_id="agora", codex_version="1.4.2")["drifting"]
    assert ok("quarter_report", "south", codex_id="agora", codex_version="1.4.1")["drifting"]
    rows = {q["id"]: q["drifting"] for q in ok("quarter_directory", fake_chain.ANONYMOUS)["quarters"]}
    assert rows == {CAPITAL: False, "north": False, "south": True}


def test_scale_status_records_intent_only():
    capital("north")
    Realm["1"].network = "test"
    assert not ok("scale_status", fake_chain.ANONYMOUS)["wanted"]
    ok("quarter_report", "north", population=9)
    s = ok("scale_status", fake_chain.ANONYMOUS)
    assert s["wanted"] and s["in_flight"] and s["requested_at"] == fake_chain.now() and s["scale_at"] == 9
    ok("quarter_register", "ctl", quarter="east")
    assert not Realm["1"].scale_in_flight


def test_I_FED_1_bob_moves_to_south(monkeypatch):
    quarter(monkeypatch, "north", "south")
    reply("south", "federation_message", member="bob", home_taken=True)
    out = ok("self_change_quarter", "bob", quarter="south")
    cid, method, arg = fake_chain.state["calls"][-1]
    body = json.loads(arg)["body"]
    assert (cid, method, json.loads(arg)["topic"]) == ("south", "federation_message", "user.arrive")
    f = Forward[out["forward"]]
    assert (f.subject, f.origin, f.destination, f.signature) == ("User:bob", "north", "south", body["signature"])
    assert Member["bob"] is None and GuestUser["bob"].home_quarter == "south" and User["bob"].home_quarter == "south"
    assert "proposal.vote" not in auth.permissions("bob")
    assert "needs self.change_quarter" in denied("self_change_quarter", "bob", quarter="south")


def test_a_member_who_moves_away_leaves_the_population_of_their_home_zone(monkeypatch):
    quarter(monkeypatch, "north", "south")
    reply("south", "federation_message")
    ok("zone_define", "ctl", zone="riverside", name="Riverside", kind="district")
    ok("user_edit", "ctl", user="bob", home_zone="riverside")
    ok("user_edit", "ctl", user="alice", home_zone="riverside")
    assert Zone["riverside"].population == 2
    ok("self_change_quarter", "bob", quarter="south")
    assert (User["bob"].home_zone, Zone["riverside"].population) == ("", 1)
    assert User["alice"].home_zone == "riverside"


def test_bob_arrives_in_south(monkeypatch):
    quarter(monkeypatch, "south", "north")
    Member["bob"].delete()
    GuestUser(id="bob", home_quarter="north")
    moved = {"user": "bob", "from": "north", "moved_at": fake_chain.now()}
    sig = quarters.digest({"subject": "User:bob", "from": "north", "to": "south", "moved_at": moved["moved_at"]})
    assert "signature" in call("federation_message", "north", topic="user.arrive", body={**moved, "signature": "x"})["error"]
    ok("federation_message", "north", topic="user.arrive", body={**moved, "signature": sig})
    assert Member["bob"].status == "active" and User["bob"].home_quarter == "south" and GuestUser["bob"] is None
    assert "needs quarter.sync" in denied("federation_message", "harbor", topic="user.arrive", body=moved)


def test_change_quarter_rules_and_delegation(monkeypatch):
    quarter(monkeypatch, "north", "south")
    reply("south", "federation_message")
    assert "not an active quarter" in call("self_change_quarter", "alice", quarter="west")["error"]
    Member["mallory"].status = "suspended"
    assert "only an active member" in call("self_change_quarter", "mallory", quarter="south")["error"]
    assert "needs self.change_quarter" in denied("self_change_quarter", "eve", quarter="south")
    assert "needs self.change_quarter" in denied("self_change_quarter", "claude-conn", quarter="south")
    from ggg import Delegation
    Delegation(id="d1", grantor="alice", delegate="claude-conn", link="alice|claude-conn", status="active",
               scope={"operations": ["self.change_quarter"]}, expires_at=fake_chain.now() + 60)
    assert "power of attorney" in denied("self_change_quarter", "claude-conn", quarter="south", on_behalf_of="alice")
    assert Member["alice"] is not None
    ok("self_change_quarter", "alice", quarter="south")
    assert Member["alice"] is None


def test_quarter_syncs_with_its_capital(monkeypatch):
    quarter(monkeypatch, "north", "gone")
    directory = [{"id": i, "name": i, "index": n, "status": "active", "population": 3, "codex_id": "agora",
                  "codex_version": "1.4.2", "last_sync": 0} for n, i in enumerate((CAPITAL, "north", "south"))]
    reply(CAPITAL, "quarter_sync", directory=directory, codex={"id": "agora", "version": "1.4.2"}, index=1)
    out = ok("quarter_sync", "ctl")
    assert out["drifting"] and Quarter["gone"] is None and Quarter["south"].population == 3
    assert Realm["1"].sync_state["index"] == 1 and Quarter["north"] is None
    assert json.loads(fake_chain.state["calls"][-1][2])["population"] == len(world.PEOPLE)


def test_south_secedes(monkeypatch):
    quarter(monkeypatch, "south", "north")
    assert "needs quarter.secede" in denied("quarter_secede", "alice")
    ok("quarter_secede", "ctl")
    r = Realm["1"]
    assert (r.is_quarter, r.is_capital, r.federation_realm_id) == (False, True, "") and Quarter.count() == 0
    assert fake_chain.state["calls"][-1][:2] == (CAPITAL, "federation_message")
    assert "only a quarter" in call("quarter_secede", "ctl")["error"]


def test_capital_forgets_a_seceded_quarter():
    capital("south")
    ok("federation_message", "south", topic="quarter.secede")
    assert Quarter["south"] is None


def test_harbor_joins_agora():
    world.build()
    reply("agora", "realm_info", realm={"timezone": "UTC"})
    assert "needs quarter.join_federation" in denied("quarter_join_federation", "alice", capital="agora")
    ok("quarter_join_federation", "ctl", capital="agora")
    r = Realm["1"]
    assert r.is_quarter and not r.is_capital and Quarter["agora"].index == 0 and quarters.capital() == "agora"
    assert "already belongs" in call("quarter_join_federation", "ctl", capital="other")["error"]


def test_a_new_quarter_starts_on_its_capitals_zone():
    world.build()
    reply("agora", "realm_info", realm={"timezone": "Europe/Madrid"})
    ok("quarter_join_federation", "ctl", capital="agora")
    assert Realm["1"].timezone == "Europe/Madrid"
    assert fake_chain.state["calls"][-1][:2] == ("agora", "realm_info")


def test_a_realm_that_chose_its_zone_keeps_it_when_it_joins():
    world.build()
    reply("agora", "realm_info", realm={"timezone": "Europe/Madrid"})
    ok("realm_configure", "ctl", timezone="America/Mexico_City")
    ok("quarter_join_federation", "ctl", capital="agora")
    assert Realm["1"].timezone == "America/Mexico_City"


def test_a_capital_that_cannot_be_reached_or_is_no_realm_is_not_joined():
    world.build()
    fake_chain.state["replies"][("agora", "realm_info")] = Exception("agora is stopped")
    out = call("quarter_join_federation", "ctl", capital="agora")
    assert out["kind"] == "unavailable" and "agora is stopped" in out["error"]
    assert "not a realm" in call("quarter_join_federation", "ctl", capital="nobody")["error"]  # it does not answer
    r = Realm["1"]
    assert not r.is_quarter and r.timezone == "UTC" and Quarter.count() == 0


def test_the_realm_sets_a_quarters_zone_which_the_quarter_applies_first():
    capital("north")
    assert "name it with quarter" in call("quarter_configure", "ctl", timezone="Asia/Tokyo")["error"]
    out = call("quarter_configure", "ctl", quarter="north", timezone="Mars/Olympus")
    assert out["kind"] == "invalid_argument" and "no zone 'Mars/Olympus'" in out["error"]
    world.policy(Department["Administration"], 2, 3)
    filed = Proposal.count()
    assert "name it with quarter" in call("quarter_configure", "ctl", timezone="Asia/Tokyo")["error"]
    assert Proposal.count() == filed  # refused before it became a proposal
    assert ok("quarter_configure", "ctl", quarter="north", timezone="Asia/Tokyo")["requires_vote"]
    world.policy(Department["Administration"], 1, 1)

    reply("north", "federation_message", message="FM-1", configured=["timezone"])
    ok("quarter_configure", "ctl", quarter="north", timezone="Asia/Tokyo", name="North")
    sent = json.loads(fake_chain.state["calls"][-1][2])
    assert sent["topic"] == quarters.LOCAL_SETTINGS and sent["body"] == {"timezone": "Asia/Tokyo"}
    assert Realm["1"].timezone == "UTC"  # the capital's own zone is set with realm_configure

    reply("north", "federation_message", message="FM-2")  # an older quarter: ok to a topic it does not know
    out = call("quarter_configure", "ctl", quarter="north", timezone="UTC", name="N")
    assert out["kind"] == "conflict" and "did not apply timezone: upgrade it" in out["error"]
    fake_chain.state["replies"][("north", "federation_message")] = json.dumps({"ok": False, "error": "no"})
    assert "refused timezone: no" in call("quarter_configure", "ctl", quarter="north", timezone="UTC", name="N")["error"]
    fake_chain.state["replies"][("north", "federation_message")] = Exception("north is stopped")
    out = call("quarter_configure", "ctl", quarter="north", timezone="UTC", name="N")
    assert out["kind"] == "unavailable" and "cannot be reached" in out["error"]
    assert Quarter["north"].name == "North"  # nothing changed


def test_a_quarter_applies_its_zone_from_its_capital_only_and_no_member_relays_one(monkeypatch):
    quarter(monkeypatch, "south", "north")
    body = {"timezone": "Asia/Tokyo"}
    ok("federation_message", CAPITAL, topic=quarters.LOCAL_SETTINGS, body=body)
    assert Realm["1"].timezone == "Asia/Tokyo"
    assert "only this quarter's capital" in denied("federation_message", "north", topic=quarters.LOCAL_SETTINGS,
                                                   body={"timezone": "UTC"})
    assert "cannot configure name" in denied("federation_message", CAPITAL, topic=quarters.LOCAL_SETTINGS,
                                             body={"name": "Mine"})
    refused = call("federation_message", "ctl", topic=quarters.LOCAL_SETTINGS, body=body, to="north")
    assert refused["kind"] == "forbidden" and "nobody sends one by hand" in refused["error"]
    assert Realm["1"].timezone == "Asia/Tokyo"


def test_population_counts_active_members_only():
    capital()
    assert ok("quarter_directory", fake_chain.ANONYMOUS)["quarters"][0]["population"] == len(world.PEOPLE)
    ok("user_set_status", "ctl", user="mallory", status="suspended")
    ok("user_remove", "ctl", user="alice")
    assert ok("scale_status", fake_chain.ANONYMOUS)["populations"][CAPITAL] == len(world.PEOPLE) - 2
    assert quarters.report()["population"] == Member.count_by("status", "active") == len(world.PEOPLE) - 2


CONDUCTOR = "conductor"


def fire_timers():
    timers, fake_chain.state["timers"] = fake_chain.state["timers"], []
    for _, cb in timers:
        out = cb()
        if out is not None:
            op.run(out)


def on_casals(*names):
    capital(*names)
    r = Realm["1"]
    r.manifest_data = {**r.manifest_data, "casals": {"conductor_canister_id": CONDUCTOR, "casals_stand": "agora"}}


def built(member, cid, status="ready"):
    fake_chain.state["replies"][(CONDUCTOR, "orchestra_get")] = json.dumps(
        {"ok": True, "canisters": [{"name": member, "canister_id": cid, "status": status}]})


def adoptable(cid, has=()):
    """The quarter ``cid`` answers every step of its adoption; it lists the extensions ``has`` ((id, version) pairs)."""
    for method in ("quarter_join_federation", "setup_step", "quarter_sync", "realm_configure_infrastructure",
                   "realm_configure_trust_policy", "governance_update", "department_set_policy", "extension_install",
                   "setup_launch"):
        reply(cid, method)
    reply(cid, "extension_list", extensions=[{"id": i, "version": v} for i, v in has], next=None)


TRUST = {"require_marketplace_approval": True, "trusted_approvers": [], "trusted_principals": []}
VOTING_DIGEST = "sha256:" + "a" * 64  # the package digest the capital's voting row keeps
VOTING = {"voting_threshold": 50 * PERCENT, "voting_quorum": 0, "voting_window": 7 * 86400}  # the capital's rule
ROOT = {"department": "Administration", "m": 1, "n": 1, "quorum": 0}  # its root's policy, which nobody decided
# A root of one officer has nobody in a quarter nobody has joined: the capital launches it with an empty root
LAUNCH = ("setup_launch", {"empty_root": True})
FURNISHING = [("realm_configure_trust_policy", TRUST), ("governance_update", VOTING), ("department_set_policy", ROOT),
              ("extension_list", {"count": 500})]


def test_quarter_add_asks_casals_and_adopts_the_quarter_it_builds():
    on_casals("north")
    reply(CONDUCTOR, "stand_grow", name="agora", members=["agora-quarter-2"])
    out = ok("quarter_add", "ctl", name="South")
    assert out["member"] == "agora-quarter-2"
    assert fake_chain.state["calls"][-1] == (CONDUCTOR, "stand_grow",
                                             json.dumps({"stand": "agora", "members": ["agora-quarter-2"]}))
    s = ok("scale_status", fake_chain.ANONYMOUS)
    assert s["in_flight"] and s["pending"]["member"] == "agora-quarter-2"
    assert "still being built" in call("quarter_add", "ctl")["error"]
    built("agora-quarter-2", "", status="created")
    fire_timers()
    assert Quarter.count() == 1 and len(timers_but_the_look()) == 1
    built("agora-quarter-2", "south-id")
    adoptable("south-id")
    Realm["1"].open_registration = True
    fire_timers()
    to_south = [(m, json.loads(a)) for cid, m, a in fake_chain.state["calls"] if cid == "south-id"]
    assert to_south == [("quarter_join_federation", {"capital": CAPITAL}),
                        ("setup_step", {"step": "realm", "open_registration": True}),  # the realm's name comes by sync
                        ("quarter_sync", {}), *FURNISHING, LAUNCH]
    south = Quarter["south-id"]
    assert (south.name, south.index, south.status) == ("South", 2, "setup")
    s = ok("scale_status", fake_chain.ANONYMOUS)
    assert not s["in_flight"] and s["pending"] is None and timers_but_the_look() == []


def test_quarter_add_refusals_and_a_failed_join_is_retried():
    capital()
    assert "conductor and stand" in call("quarter_add", "ctl")["error"]
    on_casals()
    fake_chain.state["replies"][(CONDUCTOR, "stand_grow")] = json.dumps({"ok": False, "error": "no such row"})
    assert "no such row" in call("quarter_add", "ctl")["error"]
    denied("quarter_add", "alice")
    reply(CONDUCTOR, "stand_grow")
    ok("quarter_add", "ctl")
    built("agora-quarter-1", "east-id")
    fake_chain.state["replies"][("east-id", "quarter_join_federation")] = json.dumps({"ok": False, "error": "trap"})
    fire_timers()
    assert "trap" in ok("scale_status", fake_chain.ANONYMOUS)["pending"]["error"] and Quarter.count() == 0
    adoptable("east-id")
    fire_timers()
    assert Quarter["east-id"].index == 1


def test_a_quarter_whose_first_sync_fails_stays_pending_and_is_synced_and_launched_at_the_next_look():
    on_casals()
    reply(CONDUCTOR, "stand_grow")
    ok("quarter_add", "ctl", name="East")
    built("agora-quarter-1", "east-id")
    adoptable("east-id")
    fake_chain.state["replies"][("east-id", "quarter_sync")] = json.dumps({"ok": False, "error": "capital busy"})
    fire_timers()
    p = ok("scale_status", fake_chain.ANONYMOUS)["pending"]
    assert p["done"] == ["join", "configure", "register"] and "capital busy" in p["error"]
    assert Quarter["east-id"].name == "East" and len(timers_but_the_look()) == 1  # looked at again in ADOPT_EVERY
    reply("east-id", "quarter_sync")
    fake_chain.state["calls"].clear()
    fire_timers()
    assert [m for cid, m, _ in fake_chain.state["calls"] if cid == "east-id"] == [
        "quarter_sync", "realm_configure_trust_policy", "governance_update", "department_set_policy", "extension_list",
        "setup_launch"]
    assert ok("scale_status", fake_chain.ANONYMOUS)["pending"] is None and timers_but_the_look() == []


def test_a_quarter_the_realm_grows_starts_from_its_capitals_voting_rules():
    """A new quarter has no quorum of its own and would not launch: it starts from its capital's rule, which its own
    vote changes later."""
    on_casals()
    ok("governance_update", "ctl", voting_quorum=world.QUORUM, voting_threshold=60 * PERCENT, voting_window=3 * 86400)
    reply(CONDUCTOR, "stand_grow")
    ok("quarter_add", "ctl", name="East")
    built("agora-quarter-1", "east-id")
    adoptable("east-id")
    fire_timers()
    sent = [json.loads(a) for cid, m, a in fake_chain.state["calls"] if cid == "east-id" and m == "governance_update"]
    assert sent == [{"voting_threshold": 60 * PERCENT, "voting_quorum": world.QUORUM, "voting_window": 3 * 86400}]


def test_a_quarter_the_realm_grows_starts_from_its_capitals_root_policy_without_its_veto_holders():
    """A new quarter whose root policy nobody decided would not launch: it starts from its capital's, which its own vote
    changes later. The capital's veto holders hold no seat in the quarter, which would refuse them."""
    on_casals()
    reply(CONDUCTOR, "stand_grow")
    ok("quarter_add", "ctl", name="East")
    world.seat("administration.admin", "dana", world.Department["Administration"])
    world.policy(world.Department["Administration"], 2, 3, quorum=10 * PERCENT, veto=["dana"])
    built("agora-quarter-1", "east-id")
    adoptable("east-id")
    fire_timers()
    sent = [json.loads(a) for cid, m, a in fake_chain.state["calls"]
            if cid == "east-id" and m == "department_set_policy"]
    assert sent == [{"department": "Administration", "m": 2, "n": 3, "quorum": 10 * PERCENT}]


def test_a_quarter_is_furnished_from_its_capital_before_it_launches():
    """A quarter the realm grew by itself gets what its members need to see the realm's screens: the capital's file
    registry and marketplace, its trust policy and its extensions at the capital's versions, all before it launches,
    while its root department still decides alone. One it already has at that version is not installed again."""
    on_casals()
    r = Realm["1"]
    r.file_registry_canister_id, r.marketplace_canister_id = "registry-id", "market-id"
    r.require_marketplace_approval, r.trusted_approvers = False, ["approver-id"]
    Extension(id="voting", version="2.1.0", digest=VOTING_DIGEST)
    Extension(id="vault", version="0.3.0", digest="sha256:" + "b" * 64)
    package = {"url": "https://raw.example.test/ballot/realms-package.json", "checksum": "sha256:" + "ab" * 32}
    Extension(id="ballot", version="1.0.0", package=package)  # from an address, which the quarter fetches it from too
    Extension(id="retired", version="1.0.0", status="uninstalled")
    reply(CONDUCTOR, "stand_grow")
    ok("quarter_add", "ctl", name="East")
    built("agora-quarter-1", "east-id")
    adoptable("east-id", has=[("vault", "0.3.0"), ("voting", "2.0.0")])
    reply("east-id", "install_job", job={"status": "done", "error": "", "finished_at": 1})
    fire_timers()
    to_east = [(m, json.loads(a)) for cid, m, a in fake_chain.state["calls"] if cid == "east-id"]
    furnishing = to_east[to_east.index(("quarter_sync", {})) + 1:]
    assert furnishing == [
        ("realm_configure_infrastructure", {"file_registry_canister_id": "registry-id",
                                            "marketplace_canister_id": "market-id"}),
        ("realm_configure_trust_policy", {"require_marketplace_approval": False, "trusted_approvers": ["approver-id"],
                                          "trusted_principals": []}),
        ("governance_update", VOTING),
        ("department_set_policy", ROOT),
        ("extension_list", {"count": 500}),
        # an older one is brought up to date, with the digest of the package the capital runs
        ("extension_install", {"extension": "voting", "version": "2.1.0", "checksum": VOTING_DIGEST}),
        ("extension_install", {"extension": "ballot", "version": "1.0.0", **package}),
        LAUNCH]
    assert ok("scale_status", fake_chain.ANONYMOUS)["pending"] is None


def test_a_furnishing_the_quarter_files_as_a_proposal_is_not_done_and_is_retried():
    """A quarter whose root department does not decide alone files the call as a proposal: that is not furnished, so
    the quarter is not launched, and the step runs again at the next look."""
    on_casals()
    Extension(id="voting", version="2.1.0", digest=VOTING_DIGEST)
    reply(CONDUCTOR, "stand_grow")
    ok("quarter_add", "ctl", name="East")
    built("agora-quarter-1", "east-id")
    adoptable("east-id")
    reply("east-id", "extension_install", proposal="7", requires_vote=True)
    fire_timers()
    p = ok("scale_status", fake_chain.ANONYMOUS)["pending"]
    assert p["done"] == ["join", "configure", "register", "sync"] and "did not furnish extension_install" in p["error"]
    assert "setup_launch" not in [m for cid, m, _ in fake_chain.state["calls"] if cid == "east-id"]
    reply("east-id", "extension_install")
    fire_timers()
    assert ok("scale_status", fake_chain.ANONYMOUS)["pending"] is None


def test_an_extension_the_capital_installed_before_it_kept_digests_stops_the_furnishing_and_says_what_to_do():
    """Nothing says which bytes such a row's quarter should run, and what the registry holds now is not what the
    capital's vote approved: the step fails until the capital reinstalls it with its checksum, and is then done at
    the next look."""
    on_casals()
    old = Extension(id="voting", version="2.1.0")  # installed by a release that kept no digest
    reply(CONDUCTOR, "stand_grow")
    ok("quarter_add", "ctl", name="East")
    built("agora-quarter-1", "east-id")
    adoptable("east-id")
    fire_timers()
    p = ok("scale_status", fake_chain.ANONYMOUS)["pending"]
    assert ("extension voting has no recorded digest on the capital: reinstall voting 2.1.0 with its checksum (a "
            "vote), then the quarter is furnished at the next look") in p["error"]
    assert "extension_install" not in [m for cid, m, _ in fake_chain.state["calls"] if cid == "east-id"]
    old.digest = VOTING_DIGEST  # what the reinstall records
    fire_timers()
    assert ok("scale_status", fake_chain.ANONYMOUS)["pending"] is None
    installed = [json.loads(a) for cid, m, a in fake_chain.state["calls"] if cid == "east-id" and m == "extension_install"]
    assert installed == [{"extension": "voting", "version": "2.1.0", "checksum": VOTING_DIGEST}]


def test_a_quarter_launches_only_once_the_extensions_from_an_address_are_installed():
    """The quarter installs them in a task: a task that has begun is not an extension that is there."""
    on_casals()
    package = {"url": "https://raw.example.test/ballot/realms-package.json", "checksum": "sha256:" + "ab" * 32}
    Extension(id="ballot", version="1.0.0", package=package)
    reply(CONDUCTOR, "stand_grow")
    ok("quarter_add", "ctl", name="East")
    built("agora-quarter-1", "east-id")
    adoptable("east-id")
    reply("east-id", "extension_install", job="J-1")

    def look(status, error="", finished=0):
        fake_chain.state["calls"].clear()
        reply("east-id", "install_job", job={"status": status, "error": error, "finished_at": finished})
        fire_timers()
        return ok("scale_status", fake_chain.ANONYMOUS)["pending"], [
            m for cid, m, _ in fake_chain.state["calls"] if cid == "east-id"]

    p, asked = look("running")
    assert "has not installed ballot: running" in p["error"] and "setup_launch" not in asked
    p, asked = look("running")
    assert p and "extension_install" not in asked  # the same task is asked about, not a second one started
    failed_at = fake_chain.now()
    p, asked = look("failed", "HTTP 404", failed_at)
    assert "HTTP 404" in p["error"] and "extension_install" not in asked
    later(3600)
    for _ in range(2):  # a look drops a task old enough to try again, the next one starts it
        p, asked = look("failed", "HTTP 404", failed_at)
        assert "extension_install" not in asked  # not an hour later: a failed install is tried again once a day
    later(23 * 3600)
    look("failed", "HTTP 404", failed_at)
    p, asked = look("running")
    assert p and "extension_install" in asked  # a day later it is tried again
    p, asked = look("done")
    assert p is None and "setup_launch" in asked


def test_a_quarters_install_task_is_of_one_version_and_one_package():
    """The capital's row moved on to another version, from other files: the quarter's task for the old one is not taken
    for the install of the new one."""
    on_casals()
    ballot = Extension(id="ballot", version="1.0.0", package={"url": "https://raw.example.test/ballot/realms-package.json",
                                                              "checksum": "sha256:" + "ab" * 32})
    reply(CONDUCTOR, "stand_grow")
    ok("quarter_add", "ctl", name="East")
    built("agora-quarter-1", "east-id")
    adoptable("east-id")
    reply("east-id", "extension_install", job="J-1")

    def look():
        fake_chain.state["calls"].clear()
        reply("east-id", "install_job", job={"status": "running", "error": "", "finished_at": 0})
        fire_timers()
        return [(m, arg) for cid, m, arg in fake_chain.state["calls"] if cid == "east-id"]

    look()
    assert [m for m, _ in look()].count("extension_install") == 0  # the same task, asked about
    ballot.version = "1.1.0"
    ballot.package = {"url": "https://raw.example.test/ballot/1.1/realms-package.json", "checksum": "sha256:" + "cd" * 32}
    reply("east-id", "extension_install", job="J-2")
    installs = [arg for m, arg in look() if m == "extension_install"]
    assert len(installs) == 1 and "cd" * 32 in installs[0] and "1.1.0" in installs[0]


def test_a_quarter_still_being_built_is_looked_for_after_an_upgrade():
    on_casals()
    reply(CONDUCTOR, "stand_grow")
    ok("quarter_add", "ctl")
    fake_chain.state["timers"].clear()
    quarters.resume()
    assert len(fake_chain.state["timers"]) == 1


def test_the_realm_proposes_its_next_quarter_when_one_is_wanted(monkeypatch):
    on_casals("north")
    r = Realm["1"]
    r.network, r.auto_scale_enabled = "test", True
    ok("quarter_report", "north", population=9)
    filed = [p for p in rows(Proposal) if (p.action or {}).get("op") == "quarter_add"]
    assert len(filed) == 1 and filed[0].proposer == CAPITAL and filed[0].status == "voting"
    ok("quarter_report", "north", population=10)
    assert len([p for p in rows(Proposal) if (p.action or {}).get("op") == "quarter_add"]) == 1


def test_a_quarter_cannot_add_quarters(monkeypatch):
    quarter(monkeypatch, "south", "north")
    assert "only the capital" in call("quarter_add", "ctl")["error"]


def test_the_members_vote_the_realms_own_proposal_and_casals_is_asked():
    on_casals("north")
    r = Realm["1"]
    r.network, r.auto_scale_enabled = "test", True
    ok("governance_update", "ctl", voting_window=0)
    ok("quarter_report", "north", population=9)
    p = next(p for p in rows(Proposal) if (p.action or {}).get("op") == "quarter_add")
    reply(CONDUCTOR, "stand_grow")
    for voter in ("alice", "bob", "dana"):
        ok("proposal_vote", voter, proposal=p.id, choice="yes")
    assert ok("proposal_vote", "carla", proposal=p.id, choice="yes")["status"] == "executed"
    assert fake_chain.state["calls"][-1][:2] == (CONDUCTOR, "stand_grow")
    assert ok("scale_status", fake_chain.ANONYMOUS)["pending"]["member"] == "agora-quarter-2"


def test_a_quarter_has_its_capital_redeem_an_invite_code_it_does_not_hold(monkeypatch):
    """A realm's invite codes are made on its capital, and the join page sends a newcomer to the quarter with the most
    room. Until 28 Nov 2026 that quarter refused the capital's code ("this invite code is not valid"), so once a realm
    had grown a quarter its invitations stopped working. The quarter now has the capital redeem it."""
    quarter(monkeypatch, "north")
    Realm["1"].open_registration = False
    fake_chain.state["replies"][(CAPITAL, "quarter_invite_redeem")] = json.dumps({"ok": True, "profile": "member"})
    out = ok("realm_join", "newcomer", code="ARDENIA-MEMBER", nickname="Nia")
    assert Member["newcomer"].status == "active" and "member" in out["profiles"]
    sent = [json.loads(a) for cid, name, a in fake_chain.state["calls"] if (cid, name) == (CAPITAL, "quarter_invite_redeem")]
    assert [(x["code"], x["user"]) for x in sent] == [("ARDENIA-MEMBER", "newcomer")]
    fake_chain.state["replies"][(CAPITAL, "quarter_invite_redeem")] = json.dumps(
        {"ok": False, "error": "this invite code is not valid"})
    assert "not valid" in denied("realm_join", "late", code="USED-UP") and Member["late"] is None
    assert "needs an invite code" in denied("realm_join", "nocode")  # no code, no open door: as before


def test_the_capital_redeems_its_code_for_a_quarter_once_and_for_no_one_else():
    capital("north")
    code = ok("invite_create", "ctl", profile="member", max_uses=1)["invite"]["code"]
    denied("quarter_invite_redeem", "bob", code=code, user="nia")  # bob is no quarter
    assert ok("quarter_invite_redeem", "north", code=code, user="nia")["profile"] == "member"
    assert "not valid" in denied("quarter_invite_redeem", "north", code=code, user="zed")  # its one use is spent


def quarter_proposals():
    return [(p.id, p.status) for p in rows(Proposal) if (p.action or {}).get("op") == "quarter_add"]


def test_a_quarter_the_members_turn_down_is_asked_for_again_at_the_next_check():
    """The realm asks for one quarter at a time. Until 28 Nov 2026 it then stayed "in flight" for good once its own
    quarter_add closed without running, rejected, expired or failed: one vote against a quarter ended auto-scale (a
    local mundus' swarm voted the first one down). Now the next check after such a close asks again."""
    on_casals("north")
    r = Realm["1"]
    r.network, r.auto_scale_enabled = "test", True
    ok("governance_update", "ctl", voting_window=0)
    ok("quarter_report", "north", population=9)
    ok("quarter_report", "north", population=10)
    [(first, status)] = quarter_proposals()
    assert status == "voting"  # still open: a second report asks for none
    for voter in ("alice", "bob", "carla", "dana"):
        ok("proposal_vote", voter, proposal=first, choice="no")
    assert quarter_proposals() == [(first, "rejected")]
    ok("quarter_report", "north", population=10)
    second = quarter_proposals()[-1][0]
    assert second != first and ok("scale_status", fake_chain.ANONYMOUS)["in_flight"]
    fake_chain.state["replies"][(CONDUCTOR, "stand_grow")] = json.dumps({"ok": False, "error": "no cycles"})
    for voter in ("alice", "bob", "carla", "dana"):
        ok("proposal_vote", voter, proposal=second, choice="yes")
    assert quarter_proposals()[-1] == (second, "failed")  # Casals refused: no quarter is coming
    ok("quarter_report", "north", population=10)
    assert len(quarter_proposals()) == 3 and quarter_proposals()[-1][1] == "voting"


def test_a_join_that_fills_the_capital_makes_the_realm_propose_a_quarter():
    on_casals()
    r = Realm["1"]
    r.network, r.auto_scale_enabled, r.open_registration = "test", True, True
    for n in range(9 - Member.count_by("status", "active")):
        ok("realm_join", f"newcomer-{n}")
    [asked] = [p for p in rows(Proposal) if p.action]
    assert asked.action["op"] == "quarter_add"
    # Titled for the members who vote on it: until 28 Nov 2026 it read "quarter_add {}", with no description.
    assert asked.title == "Add Quarter 1" and "9 members or more, of the 10 one quarter takes" in asked.description


def test_the_capital_runs_an_extension_on_a_quarter_it_grew_and_nobody_else_does():
    """A quarter the realm grew by itself has no members and no administrator, so nobody could start what an extension
    runs there (demo_simulator's schedule, which fills it): only the capital, a controller of the quarter, can."""
    capital("north")
    fake_chain.state["replies"][("north", "extension_call")] = json.dumps({"ok": True, "result": {"running": True}})
    out = ok("quarter_extension_call", "ctl", quarter="north", extension="demo_simulator", function="toggle",
             args={"enabled": True})
    assert out["result"] == {"running": True}
    sent = [json.loads(a) for cid, name, a in fake_chain.state["calls"] if (cid, name) == ("north", "extension_call")]
    assert [{k: x[k] for k in ("extension", "function", "args")} for x in sent] == [
        {"extension": "demo_simulator", "function": "toggle", "args": {"enabled": True}}]
    fake_chain.state["replies"][("north", "extension_call")] = json.dumps(
        {"ok": False, "error": "demo_simulator is not installed"})
    assert "not installed" in denied("quarter_extension_call", "ctl", quarter="north", extension="demo_simulator",
                                     function="toggle")
    denied("quarter_extension_call", "alice", quarter="north", extension="demo_simulator", function="toggle")


def test_members_imported_into_a_full_capital_make_the_realm_propose_a_quarter():
    """user_import and user_add add members as a join does, so an import that fills the capital asks for a quarter
    too; one that leaves room does not."""
    on_casals()
    r = Realm["1"]
    r.network, r.auto_scale_enabled = "test", True
    room = 9 - Member.count_by("status", "active")
    ok("user_import", "ctl", users=[{"user": f"imported-{n}"} for n in range(room - 2)])
    ok("user_add", "ctl", user="added-0")
    assert not [p for p in rows(Proposal) if (p.action or {}).get("op") == "quarter_add"]
    ok("user_import", "ctl", users=[{"user": "imported-last"}])
    assert [p.action["op"] for p in rows(Proposal) if p.action] == ["quarter_add"]


def test_a_home_quarter_is_set_only_to_one_of_the_realms_quarters(monkeypatch):
    """A member's pages talk to their home quarter: user_edit sets it to "" or to a quarter the realm knows, and
    refuses any other canister before anything is written."""
    capital("north", "south")
    for home in ("north", CAPITAL, ""):
        ok("user_edit", "ctl", user="bob", home_quarter=home)
        assert User["bob"].home_quarter == home
    nickname = User["bob"].nickname
    out = call("user_edit", "ctl", user="bob", home_quarter="aaaaa-aa", nickname="Robert")
    assert not out["ok"] and out["kind"] == "invalid_argument" and "not a quarter of this realm" in out["error"]
    assert (User["bob"].home_quarter, User["bob"].nickname) == ("", nickname)


def test_on_a_quarter_a_home_quarter_is_the_capital_itself_or_a_sibling(monkeypatch):
    quarter(monkeypatch, "north", "south")
    for home in (CAPITAL, "north", "south"):
        ok("user_edit", "ctl", user="bob", home_quarter=home)
    assert "not a quarter of this realm" in call("user_edit", "ctl", user="bob", home_quarter="east")["error"]
