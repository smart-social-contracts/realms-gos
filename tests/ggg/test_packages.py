"""An extension and a single-file codex installed by the url and checksum of a package's list (core.packages,
api.installs), as a layered codex is by its change list (test_installs.py): the bytes, the seal, who decides."""

import hashlib
import json

import pytest

import fake_chain
import world
from api.proposals import root
from core import packages
from core.db import Fail
from ggg import Codex, Event, Extension, InstallJob, Proposal, Realm
from kit import denied, fire_timers, later, ok, rows
from test_codex import SOURCE, manifest
from test_extensions import MANIFEST, VOTING
from test_installs import FOUR, HOUR, change_list, fire_due, own_layer, run_job

SITE = "https://raw.example.test/org/repo/0123abcd/voting/"
SEALED = "https://registry-id.icp0.io/ext/voting/2.1.0/"
LIST = "realms-package.json"
SCRIPT = bytes(range(256)) * 600


def sha(data):
    return hashlib.sha256(data).hexdigest()


def package(files, at=SITE, **changes):
    """Serve ``files`` (``{path: bytes}``) with their list under ``at``; returns the arguments that name the package."""
    entries = [{"path": path, "sha256": sha(body), "size": len(body)} for path, body in files.items()]
    listed = json.dumps({"kind": "realms-gos/package", "format": 1, "files": entries, **changes}).encode()
    for path, body in {**files, LIST: listed}.items():
        fake_chain.serve(at + path, body)
    return {"url": at + LIST, "checksum": "sha256:" + sha(listed)}


def voting(at=SITE, more=None, source=VOTING, **changes):
    return package({"manifest.json": json.dumps({**MANIFEST, **changes}).encode(),
                    "backend/entry.py": source.encode(), **(more or {})}, at)


def codex_package(at=SITE, version="1.0.0"):
    return package({"manifest.json": json.dumps(manifest(version)).encode(), "backend/hooks.py": SOURCE.encode()}, at)


def job(job_id="J-1"):
    return ok("install_job", "alice", job=job_id)["job"]


def failing(op, reason, who="ctl", **args):
    out = ok(op, who, **args)
    run_job()
    done = job(out["job"])
    assert done["status"] == "failed" and reason in done["error"], done
    assert done["installed"] == ""


@pytest.fixture
def realm():
    """In setup, so the root department decides directly; it asks nobody to vouch for code, until ``registry``."""
    depts = world.build()
    ok("governance_update", "ctl", voting_window=0)
    Realm["1"].require_marketplace_approval = False
    return depts


@pytest.fixture
def registry(realm):
    """The realm requires the seal of ``market``, asked of the file registry: ``(files by place, approvals)``."""
    held, approvals = {}, {}

    def size(arg):
        asked = json.loads(arg)
        found = held.get((asked["namespace"], asked["path"]))
        return {"sha256": found} if found else {"error": "not found"}

    fake_chain.peer("registry", get_file_size=size,
                    get_namespace_approval_icc=lambda ns: approvals.get(ns, {"approved": False, "status": "unapproved"}))
    r = Realm["1"]
    r.file_registry_canister_id, r.marketplace_canister_id = "registry", "market"
    r.require_marketplace_approval = True
    return held, approvals


def seal(registry, args, namespace="ext/voting/2.1.0", approver="market"):
    held, approvals = registry
    held[(namespace, LIST)] = args["checksum"][7:]
    approvals[namespace] = {"approved": True, "approver": approver}


# ---- the same two arguments install an extension, a single-file codex and a layered one


def test_an_extension_installs_from_an_address_and_a_checksum(realm):
    args = voting()
    assert ok("extension_install", "ctl", **args) == {"ok": True, "job": "J-1"}
    assert Extension["voting"] is None
    run_job()
    ext = Extension["voting"]
    assert (ext.version, ext.source, ext.operations) == ("2.1.0", VOTING, MANIFEST["operations"])
    done = job()
    assert (done["status"], done["installed"], done["url"], done["checksum"]) == (
        "done", "voting@2.1.0", args["url"], args["checksum"])
    listed = next(e for e in ok("extension_list", "alice")["extensions"] if e["id"] == "voting")
    assert listed["package"] == args and listed["available"]
    assert ok("codex_status", "alice")["job"] is None  # an extension's job is not the codex's


def test_a_single_file_codex_installs_from_an_address_and_a_checksum(realm):
    assert ok("codex_install", "ctl", **codex_package())["job"] == "J-1"
    run_job()
    seen = ok("codex_status", "alice")
    assert seen["codex"]["id"] == "test@1.0.0" and seen["codex"]["status"] == "active" and seen["healthy"]
    assert seen["job"]["status"] == "done" and job()["installed"] == "test@1.0.0"
    assert ok("codex_install", "ctl", **codex_package(version="2.0.0"))["job"] == "J-2"
    run_job()
    assert ok("codex_status", "alice")["codex"]["previous"] == "test@1.0.0"
    assert ok("codex_revert", "ctl")["codex"] == "test@1.0.0"


def test_a_layered_codex_still_installs_from_an_address_and_a_checksum_and_after_a_package(realm):
    ok("codex_install", "ctl", **codex_package())
    run_job()
    ok("codex_install", "ctl", **change_list(own_layer(), replaces="test@1.0.0"))
    run_job()
    assert ok("codex_status", "alice")["codex"]["id"].startswith("sha256:")
    assert job("J-2")["installed"] == ok("codex_status", "alice")["codex"]["id"]


def test_the_frontend_files_go_to_the_realms_frontend_which_checks_their_checksum(realm):
    stored = []
    fake_chain.peer("frontend", store=lambda candid: stored.append(candid) or "()")
    Realm["1"].frontend_canister_id = "frontend"
    ok("extension_install", "ctl", **voting(more={"frontend/dist/index.js": SCRIPT, "screenshots/1.png": b"no"}))
    run_job()
    [candid] = stored
    assert 'key = "/ext/voting/2.1.0/frontend/dist/index.js"' in candid
    assert 'content_type = "application/javascript"' in candid
    expected = "".join("\\" + sha(SCRIPT)[i:i + 2] for i in range(0, 64, 2))
    assert f'sha256 = opt blob "{expected}"' in candid
    assert Extension["voting"].version == "2.1.0"


def test_a_frontend_that_refuses_a_file_fails_the_install(realm):
    fake_chain.peer("frontend", store=fake_chain.traps("sha256 mismatch"))
    Realm["1"].frontend_canister_id = "frontend"
    failing("extension_install", "sha256 mismatch", **voting(more={"frontend/dist/index.js": SCRIPT}))
    assert Extension["voting"] is None


# ---- other bytes, and packages that are not what they are said to be


@pytest.mark.parametrize("op, make", [("extension_install", voting), ("codex_install", codex_package)])
def test_other_bytes_than_the_checksums_are_refused(realm, op, make):
    args = make()
    failing(op, "the text is sha256:", url=args["url"], checksum="sha256:" + "0" * 64)
    code = "backend/entry.py" if op == "extension_install" else "backend/hooks.py"
    _, body = fake_chain.state["web"][SITE + code]
    fake_chain.serve(SITE + code, body[:-1] + b"#")  # the size is right, the bytes are not
    failing(op, f"{SITE}{code}: the text is sha256:", **args)
    fake_chain.serve(SITE + code, body + b"#")
    failing(op, f"the package list says {len(body)}", **args)
    assert Extension["voting"] is None and Codex.count() == 0


def test_a_package_of_another_kind_or_name_is_refused(realm):
    failing("extension_install", "the package is a codex",
            **package({"manifest.json": json.dumps({**manifest(), "kind": "codex"}).encode()}))
    failing("codex_install", "the manifest's id is text", **voting())
    failing("extension_install", "is not a package's list", **change_list(own_layer()))
    failing("codex_install", "is not a package's list", **change_list(own_layer()), codex="agora")
    failing("extension_install", "the package is voting 2.1.0, not vault 2.1.0", **voting(), extension="vault")
    failing("codex_install", "the package is test 1.0.0, not test 9.0.0", **codex_package(), version="9.0.0")
    failing("extension_install", "names no id and version", **voting(name="../vault"))
    assert Extension.count() == 0 and Codex.count() == 0


@pytest.mark.parametrize("args, reason", [
    ({"url": "http://a.test/x"}, "over https"), ({"url": 5}, "over https"), ({"checksum": "sha256:zz"}, "64 hex digits"),
    ({"checksum": None}, "64 hex digits"), ({"extension": 5}, "extension is text")])
def test_an_extension_install_that_cannot_run_is_refused_before_a_vote(realm, args, reason):
    world.policy(root(), 2, 3)
    assert reason in denied("extension_install", "ctl", **{**voting(), **args})
    assert Proposal.count() == 0 and InstallJob.count() == 0


@pytest.mark.parametrize("files, reason", [
    ([{"path": "../x"}], "not the path"), ([{"path": "/x"}], "not the path"), ([{"path": "a b"}], "not the path"),
    ([{"path": "x"}, {"path": "x"}], "twice"), ([{"path": "x", "sha256": "zz"}], "64 hex"),
    ([{"path": "x", "size": -1}], "its bytes"), ([{"path": "x"}], "no manifest.json"), ("x", "a list of files"),
    ([{"path": f"f{i}"} for i in range(301)], "at most 300 files")])
def test_a_list_the_realm_does_not_read(files, reason):
    if isinstance(files, list):
        files = [{"sha256": "0" * 64, "size": 1, **f} for f in files]
    with pytest.raises(Fail, match=reason):
        packages.parse(json.dumps({"kind": "realms-gos/package", "format": 1, "files": files}), SITE + LIST)


def test_a_file_that_fails_once_is_asked_for_again(realm, monkeypatch):
    args, real, failed = voting(), fake_chain.http_get, []

    def flaky(url, most):
        if url.endswith("entry.py") and not failed:
            failed.append(url)
            raise Exception("no consensus")
        return (yield from real(url, most))

    monkeypatch.setattr(fake_chain, "http_get", flaky)
    ok("extension_install", "ctl", **args)
    run_job()
    assert failed and Extension["voting"].version == "2.1.0"


# ---- the marketplace: the same route, and a seal


@pytest.mark.parametrize("op, make, namespace", [
    ("extension_install", voting, "ext/voting/2.1.0"), ("codex_install", codex_package, "ext/voting/2.1.0")])
def test_a_realm_that_requires_the_seal_installs_only_what_the_marketplace_vouches_for(registry, op, make, namespace):
    args = make(SEALED)
    unsealed = ok("package_seal", "alice", **args)
    assert not unsealed["sealed"] and unsealed["required"] and "nobody vouches" in unsealed["reason"]
    failing(op, "nobody vouches for", **args)
    seal(registry, args, namespace, approver="someone-else")
    assert "does not trust" in ok("package_seal", "alice", **args)["reason"]
    failing(op, "whom this realm does not trust", **args)
    seal(registry, args, namespace)
    assert ok("package_seal", "alice", **args) == {"ok": True, "sealed": True, "by": "market", "reason": "", "required": True}
    out = ok(op, "ctl", **args)
    run_job()
    assert job(out["job"])["status"] == "done" and job(out["job"])["approved_by"] == "market"


def test_the_seal_is_on_the_bytes_not_on_the_address(registry):
    seal(registry, voting(SEALED))
    forged = voting(SEALED, source=VOTING + "\n# other")
    assert "is sha256:" in ok("package_seal", "alice", **forged)["reason"]
    failing("extension_install", "is sha256:", **forged)
    elsewhere = voting("https://evil.example/ext/voting/2.1.0/", source=VOTING + "\n# other")
    failing("extension_install", "is sha256:", **elsewhere)
    assert Extension["voting"] is None


def test_a_realm_can_pin_a_package_nobody_else_vouches_for(registry):
    args = voting()
    ok("realm_configure_trust_policy", "ctl", trusted_approvers=[args["checksum"]])
    ok("extension_install", "ctl", **args)
    run_job()
    assert job()["approved_by"] == args["checksum"]


def test_a_realm_that_requires_no_seal_still_shows_its_voters_whether_there_is_one(registry):
    Realm["1"].require_marketplace_approval = False
    args = voting(SEALED)
    assert ok("package_seal", "alice", **args)["sealed"] is False
    seal(registry, args)
    sealed = ok("package_seal", "alice", **args)
    assert sealed["sealed"] and not sealed["required"]
    assert not [e for e in rows(Event) if e.op == "package_seal"]


def test_a_layered_codexs_change_list_can_carry_the_seal(registry):
    args = change_list(own_layer(), url="https://registry-id.icp0.io/changes/arcadia/first/list.json")
    held, approvals = registry
    held[("changes/arcadia/first", "list.json")] = args["checksum"][7:]
    approvals["changes/arcadia/first"] = {"approved": True, "approver": "market"}
    assert ok("package_seal", "alice", **args)["sealed"]


# ---- who decides


def test_once_the_realm_votes_an_install_is_a_proposal_and_runs_when_it_passes(realm):
    world.policy(root(), 2, 3)
    args = {**voting(), "extension": "voting", "version": "2.1.0"}
    out = ok("extension_install", "ctl", **args)
    assert out["requires_vote"] and InstallJob.count() == 0
    p = Proposal[out["proposal"]]
    assert p.department.is_root and p.action == {"op": "extension_install", "args": args}
    for voter in FOUR:
        ok("proposal_vote", voter, proposal=p.id, choice="yes")
    assert Proposal[p.id].status == "executed" and Proposal[p.id].result["job"] == "J-1"
    run_job()
    assert Extension["voting"].version == "2.1.0" and job()["proposal"] == p.id


def test_a_department_that_handles_installs_decides_when_it_is_named(realm):
    world.policy(root(), 2, 3)
    infra = realm["Infrastructure"]
    assert "does not handle extension.install" in denied(
        "extension_install", "ctl", **voting(), department=infra.id)
    world.grant(infra, "extension.install")
    ok("extension_install", "ctl", **voting(), department=infra.id)  # one approval of one: it decides at once
    run_job()
    assert Extension["voting"].version == "2.1.0"
    world.policy(infra, 1, 2, quorum=1)
    out = ok("extension_install", "ctl", **voting(), department=infra.id)
    assert out["requires_vote"] and Proposal[out["proposal"]].department.id == infra.id
    denied("extension_install", "alice", **voting(), department=infra.id)  # she holds no extension.install


def test_a_codex_package_with_a_time_waits_for_it(realm):
    args = codex_package()
    p = ok("proposal_create", "alice", title="Codex", action={"op": "codex_install", "args": args},
           effective_at=fake_chain.now() + HOUR)["proposal"]
    for voter in FOUR:
        ok("proposal_vote", voter, proposal=p, choice="yes")
    run_job()
    assert job()["step"] == "wait" and Codex.count() == 0
    later(HOUR)
    fire_timers()
    assert Proposal[p].status == "executed" and Proposal[p].result["codex"] == "test@1.0.0"
    assert ok("codex_status", "alice")["codex"]["id"] == "test@1.0.0" and job()["status"] == "done"


# ---- several at once, an upgrade, a quarter


def test_extension_installs_run_beside_each_other_and_beside_a_codexs(realm):
    ok("codex_install", "ctl", **codex_package("https://a.test/"))
    ok("extension_install", "ctl", **voting())
    ok("extension_install", "ctl", **voting("https://b.test/", name="ballot"))
    assert "an install is running" in denied("codex_install", "ctl", **codex_package("https://a.test/"))
    run_job(60)
    assert [job(f"J-{i}")["installed"] for i in (1, 2, 3)] == ["test@1.0.0", "voting@2.1.0", "ballot@2.1.0"]


def test_an_upgrade_pauses_a_codexs_job_and_an_extensions_goes_on(realm):
    from api import installs

    ok("extension_install", "ctl", **voting())
    ok("codex_install", "ctl", **codex_package("https://a.test/"))
    fire_due()
    fake_chain.state["timers"] = []  # an upgrade drops them
    installs.pause_after_upgrade()
    run_job()
    assert Extension["voting"].version == "2.1.0" and job("J-2")["status"] == "paused"
    ok("codex_install_resume", "ctl", job="J-2")
    run_job()
    assert job("J-2")["installed"] == "test@1.0.0"
