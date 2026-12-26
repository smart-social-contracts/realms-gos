"""The calls of access_table.md for Domain 1, identity and membership, and Domain 12, private content:
``{row: (setup, args, department)}``.

``setup`` (or None) runs after the caller is placed and before the call; ``args`` is a record or a function that gives
one; ``department`` is where the officer sits: the one the call belongs to (None: Finance, for a call no department
decides). The scene is world.build's running example, launched.

Many of these operations act on the caller's own records: a grant they gave or hold, an action waiting for them or one
they prepared, their own key scope. A setup makes such a record for every principal a column calls as, the same in
every column, and ``args`` names the one of the cell's caller (``caller``)."""

import os

import fake_chain
import world
from core import pending
from core.db import next_id
from ggg import Delegation, DelegationRequest, Department, PendingAction
from kit import ok

DAY = 86400
GRANT_DAYS = 30 * DAY
# The principals the columns call as, the anonymous one aside. The members among them have a User row, so a grant to
# one of them waits until they accept it; the stranger and the controller have none.
PEOPLE = ("stranger", "alice", "officer", "other-officer", "root-officer", "frank", "ctl", "banned")
MEMBERS = ("alice", "officer", "other-officer", "root-officer", "frank", "banned")
HELPER = "helper-ai"  # an AI connection the callers give power of attorney to: not the harness's claude-conn
# Whom each column's call is for (test_access_table.CALLER), the delegate's being the officer it acts for.
FOR = {"anonymous": fake_chain.ANONYMOUS, "stranger": "stranger", "member": "alice", "banned member": "banned",
       "officer": "officer",
       "other officer": "other-officer", "root officer": "root-officer", "founder in setup": "frank",
       "delegate, other group": "officer", "controller": "ctl"}
REPORT = {"title": "Inspection report, Clinic B", "ref": "files/health/DOC-1.enc", "hash": "sha256:ab12",
          "languages": ["en"]}
made = {}  # what the setup of the running cell made: {kind: {principal: id}} or {kind: id}


def caller():
    """Whom the running cell's call is for. ``args`` is given no caller, so this reads it from the name pytest gives the
    running test (``...[<row>-<column>]``)."""
    test = os.environ.get("PYTEST_CURRENT_TEST", "")
    return next((who for column, who in FOR.items() if f"-{column}]" in test), "alice")


def mine(kind):
    """The record of ``kind`` the setup made for the caller; for a caller who can have none (the anonymous one, the
    stranger where only members can), alice's, which the permission check refuses before the operation reads it."""
    return made[kind].get(caller(), made[kind]["alice"])


# -- power of attorney and pending actions -----------------------------------------------------------------------------

def granted_by_bob(*groups, accept=True, people=PEOPLE):
    """bob gives every caller power of attorney for ``groups``; a member accepts it (or not, with ``accept`` false)."""
    made["from_bob"] = {}
    for p in people:
        d = ok("delegation_grant", "bob", delegate=p, groups=list(groups), expires_in=GRANT_DAYS)["delegation"]
        if accept and p in MEMBERS:
            ok("delegation_accept", p, delegation=d)
        made["from_bob"][p] = d


def prepared_for_bob():
    """Every caller, as bob's delegate, prepares a call that asks him each time: an action that waits for him."""
    granted_by_bob("see", "keys")
    made["prepared"] = {p: ok("private_data_update", p, on_behalf_of="bob", private_data=f"vetkeys:{p}")["pending"]
                        for p in PEOPLE}


def collectable_for_bob():
    """A read that bob approved for each caller, his delegate, to collect. No operation of this release makes one: the
    one read that asks the member, attribute_pending_list, is not in core.poa.ENABLED, so no grant reaches it. The
    rows are written as core.pending.prepare and approve leave one, for a read bob's grant covers (me)."""
    granted_by_bob("see")
    made["collect"], now = {}, fake_chain.now()
    for p in PEOPLE:
        aid, grant = next_id(PendingAction, "AC"), made["from_bob"][p]
        PendingAction(id=aid, grantor="bob", delegate=p, grant=grant, method="me", args={},
                      hash=pending.seal(aid, "me", {}, "bob", p, grant, now + pending.TTL), status="approved",
                      filed_at=now, expires_at=now + pending.TTL, decided_at=now, open_link=f"bob|{p}")
        made["collect"][p] = aid


def granted_to_helper():
    """Every caller who can give power of attorney gives HELPER, an AI connection, a grant (active at once), under
    which HELPER prepares a call that waits for them; the stranger is bob's AI connection instead, and prepares one for
    him."""
    made["to_helper"], made["for_me"] = {}, {}
    for p in PEOPLE[1:]:
        made["to_helper"][p] = ok("delegation_grant", p, delegate=HELPER, groups=["see", "keys"],
                                  expires_in=GRANT_DAYS)["delegation"]
        made["for_me"][p] = ok("private_data_update", HELPER, on_behalf_of=p, private_data="vetkeys:new")["pending"]
    made["to_helper"]["stranger"] = ok("delegation_grant", "bob", delegate="stranger", groups=["keys"],
                                       expires_in=GRANT_DAYS)["delegation"]
    ok("private_data_update", "stranger", on_behalf_of="bob", private_data="vetkeys:bob")


def waiting_grants():
    """A grant from bob that waits for each caller's acceptance. No operation makes one to the controller, who has no
    User row (a grant to it is active at once): its row is written as delegation_grant writes a pending one."""
    granted_by_bob("see", accept=False, people=MEMBERS)
    made["from_bob"]["ctl"] = Delegation(
        id=next_id(Delegation, "D"), grantor="bob", delegate="ctl", scope={"groups": ["see"]}, link="bob|ctl",
        status="pending", requires_acceptance=True, granted_by="bob",
        expires_at=fake_chain.now() + GRANT_DAYS).id


def requests_to_each():
    """HELPER asks every member caller for power of attorney. No operation makes a request to the controller, who has no
    User row (delegation_request finds the grantor's): its row is written as delegation_request writes one."""
    made["request"] = {p: ok("delegation_request", HELPER, grantor=p, groups=["see"], expires_in=GRANT_DAYS)["request"]
                       for p in MEMBERS}
    now = fake_chain.now()
    made["request"]["ctl"] = DelegationRequest(
        id=next_id(DelegationRequest, "DR"), grantor="ctl", delegate=HELPER, scope={"groups": ["see"]},
        expires_at=now + GRANT_DAYS, request_expires_at=now + 3600).id


def approval():
    a = mine("for_me")
    return {"action": a, "hash": PendingAction[a].hash}


# -- identity, attributes, invites, profiles -------------------------------------------------------------------------

def carla_proves_identity():
    made["identity"] = ok("identity_submit", "carla", kind="passport", ref="vault:carla-passport")["identity"]


def carla_submits_attribute():
    made["attribute"] = ok("attribute_submit", "carla", kind="large_family", value="general",
                           ref="vault:carla-family-card")["attribute"]


def invite_to_revoke():
    made["invite"] = ok("invite_create", "dana", code="REVOKE-ME-0001")["invite"]["id"]


def invite_to_join():
    ok("invite_create", "dana", code="WELCOME-0001", max_uses=20)


def observer_profile():
    ok("profile_create", "ctl", profile="observer", description="Reads the realm", allowed_to=["realm.data_view"])


def carla_observes():
    observer_profile()
    ok("role_assign", "ctl", user="carla", profile="observer")


# -- keys and documents ------------------------------------------------------------------------------------------------

def bob_shares_notes():
    """bob gives every caller a key to his notes."""
    ok("crypto_grant", "bob", scope="user:bob:notes", keys={p: f"env:{p}" for p in PEOPLE})


def own_scopes():
    """Every caller who manages keys of their own has given HELPER one to their private scope."""
    for p in PEOPLE[1:]:
        ok("crypto_grant", p, scope=f"user:{p}:private", keys={p: f"env:{p}", HELPER: "env:helper"})


def own_scope(**more):
    return lambda: {"scope": f"user:{caller()}:private", **more}


def vetkd_public_key():
    fake_chain.state["replies"][("aaaaa-aa", "vetkd_public_key")] = '(record { 1 = blob "\\0a\\ff" })'


def vetkd_derive_key():
    fake_chain.state["replies"][("aaaaa-aa", "vetkd_derive_key")] = '(record { 2_345 = blob "\\0a\\ffK\\5c" })'


def health_document(publish=False):
    """carla, of Health's staff, stores a report and gives dr-ana its key; published when ``publish``."""
    world.seat("health.inspector", "carla", Department["Health"], "document.manage")
    made["doc"] = ok("document_store", "carla", department="Health", keys={"carla": "env:carla", "dr-ana": "env:ana"},
                     **REPORT)["document"]
    if publish:
        ok("document_publish", "carla", document=made["doc"], ref="files/health/DOC-public.pdf", hash="sha256:cd34")


def doc(**more):
    return lambda: {"document": made["doc"], **more}


CALLS = {
    "user_get": (None, {"user": "alice"}, "Civil Registry"),
    "user_list": (None, {}, "Civil Registry"),
    "invite_list": (invite_to_revoke, {}, "Civil Registry"),
    "delegation_list": (granted_to_helper, {}, None),
    "attribute_list": (None, {}, None),
    "attribute_pending_list": (carla_submits_attribute, {}, "Civil Registry"),
    "delegable_operations": (None, {}, None),
    "delegation_groups": (None, {}, None),
    "delegation_activity": (granted_to_helper, lambda: {"delegation": mine("to_helper")}, None),
    "action_get": (prepared_for_bob, lambda: {"action": mine("prepared")}, None),
    "action_list": (prepared_for_bob, {"role": "delegate"}, None),
    "read_for": (lambda: granted_by_bob("see"), {"grantor": "bob", "method": "me", "args": {}}, None),
    "me": (None, {}, None),
    "realm_join": (invite_to_join, {"code": "WELCOME-0001"}, None),
    "profile_update": (None, {"nickname": "New name"}, None),
    "private_data_update": (None, {"private_data": "vetkeys:ciphertext"}, None),
    "user_add": (None, {"user": "newcomer-principal", "department": "Civil Registry"}, "Civil Registry"),
    "user_import": (None, {"users": [{"user": "newcomer-a", "nickname": "A"}, {"user": "newcomer-b"}],
                           "department": "Civil Registry"}, "Civil Registry"),
    "user_edit": (None, {"user": "mallory", "nickname": "Mallory M."}, "Civil Registry"),
    "user_set_status": (None, {"user": "mallory", "status": "suspended", "department": "Civil Registry"},
                        "Civil Registry"),
    "user_remove": (None, {"user": "mallory", "department": "Civil Registry"}, "Civil Registry"),
    "identity_submit": (None, {"kind": "passport", "ref": "vault:my-passport"}, None),
    "identity_review": (carla_proves_identity, lambda: {"identity": made["identity"], "status": "verified"},
                        "Civil Registry"),
    "attribute_submit": (None, {"kind": "large_family", "value": "general", "ref": "vault:family-card"}, None),
    "dependant_register": (None, {"ref": "vault:birth-certificate", "date_of_birth": "2020-05-01"}, None),
    "attribute_review": (carla_submits_attribute, lambda: {"attribute": made["attribute"], "status": "verified"},
                         "Civil Registry"),
    "invite_create": (None, {"max_uses": 1, "expires_in": 7 * DAY}, "Civil Registry"),
    "invite_revoke": (invite_to_revoke, lambda: {"invite": made["invite"]}, "Civil Registry"),
    "profile_create": (None, {"profile": "registrar", "description": "Keeps the register",
                              "allowed_to": ["realm.data_view"], "department": "Civil Registry"}, "Civil Registry"),
    "profile_edit": (observer_profile, {"profile": "observer", "description": "Reads the realm's records",
                                        "department": "Civil Registry"}, "Civil Registry"),
    "role_assign": (observer_profile, {"user": "carla", "profile": "observer", "department": "Civil Registry"},
                    "Civil Registry"),
    "role_revoke": (carla_observes, {"user": "carla", "profile": "observer", "department": "Civil Registry"},
                    "Civil Registry"),
    "delegation_grant": (None, {"delegate": HELPER, "groups": ["see"], "expires_in": GRANT_DAYS}, None),
    "delegation_accept": (waiting_grants, lambda: {"delegation": mine("from_bob")}, None),
    "delegation_revoke": (granted_to_helper, lambda: {"delegation": mine("to_helper")}, None),
    "delegation_request": (None, {"grantor": "bob", "groups": ["see"], "expires_in": GRANT_DAYS}, None),
    "delegation_request_decide": (requests_to_each, lambda: {"request": mine("request"), "approve": True}, None),
    "delegation_revoke_all": (granted_to_helper, {}, None),
    "action_approve": (granted_to_helper, approval, None),
    "action_decline": (granted_to_helper, lambda: {"action": mine("for_me")}, None),
    "action_withdraw": (prepared_for_bob, lambda: {"action": mine("prepared")}, None),
    "action_collect": (collectable_for_bob, lambda: {"action": mine("collect")}, None),
    "call_for": (lambda: granted_by_bob("profile"),
                 {"grantor": "bob", "method": "profile_update", "args": {"nickname": "Bobby"}}, None),
    "crypto_envelope": (bob_shares_notes, {"scope": "user:bob:notes"}, None),
    "crypto_scopes": (bob_shares_notes, {}, None),
    "crypto_access": (own_scopes, own_scope(), None),
    "document_list": (health_document, {"department": "Health"}, "Health"),
    "document_get": (lambda: health_document(publish=True), doc(), "Health"),
    "crypto_public_key": (vetkd_public_key, {}, None),
    "crypto_derive_key": (vetkd_derive_key, {"transport_public_key": "beef"}, None),
    "crypto_grant": (None, own_scope(keys={HELPER: "env:helper"}), None),
    "crypto_revoke": (own_scopes, own_scope(principals=[HELPER]), None),
    "document_store": (None, {"department": "Health", **REPORT}, "Health"),
    "document_share": (health_document, doc(recipient="User:elena", keys={"elena": "env:elena"}), "Health"),
    "document_publish": (health_document, doc(ref="files/health/DOC-public.pdf", hash="sha256:cd34"), "Health"),
    "document_revoke": (health_document, doc(principals=["dr-ana"]), "Health"),
    "document_delete": (health_document, doc(), "Health"),
}
