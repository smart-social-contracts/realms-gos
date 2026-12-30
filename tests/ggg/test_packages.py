"""An extension and a single-file codex installed by the url and checksum of a package's list (core.packages,
api.installs), as a layered codex is by its change list (test_installs.py): the bytes, the seal, who decides."""

import base64
import hashlib
import json

import pytest

import asset_canister
import fake_chain
import world
from api import extensions
from api.proposals import root
from core import packages
from core.frontend import EXT_POLICY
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
    """The voting extension served as a package under ``at``: the arguments that install it, its name and version
    beside the address, as its voters read them."""
    served = {**MANIFEST, **changes}
    return {**package({"manifest.json": json.dumps(served).encode(), "backend/entry.py": source.encode(), **(more or {})},
                      at),
            "extension": served.get("id") or served.get("name"), "version": served["version"]}


def codex_package(at=SITE, version="1.0.0"):
    return {**package({"manifest.json": json.dumps(manifest(version, kind="codex")).encode(),
                       "backend/hooks.py": SOURCE.encode()}, at), "codex": "test", "version": version}


def where(args):
    """What the row of an extension installed from an address keeps of its arguments: the address and the checksum."""
    return {key: args[key] for key in ("url", "checksum")}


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

    def of(arg):
        asked = json.loads(arg)
        return held.get((asked["namespace"], asked["path"]))

    def files(arg):
        namespace = json.loads(arg)["namespace"]
        return [{"path": path, "sha256": sha(body)} for (at, path), body in held.items() if at == namespace]

    fake_chain.peer("registry", list_files=files,
                    get_file_size=lambda arg: {"sha256": sha(of(arg)), "sha256_source": "registry"} if of(arg)
                    else {"error": "not found"},
                    get_file=lambda arg: {"content_b64": base64.b64encode(of(arg)).decode()} if of(arg) else {"error": "not found"},
                    get_namespace_approval_icc=lambda ns: approvals.get(ns, {"approved": False, "status": "unapproved"}))
    r = Realm["1"]
    r.file_registry_canister_id, r.marketplace_canister_id = "registry", "market"
    r.require_marketplace_approval = True
    return held, approvals


def seal(registry, args, namespace="ext/voting/2.1.0", approver="market"):
    """The file registry holds the package of ``args`` in ``namespace``, as it is served, and ``approver`` approved it,
    for the package digest of the files it holds there."""
    held, approvals = registry
    at = args["url"].rpartition("/")[0] + "/"
    held.update({(namespace, url.removeprefix(at)): body for url, (_, body) in fake_chain.state["web"].items()
                 if url.startswith(at)})
    approvals[namespace] = {"approved": True, "approver": approver, "digest": approved_digest(held, namespace)}


def approved_digest(held, namespace):
    """The package digest a file registry names in its approval of ``namespace``: of the bytes it holds there itself, of
    the files an install takes."""
    files = {path: body for (at, path), body in held.items() if at == namespace}
    taken = json.loads(files["manifest.json"])
    return extensions.package_digest({path: sha(body) for path, body in files.items() if packages.taken(path, taken)})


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
    assert listed["package"] == where(args) and listed["available"]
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
    peer = asset_canister.frontend()
    Realm["1"].frontend_canister_id = "frontend"
    ok("extension_install", "ctl", **voting(more={"frontend/dist/index.js": SCRIPT, "screenshots/1.png": b"no"}))
    run_job()
    [stored] = asset_canister.stored(peer)
    assert stored["key"] == "/ext/voting/2.1.0/frontend/dist/index.js"
    assert stored["content_type"] == "application/javascript"
    assert f'"Content-Security-Policy"; "{EXT_POLICY}"' in stored["headers"]  # a page of its own
    expected = "".join("\\" + sha(SCRIPT)[i:i + 2] for i in range(0, 64, 2))
    assert f'sha256 = opt blob "{expected}"' in "".join(peer.sent("commit_batch"))
    assert Extension["voting"].version == "2.1.0"


def test_a_frontend_that_refuses_a_file_fails_the_install(realm):
    refused = fake_chain.traps("sha256 mismatch")
    asset_canister.frontend(commit_batch=lambda batch: refused if "SetAssetContent" in batch else "()")
    Realm["1"].frontend_canister_id = "frontend"
    failing("extension_install", "sha256 mismatch", **voting(more={"frontend/dist/index.js": SCRIPT}))
    assert Extension["voting"] is None


# ---- other bytes, and packages that are not what they are said to be


@pytest.mark.parametrize("op, make", [("extension_install", voting), ("codex_install", codex_package)])
def test_other_bytes_than_the_checksums_are_refused(realm, op, make):
    args = make()
    failing(op, "the text is sha256:", **{**args, "checksum": "sha256:" + "0" * 64})
    code = "backend/entry.py" if op == "extension_install" else "backend/hooks.py"
    _, body = fake_chain.state["web"][SITE + code]
    fake_chain.serve(SITE + code, body[:-1] + b"#")  # the size is right, the bytes are not
    failing(op, f"{SITE}{code}: the text is sha256:", **args)
    fake_chain.serve(SITE + code, body + b"#")
    failing(op, f"the package list says {len(body)}", **args)
    assert Extension["voting"] is None and Codex.count() == 0


def test_a_package_of_another_kind_or_name_is_refused(realm):
    failing("extension_install", "the package is a codex",
            **package({"manifest.json": json.dumps({**manifest(), "kind": "codex"}).encode()}), extension="test",
            version="1.0.0")
    failing("codex_install", "the manifest's id is text", **{**where(voting()), "codex": "voting", "version": "2.1.0"})
    failing("extension_install", "is not a package's list", **change_list(own_layer()), extension="voting",
            version="2.1.0")
    failing("codex_install", "is not a package's list", **change_list(own_layer()), codex="agora")
    failing("extension_install", "the package is voting 2.1.0, not vault 2.1.0", **{**voting(), "extension": "vault"})
    failing("codex_install", "the package is test 1.0.0, not test 9.0.0", **{**codex_package(), "version": "9.0.0"})
    failing("extension_install", "names no id and version", **{**voting(name="../vault"), "extension": "vault"})
    assert Extension.count() == 0 and Codex.count() == 0


@pytest.mark.parametrize("changes", [{"id": ""}, {"id": "../agora"}, {"id": "."}, {"version": ""}, {"version": "1/0"}])
def test_a_codex_package_is_known_by_an_id_and_a_version_that_are_one_part_of_a_path(realm, changes):
    """A codex is known by its id, whatever its name: one that names none would install under another name than the one
    its voters were shown."""
    served = {**manifest("1.0.0", name="casals", kind="codex"), **changes}
    args = package({"manifest.json": json.dumps(served).encode(), "backend/hooks.py": SOURCE.encode()})
    failing("codex_install", "names no id and version", **args, codex="casals", version="1.0.0")
    assert Codex.count() == 0


@pytest.mark.parametrize("args, reason", [
    ({"url": "http://a.test/x"}, "an https address"), ({"url": 5}, "an https address"),
    ({"checksum": "sha256:zz"}, "64 hex digits"),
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


ENTRY_TEXT = '{"path": "manifest.json", "sha256": "%s", "size": 2}' % ("0" * 64)


def listed(top="", entry=ENTRY_TEXT, fmt="1"):
    """A list's text as it is written, so that the number lexemes are its own: ``top`` adds members to the top object."""
    return '{"kind": "realms-gos/package", "format": %s, "files": [%s]%s}' % (fmt, entry, top)


def deep(arrays):
    """``arrays`` arrays, each in the one before."""
    return "[" * arrays + "0" + "]" * arrays


@pytest.mark.parametrize("text, reason", [
    (listed(', "note": NaN'), "holds NaN"), (listed(', "note": Infinity'), "holds Infinity"),
    (listed(', "note": [-Infinity]'), "holds -Infinity"), (listed(', "note": {"x": 1e400}'), "1e400, which is not finite"),
    (listed(', "note": -1e400'), "-1e400, which is not finite"),
    (listed(fmt="1.0"), "the format written as a whole number"), (listed(fmt="1e0"), "the format written as a whole"),
    (listed(fmt="true"), "the format written as a whole number"),
    (listed(entry=ENTRY_TEXT.replace('"size": 2', '"size": 2.0')), "size is its bytes, a whole number"),
    (listed(entry=ENTRY_TEXT.replace('"size": 2', '"size": 2e0')), "size is its bytes, a whole number"),
    (listed(entry=ENTRY_TEXT.replace('"size": 2', '"size": true')), "size is its bytes, a whole number"),
    (listed(', "note": {"a": 1, "a": 1}'), "repeats the key 'a'"),
    (listed(', "note": ' + deep(100)), "more than 100 levels deep"),  # the top object and 100 arrays
    ("\ufeff" + listed(), "not JSON"),
])
def test_a_list_holds_only_what_reads_one_way(text, reason, json_of):
    """What the realm refuses of a package's list, as the pages that show an install refuse it
    (docs/architecture/trust-and-registry.md, "What the realm reads")."""
    with pytest.raises(Fail, match=reason):
        packages.parse(text, SITE + LIST)


@pytest.fixture(params=["cpython", "canister"])
def json_of(request, monkeypatch):
    """The realm reads JSON with CPython's json here and with core.fastjson in the canister (main.py installs it): what
    it refuses must be the same with either."""
    if request.param == "canister":
        from types import SimpleNamespace

        from core import change_list, fastjson

        monkeypatch.setattr(change_list, "json", SimpleNamespace(**{**vars(json), "loads": fastjson.loads}))
    return request.param


@pytest.mark.parametrize("text", [listed() + " trailing", listed() + '{"kind": "x"}', listed(', "note": "a\nb"'),
                                  listed(', "note": "tab\there"')])
def test_a_list_holds_nothing_after_its_value_and_no_control_character(text, json_of):
    """A text that a reader stopping at its first value, or one taking control characters in strings, reads otherwise
    than the pages do."""
    with pytest.raises(Fail, match="the package list is not JSON"):
        packages.parse(text, SITE + LIST)


def test_a_list_may_hold_what_the_format_does_not_know_and_finite_numbers(json_of):
    text = listed(', "note": {"ratio": 1.5, "big": 1e300, "n": -0.0, "deep": %s}' % deep(98))
    assert list(packages.parse(text, SITE + LIST)) == ["manifest.json"]
    assert list(packages.parse(listed(', "note": ' + deep(99)), SITE + LIST)) == ["manifest.json"]  # 100 levels


@pytest.mark.parametrize("extra, reason", [
    ('"note": NaN', "holds NaN"), ('"meta": {"limit": 1e400}', "not finite"), ('"x": ' + deep(100), "more than 100"),
    ('"x": {"a": 1, "a": 2}', "repeats the key"), ('"x": "a\nb"', "is not JSON"), ('"x": 1} {"y": 2', "is not JSON"),
])
@pytest.mark.parametrize("op, name", [("extension_install", "voting"), ("codex_install", "test")])
def test_a_manifest_holds_only_what_reads_one_way(realm, extra, reason, op, name, json_of):
    code = "backend/entry.py" if op == "extension_install" else "backend/hooks.py"
    kind = '"kind": "codex", "codex_api_version": 2, ' if op == "codex_install" else ""
    text = '{"id": "%s", "version": "2.1.0", %s%s}' % (name, kind, extra)
    args = package({"manifest.json": text.encode(), code: SOURCE.encode()})
    failing(op, reason, **args, **({"extension": name} if op == "extension_install" else {"codex": name}),
            version="2.1.0")


def test_a_manifest_with_finite_numbers_where_the_format_names_none_installs(realm):
    """Probe P7's second list: a float under a key the format does not know is no reason to refuse."""
    served = {**MANIFEST, "meta": {"size": 1.5}}
    args = package({"manifest.json": json.dumps(served).encode(), "backend/entry.py": VOTING.encode()}, meta={"size": 1.5})
    ok("extension_install", "ctl", **args, extension="voting", version="2.1.0")
    run_job()
    assert job()["status"] == "done"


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
    ("extension_install", voting, "ext/voting/2.1.0"), ("codex_install", codex_package, "ext/test/1.0.0")])
def test_a_realm_that_requires_the_seal_installs_only_what_the_marketplace_vouches_for(registry, op, make, namespace):
    args = make(f"https://registry-id.icp0.io/{namespace}/")
    unsealed = ok("package_seal", "alice", **args)
    assert not unsealed["sealed"] and unsealed["required"] and "nobody vouches" in unsealed["reason"]
    failing(op, "is not approved by the marketplace", **args)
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
    failing("extension_install", "ext/voting/2.1.0 is approved for sha256:", **forged)
    elsewhere = voting("https://evil.example/ext/voting/2.1.0/", source=VOTING + "\n# other")
    failing("extension_install", "ext/voting/2.1.0 is approved for sha256:", **elsewhere)
    assert Extension["voting"] is None


def test_a_realm_can_pin_a_package_nobody_else_vouches_for(registry):
    args = voting()
    ok("realm_configure_trust_policy", "ctl", trusted_approvers=[args["checksum"]])
    ok("extension_install", "ctl", **args)
    run_job()
    assert job()["approved_by"] == args["checksum"]


def test_a_pin_of_the_package_digest_vouches_for_the_same_files_under_any_list(registry):
    """The digest covers the files an install takes: a list that adds a file the install does not take names the same."""
    pinned = voting(more={"frontend/dist/a.js": b"a"})
    files = packages.parse(fake_chain.state["web"][pinned["url"]][1].decode(), pinned["url"])
    digest = extensions.listed_digest(files, MANIFEST)
    ok("realm_configure_trust_policy", "ctl", trusted_approvers=[digest])
    relisted = voting("https://raw.example.test/org/repo/ffff/voting/", more={"frontend/dist/a.js": b"a", "README.md": b"hi"})
    assert relisted["checksum"] != pinned["checksum"]
    ok("extension_install", "ctl", **relisted)
    run_job()
    assert job()["status"] == "done" and job()["approved_by"] == digest
    other = voting("https://raw.example.test/org/repo/eeee/voting/", more={"frontend/dist/a.js": b"b"})
    failing("extension_install", "nobody vouches for it", **other)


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
    held[("changes/arcadia/first", "list.json")] = fake_chain.state["web"][args["url"]][1]
    approvals["changes/arcadia/first"] = {"approved": True, "approver": "market"}
    assert ok("package_seal", "alice", **args)["sealed"]


def test_a_change_lists_seal_takes_only_the_hash_the_registry_computed(registry):
    """A file the registry names by path vouches for its bytes by the hash the registry took of them, not one an uploader
    stated."""
    args = change_list(own_layer(), url="https://registry-id.icp0.io/changes/arcadia/first/list.json")
    held, approvals = registry
    held[("changes/arcadia/first", "list.json")] = fake_chain.state["web"][args["url"]][1]
    approvals["changes/arcadia/first"] = {"approved": True, "approver": "market"}
    registry_peer = fake_chain.state["peers"]["registry"]
    registry_peer.replies["get_file_size"] = {"sha256": args["checksum"].removeprefix("sha256:"), "sha256_source": "uploader"}
    sealed = ok("package_seal", "alice", **args)
    assert not sealed["sealed"] and "did not hash changes/arcadia/first/list.json itself" in sealed["reason"]


def test_an_approval_vouches_only_for_the_package_digest_it_names(registry):
    """The marketplace approves the files it finds in a namespace, and the registry names their package digest, hashed
    from the bytes it holds. A list served beside them, or a hash its records state as an uploader gave it, lends that
    approval to no other bytes."""
    held, approvals = registry
    other = VOTING + "\n# nobody looked at this"
    args = voting("https://evil.example/ext/voting/2.1.0/", source=other)
    seal(registry, args)
    held[("ext/voting/2.1.0", "backend/entry.py")] = VOTING.encode()  # what the marketplace looked at
    approvals["ext/voting/2.1.0"]["digest"] = approved_digest(held, "ext/voting/2.1.0")
    stated = {"backend/entry.py": sha(other.encode())}  # what an uploader stated, unchecked
    registry_peer = fake_chain.state["peers"]["registry"]
    registry_peer.replies["list_files"] = lambda arg: [
        {"path": path, "sha256": stated.get(path) or sha(body), "sha256_source": "uploader" if path in stated else "registry"}
        for (at, path), body in held.items() if at == json.loads(arg)["namespace"]]
    reason = ok("package_seal", "alice", **args)["reason"]
    assert "ext/voting/2.1.0 is approved for sha256:" in reason
    failing("extension_install", "ext/voting/2.1.0 is approved for sha256:", **args)
    assert Extension["voting"] is None
    del approvals["ext/voting/2.1.0"]["digest"]  # an approval that names no digest names no files
    assert "approved without a package digest" in ok("package_seal", "alice", **args)["reason"]
    failing("extension_install", "approved without a package digest", **args)
    assert Extension["voting"] is None


@pytest.mark.parametrize("op, make", [("extension_install", voting), ("codex_install", codex_package)])
def test_a_seal_on_one_package_does_not_vouch_for_another(registry, op, make):
    args = make("https://registry-id.icp0.io/ext/harmless/1.0.0/")
    seal(registry, args, "ext/harmless/1.0.0")
    assert "ext/harmless/1.0.0 holds the package of" in ok("package_seal", "alice", **args)["reason"]
    failing(op, "nobody vouches for it", **args)


# ---- the frontend keeps an extension's files by its name and version


@pytest.fixture
def frontend(realm):
    """The files the realm's frontend holds, by key, each the Candid text of its bytes, as the batches of
    core.frontend.store_files put them there; a batch that names a key in ``refused`` is refused whole."""
    stored, refused, chunks = {}, set(), []

    def chunk(arg):
        chunks.append(arg.split("content = ", 1)[1].rsplit(" })", 1)[0])
        return f"(record {{ chunk_id = {len(chunks)} : nat }})"

    def commit(batch):
        operations = batch.split("variant { ")[1:]
        keys = [operation.split('key = "', 1)[1].split('"', 1)[0] for operation in operations]
        if refused & set(keys):
            raise Exception("out of cycles")
        for operation, key in zip(operations, keys):
            if operation.startswith("DeleteAsset"):
                stored.pop(key, None)
            elif operation.startswith("SetAssetContent"):
                stored[key] = chunks[int(operation.split("chunk_ids = vec { ", 1)[1].split(" ", 1)[0]) - 1]
        return "()"

    asset_canister.frontend(create_chunk=chunk, commit_batch=commit)
    Realm["1"].frontend_canister_id = "frontend"
    return stored, refused


def pages(letter):
    return {f"frontend/dist/{name}.js": f"{name}{letter}".encode() for name in "ab"}


def test_another_package_of_an_installed_name_and_version_touches_none_of_its_files(realm, frontend):
    stored, _ = frontend
    first = voting(more=pages("1"))
    ok("extension_install", "ctl", **first)
    run_job()
    before = dict(stored)
    assert len(before) == 2
    second = voting("https://other.example/x/", more=pages("2"))
    failing("extension_install", "voting 2.1.0 is installed from other files", **second)
    assert stored == before and Extension["voting"].package == where(first)
    ok("extension_install", "ctl", **first)  # the same package again is the same files
    run_job()
    assert job("J-3")["status"] == "done" and stored == before
    ok("extension_uninstall", "ctl", extension="voting")
    ok("extension_install", "ctl", **second)
    run_job()
    assert Extension["voting"].package == where(second) and stored != before


def test_two_packages_of_one_name_and_version_are_not_installed_at_once(realm, frontend):
    stored, _ = frontend
    ok("extension_install", "ctl", **voting(more=pages("1")))
    ok("extension_install", "ctl", **voting("https://other.example/x/", more=pages("2")))
    run_job(60)
    assert [job(j)["status"] for j in ("J-1", "J-2")] == ["done", "failed"]
    assert "J-1 is installing voting 2.1.0 from other files" in job("J-2")["error"]
    assert Extension["voting"].package["url"].startswith(SITE)


def test_the_registrys_package_does_not_overwrite_one_from_an_address(realm, frontend, monkeypatch):
    ok("extension_install", "ctl", **voting(more=pages("1")))
    run_job()
    before = dict(frontend[0])
    text = json.dumps({**MANIFEST, "backend": False})
    fake_chain.peer("registry", get_file=lambda arg: {"content_b64": base64.b64encode(text.encode()).decode()},
                    list_files=lambda arg: [{"path": "manifest.json", "sha256": sha(text.encode())}])
    Realm["1"].file_registry_canister_id = "registry"
    assert "is installed from other files" in denied("extension_install", "ctl", extension="voting", version="2.1.0")
    assert frontend[0] == before


def test_a_page_too_large_is_refused_before_any_is_stored(realm, frontend):
    big = {**pages("1"), "frontend/dist/z.js": b"x" * (extensions.FRONTEND_FILE_MAX + 1)}
    failing("extension_install", "frontend/dist/z.js is larger than", **voting(more=big))
    assert frontend[0] == {}


# ---- what a vote on an install is told


def test_an_install_from_an_address_names_the_extension_and_version_it_replaces(realm):
    """A package that names nothing beside its address could take the place of any installed extension, with its
    access, and its voters would not be told which."""
    ok("extension_install", "ctl", **voting())
    run_job()
    unnamed = where(voting(OTHER, version="9.0.0", operations=["proposal_vote", "realm_configure_trust_policy"]))
    for args in (unnamed, {**unnamed, "extension": "voting"}, {**unnamed, "version": "9.0.0"},
                 {**unnamed, "extension": "", "version": "9.0.0"}, {**unnamed, "extension": "voting", "version": 9}):
        assert "an install from an address names the" in denied("extension_install", "ctl", **args)
    action = {"op": "extension_install", "args": unnamed}
    assert "an install from an address names the" in denied("proposal_create", "alice", title="Voting", action=action)
    assert Extension["voting"].version == "2.1.0" and InstallJob.count() == 1


def test_a_codex_package_named_by_nothing_but_its_address_is_not_installed(realm):
    failing("codex_install", "is a codex package's list: codex_install names the codex and version",
            **where(codex_package()))
    assert Codex.count() == 0


@pytest.mark.parametrize("text", ['{"id": "voting", "version": "2.1.0", "id": "vault"}',
                                  '{"id": "voting", "version": "2.1.0", "sidebar": {"label": "A", "label": "B"}}',
                                  '{"id": "voting", "version": "2.1.0", "x": [[{"a": 1, "a": 2}]]}'])
@pytest.mark.parametrize("op, name", [("extension_install", "voting"), ("codex_install", "test")])
def test_a_manifest_that_gives_a_key_twice_is_refused_at_any_depth(realm, text, op, name):
    """A key given twice reads as its last value here and as its first in a tool that stops at the first: what voters
    were shown could differ from what is installed."""
    code = "backend/entry.py" if op == "extension_install" else "backend/hooks.py"
    args = package({"manifest.json": text.replace('"voting"', f'"{name}"', 1).encode(), code: SOURCE.encode()})
    failing(op, "repeats the key", **args, **({"extension": name} if op == "extension_install" else {"codex": name}),
            version="2.1.0")


# ---- one install at a time changes an extension's row


OTHER = "https://raw.example.test/org/repo/ffff/other/"
THIRD = "https://raw.example.test/org/repo/eeee/third/"


def slow(at=SITE):
    """The voting extension with six frontend files: its job takes a message for each."""
    return voting(at, more={f"frontend/dist/f{i}.js": b"x" * 10 for i in range(6)})


def test_an_install_that_ends_after_a_newer_one_does_not_bring_its_older_version_back(realm):
    asset_canister.frontend()
    Realm["1"].frontend_canister_id = "frontend"
    older = ok("extension_install", "ctl", **slow())["job"]
    for _ in range(3):
        fire_due()
    newer = ok("extension_install", "ctl", **voting(OTHER, version="3.0.0"))["job"]
    for _ in range(6):
        fire_due()
    assert job(newer)["status"] == "done" and Extension["voting"].version == "3.0.0"
    run_job()
    assert job(older)["status"] == "failed" and "stale: voting was not installed" in job(older)["error"]
    assert "is 3.0.0" in job(older)["error"] and Extension["voting"].version == "3.0.0"


def test_uninstalling_an_extension_ends_the_install_of_it_that_is_running(realm):
    asset_canister.frontend()
    Realm["1"].frontend_canister_id = "frontend"
    ok("extension_install", "ctl", **voting(THIRD, version="0.1.0"))
    run_job()
    running = ok("extension_install", "ctl", **{**slow(), "extension": "voting", "version": "2.1.0"})["job"]
    fire_due()
    ok("extension_uninstall", "ctl", extension="voting")
    assert job(running)["status"] == "failed" and "voting was uninstalled while this install ran" in job(running)["error"]
    run_job()
    assert Extension["voting"] is None


def test_an_install_whose_list_is_not_read_yet_does_not_stop_another_uninstall(realm):
    """A job that has stored a list it will refuse, and not checked it yet, is known by the name its call gave."""
    ok("extension_install", "ctl", **voting(THIRD, version="0.1.0"))
    run_job()
    listed = json.dumps({"kind": "realms-gos/package", "format": 1, "files": "not a list"}).encode()
    fake_chain.serve(OTHER + "realms-package.json", listed)
    running = ok("extension_install", "ctl", url=OTHER + "realms-package.json", checksum="sha256:" + sha(listed),
                 extension="board", version="1.0.0")["job"]
    fire_due()
    assert job(running)["status"] == "running" and job(running)["step"] == "check_change_list"
    ok("extension_uninstall", "ctl", extension="voting")
    assert Extension["voting"] is None and job(running)["status"] == "running"
    run_job()
    assert job(running)["status"] == "failed" and "files is a list of files" in job(running)["error"]


def test_an_approval_withdrawn_while_the_files_are_published_installs_nothing(registry):
    asset_canister.frontend()
    Realm["1"].frontend_canister_id = "frontend"
    args = slow("https://registry-id.icp0.io/ext/voting/2.1.0/")
    seal(registry, args)
    running = ok("extension_install", "ctl", **args)["job"]
    while job(running)["step"] != "publish_package":
        fire_due()
    fire_due()
    _, approvals = registry
    approvals["ext/voting/2.1.0"] = {"approved": False, "status": "revoked"}
    run_job()
    assert job(running)["status"] == "failed" and "is not approved by the marketplace (revoked)" in job(running)["error"]
    assert Extension["voting"] is None


# ---- one name and version is one set of files on the realm's frontend


def test_an_install_that_failed_half_way_keeps_its_folder_for_the_same_files(realm, frontend):
    """Probe P4: the files an install stored before it failed stay on the realm's frontend, under its name and version."""
    stored, refused = frontend
    refused.add("/ext/voting/2.1.0/frontend/dist/b.js")
    first = voting(more=pages("1"))
    failing("extension_install", "the realm's frontend did not store /ext/voting/2.1.0/frontend/dist/b.js", **first)
    assert list(stored) == ["/ext/voting/2.1.0/frontend/dist/a.js"]
    failing("extension_install", "holds the files of another package of voting 2.1.0", **voting(OTHER, more=pages("2")))
    assert "they stay after an install of it that failed: uninstall voting" in job("J-2")["error"]
    refused.clear()
    ok("extension_install", "ctl", **first)  # the same files again
    run_job()
    assert job("J-3")["status"] == "done" and Extension["voting"].version == "2.1.0"


def test_the_same_files_install_again_at_the_same_version(realm, frontend):
    args = voting(more=pages("1"))
    for _ in range(2):
        ok("extension_install", "ctl", **args)
        run_job()
    assert [job(j)["status"] for j in ("J-1", "J-2")] == ["done", "done"]


def test_after_an_uninstall_that_deleted_its_files_the_same_version_installs_from_other_files(realm, frontend):
    stored, _ = frontend
    ok("extension_install", "ctl", **voting(more=pages("1")))
    run_job()
    assert sorted(stored) == ["/ext/voting/2.1.0/frontend/dist/a.js", "/ext/voting/2.1.0/frontend/dist/b.js"]
    assert ok("extension_uninstall", "ctl", extension="voting")["left"] == []
    assert stored == {}
    ok("extension_install", "ctl", **voting(OTHER, more=pages("2")))
    run_job()
    assert job("J-2")["status"] == "done" and Extension["voting"].package["url"].startswith(OTHER)


def test_an_uninstall_that_could_not_delete_the_files_says_so_and_can_be_tried_again(realm):
    failing_deletes = {"on": False}

    def commit(arg):
        only_deletes = "DeleteAsset" in arg and "CreateAsset" not in arg and "SetAssetContent" not in arg
        return fake_chain.traps("out of cycles") if failing_deletes["on"] and only_deletes and "a.js" in arg else "()"

    peer = asset_canister.frontend(commit_batch=commit)
    Realm["1"].frontend_canister_id = "frontend"
    ok("extension_install", "ctl", **voting(more=pages("1")))
    run_job()
    assert job()["status"] == "done"
    failing_deletes["on"] = True  # the frontend now refuses to delete a.js
    assert ok("extension_uninstall", "ctl", extension="voting")["left"] == ["2.1.0"]
    assert Extension["voting"] is None
    failing("extension_install", "an uninstall of voting could not delete them", **voting(OTHER, more=pages("2")))
    assert "out of cycles" in job("J-2")["error"] and "uninstall voting again" in job("J-2")["error"]
    failing_deletes["on"] = False
    assert ok("extension_uninstall", "ctl", extension="voting")["left"] == []  # no row: the files it left
    ok("extension_install", "ctl", **voting(OTHER, more=pages("2")))
    run_job()
    assert job("J-3")["status"] == "done"
    assert denied("extension_uninstall", "ctl", extension="vault")  # neither installed nor left any files


def test_a_by_name_install_keeps_to_the_files_of_its_name_and_version_too(realm):
    """The file registry's route writes to the same folder: files another package left there refuse it as well."""
    refusing = {"on": True}
    asset_canister.frontend(commit_batch=lambda arg: fake_chain.traps("out of cycles")
                            if refusing["on"] and "SetAssetContent" in arg and "b.js" in arg else "()")
    Realm["1"].frontend_canister_id = "frontend"
    failing("extension_install", "did not store", **voting(more=pages("1")))  # a.js stays, of no installed extension
    text = json.dumps({**MANIFEST, "backend": False})
    chunk = {"content_b64": base64.b64encode(b"other").decode(), "length": 5, "eof": True}
    fake_chain.peer("registry", get_file=lambda arg: {"content_b64": base64.b64encode(text.encode()).decode()},
                    get_file_chunk=lambda arg: chunk,
                    list_files=lambda arg: [{"path": "manifest.json"}, {"path": "frontend/dist/a.js"}])
    Realm["1"].file_registry_canister_id = "registry"
    assert "holds the files of another package of voting 2.1.0" in denied("extension_install", "ctl", extension="voting",
                                                                           version="2.1.0")
    refusing["on"] = False
    assert ok("extension_uninstall", "ctl", extension="voting")["left"] == []
    assert ok("extension_install", "ctl", extension="voting", version="2.1.0")["extension"] == "voting"


def blob(data):
    """The Candid text of ``data`` as the realm's frontend is given it."""
    return 'blob "' + "".join("\\%02x" % byte for byte in data) + '"'


def registry_holds(files):
    """The file registry holds voting 2.1.0, to install by name: its manifest and ``files``, its frontend."""
    held = {"manifest.json": json.dumps({**MANIFEST, "backend": False}).encode(), **files}

    def chunk(arg):
        asked = json.loads(arg)
        data = held[asked["path"]][asked["offset"]:asked["offset"] + 128 * 1024]
        return {"content_b64": base64.b64encode(data).decode(), "length": len(data),
                "eof": asked["offset"] + len(data) >= len(held[asked["path"]])}

    fake_chain.peer("registry", get_file=lambda arg: {"content_b64": base64.b64encode(held[json.loads(arg)["path"]]).decode()},
                    get_file_chunk=chunk, list_files=lambda arg: [{"path": path} for path in held])
    Realm["1"].file_registry_canister_id = "registry"


BY_NAME = {"extension": "voting", "version": "2.1.0"}
A, B = "/ext/voting/2.1.0/frontend/dist/a.js", "/ext/voting/2.1.0/frontend/dist/b.js"


def test_an_extension_installed_by_name_is_replaced_at_its_version_by_other_files(realm, frontend):
    """What a release's list does that names another digest for an installed version (realms extension
    reinstall-by-list): the row keeps who sees it and its place in the menu, the frontend holds the new files only."""
    stored, _ = frontend
    registry_holds({"frontend/dist/a.js": b"a1", "frontend/dist/b.js": b"b1"})
    first = ok("extension_install", "ctl", **BY_NAME)["digest"]
    ok("extension_set_access", "ctl", extension="voting", profiles=["member"], departments=[])
    ok("sidebar_configure", "ctl", extension="voting", sidebar={"sidebar_label": "Votes"})
    access, sidebar = Extension["voting"].access, Extension["voting"].sidebar
    registry_holds({"frontend/dist/a.js": b"a2"})  # a file fewer, and one changed
    out = ok("extension_install", "ctl", **BY_NAME)
    assert out["digest"] != first and Extension["voting"].digest == out["digest"]
    assert (Extension["voting"].access, Extension["voting"].sidebar) == (access, sidebar)
    assert stored == {A: blob(b"a2")}


def test_a_replacement_by_name_that_the_frontend_stopped_half_way_can_be_tried_again(realm, frontend):
    stored, refused = frontend
    registry_holds({"frontend/dist/a.js": b"a1", "frontend/dist/b.js": b"b1"})
    ok("extension_install", "ctl", **BY_NAME)
    registry_holds({"frontend/dist/a.js": b"a2"})
    refused.add(B)  # the new file goes; the old one, which the new package has not, is not deleted
    assert "did not store the files under /ext/voting/2.1.0/" in denied("extension_install", "ctl", **BY_NAME)
    assert stored == {A: blob(b"a2"), B: blob(b"b1")}
    refused.clear()
    out = ok("extension_install", "ctl", **BY_NAME)
    assert stored == {A: blob(b"a2")} and Extension["voting"].digest == out["digest"]


def test_files_an_address_install_stored_while_an_uninstall_ran_are_noted_again(realm, frontend, monkeypatch):
    from api import installs

    stored, _ = frontend
    real, calls = installs.store_files, []

    def uninstall_on_the_second(frontend_id, files, headers):
        calls.append(files[0][0])
        if len(calls) == 2:  # the uninstall comes while this file is on its way
            assert ok("extension_uninstall", "ctl", extension="voting")["left"] == []
        yield from real(frontend_id, files, headers)

    monkeypatch.setattr(installs, "store_files", uninstall_on_the_second)
    failing("extension_install", "voting was uninstalled while this install ran", **voting(more=pages("1")))
    assert stored == {B: blob(b"b1")}  # deleted by the uninstall but the file on its way
    monkeypatch.setattr(installs, "store_files", real)
    failing("extension_install", "holds the files of another package of voting 2.1.0", **voting(OTHER, more=pages("2")))
    ok("extension_uninstall", "ctl", extension="voting")
    ok("extension_install", "ctl", **voting(OTHER, more=pages("2")))
    run_job()
    assert stored == {A: blob(b"a2"), B: blob(b"b2")}


def test_files_a_by_name_install_stored_while_an_uninstall_ran_are_noted_again(realm, frontend, monkeypatch):
    stored, _ = frontend
    real = extensions.store_files

    def uninstall_first(frontend_id, files, headers):
        assert ok("extension_uninstall", "ctl", extension="voting")["left"] == []
        yield from real(frontend_id, files, headers)

    registry_holds({"frontend/dist/a.js": b"a1", "frontend/dist/b.js": b"b1"})
    monkeypatch.setattr(extensions, "store_files", uninstall_first)
    assert "voting was uninstalled while this install ran" in denied("extension_install", "ctl", **BY_NAME)
    assert Extension["voting"] is None and stored == {A: blob(b"a1"), B: blob(b"b1")}
    monkeypatch.setattr(extensions, "store_files", real)
    registry_holds({"frontend/dist/a.js": b"a2"})
    assert "holds the files of another package of voting 2.1.0" in denied("extension_install", "ctl", **BY_NAME)
    ok("extension_uninstall", "ctl", extension="voting")
    ok("extension_install", "ctl", **BY_NAME)
    assert stored == {A: blob(b"a2")}

def test_the_same_files_from_another_list_install_again_at_their_version(realm, frontend):
    """The package digest names the files an install takes: a list that names them again, with a file no install takes,
    is the same package."""
    stored, _ = frontend
    first = voting(more=pages("1"))
    ok("extension_install", "ctl", **first)
    run_job()
    before = dict(stored)
    again = voting(OTHER, more={**pages("1"), "README.md": b"what it is"})
    assert again["checksum"] != first["checksum"]
    ok("extension_install", "ctl", **again)
    run_job()
    assert job("J-2")["status"] == "done" and stored == before and Extension["voting"].package == where(again)
    assert Extension["voting"].digest == extensions.listed_digest(
        packages.parse(fake_chain.state["web"][again["url"]][1].decode(), again["url"]), MANIFEST)


def test_the_registrys_package_of_the_same_files_installs_over_one_from_an_address(realm, frontend):
    stored, _ = frontend
    served = {**MANIFEST, "backend": False}
    files = {"frontend/dist/a.js": b"a1"}
    args = package({"manifest.json": json.dumps(served).encode(), **files})
    ok("extension_install", "ctl", **args, extension="voting", version="2.1.0")
    run_job()
    # The row's digest is the package digest of the same files installed by name, which a release's list names.
    by_name = {"manifest.json": json.dumps(served).encode(), **files}
    assert Extension["voting"].digest == extensions.package_digest({path: sha(body) for path, body in by_name.items()})
    registry_holds({"frontend/dist/a.js": b"a2"})
    assert "voting 2.1.0 is installed from other files" in denied("extension_install", "ctl", **BY_NAME)
    assert stored == {A: blob(b"a1")}
    registry_holds(files)  # the same manifest and files, by name
    assert ok("extension_install", "ctl", **BY_NAME)["digest"] == Extension["voting"].digest
    assert stored == {A: blob(b"a1")} and not Extension["voting"].package  # installed by name from now on


def asked_for(monkeypatch):
    """The addresses the realm fetches from now on."""
    asked, real = [], fake_chain.http_get

    def http_get(url, most):
        asked.append(url)
        return real(url, most)

    monkeypatch.setattr(fake_chain, "http_get", http_get)
    return asked


def listed_with(sizes, extra=()):
    """A package whose list gives its frontend files ``sizes`` (``{path: bytes}``), with no file behind them, beside its
    manifest; ``extra`` files the install does not take."""
    manifest_bytes = json.dumps({**MANIFEST, "backend": False}).encode()
    entries = [{"path": "manifest.json", "sha256": sha(manifest_bytes), "size": len(manifest_bytes)}]
    entries += [{"path": path, "sha256": "0" * 64, "size": size} for path, size in [*sizes.items(), *extra]]
    text = json.dumps({"kind": "realms-gos/package", "format": 1, "files": entries}).encode()
    fake_chain.serve(SITE + "manifest.json", manifest_bytes)
    fake_chain.serve(SITE + LIST, text)
    return {"url": SITE + LIST, "checksum": "sha256:" + sha(text), "extension": "voting", "version": "2.1.0"}


def test_a_package_larger_than_an_install_takes_is_refused_before_its_files_are_fetched(realm, frontend, monkeypatch):
    asked = asked_for(monkeypatch)
    args = listed_with({"frontend/dist/a.js": 4_000_000, "frontend/dist/b.js": 4_000_000})
    failing("extension_install", "more than the 8,000,000 the realm takes in one install", **args)
    assert asked == [SITE + LIST, SITE + "manifest.json"]


def test_a_file_no_install_takes_counts_for_nothing(realm, frontend, monkeypatch):
    asked = asked_for(monkeypatch)
    args = listed_with({"frontend/dist/a.js": 3}, extra=[("docs/manual.pdf", 50_000_000)])
    fake_chain.serve(SITE + "frontend/dist/a.js", b"abc")
    out = ok("extension_install", "ctl", **args)
    run_job()
    assert "more than" not in job(out["job"])["error"] and SITE + "docs/manual.pdf" not in asked


# ---- a job read again after every wait


def stopped_while(job_id, reason):
    """A wait (an outcall, a hook) during which the job ``job_id`` is stopped."""
    from api import installs

    def waits(*args, **kwargs):
        installs.fail(InstallJob["id", job_id], reason)
        return
        yield

    return waits


def test_a_codex_whose_job_ended_while_the_update_rules_were_asked_does_not_switch(realm, monkeypatch):
    from api import update_rules

    monkeypatch.setattr(update_rules, "check", stopped_while("J-1", "stopped while the rules were asked"))
    ok("codex_install", "ctl", **codex_package())
    run_job()
    assert job()["status"] == "failed" and job()["error"] == "stopped while the rules were asked"
    assert Codex.count() == 0 and ok("codex_status", "alice")["codex"] is None


def test_a_codex_job_ends_done_where_it_switches_and_a_later_stop_changes_nothing(realm, monkeypatch):
    from api import codex

    real = codex.hook

    def init_then_stop(name, *args, **kwargs):
        out = yield from real(name, *args, **kwargs)
        if name == "init":
            yield from stopped_while("J-1", "stopped while init ran")()
        return out

    monkeypatch.setattr(codex, "hook", init_then_stop)
    ok("codex_install", "ctl", **codex_package())
    run_job()
    assert job()["status"] == "done" and job()["installed"] == "test@1.0.0" and job()["error"] == ""


def test_a_job_stopped_while_a_file_is_stored_keeps_its_reason_and_stores_no_more(realm, frontend, monkeypatch):
    from api import installs

    stored, _ = frontend
    monkeypatch.setattr(installs, "store_files", stopped_while("J-1", "stopped while a file was stored"))
    ok("extension_install", "ctl", **voting(more=pages("1")))
    run_job()
    assert job()["status"] == "failed" and job()["error"] == "stopped while a file was stored"
    assert stored == {} and Extension["voting"] is None


def test_a_job_stopped_while_a_file_is_fetched_keeps_nothing_of_it(realm, monkeypatch):
    from ggg import ChapterSource

    args = voting()
    real = packages.fetch

    def fetch(files, path, most):
        body = yield from real(files, path, most)
        if path == "backend/entry.py":
            yield from stopped_while("J-1", "stopped while a file was fetched")()
        return body

    monkeypatch.setattr(packages, "fetch", fetch)
    ok("extension_install", "ctl", **args)
    run_job()
    assert job()["status"] == "failed" and job()["error"] == "stopped while a file was fetched"
    assert ChapterSource["sha256", "sha256:" + sha(VOTING.encode())] is None


# ---- who decides


def test_once_the_realm_votes_an_install_is_a_proposal_and_runs_when_it_passes(realm):
    Realm["1"].status = "alpha"  # launched: in setup the founder decides alone (GGG I-ADM-2)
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
    ok("extension_install", "carla", **voting(), department=infra.id)  # her seat's one approval of one: it decides at once
    run_job()
    assert Extension["voting"].version == "2.1.0"
    world.policy(infra, 1, 2, quorum=1)
    out = ok("extension_install", "ctl", **voting(), department=infra.id)
    assert out["requires_vote"] and Proposal[out["proposal"]].department.id == infra.id
    denied("extension_install", "alice", **voting(), department=infra.id)  # she holds no extension.install


@pytest.mark.parametrize("who", ("bob", "adm"))
def test_who_holds_no_seat_in_the_department_only_proposes_there(realm, who):
    """Neither a seat elsewhere nor the admin's permission lets one say the department's one word."""
    world.policy(root(), 2, 3)
    finance, infra = realm["Finance"], realm["Infrastructure"]
    for department in (finance, infra):
        world.grant(department, "extension.install")
    world.policy(finance, 3, 5)
    world.seat("finance.clerk", "bob", finance)
    world.person("adm", "admin")
    out = ok("extension_install", who, **voting(), department=infra.id)
    assert out["requires_vote"] and Proposal[out["proposal"]].department.id == infra.id and InstallJob.count() == 0


def test_a_proposal_to_install_from_no_address_is_refused_when_it_is_filed(realm):
    action = {"op": "extension_install", "args": {**voting(), "url": "http://plain.test/x"}}
    assert "an https address" in denied("proposal_create", "alice", title="Voting", action=action)


@pytest.mark.parametrize("url", [
    "https://raw.githubusercontent.com/smart-social-contracts\u2215evil/x/realms-package.json",  # a slash that is not one
    "https://raw.githubusercontent.com/smart-social-contracts/\u202etxt.lave/realms-package.json",  # right-to-left
    "https://example.test/\u200b/realms-package.json",  # a character that shows as nothing
    "https://example.test/a b/realms-package.json",
    "https://user:pass@example.test/realms-package.json",
    "https://a.example\\@b.example/realms-package.json",  # a browser reads the backslash as a slash
    "https:///realms-package.json", "https://?x", "https://#x",
    "https://example.test/" + "a" * 2028 + "/realms-package.json",
])
def test_an_address_reads_one_way_only_and_names_no_user(realm, url):
    """An address a voter is shown is the one the realm fetches: printable ASCII, a host, no user or password."""
    args = {"url": url, "checksum": "sha256:" + "0" * 64, "extension": "voting", "version": "2.1.0"}
    assert "url is an https address" in denied("extension_install", "ctl", **args)
    assert "url is an https address" in denied("package_seal", "alice", url=url, checksum=args["checksum"])
    assert InstallJob.count() == 0


def test_an_address_of_at_most_2048_printable_characters_is_taken(realm):
    url = "https://example.test/" + "a" * (2048 - len("https://example.test/") - len("/p.json")) + "/p.json"
    assert len(url) == 2048
    packages.check_named({"url": url, "checksum": "sha256:" + "0" * 64})
    with pytest.raises(Fail, match="an https address"):
        packages.check_named({"url": url + "x", "checksum": "sha256:" + "0" * 64})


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
