"""The calls of access_table.md for Domain 2 (departments and organizations), Domain 3 (governance) and Domain 11 (realm
setup): ``{row: (setup, args, department)}``.

``setup`` (or None) runs after the callers are placed and before the call; ``args`` is a record or a function that gives
one; ``department`` is where the officer sits: the one that governs the call with these args, or owns what it acts on
(None: Finance, for a call no department decides). The scene is world.build's running example, launched. What a setup
makes is kept in ``MADE`` for the args to name; proposals are filed there, after the callers are placed, so that the
electorate fixed when a vote opens holds them."""

import fake_chain
import world
from api import proposals
from core.db import next_id
from ggg import Contract, Department, Mandate, Organization, Proposal, Realm
from kit import later, ok

MADE = {}
DAY = 86400
PINNED = "cc" * 32  # the release wasm digest a realm_upgrade names, pinned in the trust policy


def made(key):
    """Args that name what the setup made, read when the call is made."""
    return lambda: {k: MADE[v] if isinstance(v, str) and v in MADE else v for k, v in key.items()}


# -- departments and organizations ------------------------------------------------------------------------------------

def archive():
    """An empty department under Infrastructure, which its parent may delete."""
    ok("department_create", "ctl", department="Archive", parent="Infrastructure", description="Old road files")


def surveyor():
    """A vacant seat in Infrastructure."""
    ok("position_create", "ctl", department="Infrastructure", position="infrastructure.surveyor", title="Surveyor")


def authority():
    MADE["authority"] = ok("authority_grant", "ctl", department="Infrastructure", target="Department:Finance",
                           operations=["tender.manage"])["authority"]


def greenco():
    """An organization the officer administers: organization_edit and its seats are its admins' to change."""
    Organization(id="greenco", description="GreenCo, gardeners", admins=["officer"], kind="company")


def greenco_seat():
    greenco()
    MADE["seat"] = ok("representative_add", "officer", organization="greenco", position="greenco.rep",
                      user="mallory", title="Representative")["appointment"]


# -- proposals --------------------------------------------------------------------------------------------------------

def motion(by="alice", **extra):
    """A realm-wide proposal filed by ``by``, open for voting."""
    MADE["proposal"] = ok("proposal_create", by, title="Bike lane on Main St", **extra)["proposal"]
    return MADE["proposal"]


def linked():
    first = motion()
    MADE["proposal"] = ok("proposal_create", "bob", title="Bike lane on Side St",
                          links=[{"kind": "relates_to", "proposal": first}])["proposal"]
    MADE["linked"] = first


def draft():
    """A draft: proposal_create opens the vote at once, so the row is set back to draft, as an earlier release made."""
    Proposal[motion()].status = "draft"


def ended():
    """A proposal three members voted for, whose voting window has passed."""
    pid = motion()
    for voter in ("alice", "bob", "dana"):
        ok("proposal_vote", voter, proposal=pid, choice="yes")
    later(proposals.window() + 1)


JUSTICE_ACTION = {"op": "department_edit", "args": {"department": "Justice", "description": "Courts and appeals"}}


def accepted():
    """A proposal accepted whose action has not run (``settle`` runs it at once, so the row is set to accepted)."""
    Proposal[motion(action=JUSTICE_ACTION)].status = "accepted"


def scheduled():
    """A Justice proposal accepted, its action waiting for its effective time."""
    pid = ok("proposal_create", "elena", title="Rename Justice", department="Justice", action=JUSTICE_ACTION,
             effective_at=fake_chain.now() + DAY)["proposal"]
    ok("proposal_vote", "elena", proposal=pid, choice="yes")
    assert Proposal[pid].status == "execution_scheduled", Proposal[pid].status
    MADE["proposal"] = pid


# -- mandates and contracts -------------------------------------------------------------------------------------------

def mandate():
    MADE["mandate"] = ok("mandate_create", "ctl", title="Road upkeep 2027", scope={"max_value": 200_000},
                         executor="Infrastructure")["mandate"]


def contract():
    MADE["contract"] = ok("contract_create", "ctl", title="Street lights", parties=["Organization:buildco"],
                          value=20_000)["contract"]


def contract_under_mandate():
    """A contract under Infrastructure's mandate, which Infrastructure then governs. No one in the scene both holds
    contract.create_under_mandate and sits in Infrastructure, so the row is made directly, in the realm's currency, as
    contract_create makes one, the currency of the mandate's cap."""
    mandate()
    k = Contract(id=next_id(Contract, "C"), title="Pothole repair", parties=["Organization:buildco"],
                 mandate=Mandate[MADE["mandate"]], value=50_000, symbol=Realm["1"].accounting_currency, status="active",
                 starts_at=fake_chain.now())
    MADE["contract"] = k.id


# -- realm setup ------------------------------------------------------------------------------------------------------

def named():
    """A realm that has a name, which its launch needs."""
    Realm["1"].name = "Agora"


def launchable():
    """A realm its launch takes: it has a name, and an officer of its root department (decided 1 of 1) who could fill
    the root's seats once the founder's setup rights end."""
    named()
    world.seat("administration.secretary", "dana", Department["Administration"], "org.appoint")


def registry():
    fake_chain.state["replies"][("reg", "register_realm")] = '(variant { Ok = "registered" })'


def pinned():
    """The trust policy pins the release's wasm: no registry need be asked."""
    Realm["1"].trusted_approvers = [f"sha256:{PINNED}"]


CALLS = {
    # Domain 2: departments and organizations
    "department_get": (None, {"department": "Infrastructure"}, "Infrastructure"),
    "department_list": (None, {}, None),
    "department_chart": (None, {}, None),
    "organization_get": (None, {"organization": "clinic-b"}, None),
    "organization_list": (None, {}, None),
    "department_create": (None, {"department": "Street Lighting", "parent": "Infrastructure"}, "Infrastructure"),
    "department_edit": (None, {"department": "Infrastructure", "description": "Roads, bridges and lighting"},
                        "Infrastructure"),
    "department_delete": (archive, {"department": "Archive"}, "Infrastructure"),
    "department_set_policy": (None, {"department": "Justice", "m": 1, "n": 2}, "Justice"),
    "position_create": (None, {"department": "Infrastructure", "position": "infrastructure.inspector",
                               "title": "Inspector"}, "Infrastructure"),
    "position_edit": (None, {"position": "infrastructure.planning_officer", "headcount": 2}, "Infrastructure"),
    "position_close": (surveyor, {"position": "infrastructure.surveyor"}, "Infrastructure"),
    "appoint": (surveyor, {"position": "infrastructure.surveyor", "user": "mallory"}, "Infrastructure"),
    "appoint_acting": (surveyor, {"position": "infrastructure.surveyor", "user": "mallory"}, "Infrastructure"),
    "appointment_end": (None, {"appointment": "infrastructure.planning_officer:carla"}, "Infrastructure"),
    "department_expel": (None, {"department": "Infrastructure", "user": "carla"}, "Infrastructure"),
    "authority_grant": (None, {"department": "Infrastructure", "target": "Department:Finance",
                               "operations": ["tender.manage"]}, "Infrastructure"),
    "authority_revoke": (authority, made({"authority": "authority"}), "Infrastructure"),
    "organization_register": (None, {"organization": "parkco", "description": "ParkCo, park keepers",
                                     "kind": "company"}, None),
    "organization_edit": (greenco, {"organization": "greenco", "description": "GreenCo, gardeners and tree care"},
                          None),
    "representative_add": (greenco, {"organization": "greenco", "position": "greenco.rep", "user": "mallory",
                                     "title": "Representative"}, None),
    "representative_remove": (greenco_seat, made({"organization": "greenco", "appointment": "seat"}), None),
    "organization_leave": (greenco, {"organization": "greenco"}, None),
    "organization_set_status": (None, {"organization": "buildco", "status": "suspended"}, "Administration"),
    # Domain 3: governance
    "proposal_get": (motion, made({"proposal": "proposal"}), None),
    "proposal_linked_from": (linked, made({"proposal": "linked"}), None),
    "proposal_list": (motion, {"status": "voting"}, None),
    "proposal_create": (None, {"title": "Bike lane on Main St", "description": "Paint a lane from the station"}, None),
    "proposal_vote": (motion, made({"proposal": "proposal", "choice": "yes"}), None),
    # A proposal is withdrawn and re-tagged by its proposer: alice's, so the member column is the proposer.
    "proposal_withdraw": (motion, made({"proposal": "proposal"}), None),
    "proposal_set_tags": (draft, made({"proposal": "proposal", "tags": ["parks"]}), None),
    "proposal_open": (draft, made({"proposal": "proposal"}), None),
    "proposal_finalize": (ended, made({"proposal": "proposal"}), None),
    "proposal_execute": (accepted, made({"proposal": "proposal"}), None),
    "proposal_stop": (scheduled, made({"proposal": "proposal"}), "Justice"),
    "mandate_create": (None, {"title": "Road upkeep 2027", "scope": {"max_value": 200_000},
                              "executor": "Infrastructure"}, "Administration"),
    "mandate_revoke": (mandate, made({"mandate": "mandate"}), "Administration"),
    "mandate_assign_executor": (mandate, made({"mandate": "mandate", "executor": "Finance"}), "Administration"),
    "contract_create": (mandate, made({"title": "Pothole repair", "parties": ["Organization:buildco"],
                                       "value": 50_000, "mandate": "mandate"}), "Infrastructure"),
    "contract_terminate": (contract, made({"contract": "contract"}), None),
    "contract_amend": (contract_under_mandate, made({"contract": "contract", "value": 60_000}), "Infrastructure"),
    "contract_get": (contract, made({"contract": "contract"}), None),
    "governance_update": (None, {"voting_window": 5 * DAY}, "Administration"),
    # Domain 11: realm setup
    "realm_info": (None, {}, None),
    "realm_monitor": (None, {}, None),
    "setup_state": (None, {}, None),
    # The scene is launched; only the founder column puts the realm back in setup, which these steps are about.
    "setup_step": (None, {"step": "realm", "welcome_message": "Welcome to Agora"}, None),
    "setup_launch": (launchable, {}, None),
    "host_install": (None, {"founder": "frank", "network": "ic"}, None),
    "host_infrastructure": (None, {"frontend": "agora-frontend"}, None),
    "realm_configure": (None, {"welcome_message": "Welcome to Agora"}, "Administration"),
    "realm_configure_branding": (None, {"primary_color": "#1E6B52"}, "Administration"),
    "realm_configure_tokens": (None, {"accounting_currency": "REALM", "accounting_currency_decimals": 8},
                               "Administration"),
    "realm_configure_trust_policy": (None, {"require_marketplace_approval": True}, "Administration"),
    "realm_register": (registry, {"registry": "reg", "url": "https://agora.example"}, "Administration"),
    "realm_upgrade": (pinned, {"version": "0.9.3", "module_hash": f"sha256:{PINNED}"}, "Administration"),
}
