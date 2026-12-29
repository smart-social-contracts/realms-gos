import base64
import json
import os
import pathlib
import subprocess
import sys

import pytest

import ggg_api
import ggg_methods as g
from api import codex, orgs
from core import layered_codex as store
import fake_chain
from core import op
import world
from ggg import Codex, Department, Event, Invoice, LayeredCodex, Member, Proposal, Realm
from kit import call, denied, fire_timers, ok, rows, touch
from registry_digest import approved_for
from test_spec import spec_ops

REPO = pathlib.Path(__file__).resolve().parents[2]
CODICES = REPO / "codices" / "codices"
SOURCE = '''
from ggg_sdk import hook, realm


@hook
def init(args):
    return {"stage": realm.stage}


@hook
def act(args):
    first = realm.effect("t_note", text="a")
    realm.effect("t_note", text=first["note"])
    realm.effect("proposal_open", proposal="P-1")
    realm.effect("t_note", text="for alice", on_behalf_of="alice")
    return {"first": first["note"], "peek": realm.call("t_peek", what="w")["seen"]}


@hook
def write_through_rpc(args):
    return realm.call("t_note", text="sneaky")


@hook
def read_undeclared(args):
    return realm.call("proposal_list")


@hook
def broken(args):
    return 1 // 0
'''


@op.op("treasury.manage")
def t_codex_poke(c, args):
    """A write the layered codices below guard, to tell which codex the runtime runs."""
    return {"done": args.get("what", "")}


@op.op("treasury.manage")
def t_note(c, args):
    touch()  # as a note is kept
    return {"note": "N-" + args["text"], "user": c.user, "origin": c.origin}


@op.op("realm.data_view", read=True)
def t_peek(c, args):
    return {"seen": args["what"]}


def manifest(version="1.0.0", **more):
    return {"id": "test", "version": version, "codex_api_version": 2, "capabilities": ["t_note", "t_peek"],
            "hooks": ["init", "act", "write_through_rpc", "read_undeclared", "broken"], **more}


def package(name, **changes):
    m = json.loads((CODICES / name / "manifest.json").read_text())
    return {"manifest": {**m, **changes}, "source": (CODICES / name / "backend" / "hooks.py").read_text()}


def build(approval=False):
    depts = world.build()
    Realm["1"].require_marketplace_approval = approval
    return depts


def hook(name, context=None):
    return op.run(codex.hook(name, context))


def vote_through(proposal):
    """Every member votes yes: the last vote ends the vote and runs the action."""
    for v in world.PEOPLE:
        ok("proposal_vote", v, proposal=proposal, choice="yes")
    assert Proposal[proposal].status == "executed", Proposal[proposal].result


def test_install_status_uninstall():
    build()
    assert ok("codex_status", "alice")["codex"] is None
    out = ok("codex_install", "ctl", manifest=manifest(), source=SOURCE)
    assert out["codex"] == "test@1.0.0" and out["init"]["result"] == {"stage": "setup"}
    s = ok("codex_status", "alice")
    assert s["codex"]["version"] == "1.0.0" and s["codex"]["status"] == "active" and s["healthy"]
    assert s["codex"]["capabilities"] == ["t_note", "t_peek"] and s["config"]["id"] == "test"
    assert "already active" in call("codex_install", "ctl", manifest=manifest(), source=SOURCE)["error"]
    ok("codex_uninstall", "ctl")
    assert ok("codex_status", "alice")["codex"] is None
    assert "no codex" in call("codex_uninstall", "ctl")["error"]


def test_codex_status_reports_the_signing_policy_this_realm_enforces():
    # Agents never sign and nobody signs on another's behalf, whatever a codex says (auth.GUARDRAILS).
    assert ggg_api.signing() == {"agents": [], "delegable": [], "supervision": "required"}


def test_permissions():
    build()
    assert "codex.install" in denied("codex_install", "alice", manifest=manifest(), source=SOURCE)
    ok("codex_install", "ctl", manifest=manifest(), source=SOURCE)
    assert "codex.uninstall" in denied("codex_uninstall", "bob")
    assert "codex.revert" in denied("codex_revert", "bob")


def test_anyone_reads_the_codex_but_only_members_read_its_failures():
    """The codex carries the realm's laws, which are public; what the IT admin team reads about it is the members'."""
    build()
    ok("codex_install", "ctl", manifest=manifest(), source=SOURCE)
    Realm["1"].codex_install_state = {"codex": ok("codex_status", "alice")["codex"]["id"], "error": "a hook failed"}
    member, anyone = ok("codex_status", "alice"), ok("codex_status", fake_chain.ANONYMOUS)
    assert anyone["codex"] == member["codex"] and anyone["history"] == member["history"]
    assert member["problem"]["error"] == "a hook failed"
    assert {key: anyone[key] for key in codex.OPERATIONS} == codex.OPERATIONS
    fake_chain.state["caller"] = fake_chain.ANONYMOUS
    assert g.ggg_codex_status({"cursor": None, "limit": None, "on_behalf_of": None})["Ok"]["checksum"] == member["codex"]["id"]


def test_upgrade_and_revert_to_previous():
    build()
    ok("codex_install", "ctl", manifest=manifest(), source=SOURCE)
    ok("codex_install", "ctl", manifest=manifest("1.1.0"), source=SOURCE)
    assert Codex["test@1.1.0"].previous == "test@1.0.0" and Codex["test@1.0.0"].status == "inactive"
    assert ok("codex_revert", "ctl")["codex"] == "test@1.0.0"
    assert (Codex["test@1.0.0"].status, Codex["test@1.1.0"].status) == ("active", "reverted")
    assert "no previous" in call("codex_revert", "ctl")["error"]


def test_refuses_another_hook_api():
    build()
    assert "codex API 2" in call("codex_install", "ctl", manifest=manifest(codex_api_version=1), source=SOURCE)["error"]


def test_revert_refuses_a_codex_on_another_hook_api():
    build()
    ok("codex_install", "ctl", manifest=manifest(), source=SOURCE)
    Codex["test@1.0.0"].manifest = manifest(codex_api_version=1)
    ok("codex_install", "ctl", manifest=manifest("1.1.0"), source=SOURCE)
    assert "codex API 2, not 1" in call("codex_revert", "ctl")["error"]
    assert (Codex["test@1.0.0"].status, Codex["test@1.1.0"].status) == ("inactive", "active")


def test_status_pages_the_install_history():
    build()
    for v in ("1.0.0", "1.1.0", "1.2.0"):
        ok("codex_install", "ctl", manifest=manifest(v), source=SOURCE)
    first = ok("codex_status", "alice", count=2)
    assert [h["id"] for h in first["history"]] == ["test@1.0.0", "test@1.1.0"] and first["next"] == 3
    rest = ok("codex_status", "alice", count=2, **{"from": first["next"]})
    assert [h["id"] for h in rest["history"]] == ["test@1.2.0"] and rest["next"] is None
    assert rest["codex"]["id"] == "test@1.2.0"


def test_refuses_more_reads_than_the_sandbox_allows():
    build()
    reads = sorted(n for n, s in op.ops().items() if s["read"])[:33]
    assert "at most 32" in call("codex_install", "ctl", manifest=manifest(capabilities=reads), source=SOURCE)["error"]


def test_hook_needs_an_active_codex_declaring_it():
    build()
    assert hook("act") is None
    ok("codex_install", "ctl", manifest=manifest(), source=SOURCE)
    assert hook("on_user_register", {"user": "bob"}) is None


def test_I_EXT_2_codex_applies_only_declared_effects():
    build()
    ok("codex_install", "ctl", manifest=manifest(), source=SOURCE)
    out = hook("act")
    assert out["ok"] and out["result"] == {"first": "N-a", "peek": "w"}
    first, chained, undeclared, impersonating = out["effects"]
    assert first["ok"] and (first["user"], first["origin"]) == (fake_chain.SELF, "codex")
    assert chained["note"] == "N-N-a"
    assert not undeclared["ok"] and "about a proposal" in undeclared["error"]  # no effect of a codex's
    assert not impersonating["ok"] and "power of attorney" in impersonating["error"]
    assert [e.op for e in rows(Event) if e.origin == "codex"] == ["t_note", "t_note"]


def test_I_EXT_2_reads_only_declared_and_never_writes():
    build()
    ok("codex_install", "ctl", manifest=manifest(), source=SOURCE)
    assert "not a read operation" in hook("write_through_rpc")["error"]
    assert "not declared" in hook("read_undeclared")["error"]


def test_failing_hook_marks_the_codex_unhealthy_until_one_succeeds():
    build()
    ok("codex_install", "ctl", manifest=manifest(), source=SOURCE)
    assert "ZeroDivisionError" in hook("broken")["error"]
    s = ok("codex_status", "alice")
    assert not s["healthy"] and s["problem"]["hook"] == "broken"
    hook("init")
    assert ok("codex_status", "alice")["healthy"]


def registry(approval, files):
    def get_file(arg):
        return {"content_b64": base64.b64encode(files[json.loads(arg)["path"]].encode()).decode()}

    fake_chain.peer("registry", get_file=get_file, get_namespace_approval_icc=approved_for(approval, files))
    Realm["1"].file_registry_canister_id, Realm["1"].marketplace_canister_id = "registry", "mkt"


def test_I_EXT_3_code_from_args_needs_an_allowlisted_checksum():
    build(approval=True)
    m = manifest()
    assert "neither allowlisted" in call("codex_install", "ctl", manifest=m, source=SOURCE)["error"]
    Realm["1"].trusted_approvers = ["sha256:" + codex.checksum(m, SOURCE)]
    ok("codex_install", "ctl", manifest=m, source=SOURCE)
    assert "neither allowlisted" in call("codex_install", "ctl", manifest=manifest("1.1.0"), source=SOURCE)["error"]


@pytest.mark.parametrize("approval, trusted, error", [
    ({"approved": True, "approver": "mkt"}, [], None),
    ({"approved": True, "approver": "mkt"}, ["sha256:" + "0" * 64], None),
    ({"approved": True, "approver": "evil"}, [], "does not trust"),
    ({"approved": True, "approver": "evil"}, ["evil"], None),
    ({"approved": False, "status": "pending"}, [], "not approved"),
])
def test_I_EXT_3_registry_code_needs_a_trusted_approval(approval, trusted, error):
    build(approval=True)
    files = {"manifest.json": json.dumps(manifest(kind="codex")), "backend/hooks.py": SOURCE}
    registry({"namespace": "ext/test/1.0.0", **approval}, files)
    Realm["1"].trusted_approvers = trusted
    out = call("codex_install", "ctl", codex="test", version="1.0.0")
    assert (out.get("error") is None if error is None else error in out["error"]), out
    assert ("registry", "get_namespace_approval_icc", "ext/test/1.0.0") in fake_chain.state["calls"]
    assert (Codex["test@1.0.0"] is not None) == (error is None)


def test_story_agora_upgrade_by_realm_wide_vote_then_revert():
    build()
    ok("codex_install", "ctl", **package("agora", version="1.4.2"))
    assert Department["Parliament"] is not None
    world.policy(Department["Administration"], 2, 3)
    Realm["1"].status = "alpha"  # launched: the root decides by its policy, which in setup it does not
    p = ok("codex_install", "ctl", **package("agora", version="1.5.0"))["proposal"]
    assert ok("codex_status", "alice")["codex"]["version"] == "1.4.2"
    vote_through(p)
    s = ok("codex_status", "alice")["codex"]
    assert (s["version"], s["previous"]) == ("1.5.0", "agora@1.4.2")
    vote_through(ok("codex_revert", "ctl")["proposal"])
    assert ok("codex_status", "alice")["codex"]["version"] == "1.4.2"


def test_a_community_adopting_agora_staffs_its_economy_department():
    """Agora seeds Economy with 5 seats, 3 of which must agree, and nobody in them, so it cannot pass a vote of its own:
    its first seats are filled by the department above it that can decide (the root, which decides directly here), then
    Economy decides the rest."""
    build()
    ok("codex_install", "ctl", **package("agora"))
    economy = Department["Economy"]
    assert economy.policy["m"] == 3 and not [a for p in economy.positions for a in p.appointments]
    assert "appointment" in ok("appoint", "ctl", position="economy.treasurer", user="alice")
    for user in ("bob", "carla"):
        assert "appointment" in ok("appoint", "ctl", position="economy.tax_officer", user=user)
    out = ok("appoint", "ctl", position="economy.tax_officer", user="dana")
    assert Proposal[out["proposal"]].department.id == "Economy"
    for voter in ("alice", "bob", "carla"):
        ok("proposal_vote", voter, proposal=out["proposal"], choice="yes")
    assert Proposal[out["proposal"]].status == "executed"
    assert sorted(a.user for p in economy.positions for a in p.appointments if a.status == "active") == [
        "alice", "bob", "carla", "dana"]


@pytest.mark.parametrize("name", ["agora", "dominion", "syntropia"])
def test_rewritten_codex_hooks_run_against_the_world(name):
    build()
    Realm["1"].status, Realm["1"].accounting_currency = "beta", "REALM"  # Syntropia asks a deposit in a realm with money
    pkg = package(name)
    hooks, declared, specified = pkg["manifest"]["hooks"], pkg["manifest"]["capabilities"], spec_ops()[0]
    assert set(declared) <= set(specified)
    runs = [ok("codex_install", "ctl", **pkg)["init"], hook("on_user_register", {"user": "bob"})]
    if "on_stage_change" in hooks:
        runs.append(hook("on_stage_change", {"stage": "beta"}))
        # On beta the codex schedules its billing, a page of members a run (bill_beta): one run bills them here.
        assert "codex_task_schedule" in [e["op"] for e in runs[-1]["effects"]]
        runs.append(hook("bill_beta", {}))
        billed = {i.payer for i in Invoice.load_some(1, 1000) if i.reason == "membership"}
        assert len(billed) >= len(world.PEOPLE) - 1
    if "assign_quarter" in hooks:
        quarters = [{"id": "north", "population": 5}, {"id": "south", "population": 2}]
        assert hook("assign_quarter", {"user": "bob", "quarters": quarters})["result"] == {"quarter": "south"}
        assert hook("assign_quarter", {"user": "bob", "quarters": quarters, "preferred": "north"})["result"] == {
            "quarter": "north"}
    for out in runs:
        assert out["ok"], out
        for e in out["effects"]:
            assert e["op"] in declared and "not declared" not in e.get("error", ""), e
    registered = runs[1]["effects"]
    then = "user_set_status" if name == "syntropia" else "codex_remember"  # Syntropia: no vote before the deposit is paid
    assert [e["op"] for e in registered] == ["invoice_create", then, "notification_send"]
    assert Member["bob"].status == ("suspended" if name == "syntropia" else "active")
    assert registered[0]["ok"] and Invoice[registered[0]["invoice"]].payer == "User:bob", registered[0]



def scaffold_codex(tmp_path):
    """A codex as `realms new codex` writes it: this checkout's CLI, run as a developer runs it, in a process of its own
    (in this one, ``realms`` is the realm backend's package)."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(REPO / "cli")
    run = subprocess.run([sys.executable, "-m", "realms.cli.main", "new", "codex", str(tmp_path / "my-hello-codex"),
                          "--extension", "my_hello_world"], cwd=tmp_path, env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr
    return tmp_path / "my-hello-codex"


def test_the_codex_realms_new_codex_writes_is_one_this_realm_installs_and_runs(tmp_path):
    """The README's quickstart publishes the codex `realms new codex` scaffolds and installs it (`realms local setup
    --codex`, which fetches ``backend/hooks.py`` and the manifest from the file registry). From 0.8.0 to 0.8.2 the
    template was the earlier API (``backend/entry.py``, codex API 1), and the install failed with ``backend/hooks.py:
    Not found``; this realm refuses API 1 in any case."""
    build()
    dest = scaffold_codex(tmp_path)
    assert (dest / "backend" / "hooks.py").is_file() and not (dest / "backend" / "entry.py").exists()
    m = json.loads((dest / "manifest.json").read_text())
    codex.check_manifest(m)  # what the install asks of a manifest the file registry sends
    assert m["id"] == "my_hello_codex" and m["kind"] == "codex" and m["dependencies"] == ["my_hello_world"]
    assert set(m["capabilities"]) <= set(spec_ops()[0])
    Realm["1"].name, Realm["1"].open_registration = "", False
    out = ok("codex_install", "ctl", manifest=m, source=(dest / "backend" / "hooks.py").read_text())
    runs = [out["init"], hook("on_user_register", {"user": "bob"})]
    for run in runs:
        assert run["ok"] and run["effects"] and all(e["ok"] and e["op"] in m["capabilities"] for e in run["effects"]), run
    assert out["codex"] == "my_hello_codex@0.1.0" and runs[0]["result"] == {"codex": "my_hello_codex"}
    assert (Realm["1"].name, Realm["1"].open_registration) == ("My Hello Codex", True)
    assert [e["op"] for e in runs[1]["effects"]] == ["notification_send"]
    assert ok("codex_install", "ctl", manifest={**m, "version": "0.1.1"}, source=(dest / "backend" / "hooks.py").read_text(
        ))["init"]["effects"] == []  # a reinstall asks for nothing: the realm is as init left it


WIRED = '''
from ggg_sdk import hook, realm


@hook
def on_user_register(args):
    realm.effect("t_note", text="welcome " + args["user"])
    return {}


@hook
def on_stage_change(args):
    realm.effect("t_note", text="stage " + args["stage"])
    return {}


@hook
def assign_quarter(args):
    return {"quarter": args["quarters"][-1]["id"]}
'''


def test_hooks_fire_from_their_operations():
    build()
    Realm["1"].open_registration = True
    m = manifest(hooks=["on_user_register", "on_stage_change", "assign_quarter"])
    ok("codex_install", "ctl", manifest=m, source=WIRED)
    ok("realm_join", "newbie")
    notes = [e.result.get("note") for e in rows(Event) if e.op == "t_note"]
    assert "N-welcome newbie" in notes


ZONING = '''
from ggg_sdk import hook, realm


@hook
def zone(args):
    realm.effect("realm_configure", timezone="Asia/Tokyo")
    realm.effect("setup_step", step="realm", timezone="Asia/Tokyo")
    return {}
'''


def test_a_legacy_codex_never_sets_a_time_zone():
    build()
    m = manifest(capabilities=["realm_configure", "setup_step"], hooks=["zone"])
    ok("codex_install", "ctl", manifest=m, source=ZONING)
    effects = hook("zone")["effects"]
    assert [(e["op"], e["ok"], e["error"]) for e in effects] == [
        ("realm_configure", False, "a codex never sets a time zone"),
        ("setup_step", False, "setup_step is a step of the realm's setup, which its founder and its host make: no codex makes it")]
    assert Realm["1"].timezone == "UTC"


TOWN_TAX = "from realms.legislation import above\n\nclass Tax(above('tax')):\n    pass\n"


def waiting_codex():
    """A layered codex installed and checked but not yet in force, as an install leaves it: one chapter, stored, so
    that the runtime can load it at the switch."""
    from core import layered_codex as store

    sha256 = store.store_chapter(store.checksum(TOWN_TAX), TOWN_TAX).sha256
    chapters = {"town/tax": {"source": "town", "version": None, "sha256": sha256, "vouched_by": "town",
                             "route": "https", "fetched_at": fake_chain.now(), "url": "https://example.test/tax.py",
                             "size": len(TOWN_TAX)}}
    return LayeredCodex(id=store.codex_id(["town"], {"tax": ["town"]}, chapters), layers=["town"],
                        layer_paths={"tax": ["town"]}, chapters=chapters, status="pending", installed_at=fake_chain.now())


def test_codex_activate_is_a_conflict_while_no_codex_is_pending():
    build()
    ok("codex_install", "ctl", manifest=manifest(), source=SOURCE)
    assert codex.pending() is None and ok("codex_status", "alice")["pending"] is None
    out = call("codex_activate", "ctl", codex="sha256:" + "0" * 64)
    assert out["kind"] == "conflict" and "no codex is pending" in out["error"]
    assert ok("codex_status", "alice")["codex"]["version"] == "1.0.0"


def test_codex_activate_makes_the_pending_codex_active_and_keeps_the_one_it_replaces():
    build()
    ok("codex_install", "ctl", manifest=manifest(), source=SOURCE)
    waiting = waiting_codex()
    seen = ok("codex_status", "alice")
    assert (seen["pending"]["id"], seen["codex"]["version"]) == (waiting.id, "1.0.0")
    other = call("codex_activate", "ctl", codex="sha256:" + "0" * 64)
    assert other["kind"] == "conflict" and "not the pending codex" in other["error"]
    assert waiting.status == "pending"
    out = ok("codex_activate", "ctl", codex=waiting.id, at=fake_chain.now())
    assert out["codex"] == waiting.id
    seen = ok("codex_status", "alice")
    assert (seen["codex"]["id"], seen["codex"]["previous"], seen["pending"]) == (waiting.id, "test@1.0.0", None)
    assert seen["codex"]["installed_at"] == fake_chain.now() and store.own_source() == "town"  # with no job behind it
    assert Codex["test@1.0.0"].status == "inactive"
    assert ok("codex_revert", "ctl")["codex"] == "test@1.0.0" and Codex["test@1.0.0"].status == "active"
    assert call("codex_activate", "ctl", codex=waiting.id)["kind"] == "conflict"  # it is not pending any more


def test_codex_activate_in_a_realm_without_a_codex():
    build()
    waiting = waiting_codex()
    ok("codex_activate", "ctl", codex=waiting.id)
    assert (waiting.status, waiting.previous) == ("active", "") and codex.active().id == waiting.id


def test_a_pending_codex_is_not_activated_ahead_of_its_time():
    build()
    waiting = waiting_codex()
    out = call("codex_activate", "ctl", codex=waiting.id, at=fake_chain.now() + 3600)
    assert not out["ok"] and "at once" in out["error"] and waiting.status == "pending"


def test_activating_a_codex_is_the_realms_to_decide():
    build()
    waiting = waiting_codex()
    world.policy(Department["Administration"], 2, 3)
    Realm["1"].status = "alpha"  # launched: the root decides by its policy, which in setup it does not
    p = ok("codex_activate", "ctl", codex=waiting.id)["proposal"]
    assert waiting.status == "pending"
    vote_through(p)
    assert waiting.status == "active"


REGISTER = '''
from realms.legislation import above

class Register(above("register")):
    def check_t_codex_poke(self, args):
        if args.what == "who":
            return self.deny("%s")

    def on_codex_activate(self, event):
        self.ggg.t_log(text="activated by %s")
'''


def test_codex_activate_switches_the_runtime_and_runs_the_new_codexs_hook_once_in_the_next_message():
    from core import legislation
    from test_legislation_runtime import LOG, TOWN, activate as running, layered

    build()
    a = running(layered({(TOWN, "register"): REGISTER % ("A", "A")}, layers=[TOWN]))
    b = layered({(TOWN, "register"): REGISTER % ("B", "B")}, layers=[TOWN], status="pending")
    LOG.clear()
    assert call("t_codex_poke", "ctl", what="who")["error"] == "A"
    assert ok("codex_activate", "ctl", codex=b.id)["codex"] == b.id
    assert (a.status, b.status, b.previous) == ("inactive", "active", a.id)
    assert legislation._state["codex"] == b.id and call("t_codex_poke", "ctl", what="who")["error"] == "B"
    assert LOG == []  # the switch's own message runs no hook: not A's for the operation, not B's yet
    fire_timers()
    assert LOG == [("activated by B", "codex")]
    fire_timers()
    assert LOG == [("activated by B", "codex")]  # once


def test_codex_activate_refuses_a_codex_that_does_not_load_and_switches_nothing():
    from core import legislation
    from test_legislation_runtime import LOG, TOWN, activate as running, layered

    build()
    a = running(layered({(TOWN, "register"): REGISTER % ("A", "A")}, layers=[TOWN]))
    b = layered({(TOWN, "register"): "class Register:\n    pass\n"}, layers=[TOWN], status="pending")
    LOG.clear()
    out = call("codex_activate", "ctl", codex=b.id)
    assert not out["ok"] and "x/town/register.py" in out["error"], out  # the load refused the chapter
    assert (a.status, b.status) == ("active", "pending") and codex.active().id == a.id
    assert legislation._state["codex"] == a.id and call("t_codex_poke", "ctl", what="who")["error"] == "A"
    fire_timers()
    assert LOG == []


def test_codex_compute_gives_no_answer_until_the_layered_runtime_gives_one():
    build()
    ok("codex_install", "ctl", manifest=manifest(), source=SOURCE)
    assert op.run(codex.compute("tax_assess", {"entry": {}, "subject": "User:alice"})) is None


# ---- a policy the codex declares for a department that exists


def agora_declaring(policy):
    """Agora, with ``policy`` declared for Administration, the root department every realm starts with, or with
    none for it (None)."""
    pkg = package("agora")
    seed = pkg["manifest"]["seed"]
    administration = {"name": "Administration", **({"policy": policy} if policy else {})}
    departments = [administration if d["name"] == "Administration" else d for d in seed["departments"]]
    return {**pkg, "manifest": {**pkg["manifest"], "seed": {**seed, "departments": departments}}}


def test_a_codex_sets_the_policy_it_declares_for_a_department_nobody_has_decided():
    build()
    assert not orgs.policy_decided(Department["Administration"])
    ok("codex_install", "ctl", **agora_declaring({"m": 2, "n": 3}))
    root = Department["Administration"]
    assert (root.policy["m"], root.policy["n"]) == (2, 3) and orgs.policy_decided(root)
    assert ok("department_list", "alice")["departments"][0]["policy_decided"]


def test_a_policy_somebody_set_stays_when_a_codex_seeds_again():
    build()
    ok("department_set_policy", "ctl", department="Administration", m=1, n=1)  # an explicit 1 of 1
    ok("codex_install", "ctl", **agora_declaring({"m": 2, "n": 3}))
    hook("init")  # the seed once more, as after an upgrade
    assert Department["Administration"].policy["m"] == 1


def test_a_root_policy_a_codex_declares_in_setup_holds_from_the_launch_and_the_setup_runs_on():
    build()
    ok("setup_step", "ctl", step="install", network="ic", founder="frank")
    ok("setup_step", "frank", step="realm", name="Agora")
    ok("codex_install", "frank", **agora_declaring({"m": 2, "n": 3}))
    token = ok("token_register", "ctl", symbol="AGO", ledger="ago-ledger", decimals=8, fee=10)
    assert "requires_vote" not in token  # the steps after it still run at once
    assert ok("setup_launch", "frank")["status"] == "alpha"  # the codex decided the root's policy
    assert ok("token_register", "ctl", symbol="AGX", ledger="agx-ledger", decimals=8, fee=10)["requires_vote"]


def another(pkg, version="9.9.9"):
    """``pkg`` as another codex: the same, at another version."""
    return {**pkg, "manifest": {**pkg["manifest"], "version": version}}


def in_setup_with(policy):
    """A realm in setup whose founder frank picked Agora declaring ``policy`` for Administration."""
    build()
    ok("setup_step", "ctl", step="install", network="ic", founder="frank")
    ok("setup_step", "frank", step="realm", name="Agora")
    ok("codex_install", "frank", **agora_declaring(policy))


def test_a_policy_a_vote_set_before_the_record_was_kept_stays_when_a_codex_declares_another():
    build()
    ok("codex_install", "ctl", **package("agora"))
    Department["Administration"].policy = {"m": 3, "n": 5, "quorum": 0, "veto": []}  # as an earlier release kept it
    Realm["1"].manifest_data = {k: v for k, v in Realm["1"].manifest_data.items() if k != orgs.CHOSEN_BY}
    out = ok("codex_install", "ctl", **another(agora_declaring({"m": 2, "n": 3})))
    assert Department["Administration"].policy["m"] == 3
    kept = "the codex declares 2 of 3 for Administration, the realm keeps the 3 of 5 its founder set"
    assert out["policies"] == [kept]


def test_a_second_codex_picked_in_setup_brings_its_own_policy_in_place_of_the_first_ones():
    in_setup_with({"m": 2, "n": 3})
    ok("codex_install", "frank", **another(agora_declaring({"m": 3, "n": 5})))
    assert (Department["Administration"].policy["m"], orgs.policy_chosen_by(Department["Administration"])) == (3, "codex")


def test_a_second_codex_that_declares_no_policy_leaves_the_root_to_the_founder_again():
    in_setup_with({"m": 2, "n": 3})
    ok("codex_install", "frank", **another(agora_declaring(None)))
    assert Department["Administration"].policy == {"m": 1, "n": 1, "quorum": 0, "veto": []}
    assert orgs.policy_chosen_by(Department["Administration"]) == ""


def test_a_department_an_earlier_codex_made_keeps_its_policy_when_the_next_codex_has_none_for_it():
    in_setup_with({"m": 2, "n": 3})
    assert Department["Economy"].policy["m"] == 3  # Agora's own code made it 3 of its 5 seats
    pkg = another(package("agora"))
    seed = pkg["manifest"]["seed"]
    pkg["manifest"]["seed"] = {**seed, "departments": [d for d in seed["departments"] if d["name"] != "Economy"]}
    ok("codex_install", "frank", **pkg)
    economy = Department["Economy"]
    assert (economy.policy["m"], economy.policy["n"], orgs.policy_chosen_by(economy)) == (3, 5, "codex")
    third = agora_declaring({"m": 2, "n": 3})
    seed = third["manifest"]["seed"]
    economy_policy = [{**d, "policy": {"m": 3, "n": 5}} if d["name"] == "Economy" else d for d in seed["departments"]]
    third["manifest"]["seed"] = {**seed, "departments": economy_policy}
    ok("codex_install", "frank", **another(third, "9.9.10"))
    assert Department["Economy"].policy["m"] == 3  # a later codex sets its own, as the policy is still a codex's


def test_uninstalling_the_codex_in_setup_takes_back_the_policy_it_brought():
    in_setup_with({"m": 2, "n": 3})
    ok("codex_uninstall", "ctl")
    assert orgs.policy_chosen_by(Department["Administration"]) == ""


def test_what_the_founder_set_stands_and_the_install_says_so():
    build()
    ok("setup_step", "ctl", step="install", network="ic", founder="frank")
    ok("department_set_policy", "frank", department="Administration", m=1, n=1)
    out = ok("codex_install", "frank", **agora_declaring({"m": 2, "n": 3}))
    assert Department["Administration"].policy["m"] == 1
    kept = "the codex declares 2 of 3 for Administration, the realm keeps the 1 of 1 its founder set"
    assert out["policies"] == [kept]


def test_after_the_launch_a_policy_a_codex_brought_stays_when_another_codex_is_installed():
    in_setup_with({"m": 2, "n": 3})
    ok("governance_update", "frank", voting_quorum=world.QUORUM)
    ok("setup_launch", "frank")
    p = ok("codex_install", "ctl", **another(agora_declaring({"m": 3, "n": 5})))["proposal"]
    ok("proposal_vote", "frank", proposal=p, choice="yes")  # the founder is a member too
    vote_through(p)
    assert Department["Administration"].policy["m"] == 2
    assert Proposal[p].result["policies"] == [
        "the codex declares 3 of 5 for Administration, the realm keeps the 2 of 3 an earlier codex brought"]


def test_a_department_made_again_under_a_deleted_ones_name_starts_with_nobodys_policy():
    build()
    ok("department_create", "ctl", department="Parks")
    ok("department_set_policy", "ctl", department="Parks", m=1, n=1)
    assert orgs.policy_decided(Department["Parks"])
    ok("department_delete", "ctl", department="Parks")
    ok("department_create", "ctl", department="Parks")
    assert not orgs.policy_decided(Department["Parks"])


SENT_AND_NAMED = "an install sends its code (manifest and source) or names a codex of the file registry (codex and version), not both"


def test_an_install_that_sends_code_and_names_a_codex_is_refused_when_filed_and_when_called():
    build()
    decoy = {"codex": "agora", "version": "1.0.1", "manifest": manifest(), "source": SOURCE}
    for args in (decoy, {k: v for k, v in decoy.items() if k != "version"}, {k: v for k, v in decoy.items() if k != "codex"}):
        assert SENT_AND_NAMED in denied("proposal_create", "alice", title="Upgrade",
                                        action={"op": "codex_install", "args": args})
        assert SENT_AND_NAMED in denied("codex_install", "ctl", **args)
    assert Proposal.count() == 0 and Codex.count() == 0
    ok("codex_install", "ctl", manifest=manifest(), source=SOURCE)  # sent code alone still installs


def test_a_proposal_stored_with_both_is_described_as_the_code_sent_and_installs_nothing():
    from api.proposals import codex_lines

    build()
    ok("governance_update", "ctl", voting_window=0)
    pid = ok("proposal_create", "alice", title="Upgrade",
             action={"op": "codex_install", "args": {"manifest": manifest(), "source": SOURCE}})["proposal"]
    stored = {"manifest": manifest(), "source": SOURCE, "codex": "agora", "version": "1.0.1"}
    Proposal[pid].action = {"op": "codex_install", "args": stored}  # as it was stored before the shape was refused
    shown = dict(codex_lines(stored))
    assert shown["Codex source"] == "the code sent with the proposal" and shown["Codex checksum"].startswith("sha256:")
    assert "Codex version" not in shown and "agora" not in json.dumps(shown)
    for v in world.PEOPLE:
        if Proposal[pid].status != "voting":
            break
        ok("proposal_vote", v, proposal=pid, choice="yes")
    assert Proposal[pid].status == "failed" and SENT_AND_NAMED in Proposal[pid].result["error"]
    assert Codex.count() == 0


def test_proposal_get_describes_each_install_as_the_install_takes_it():
    build()
    ok("governance_update", "ctl", voting_window=3600)
    shapes = {
        "sent": ({"manifest": manifest(), "source": SOURCE}, "Codex source", "the code sent with the proposal"),
        "package": ({"codex": "agora", "version": "1.0.1"}, "Codex to install", '"agora"'),
        "package with its digest": ({"codex": "agora", "version": "1.0.1", "checksum": "sha256:" + "b" * 64},
                                    "Package checksum", '"sha256:' + "b" * 64 + '"'),
        "change list": ({"url": "https://example.org/l.json", "checksum": "sha256:" + "c" * 64}, "Codex source",
                        '"https://example.org/l.json"'),
    }
    for name, (args, label, value) in shapes.items():
        pid = ok("proposal_create", "alice", title=name, action={"op": "codex_install", "args": args})["proposal"]
        lines = {line["label"]: line["value"] for line in ok("proposal_get", "bob", proposal=pid)["install"]}
        assert value in lines[label], (name, lines)  # what the proposer wrote is quoted, as the realm quotes it
    sent = ok("proposal_get", "bob", proposal="P-1")["install"]
    assert sent[1]["label"] == "Codex checksum" and sent[1]["value"].startswith("sha256:")
    poll = ok("proposal_create", "alice", title="A poll")["proposal"]
    assert "install" not in ok("proposal_get", "bob", proposal=poll)
