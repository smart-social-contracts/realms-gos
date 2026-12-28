"""The calls of access_table.md for the rest of what Realms GOS adds (docs/ggg/spec.md §5): tasks, extensions, the
shell, status and version, email, ops_list, the token catalog, scale status, pictures and the members' reads of taxes,
budgets and contracts: ``{row: (setup, args, department)}``.

``setup`` (or None) runs after the caller is placed and before the call; ``args`` is a record or a function that gives
one; ``department`` is where the officer sits: the one the call belongs to (None: Finance, for a call no department
decides). A governed call here is realm-wide, so its officer sits in the root department. State a row needs is made in
its ``setup``, not in ``scene``, unless it costs a vote: the scene is every module's."""

import base64
import hashlib
import json

import fake_chain
from api import tasks
from ggg import EmailOut, Member, Proposal, Realm, Task
from kit import call, ok, rows
from registry_digest import approved_for
from test_email import CODE, OTHER, SENDER, ct, deliver, give, hashed, senders, vetkd_answers
from test_tasks import CHECK
from test_user_pictures import data_url

ROOT = "Administration"
HOUR, DAY = 3600, 86400
# Every principal a column may call as and who can be a member: each gets an address of their own where a row needs one,
# whichever column runs, so that a setup does not depend on the column.
MEMBERS = ("alice", "officer", "other-officer", "root-officer", "frank")
TASK = "invoice-check"
STEPS = [{"op": "profile_update", "args": {"nickname": "Finance desk"}}]
EXTENSION, VERSION = "cards", "1.0.0"
MANIFEST = {"name": EXTENSION, "version": VERSION, "profiles": ["member"], "backend": True, "operations": ["me"]}
BACKEND = '''
def my_card():
    return rpc("me")
'''
FILES = {"manifest.json": json.dumps(MANIFEST), "backend/entry.py": BACKEND}
INVITE_CODE = "AGORA-WELCOME"
scheduled = {}  # the id of the proposal the scene has waiting for its effective time


def scene():
    """A realm-wide proposal every member accepted, waiting for its effective time an hour on: what
    proposal_run_scheduled runs. Made here because it takes every member's vote."""
    works = {"op": "mandate_create", "args": {"title": "Road works"}}
    p = ok("proposal_create", "alice", title="Road works", action=works,
           effective_at=fake_chain.now() + HOUR)["proposal"]
    for m in rows(Member):
        if m.status == "active":
            call("proposal_vote", m.id, proposal=p, choice="yes")
    assert Proposal[p].status == "execution_scheduled", Proposal[p].status
    scheduled["proposal"] = p


# -- tasks: the officer's own task, as task_create makes it ------------------------------------------------------------

def officers_task():
    """The officer's task, made as task_create makes it: the officer of a task row holds that row's permission only,
    not task.create, and a task is its creator's (only they, or a holder of all, edit, run, schedule or delete it)."""
    task = Task(name=TASK, metadata=json.dumps({"creator": "officer", "grant": ""}), status="pending")
    tasks.define(task, tasks.checked(STEPS))


def task_with_a_run():
    """An administrator's daily invoice check (test_tasks.CHECK), run once: its runs are what task_logs reads."""
    ok("task_create", "ctl", name=TASK, steps=CHECK)
    ok("task_run", "ctl", task=TASK)


# -- extensions: a file registry holding one approved extension -------------------------------------------------------

def registry():
    """The file registry and marketplace of the realm, holding ``cards`` 1.0.0, approved by the marketplace for the
    package digest of its files."""
    def get_file(arg):
        return {"content_b64": base64.b64encode(FILES[json.loads(arg)["path"]].encode()).decode()}

    fake_chain.peer("registry", get_namespace_approval_icc=approved_for({"approved": True, "approver": "market"}, FILES),
                    list_files=[{"path": path, "content_type": ""} for path in FILES], get_file=get_file)
    realm = Realm["1"]
    realm.file_registry_canister_id, realm.marketplace_canister_id = "registry", "market"


def installed():
    registry()
    ok("extension_install", "ctl", extension=EXTENSION, version=VERSION)


# -- email: the realm's Email sender, and the members' addresses ------------------------------------------------------

def sender():
    senders(SENDER)


def addresses():
    """Each member a column may be gets an address, unverified."""
    sender()
    for m in MEMBERS:
        give(m, f"{m}@example.org")


def codes_mailed():
    """Each member's address, and the sender has mailed each one its code."""
    addresses()
    deliver()


def verified_addresses():
    codes_mailed()
    for m in MEMBERS:
        ok("email_verify", m, code=CODE)


def an_invite():
    sender()
    ok("invite_create", "dana", code=INVITE_CODE, max_uses=100)


def join_link():
    return {"invite": hashlib.sha256(INVITE_CODE.encode()).hexdigest(),
            "ciphertext": ct(json.dumps({"to": "zoe@example.org", "code": INVITE_CODE})), "epoch": 1}


def code_reported():
    """What a sender reports of the code it mailed to Alice."""
    item = rows(EmailOut)[0].id
    return {"items": [{"item": item, "status": "sent", "code_hash": hashed(item)}]}


def mail_waiting():
    sender()
    give("alice")


def key_derivable():
    sender()
    vetkd_answers()


# -- the rest ---------------------------------------------------------------------------------------------------------

def run_time_came():
    fake_chain.state["now"] += HOUR


def bobs_picture():
    ok("profile_update", "bob", avatar=data_url("face.png"))


def clinic_licensed():
    """Clinic B's health entitlement, applied for by Dr. Ana and issued."""
    lic = ok("entitlement_apply", "dr-ana", kind="health", holder="Organization:clinic-b", department="Health",
             evidence_ref="file:clinic-b-dossier")["entitlement"]
    ok("entitlement_decide", "ctl", entitlement=lic, approve=True)


CLINIC = {"holder": "Organization:clinic-b", "kind": "health"}

CALLS = {
    "task_create": (None, {"name": TASK, "steps": STEPS}, None),
    "task_edit": (officers_task, {"task": TASK, "steps": STEPS + STEPS}, None),
    "task_delete": (officers_task, {"task": TASK}, None),
    "task_run": (officers_task, {"task": TASK}, None),
    "task_add_schedule": (officers_task, lambda: {"task": TASK, "run_at": fake_chain.now() + HOUR, "repeat_every": DAY},
                          None),
    "task_logs": (task_with_a_run, {"task": TASK, "count": 3}, None),
    "proposal_run_scheduled": (run_time_came, lambda: {"proposal": scheduled["proposal"]}, None),
    "ops_list": (None, {}, None),
    "license_list": (clinic_licensed, {"holder": "Organization:clinic-b"}, "Health"),
    "license_verify": (clinic_licensed, CLINIC, "Health"),
    "extension_install": (registry, {"extension": EXTENSION, "version": VERSION}, ROOT),
    "extension_uninstall": (installed, {"extension": EXTENSION}, ROOT),
    "extension_call": (installed, {"extension": EXTENSION, "function": "my_card"}, None),
    "extension_set_access": (installed, {"extension": EXTENSION, "profiles": [], "departments": ["Finance"]}, ROOT),
    "sidebar_configure": (installed, {"extension": EXTENSION, "sidebar": {"label": "Cards", "order": 2}}, ROOT),
    "extension_list": (installed, {}, None),
    "shell": (None, {"expr": "ops.proposal_list(status='voting')"}, None),
    "status": (None, {}, None),
    "version": (None, {}, None),
    "user_picture": (bobs_picture, {"user": "bob"}, "Civil Registry"),
    "terms_accepted": (None, {"user": "bob"}, "Civil Registry"),
    "token_catalog": (None, {}, None),
    "scale_status": (None, {}, None),
    "tax_policy_view": (None, {}, "Finance"),
    "budget_view": (None, {}, "Finance"),
    "contract_list": (None, {}, "Finance"),
    "email_status": (sender, {}, None),
    "email_set": (sender, {"for_senders": ct("senders:1:me@example.org"), "own_copy": ct("own:me@example.org"),
                           "epoch": 1}, None),
    "email_verify": (codes_mailed, {"code": CODE}, None),
    "email_enable": (addresses, {"enabled": False}, None),
    "email_delete": (addresses, {}, None),
    "email_configure": (sender, {"senders": [{"principal": SENDER, "name": "Mail of gos.earth"},
                                             {"principal": OTHER, "name": "Backup mail"}]}, ROOT),
    "email_test": (verified_addresses, {}, None),
    "email_invite_send": (an_invite, join_link, "Civil Registry"),
    # The three below are an Email sender's, calling for itself (SENDER): none of the nine columns is one.
    "email_queue": (mail_waiting, {}, None),
    "email_done": (mail_waiting, code_reported, None),
    "email_sender_key": (key_derivable, {"transport_public_key": "ab" * 48}, None),
}
