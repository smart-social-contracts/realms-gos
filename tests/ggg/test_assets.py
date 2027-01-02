import pytest

import fake_chain
import world
from api.assets import mint_arg, quote, value
from core import candid
from core.candid import idl_hash
from ggg import (Case, Codex, Delegation, Department, Dispute, Event, Land, NFTToken, Organization, Verdict,
                 Zone)
from kit import call, denied, later, ok, rows

OK = "(variant { Ok = 4_412 : nat })"
RX = "health.prescription/1"


CASES = {idl_hash(case): case for case in ("Nat", "Int", "Text", "Blob")}


def minted(arg):
    """The metadata of a mint call as the ledger reads it, from the text the IC writes for its argument: each key with
    its MetadataValue case and value."""
    (record,) = candid.Reader(arg).args()
    entries = record[idl_hash("metadata")] or []
    return {e[0]: next((CASES[case], v) for case, v in e[1].items()) for e in entries}


def metadata_reply(header, text="Text"):
    """``icrc7_token_metadata``'s reply for a token carrying ``header``, its Text label as named or hashed."""
    pairs = "; ".join(f"record {{ {quote(k)}; {value(v).replace('Text =', text + ' =', 1)} }}" for k, v in header.items())
    return f"(opt vec {{ {pairs} }})"


def order(land, status="issued", plaintiff="alice", defendant="User:mallory", n=1):
    """A court verdict ``V-n`` in a case about ``land`` between ``plaintiff`` and ``defendant``."""
    Dispute(id=f"D-{n}", claimant=plaintiff, respondent=defendant, subject=f"Land:{land}", status="accepted",
            case=f"CASE-{n}")
    case = Case(id=f"CASE-{n}", plaintiff=f"User:{plaintiff}", defendant=defendant, dispute=f"D-{n}")
    return Verdict(id=f"V-{n}", case=case, status=status).id


def agora(after_license="void"):
    depts = world.build()
    world.person("hector")
    world.seat("health.officer", "hector", depts["Health"], "license.issue", "license.revoke")
    NFTToken(id="LAND", canister="land-ledger", transferable=True)
    NFTToken(id="CRED", canister="cred-ledger", transferable=False, required_license="health")
    Codex(id="agora", status="active", manifest={"credentials": {RX: {
        "license": "health", "positions": ["clinic-b.physician"], "collection": "CRED", "public": ["class"],
        "after_license": after_license}}})
    for cid in ("land-ledger", "cred-ledger"):
        for method in ("mint", "force_transfer", "freeze_token", "unfreeze_token"):
            fake_chain.state["replies"][(cid, method)] = OK
    return depts


def license_clinic():
    lic = ok("entitlement_apply", "dr-ana", kind="health", holder="Organization:clinic-b", department="Health")["entitlement"]
    ok("entitlement_decide", "hector", entitlement=lic, approve=True)
    return lic


def prescribe(caller="dr-ana", **extra):
    args = {"schema": RX, "holder": "alice", "organization": "clinic-b", "prepared_by": "records-bot",
            "subject": "Contract:C-88", "payload_hash": "sha256:9f2c", "payload_ref": "user:alice:rx-88",
            "expires_at": fake_chain.now() + 30 * 86400, **extra}
    return call("credential_issue", caller, **args)


def ledger_calls(method):
    return [arg for _, m, arg in fake_chain.state["calls"] if m == method]


def register(owner="alice", x=12, y=40, w=3, h=2):
    return ok("land_register", "ctl", owner=owner, x=x, y=y, width=w, height=h, kind="residential")["land"]


def test_a_mint_the_ledger_cannot_take_changes_nothing_and_can_be_made_again():
    """A ledger that traps on the mint (one that cannot decode its argument, say) fails the call: the land keeps no token
    and the collection counts none, so the same land is minted once the ledger takes it."""
    agora()
    land = register("mallory")
    before = (Land[land].status, Land[land].owner, Land[land].token_id, NFTToken["LAND"].total_supply)
    fake_chain.peer("land-ledger", mint=fake_chain.traps("Deserialize error: trailing value"))  # the call is rejected
    for _ in range(2):
        refused = call("land_mint_nft", "ctl", land=land)
        assert not refused["ok"] and "LAND ledger refused mint" in refused["error"], refused  # an error, not a trap
        assert (Land[land].status, Land[land].owner, Land[land].token_id, NFTToken["LAND"].total_supply) == before
    del fake_chain.state["peers"]["land-ledger"]
    assert ok("land_mint_nft", "ctl", land=land)["token_id"] == 4412
    assert Land[land].token_id == "4412" and NFTToken["LAND"].total_supply == before[3] + 1


def test_a_credential_the_ledger_cannot_take_is_an_error_and_counts_nothing():
    agora()
    license_clinic()
    fake_chain.peer("cred-ledger", mint=fake_chain.traps("Deserialize error: trailing value"))  # the call is rejected
    for _ in range(2):
        out = prescribe()
        assert not out["ok"] and "CRED ledger refused mint" in out["error"], out  # an error, not a trap
        assert NFTToken["CRED"].total_supply == 0


@pytest.mark.parametrize("reply", ["(variant { Ok = 4_412 : nat })", "(variant { 17_724 = 4_412 : nat })"],
                         ids=["label by name", "label by hash, as the IC writes a reply it has no interface for"])
def test_a_ledger_that_answers_ok_mints_whether_its_label_is_named_or_hashed(reply):
    agora()
    land = register("mallory")
    fake_chain.state["replies"][("land-ledger", "mint")] = reply
    assert ok("land_mint_nft", "ctl", land=land)["token_id"] == 4412 and Land[land].token_id == "4412"
    fake_chain.state["replies"][("land-ledger", "freeze_token")] = reply.replace("4_412", "7")
    assert ok("land_freeze", "ctl", land=land, reason="check")["status"] == "disputed"


@pytest.mark.parametrize("reply", ["(variant { Err = variant { Unauthorized } })",
                                   "(variant { 3_456_837 = variant { 1_234 } })", "(variant { Ok = \"x\" })", "()"])
def test_a_ledger_that_does_not_answer_ok_with_a_number_mints_nothing(reply):
    agora()
    land = register("mallory")
    fake_chain.state["replies"][("land-ledger", "mint")] = reply
    out = call("land_mint_nft", "ctl", land=land)
    assert not out["ok"] and "LAND ledger refused mint" in out["error"] and not Land[land].token_id, out


def test_a_mint_argument_keeps_each_metadata_value_as_its_own_kind():
    """Nat, Int and Text in one metadata list, read back by the argument's own types, each as it is."""
    arg = mint_arg("alice", {"v": 1, "lat": -40, "subject": "Land:L-1", "zero": 0})
    assert arg[:4] == b"DIDL"
    assert minted(fake_chain.candid_decode(arg)) == {
        "v": ("Nat", 1), "lat": ("Int", -40), "subject": ("Text", "Land:L-1"), "zero": ("Nat", 0)}


def test_a_land_mint_sends_its_numbers_as_nat_and_its_names_as_text():
    agora()
    land = register("mallory")
    ok("land_mint_nft", "ctl", land=land)
    sent = minted(ledger_calls("mint")[0])
    assert sent["ggg:v"] == ("Nat", 1) and sent["x"] == ("Nat", 12) and sent["width"] == ("Nat", 3)
    assert sent["ggg:subject"] == ("Text", "Land:L-1") and sent["kind"] == ("Text", "residential")


def test_the_outside_types_do_not_take_a_name_of_ggg():
    import ggg_api

    assert not set(ggg_api.OUTSIDE) & set(ggg_api.SCHEMA)


def test_story_land_registered_minted_disputed_and_moved_by_court_order():
    agora()
    land = register("mallory")
    assert Land[land].owner == "User:mallory"
    assert ok("land_mint_nft", "ctl", land=land)["token_id"] == 4412
    (mint,) = ledger_calls("mint")
    assert 'principal "mallory"' in mint and minted(mint)["ggg:subject"] == ("Text", "Land:L-1")
    assert "already minted" in call("land_mint_nft", "ctl", land=land)["error"]
    ok("land_freeze", "ctl", land=land, reason="ownership dispute")
    assert Land[land].status == "disputed" and ledger_calls("freeze_token")
    ok("land_transfer", "ctl", land=land, to="alice", order=f"Verdict:{order(land)}")
    assert Land[land].owner == "User:alice" and 'principal "alice"' in ledger_calls("force_transfer")[0]
    ok("land_unfreeze", "ctl", land=land)
    assert Land[land].status == "active" and ledger_calls("unfreeze_token")
    assert [p["id"] for p in ok("land_list", "bob", owner="alice")["lands"]] == [land]
    assert [p["id"] for p in ok("land_map", "bob", x=10, y=35, w=10, h=10)["parcels"]] == [land]
    assert ok("land_map", "bob", x=0, w=5)["parcels"] == []


def test_land_operations_need_their_permissions():
    agora()
    assert "nft.mint" in denied("land_register", "alice", owner="alice", x=1, y=1)
    land = register()
    assert "nft.mint" in denied("land_mint_nft", "alice", land=land)
    assert "nft.freeze" in denied("land_freeze", "bob", land=land)
    assert "nft.freeze" in denied("land_unfreeze", "bob", land=land)
    order(land)
    assert "nft.force_transfer" in denied("land_transfer", "bob", land=land, to="carla", order="Verdict:V-1")
    assert "sign in" in denied("land_list", fake_chain.ANONYMOUS)
    assert "sign in" in denied("land_map", fake_chain.ANONYMOUS)
    world.person("alice", "admin")
    assert "party" in denied("land_freeze", "alice", land=land)


def test_zones_are_chosen_by_their_user():
    agora()
    ok("zone_set", "alice", zone="871f1d489ffffff", name="Riverside", kind="residential")
    assert Zone["871f1d489ffffff"].user == "alice"
    assert "someone else's" in call("zone_set", "bob", zone="871f1d489ffffff")["error"]
    assert "not your home" in call("zone_clear", "bob", zone="871f1d489ffffff")["error"]
    Delegation(id="d1", grantor="alice", delegate="claude-conn", link="alice|claude-conn", status="active",
               scope={"operations": ["self.data_manage"]}, expires_at=fake_chain.now() + 3600)
    ok("zone_set", "claude-conn", zone="871f1d48bffffff", on_behalf_of="alice")
    assert Zone["871f1d489ffffff"] is None and Zone["871f1d48bffffff"].user == "alice"  # the cell she left is gone
    assert "sign in" in denied("zone_set", fake_chain.ANONYMOUS, zone="x")
    assert "sign in" in denied("zone_clear", fake_chain.ANONYMOUS, zone="x")
    assert ok("land_map", "bob")["zones"] == []  # another member's cell is never listed
    assert [z["id"] for z in ok("land_map", "alice")["zones"]] == ["871f1d48bffffff"]
    ok("zone_clear", "alice", zone="871f1d48bffffff")
    assert Zone["871f1d48bffffff"] is None and ok("land_map", "alice")["zones"] == []
    ok("zone_set", "alice", zone="871f1d489ffffff")
    ok("zone_define", "ctl", zone="harbour", name="Harbour", kind="district")
    assert [z["id"] for z in ok("realm_export", "ctl", entity="Zone")["rows"]] == ["harbour"]


def test_the_realm_defines_zones_that_members_can_name_as_home():
    agora()
    assert "realm.configure" in denied("zone_define", "alice", zone="riverside", name="Riverside", kind="district")
    ok("zone_define", "ctl", zone="riverside", name="Riverside", kind="district")
    ok("zone_define", "ctl", zone="riverside", name="Riverside North", kind="district")
    zone = Zone["riverside"]
    shown = (zone.name, zone.kind, zone.defined, zone.population, zone.user)
    assert shown == ("Riverside North", "district", True, 0, "")
    ok("zone_set", "alice", zone="871f1d489ffffff")
    assert "zone of the realm" in call("zone_set", "bob", zone="riverside")["error"]
    assert [z["id"] for z in ok("land_map", "bob")["zones"]] == ["riverside"]
    assert [z["id"] for z in ok("land_map", "alice")["zones"]] == ["riverside", "871f1d489ffffff"]


def test_land_map_says_which_zones_the_realm_defines_and_which_is_the_callers_home_cell():
    agora()
    ok("zone_define", "ctl", zone="riverside", name="Riverside", kind="district")
    ok("zone_set", "alice", zone="871f1d489ffffff")
    ok("zone_set", "bob", zone="871f1d48bffffff")
    zones = ok("land_map", "bob")["zones"]
    assert {z["id"]: z["defined"] for z in zones} == {"riverside": True, "871f1d48bffffff": False}


def test_defining_a_zone_is_governed_once_the_realm_has_launched():
    agora()
    world.policy(Department["Administration"], 2, 3)
    ok("setup_step", "ctl", step="install", network="local", founder="frank")
    ok("setup_step", "frank", step="realm", name="Agora")
    ok("zone_define", "frank", zone="riverside", name="Riverside", kind="district")
    world.launch("frank")
    out = ok("zone_define", "ctl", zone="hillside", name="Hillside", kind="district")
    assert out["requires_vote"] and Zone["hillside"] is None


def test_story_dr_ana_prescribes_and_a_pharmacy_verifies():
    agora()
    lic = license_clinic()
    out = prescribe(fields={"class": "antibiotic"})
    assert out["ok"] and out["collection"] == "CRED" and out["token_id"] == 4412
    h = out["header"]
    assert (h["ggg:issuer"], h["ggg:license"], h["ggg:signer"], h["ggg:prepared_by"]) == (
        "Organization:clinic-b", lic, "dr-ana", "records-bot")
    pharmacy = fake_chain.ANONYMOUS
    assert ok("credential_verify", pharmacy, header=h)["valid"]
    later(31 * 86400)
    assert ok("credential_verify", pharmacy, header=h)["checks"]["expired"]


def test_credential_revoke():
    agora()
    license_clinic()
    h = prescribe()["header"]
    fake_chain.state["replies"][("cred-ledger", "icrc7_token_metadata")] = metadata_reply(h)
    assert "credential.sign" in denied("credential_revoke", "alice", schema=RX, organization="clinic-b", token_id=4412)
    assert ok("credential_revoke", "dr-ana", schema=RX, organization="clinic-b", token_id=4412,
              reason="issued in error")["status"] == "revoked"
    assert ledger_calls("icrc7_token_metadata") == ["(4412 : nat)"]
    assert "ggg:revoked" in ledger_calls("freeze_token")[0]
    assert not ok("credential_verify", fake_chain.ANONYMOUS, header=h, frozen=True)["valid"]


def test_credential_revoke_needs_a_token_the_organization_issued_under_that_schema():
    agora()
    license_clinic()
    h = prescribe()["header"]
    replies = fake_chain.state["replies"]
    for theirs in ({**h, "ggg:issuer": "Organization:clinic-c"}, {**h, "ggg:schema": "edu.diploma/1"}, {}):
        replies[("cred-ledger", "icrc7_token_metadata")] = metadata_reply(theirs) if theirs else "(null)"
        assert "is not a" in call("credential_revoke", "dr-ana", schema=RX, organization="clinic-b",
                                  token_id=4412)["error"]
    assert not ledger_calls("freeze_token")
    tricky = {**h, "ggg:subject": 'say "ggg:issuer"; variant { Text = "x" }'}
    replies[("cred-ledger", "icrc7_token_metadata")] = metadata_reply(tricky, text="936_573_133")
    ok("credential_revoke", "dr-ana", schema=RX, organization="clinic-b", token_id=4412)
    assert len(ledger_calls("freeze_token")) == 1


def test_I_AST_1_credentials_need_licence_seat_and_codex():
    agora()
    world.seat("clinic-b.receptionist", "bob", Organization["clinic-b"], "credential.sign")
    world.profile("clinic-b.records_agent").allowed_to = ["credential.sign"]
    assert "no active health licence" in prescribe()["error"]
    lic = license_clinic()
    assert "no seat" in prescribe("bob")["error"]
    assert "human" in prescribe("records-bot")["error"]
    assert "credential.sign" in prescribe("alice")["error"]
    Delegation(id="d1", grantor="dr-ana", delegate="claude-conn", link="dr-ana|claude-conn", status="active",
               scope={"operations": ["credential.sign"]}, expires_at=fake_chain.now() + 3600)
    assert not prescribe("claude-conn", on_behalf_of="dr-ana")["ok"]
    assert "codex" in prescribe(schema="edu.diploma/1")["error"]
    assert "does not represent" in prescribe(prepared_by="carla")["error"]
    ok("entitlement_suspend", "hector", entitlement=lic)
    assert "no active health licence" in prescribe()["error"]
    ok("entitlement_suspend", "hector", entitlement=lic, resume=True)
    Codex["agora"].status = "inactive"
    assert "codex" in prescribe()["error"]
    Codex["agora"].status = "active"
    assert prescribe()["ok"] and len(ledger_calls("mint")) == 1


def test_I_AST_2_tokens_change_owner_only_by_court_order():
    agora()
    land = register("mallory")
    ok("land_mint_nft", "ctl", land=land)
    assert "missing 'order'" in call("land_transfer", "ctl", land=land, to="alice")["error"]
    order(land, status="draft")
    assert "court verdict" in call("land_transfer", "ctl", land=land, to="alice", order="Verdict:V-1")["error"]
    world.person("mallory", "admin")
    world.person("alice", "admin")
    assert "party" in denied("land_transfer", "mallory", land=land, to="alice", order="Verdict:V-1")
    assert "party" in denied("land_transfer", "alice", land=land, to="alice", order="Verdict:V-1")
    Verdict["V-1"].status = "issued"
    ok("land_transfer", "ctl", land=land, to="alice", order="Verdict:V-1")
    assert len(ledger_calls("force_transfer")) == 1


def test_land_transfer_needs_a_verdict_about_this_parcel_awarding_a_party():
    agora()
    land, other = register("mallory"), register("bob", x=0, y=0)
    elsewhere = order(other, defendant="User:bob")
    assert "does not settle" in call("land_transfer", "ctl", land=land, to="alice", order=f"Verdict:{elsewhere}")["error"]
    here = order(land, n=2)
    assert "does not settle" in call("land_transfer", "ctl", land=land, to="carla", order=f"Verdict:{here}")["error"]
    assert Land[land].owner == "User:mallory"
    ok("land_transfer", "ctl", land=land, to="alice", order=f"Verdict:{here}")
    assert (Land[land].owner, Land[land].status) == ("User:alice", "active")


def test_parcels_are_found_through_their_cells():
    agora()
    a = register(x=14, y=14, w=4, h=4)
    assert Land[a].cell == "0:0"
    assert "overlaps L-1" in call("land_register", "ctl", owner="bob", x=17, y=17)["error"]
    assert "overlaps L-1" in call("land_register", "ctl", owner="bob", x=3, y=10, width=16, height=16)["error"]
    refused = call("land_register", "ctl", owner="bob", x=-1, y=10)  # GGG's coordinates are natural numbers
    assert refused["kind"] == "invalid_argument" and "x is -1" in refused["error"]
    assert "1 to 16" in call("land_register", "ctl", owner="bob", x=100, y=0, width=17)["error"]
    b = register("bob", x=18, y=14, w=16, h=16)
    register("carla", x=32, y=32, w=16, h=16)
    assert [p["id"] for p in ok("land_map", "bob", x=16, y=16, w=2, h=2)["parcels"]] == [a]
    assert {p["id"] for p in ok("land_map", "bob", x=16, y=16, w=3, h=3)["parcels"]} == {a, b}
    assert [p["id"] for p in ok("land_map", "bob", x=32, y=32, w=1, h=1)["parcels"]] == ["L-3"]
    assert "1 to 32" in call("land_map", "bob", w=33)["error"]


def test_land_map_pages_zones():
    agora()
    for n in range(3):
        ok("zone_define", "ctl", zone=f"cell-{n}", name=f"Cell {n}", kind="district")
    first = ok("land_map", "bob", count=2)
    second = ok("land_map", "bob", count=2, **{"from": first["next"]})
    assert [z["id"] for z in first["zones"] + second["zones"]] == ["cell-0", "cell-1", "cell-2"]
    assert second["next"] is None


@pytest.mark.parametrize("rule, still_valid", [("void", False), ("keep", True)])
def test_I_AST_3_licence_revocation_stops_mints_and_codex_decides_the_rest(rule, still_valid):
    agora(rule)
    lic = license_clinic()
    h = prescribe()["header"]
    ok("entitlement_revoke", "hector", entitlement=lic)
    assert "no active health licence" in prescribe()["error"]
    assert ok("credential_verify", fake_chain.ANONYMOUS, header=h)["valid"] is still_valid


def test_I_AST_4_no_personal_data_on_tokens():
    agora()
    license_clinic()
    assert "public fields" in prescribe(fields={"patient_name": "Alice Smith"})["error"]
    assert "payload_hash" in prescribe(payload_hash="aspirin 3x/day")["error"]
    out = prescribe(fields={"class": "antibiotic"})
    keys = {"ggg:" + k for k in ("v", "realm", "quarter", "network", "schema", "subject", "issuer", "license",
                                 "signer", "prepared_by", "issued_at", "expires_at", "payload_hash", "payload_ref")}
    assert set(out["header"]) == keys | {"class"}
    (mint,) = ledger_calls("mint")
    assert "Alice" not in mint and all(f'"{k}"' in mint for k in keys | {"class"})


def test_I_AST_5_a_parcel_has_exactly_one_owner():
    agora()
    register()
    assert "overlaps L-1" in call("land_register", "ctl", owner="bob", x=14, y=41)["error"]
    assert "cannot own land" in call("land_register", "ctl", owner="Department:Health", x=0, y=0)["error"]
    assert "unknown" in call("land_register", "ctl", owner="nobody", x=0, y=0)["error"]
    other = ok("land_register", "ctl", owner="Organization:buildco", x=15, y=40)["land"]
    ok("land_mint_nft", "ctl", land=other)
    assert f'principal "{fake_chain.SELF}"' in ledger_calls("mint")[0]
    assert {p.owner for p in Land.load_some(1, 10)} == {"User:alice", "Organization:buildco"}


def assessor(depts):
    world.person("hector")
    world.seat("finance.assessor", "hector", depts["Finance"], "land.assess")


def test_the_assessor_sets_the_value_and_area_of_a_parcel_signing_for_it():
    assessor(agora())
    land = register()
    assert Land[land].assessed_value is None and Land[land].area is None and Land[land].assessed_at == 0
    out = ok("land_assess", "hector", land=land, value=95_000, area=120, reference="CAT-17", legislation="Art. 7")
    assert out["land"] == land
    row = Land[land]
    assert (row.assessed_value, row.area, row.assessed_at, row.assessment_ref) == (95_000, 120, fake_chain.now(), "CAT-17")
    later(60)
    ok("land_assess", "hector", land=land, value=96_000)  # a field left out keeps its value
    assert (row.assessed_value, row.area, row.assessment_ref, row.assessed_at) == (96_000, 120, "CAT-17", fake_chain.now())
    assert ok("land_list", "bob")["lands"][0]["assessed_value"] == "96000"  # Money, as GGG's JSON writes it
    first = [e for e in rows(Event) if e.op == "land_assess"][0]
    assert (first.user, first.args["legislation"]) == ("hector", "Art. 7")  # the audit event names the provision


def test_an_assessment_sets_something_and_a_revoked_parcel_has_none():
    assessor(agora())
    land = register()
    assert "sets a value, an area or a reference" in denied("land_assess", "hector", land=land)
    assert "unknown Land" in denied("land_assess", "hector", land="L-99", value=1)
    Land[land].status = "revoked"
    assert call("land_assess", "hector", land=land, value=1)["kind"] == "conflict"
    assert Land[land].assessed_value is None


def test_assessing_a_parcel_needs_the_permission_and_cannot_be_delegated_or_left_to_an_agent():
    depts = agora()
    assessor(depts)
    land = register()
    assert "land.assess" in denied("land_assess", "bob", land=land, value=1)
    Delegation(id="d1", grantor="hector", delegate="claude-conn", link="hector|claude-conn", status="active",
               scope={"operations": ["land.assess"]}, expires_at=fake_chain.now() + 3600)
    assert "power of attorney" in denied("land_assess", "claude-conn", land=land, value=1, on_behalf_of="hector")
    world.seat("finance.assessment_bot", "records-bot", depts["Finance"], "land.assess", agent=True, supervisor="hector")
    assert "human" in denied("land_assess", "records-bot", land=land, value=1)
    assert Land[land].assessed_value is None


def test_defining_a_zone_takes_over_a_members_home_cell_clean_and_tells_the_member():
    from ggg import Notification

    agora()
    ok("zone_set", "alice", zone="871f1d489ffffff", name="Flat 4", kind="residential")
    Zone["871f1d489ffffff"].metadata = {"door": "blue"}
    ok("zone_define", "ctl", zone="871f1d489ffffff", name="North", kind="district")
    zone = Zone["871f1d489ffffff"]
    assert (zone.defined, zone.user, zone.name, zone.kind, zone.metadata, zone.population) == (
        True, "", "North", "district", {}, 0)
    (told,) = [n for n in rows(Notification) if n.recipient == "User:alice"]
    assert told.topic == "zone" and "871f1d489ffffff" in told.body
    ok("user_edit", "ctl", user="alice", home_zone="871f1d489ffffff")
    assert Zone["871f1d489ffffff"].population == 1
    assert "zone of the realm" in call("zone_set", "alice", zone="871f1d489ffffff")["error"]


def test_a_notice_that_cannot_be_written_holds_up_neither_the_define_nor_a_quarters_zones(monkeypatch):
    from api import notifications, quarters

    agora()
    ok("zone_set", "alice", zone="871f1d489ffffff")
    ok("zone_set", "bob", zone="871f1d48bffffff")

    def full(*a, **k):
        raise ValueError("the notification is too long")
    monkeypatch.setattr(notifications, "notify", full)
    ok("zone_define", "ctl", zone="871f1d489ffffff", name="North", kind="district")
    quarters.apply_zones([{"zone": "871f1d48bffffff", "name": "South", "kind": "district"}])
    assert Zone["871f1d489ffffff"].defined and Zone["871f1d48bffffff"].defined and Zone["871f1d48bffffff"].user == ""


def test_a_member_moving_from_cell_to_cell_leaves_no_row_behind():
    agora()
    for n in range(20):
        ok("zone_set", "alice", zone=f"871f1d4{n:02d}ffffff")
    assert [z.id for z in rows(Zone)] == ["871f1d419ffffff"]


def test_cells_left_under_a_release_that_kept_them_are_deleted_after_the_upgrade_a_page_at_a_time(monkeypatch):
    from api import assets
    from kit import fire_timers

    agora()
    ok("zone_define", "ctl", zone="riverside", name="Riverside", kind="district")
    ok("zone_set", "alice", zone="871f1d489ffffff")
    for n in range(7):
        Zone(id=f"left-{n}")  # left by its member: no user, not defined
    parcel = Zone(id="parcel-cell")
    parcel.land = Land(id="L-77", owner="User:bob", x=0, y=0, width=1, height=1)
    monkeypatch.setattr(assets, "CELLS_A_MESSAGE", 3)
    assets.drop_left_cells()
    for _ in range(5):  # a page a message: each sets the timer of the next
        fire_timers()
    assert sorted(z.id for z in rows(Zone)) == ["871f1d489ffffff", "parcel-cell", "riverside"]


def test_a_delegate_reads_the_members_own_cell_and_no_one_elses(monkeypatch):
    agora()
    ok("zone_define", "ctl", zone="riverside", name="Riverside", kind="district")
    ok("zone_set", "alice", zone="871f1d489ffffff")
    ok("zone_set", "bob", zone="871f1d48bffffff")
    ok("delegation_grant", "alice", delegate="claude-conn", groups=["see"], expires_in=30 * 86400)
    shown = ok("land_map", "claude-conn", on_behalf_of="alice")["zones"]
    assert [z["id"] for z in shown] == ["riverside", "871f1d489ffffff"]
    assert [z["id"] for z in ok("land_map", "ctl")["zones"]] == ["riverside"]  # a controller is no member here


def test_land_map_pages_past_the_cells_it_does_not_show():
    agora()
    for n, who in enumerate(("bob", "carla", "dana")):
        ok("zone_set", who, zone=f"871f1d48{n}ffffff")
    ok("zone_define", "ctl", zone="riverside", name="Riverside", kind="district")
    ok("zone_set", "alice", zone="871f1d489ffffff")
    seen, cursor, pages = [], 1, 0
    while cursor:
        out = ok("land_map", "alice", count=2, **{"from": cursor})
        seen += [z["id"] for z in out["zones"]]
        cursor, pages = out["next"], pages + 1
        assert cursor is None or isinstance(cursor, int)  # a row number, never a cell's id
    assert seen == ["riverside", "871f1d489ffffff"] and pages >= 2
