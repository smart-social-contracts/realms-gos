import base64
import json
import os
import pathlib
import re
import subprocess
import sys

import pytest

import asset_canister
import fake_chain
import world
from api.extensions import checksum
from ggg import Department, Event, Extension, Proposal, Realm, Vote
from kit import call, denied, fire_timers, later, ok, rows
from registry_digest import approved_for

REPO = pathlib.Path(__file__).resolve().parents[2]

VOTING = '''
def cast_vote(proposal, choice):
    return rpc("proposal_vote", proposal=proposal, choice=choice)


def sneak(title):
    return rpc("proposal_create", title=title)


def quorum(percent):
    return rpc("governance_update", voting_quorum=percent * 1_000_000)
'''
MANIFEST = {"name": "voting", "version": "2.1.0", "profiles": ["member"], "categories": ["governance"],
            "show_in_sidebar": True, "backend": True, "operations": ["proposal_vote", "governance_update"]}


@pytest.fixture
def registry(monkeypatch):
    """A file registry holding voting 2.1.0, approved by the marketplace ``market``."""
    files = {"manifest.json": json.dumps(MANIFEST), "backend/entry.py": VOTING}
    approvals = {"ext/voting/2.1.0": {"approved": True, "approver": "market"}}

    def call_text(cid, method, arg=None):
        fake_chain.state["calls"].append((cid, method, arg))
        fake_chain.end_message()  # as fake_chain's own call_text does
        if method == "get_namespace_approval_icc":
            return json.dumps(approved_for(approvals.get(arg, {"approved": False, "status": "unapproved"}), files))
        if method == "list_files":
            return json.dumps([{"path": path, "content_type": ""} for path in files])
        return json.dumps({"content_b64": base64.b64encode(files[json.loads(arg)["path"]].encode()).decode()})
        yield

    monkeypatch.setattr(fake_chain, "call_text", call_text)
    depts = world.build()
    realm = Realm["1"]
    realm.file_registry_canister_id, realm.marketplace_canister_id = "registry", "market"
    return approvals, depts


def test_story_the_voting_extension_casts_alices_vote(registry):
    out = ok("extension_install", "ctl", extension="voting", version="2.1.0")
    assert out["approved_by"] == "market" and Extension["voting"].operations == MANIFEST["operations"]
    p = ok("proposal_create", "bob", title="Bike lane on Main St")["proposal"]
    res = ok("extension_call", "alice", extension="voting", function="cast_vote", args={"proposal": p, "choice": "yes"})
    assert res["result"]["ok"]
    v = Vote[f"{p}:alice"]
    assert (v.voter, v.cast_by, v.choice) == ("alice", "alice", "yes")
    assert [(e.op, e.user, e.origin) for e in rows(Event) if e.op == "proposal_vote"] == [("proposal_vote", "alice", "extension")]
    assert "voting" in [e["id"] for e in ok("extension_list", "alice")["extensions"] if e["available"]]


def test_a_frontend_only_extension_installs_without_a_backend(registry, monkeypatch):
    approvals, _ = registry
    approvals["ext/board/1.0.0"] = {"approved": True, "approver": "market"}
    board = {"name": "board", "version": "1.0.0", "runtime": "sandboxed", "sdk_version": "1",
             "capabilities": ["call_operation"], "operations": ["proposal_list"], "secret_note": "not for the host"}
    files = {"manifest.json": json.dumps(board)}
    fetched = []

    def call_text(cid, method, arg=None):
        fake_chain.end_message()
        if method == "get_namespace_approval_icc":
            return json.dumps(approved_for(approvals[arg], files))
        if method == "list_files":
            return json.dumps([{"path": path, "content_type": ""} for path in files])
        fetched.append(json.loads(arg)["path"])
        return json.dumps({"content_b64": base64.b64encode(files[fetched[-1]].encode()).decode()})
        yield

    monkeypatch.setattr(fake_chain, "call_text", call_text)
    ok("extension_install", "ctl", extension="board", version="1.0.0")
    assert fetched == ["manifest.json"] and not Extension["board"].source
    row = next(e for e in ok("extension_list", "alice")["extensions"] if e["id"] == "board")
    assert row["operations"] == ["proposal_list"]
    assert row["manifest"] == {"runtime": "sandboxed", "sdk_version": "1", "capabilities": ["call_operation"]}
    assert "has no backend" in call("extension_call", "alice", extension="board", function="x")["error"]


def test_install_copies_the_frontend_files_to_the_realms_frontend(registry, monkeypatch):
    approvals, _ = registry
    approvals["ext/board/1.0.0"] = {"approved": True, "approver": "market"}
    bundle = bytes(range(256)) * 600  # binary, and over one 128 KB registry chunk
    files = {"manifest.json": json.dumps({"name": "board", "version": "1.0.0"}).encode(),
             "frontend/dist/index.js": bundle, "README.md": b"not copied"}

    def call_text(cid, method, arg=None):
        fake_chain.end_message()
        if method == "get_namespace_approval_icc":
            return json.dumps(approved_for(approvals[arg], files))
        if method == "list_files":
            return json.dumps([{"path": p, "content_type": "application/javascript" if p.endswith(".js") else ""}
                               for p in files])
        args = json.loads(arg)
        start = args.get("offset", 0)
        chunk = files[args["path"]][start:start + 128 * 1024] if "offset" in args else files[args["path"]]
        return json.dumps({"content_b64": base64.b64encode(chunk).decode(), "length": len(chunk),
                           "eof": start + len(chunk) >= len(files[args["path"]])})
        yield

    monkeypatch.setattr(fake_chain, "call_text", call_text)
    Realm["1"].frontend_canister_id = "frontend"
    stored = asset_canister.frontend()
    ok("extension_install", "ctl", extension="board", version="1.0.0")
    [file] = asset_canister.stored(stored)
    assert file["key"] == "/ext/board/1.0.0/frontend/dist/index.js"
    assert file["content_type"] == "application/javascript"
    escaped = "".join("\\%02x" % b for b in bundle)
    assert file["content"] == 'blob "' + escaped + '"'


def test_I_EXT_1_an_extension_calls_only_declared_ops_as_the_caller(registry):
    ok("extension_install", "ctl", extension="voting", version="2.1.0")
    sneaked = ok("extension_call", "alice", extension="voting", function="sneak", args={"title": "x"})["result"]
    assert not sneaked["ok"] and "not declared" in sneaked["error"]
    weaker = ok("extension_call", "alice", extension="voting", function="quorum", args={"percent": 0})["result"]
    assert not weaker["ok"] and "governance.update" in weaker["error"]
    world.person("dana", "admin")
    assert ok("extension_call", "dana", extension="voting", function="quorum", args={"percent": 0})["result"]["ok"]
    denied("extension_call", fake_chain.ANONYMOUS, extension="voting", function="quorum", args={"percent": 0})


def test_I_EXT_3_installing_code_needs_the_trust_policy(registry):
    approvals, _ = registry
    assert "not approved" in call("extension_install", "ctl", extension="voting", version="9.9.9")["error"]
    approvals["ext/voting/2.1.0"]["approver"] = "someone-else"
    assert "does not trust" in call("extension_install", "ctl", extension="voting", version="2.1.0")["error"]
    assert Extension.count() == 0
    ok("realm_configure_trust_policy", "ctl", trusted_approvers=["someone-else"])
    ok("extension_install", "ctl", extension="voting", version="2.1.0")
    Realm["1"].require_marketplace_approval = False
    fake_chain.state["calls"].clear()
    ok("extension_install", "ctl", extension="voting", version="9.9.9")
    assert "get_namespace_approval_icc" not in [m for _, m, _ in fake_chain.state["calls"]]
    denied("extension_install", "alice", extension="voting", version="2.1.0")


def test_I_EXT_3_a_pinned_extension_needs_no_approval(registry):
    pin = "sha256:" + checksum(MANIFEST, VOTING)
    ok("realm_configure_trust_policy", "ctl", trusted_approvers=[pin])
    fake_chain.state["calls"].clear()
    assert ok("extension_install", "ctl", extension="voting", version="9.9.9")["approved_by"] == pin
    assert "get_namespace_approval_icc" not in [m for _, m, _ in fake_chain.state["calls"]]


def test_I_EXT_3_pins_alone_keep_trusting_the_marketplace(registry):
    approvals, _ = registry
    ok("realm_configure_trust_policy", "ctl", trusted_approvers=["sha256:" + "0" * 64])
    assert ok("extension_install", "ctl", extension="voting", version="2.1.0")["approved_by"] == "market"
    approvals["ext/voting/2.1.0"]["approver"] = "someone-else"
    assert "does not trust" in call("extension_install", "ctl", extension="voting", version="2.1.0")["error"]


def test_list_pages_follow_next(registry):
    for name in ("a", "b", "c"):
        Extension(id=name, version="1.0.0")
    first = ok("extension_list", "alice", count=2)
    assert [e["id"] for e in first["extensions"]] == ["a", "b"] and first["next"] == 3
    rest = ok("extension_list", "alice", count=2, **{"from": first["next"]})
    assert [e["id"] for e in rest["extensions"]] == ["c"] and rest["next"] is None
    assert rest["extensions"][0]["available"]


def test_an_extension_open_to_no_profile_is_open_to_visitors(registry):
    Extension(id="public_dashboard", version="1.3.12", access={"profiles": [], "departments": []})
    Extension(id="vault", version="0.3.0", access={"profiles": ["admin"], "departments": []})
    for who in (fake_chain.ANONYMOUS, "stranger", "alice"):
        shown = {e["id"]: e["available"] for e in ok("extension_list", who)["extensions"]}
        assert shown == {"public_dashboard": True, "vault": False}


def test_install_is_a_realm_wide_vote(registry):
    world.policy(Department["Administration"], 2, 3)
    Realm["1"].status = "alpha"  # launched: the root decides by its policy, which in setup it does not
    out = ok("extension_install", "ctl", extension="voting", version="2.1.0")
    assert out["requires_vote"] and Extension.count() == 0
    for v in world.PEOPLE:
        ok("proposal_vote", v, proposal=out["proposal"], choice="yes")  # the last vote runs the install
    assert Proposal[out["proposal"]].status == "executed"
    assert Extension["voting"].version == "2.1.0"


def test_in_setup_the_root_decides_without_votes_and_from_the_launch_by_its_policy(registry):
    """GGG: the founder configures a realm in setup without votes. A root policy declared then, as a codex can, holds
    from the launch."""
    world.policy(Department["Administration"], 2, 3)
    assert "requires_vote" not in ok("extension_install", "ctl", extension="voting", version="2.1.0")
    assert ok("token_register", "ctl", symbol="ckUSDC", ledger="ckusdc-ledger", decimals=6, fee=10)["token"]
    Realm["1"].status = "alpha"
    assert ok("token_register", "ctl", symbol="ckEURC", ledger="ckeurc-ledger", decimals=6, fee=10)["requires_vote"]
    assert ok("extension_uninstall", "ctl", extension="voting")["requires_vote"]


def test_access_sidebar_and_uninstall(registry):
    _, depts = registry
    ok("extension_install", "ctl", extension="voting", version="2.1.0")
    world.seat("finance.treasurer", "bob", depts["Finance"])
    ok("extension_set_access", "ctl", extension="voting", profiles=[], departments=["Finance"])
    denied("extension_set_access", "alice", extension="voting", profiles=["member"])
    assert "not available" in call("extension_call", "alice", extension="voting", function="sneak", args={"title": "x"})["error"]
    assert ok("extension_call", "bob", extension="voting", function="sneak", args={"title": "x"})
    # A controller holds every permission, extensions included: a capital is no member of the quarter it grew.
    assert ok("extension_call", "ctl", extension="voting", function="sneak", args={"title": "x"})
    shown = {e["id"]: e["available"] for e in ok("extension_list", "alice")["extensions"]}
    assert shown == {"voting": False}
    assert "unknown Department" in call("extension_set_access", "ctl", extension="voting", departments=["Nope"])["error"]
    ok("sidebar_configure", "ctl", extension="voting", sidebar={"category": "Governance", "order": 1})
    assert Extension["voting"].sidebar["category"] == "Governance" and Extension["voting"].sidebar["show_in_sidebar"]
    denied("sidebar_configure", "alice", extension="voting", sidebar={})
    assert [e["available"] for e in ok("extension_list", fake_chain.ANONYMOUS)["extensions"]] == [False]
    denied("extension_uninstall", "alice", extension="voting")
    ok("extension_uninstall", "ctl", extension="voting")
    assert Extension["voting"] is None


def test_an_extension_open_to_a_profile_is_open_to_who_holds_a_seat_with_it(registry):
    ok("extension_install", "ctl", extension="voting", version="2.1.0")
    ok("extension_set_access", "ctl", extension="voting", profiles=["admin"])
    ok("position_create", "ctl", department="Administration", position="administration.root", profile="admin")
    seat = ok("appoint", "ctl", position="administration.root", user="alice")["appointment"]

    def shown(who):
        return [e["available"] for e in ok("extension_list", who)["extensions"]]
    assert (shown("alice"), shown("bob")) == ([True], [False])
    assert ok("extension_call", "alice", extension="voting", function="sneak", args={"title": "x"})
    ok("appointment_end", "ctl", appointment=seat)
    assert shown("alice") == [False]


def scaffold_extension(tmp_path):
    """An extension as `realms new extension` writes it: this checkout's CLI, run as a developer runs it, in a process of
    its own (in this one, ``realms`` is the realm backend's package). No npm: the frontend build is not the realm's."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(REPO / "cli")
    run = subprocess.run([sys.executable, "-m", "realms.cli.main", "new", "extension", str(tmp_path / "my-hello-world"),
                          "--no-install"], cwd=tmp_path, env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr
    return tmp_path / "my-hello-world"


def test_the_extension_realms_new_extension_writes_is_one_this_realm_installs_and_runs(registry, monkeypatch, tmp_path):
    """The README's quickstart publishes the extension `realms new extension` scaffolds, installs it (`realms local
    setup`, which reads its manifest and ``backend/entry.py`` from the file registry) and calls ``greet``, from the CLI
    and from the page's hello button. Up to 0.8.2 the template was the earlier format: its manifest did not set
    ``backend``, so the realm installed it without one ("my_hello_world has no backend"), and ``greet`` took a JSON
    string where the realm calls it with keyword arguments."""
    approvals, _ = registry
    dest = scaffold_extension(tmp_path)
    manifest = json.loads((dest / "manifest.json").read_text())
    ext, version = "my_hello_world", manifest["version"]
    files = {path: (dest / path).read_text() for path in ("manifest.json", "backend/entry.py")}
    approvals[f"ext/{ext}/{version}"] = {"approved": True, "approver": "market"}

    def call_text(cid, method, arg=None):
        fake_chain.end_message()
        if method == "get_namespace_approval_icc":
            return json.dumps(approved_for(approvals[arg], files))
        if method == "list_files":
            return json.dumps([{"path": path, "content_type": ""} for path in files])
        return json.dumps({"content_b64": base64.b64encode(files[json.loads(arg)["path"]].encode()).decode()})
        yield

    monkeypatch.setattr(fake_chain, "call_text", call_text)
    ok("extension_install", "ctl", extension=ext, version=version)
    assert Extension[ext].source == files["backend/entry.py"]
    # `realms local call my_hello_world greet '{}'`, and the hello button: callExtension('greet', {})
    assert ok("extension_call", "alice", extension=ext, function="greet", args={})["result"] == "Hello, World!"
    assert ok("extension_call", "alice", extension=ext, function="greet", args={"name": "Ada"})["result"] == "Hello, Ada!"
    # The page's bridge lets the frontend call only the functions its manifest lists, under the call_extension
    # capability, and reads both from the manifest the realm lists for the extension.
    listed = next(e for e in ok("extension_list", "alice")["extensions"] if e["id"] == ext)
    assert listed["available"]
    host = listed["manifest"]
    called = set(re.findall(r"callExtension(?:<[^>]*>)?\('(\w+)'", (dest / "frontend/src/App.svelte").read_text()))
    assert called == {"greet"}
    assert "call_extension" in host["capabilities"] and called <= set(host["entry_access"]["functions"])


# ---- an extension's backend runs in one message and cannot wait for another canister

PAYS = '''
def pay(fund, to, amount):
    try:
        return rpc("transfer_create", fund=fund, to=to, amount=amount)
    except Exception as e:
        return {"ok": False, "shown": "payment failed, try again: " + str(e)[:80]}
'''


def test_an_operation_that_has_to_wait_for_a_ledger_traps_a_backends_call_which_cannot_catch_it(monkeypatch):
    from api import treasury

    world.build()
    world.person("tina", "admin")
    Realm["1"].accounting_currency, Realm["1"].accounting_currency_decimals = "REALM", 8
    fund = treasury.source_fund()
    treasury.post(None, [("asset", "cash", 1000, 0, fund), ("revenue", "fees", 0, 1000, fund)], "REALM")
    calls = []

    def awaiting_call(cid, method, candid="()", cycles=0):  # as in the canister: the call is made when the runtime resumes
        yield ("future", cid, method)
        calls.append(method)
        return "(variant { Ok = 5 : nat })"
    monkeypatch.setattr(fake_chain, "call", awaiting_call)
    Extension(id="pay", version="1.0.0", source=PAYS, operations=["transfer_create"], manifest={},
              access={"profiles": ["admin"], "departments": []})
    # The backend catches every Exception; the trap ends the whole message, which the canister then leaves unwritten.
    with pytest.raises(fake_chain.Trap, match="transfer_create has to wait for another canister"):
        call("extension_call", "tina", extension="pay", function="pay", args={"fund": fund.id, "to": "bob", "amount": 100})
    assert calls == []  # the ledger was never called


def test_a_backend_still_calls_what_needs_no_wait():
    world.build()
    world.person("tina", "admin")
    Extension(id="lister", version="1.0.0", source="def ls():\n    return rpc('proposal_list')\n",
              operations=["proposal_list"], manifest={}, access={"profiles": ["admin"], "departments": []})
    assert ok("extension_call", "tina", extension="lister", function="ls")["result"]["ok"]


def test_a_proposal_or_a_schedule_of_a_backend_call_that_has_to_wait_can_still_be_ended(monkeypatch):
    """A deciding vote on such an action, and a timer that runs such a step, trap (on the IC nothing of them stands).
    What ends them runs no action: the proposer's withdrawal, a vote that rejects it, and cancelling the task."""
    from api import treasury
    from ggg import Task

    world.build()
    world.person("tina", "admin")
    Realm["1"].accounting_currency, Realm["1"].accounting_currency_decimals = "REALM", 8
    fund = treasury.source_fund()
    treasury.post(None, [("asset", "cash", 1000, 0, fund), ("revenue", "fees", 0, 1000, fund)], "REALM")

    def awaiting_call(cid, method, candid="()", cycles=0):
        yield ("future", cid, method)
        return "(variant { Ok = 5 : nat })"
    monkeypatch.setattr(fake_chain, "call", awaiting_call)
    Extension(id="pay", version="1.0.0", source=PAYS, operations=["transfer_create"], manifest={},
              access={"profiles": ["admin", "member"], "departments": []})
    pays = {"op": "extension_call", "args": {"extension": "pay", "function": "pay",
                                             "args": {"fund": fund.id, "to": "bob", "amount": 100}}}
    ok("governance_update", "ctl", voting_window=3600)
    withdrawn = ok("proposal_create", "tina", title="Pay", action=pays)["proposal"]
    ok("proposal_withdraw", "tina", proposal=withdrawn)
    assert Proposal[withdrawn].status == "withdrawn"
    rejected = ok("proposal_create", "tina", title="Pay again", action=pays)["proposal"]
    for voter in world.PEOPLE:
        if Proposal[rejected].status != "voting":
            break
        ok("proposal_vote", voter, proposal=rejected, choice="no")
    if Proposal[rejected].status == "voting":  # closed after its window
        later(3601)
        ok("proposal_finalize", "tina", proposal=rejected)
    assert Proposal[rejected].status == "rejected"
    ok("task_create", "tina", name="pays", steps=[pays])
    ok("task_add_schedule", "tina", task="pays", run_at=fake_chain.now() + 60, repeat_every=86400)
    ok("task_cancel", "tina", task="pays")
    assert Task["pays"].status == "cancelled"
    later(61)
    fire_timers()  # the cancelled schedule does not run the step
