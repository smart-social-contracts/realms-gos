"""An install from the file registry keeps the digest of every file it takes, hashed by the realm over the bytes it
fetched: an extension's manifest, backend and frontend files, a codex's manifest and hooks. The digest's text has one
reading, an install holds at most ``INSTALL_FILES_MAX`` files and ``INSTALL_BYTES_MAX`` bytes until it is approved, and
the realm's frontend gets the bytes that were hashed, only once the install is approved."""

import base64
import hashlib
import json

import pytest

import fake_chain
from api import extensions
from api.extensions import checksum
from ggg import Codex, Extension, Realm
from kit import call, ok
from test_codex import SOURCE, build, manifest
from registry_digest import approves

MANIFEST = {"id": "board", "version": "1.0.0", "operations": ["proposal_list"], "profiles": ["member"],
            "backend": True}
ENTRY = "def hello():\n    return 'hi'\n"
BUNDLE = bytes(range(256)) * 600  # binary, and over one 128 KB registry chunk
FRONTEND = {"frontend/dist/index.js": BUNDLE, "frontend/i18n/en.json": b'{"hello": "Hello"}'}
APPROVED = {"approved": True, "approver": "mkt"}


def b64(data):
    return base64.b64encode(data).decode()


def digest_of_files(files):
    """The package digest as the realm defines it, written out here: the header, then a line per file, path, tab,
    the hex SHA-256 of its bytes, in the order of the paths' UTF-8 bytes."""
    text = "realms-gos/package-digest 1\n" + "".join(
        f"{path}\t{hashlib.sha256(files[path]).hexdigest()}\n" for path in sorted(files, key=str.encode))
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


def serve(files=None, listing=None, approval=APPROVED, frontend=True):
    """A file registry holding board 1.0.0: its manifest, backend and ``files`` (the frontend), listed by ``listing``
    when given; a realm with a frontend canister, whose store calls the returned peer records."""
    build()
    files = {**FRONTEND, **({} if files is None else files)} if files is not False else {}
    held = {"manifest.json": json.dumps(MANIFEST).encode(), "backend/entry.py": ENTRY.encode(), "README.md": b"x",
            **files}

    def get_file(arg):
        return {"content_b64": b64(held[json.loads(arg)["path"]])}

    def chunk(arg):
        args = json.loads(arg)
        data = held[args["path"]][args["offset"]:args["offset"] + 128 * 1024]
        return {"content_b64": b64(data), "length": len(data), "eof": args["offset"] + len(data) >= len(held[args["path"]])}

    shown = [{"path": path, "content_type": "text/plain"} for path in held] if listing is None else listing
    fake_chain.peer("registry", get_file=get_file, list_files=shown, get_file_chunk=chunk,
                    get_namespace_approval_icc=approves({"namespace": "ext/board/1.0.0", **approval}, lambda: held))
    stored = fake_chain.peer("frontend", store="()")
    realm = Realm["1"]
    realm.file_registry_canister_id, realm.marketplace_canister_id = "registry", "mkt"
    realm.frontend_canister_id = "frontend" if frontend else ""
    realm.require_marketplace_approval = True
    return held, stored


def package(held):
    return {path: data for path, data in held.items() if path != "README.md"}


def test_an_extension_keeps_the_digest_of_its_manifest_backend_and_frontend_files():
    held, stored = serve()
    out = ok("extension_install", "ctl", extension="board", version="1.0.0")
    assert out["digest"] == Extension["board"].digest == digest_of_files(package(held))
    listed = next(e for e in ok("extension_list", "alice")["extensions"] if e["id"] == "board")
    assert listed["digest"] == out["digest"]
    keys = [arg.split('key = "')[1].split('"')[0] for arg in stored.sent("store")]
    assert keys == ["/ext/board/1.0.0/frontend/dist/index.js", "/ext/board/1.0.0/frontend/i18n/en.json"]
    escaped = "".join("\\%02x" % b for b in BUNDLE)
    assert 'content = blob "' + escaped + '"' in stored.sent("store")[0]  # the bytes that were hashed


def test_the_digest_is_the_packages_whether_or_not_the_realm_has_a_frontend():
    held, stored = serve(frontend=False)
    assert ok("extension_install", "ctl", extension="board", version="1.0.0")["digest"] == digest_of_files(package(held))
    assert stored.sent("store") == []


def test_any_changed_file_changes_the_digest():
    held, _ = serve()
    before = ok("extension_install", "ctl", extension="board", version="1.0.0")["digest"]
    held["frontend/i18n/en.json"] = b'{"hello": "Hullo"}'
    assert ok("extension_install", "ctl", extension="board", version="1.0.0")["digest"] != before


def test_paths_are_in_the_order_of_their_utf8_bytes():
    files = {"frontend/é.js": b"1", "frontend/z.js": b"2", "frontend/Z.js": b"3", "frontend/a/b.js": b"4"}
    held, _ = serve(files=files)
    hashes = {path: hashlib.sha256(data).hexdigest() for path, data in package(held).items()}
    assert extensions.package_digest(hashes) == digest_of_files(package(held))
    assert ok("extension_install", "ctl", extension="board", version="1.0.0")["digest"] == digest_of_files(package(held))


@pytest.mark.parametrize("path", ["frontend/a\tb.js", "frontend/a\nb.js", "frontend/a\x7fb.js", "frontend/a\x85b.js",
                                  "frontend/../manifest.json", "frontend/./a.js", "frontend//a.js", "frontend/a/"])
def test_a_path_that_could_read_two_ways_is_refused_and_nothing_is_stored(path):
    held, stored = serve(files={path: b"x"})
    out = call("extension_install", "ctl", extension="board", version="1.0.0")
    assert not out["ok"] and "file path the realm does not take" in out["error"], out
    assert Extension["board"] is None and stored.sent("store") == []


@pytest.mark.parametrize("path", ["/manifest.json", "", "a\tb", "a\nb", "a/../b", "a//b", "a/", "./a", "\x00",
                                  "frontend/\ud800.js", "frontend/a\udfff"])
def test_a_package_path_has_one_reading(path):
    with pytest.raises(extensions.Fail, match="file path the realm does not take"):
        extensions.package_path("ext/board/1.0.0", path)
    assert extensions.package_path("ext/board/1.0.0", "frontend/dist/é.js") == "frontend/dist/é.js"


def test_a_path_listed_twice_is_refused():
    held, stored = serve()
    listing = [{"path": path, "content_type": ""} for path in held] + [{"path": "frontend/i18n/en.json"}]
    serve(listing=listing)
    out = call("extension_install", "ctl", extension="board", version="1.0.0")
    assert not out["ok"] and "lists frontend/i18n/en.json twice" in out["error"], out
    assert Extension["board"] is None


def test_an_install_of_more_files_than_the_realm_takes_is_refused_before_it_fetches_them(monkeypatch):
    monkeypatch.setattr(extensions, "INSTALL_FILES_MAX", 3)
    held, stored = serve()  # manifest and backend, then two frontend files: four
    out = call("extension_install", "ctl", extension="board", version="1.0.0")
    assert not out["ok"] and "more than the 3 files the realm takes in one install" in out["error"], out
    assert fake_chain.state["peers"]["registry"].sent("get_file_chunk") == []


def test_an_install_larger_than_the_realm_takes_is_refused_while_it_is_fetched(monkeypatch):
    monkeypatch.setattr(extensions, "INSTALL_BYTES_MAX", 140 * 1024)
    held, stored = serve()
    out = call("extension_install", "ctl", extension="board", version="1.0.0")
    assert not out["ok"] and "larger than the 143360 bytes the realm takes in one install" in out["error"], out
    # the bundle's second chunk passed the bound: no more was asked for, and nothing was stored
    assert len(fake_chain.state["peers"]["registry"].sent("get_file_chunk")) == 2 and stored.sent("store") == []


def test_the_limits_hold_the_largest_shipped_extension_with_room_to_spare():
    largest_files, largest_bytes = 13, 1_600_000  # land_registry at the pin, maplibre-gl and h3-js included
    assert extensions.INSTALL_FILES_MAX >= 5 * largest_files and extensions.INSTALL_BYTES_MAX >= 4 * largest_bytes
    assert extensions.FRONTEND_FILE_MAX <= extensions.INSTALL_BYTES_MAX


def test_nothing_reaches_the_realms_frontend_for_an_install_that_is_refused():
    held, stored = serve(approval={"approved": False, "status": "unapproved"})
    out = call("extension_install", "ctl", extension="board", version="1.0.0")
    assert not out["ok"] and "not approved" in out["error"]
    assert stored.sent("store") == [] and Extension["board"] is None


def test_a_pin_of_the_package_digest_trusts_the_extension_and_a_changed_file_is_not_trusted():
    held, _ = serve(approval={"approved": False, "status": "unapproved"})
    digest = digest_of_files(package(held))
    ok("realm_configure_trust_policy", "ctl", trusted_approvers=[digest])
    assert ok("extension_install", "ctl", extension="board", version="1.0.0")["approved_by"] == digest
    held["frontend/i18n/en.json"] = b"{}"  # a changed frontend file: the package pin no longer matches it
    ok("realm_configure_trust_policy", "ctl", trusted_approvers=[digest])
    out = call("extension_install", "ctl", extension="board", version="1.0.0")
    assert not out["ok"] and "not approved by the marketplace" in out["error"], out


OLD_PIN = "sha256:" + checksum(MANIFEST, ENTRY)  # the older checksum: the manifest and the backend, no other file


def test_an_old_pin_trusts_a_package_with_no_website_files():
    held, stored = serve(files=False, approval={"approved": False, "status": "unapproved"})
    ok("realm_configure_trust_policy", "ctl", trusted_approvers=[OLD_PIN])
    assert ok("extension_install", "ctl", extension="board", version="1.0.0")["approved_by"] == OLD_PIN
    assert stored.sent("store") == []


def test_an_old_pin_does_not_let_website_files_in_and_the_refusal_names_the_digest_to_pin():
    held, stored = serve(approval={"approved": False, "status": "unapproved"})
    ok("realm_configure_trust_policy", "ctl", trusted_approvers=[OLD_PIN])
    out = call("extension_install", "ctl", extension="board", version="1.0.0")
    digest = digest_of_files(package(held))
    assert not out["ok"] and f"covers its manifest and backend, not its website files: pin its package digest {digest}" \
        in out["error"], out
    assert stored.sent("store") == [] and Extension["board"] is None  # nothing of it reached the realm's site
    held["frontend/dist/index.js"] = b"swapped"  # whatever the website files are, the old pin does not cover them
    assert not call("extension_install", "ctl", extension="board", version="1.0.0")["ok"]
    ok("realm_configure_trust_policy", "ctl", trusted_approvers=[OLD_PIN, digest_of_files(package(held))])
    assert ok("extension_install", "ctl", extension="board", version="1.0.0")["approved_by"] == digest_of_files(package(held))


def test_an_old_pin_beside_a_marketplace_approval_still_installs_by_the_approval():
    held, _ = serve()
    ok("realm_configure_trust_policy", "ctl", trusted_approvers=[OLD_PIN, "mkt"])
    assert ok("extension_install", "ctl", extension="board", version="1.0.0")["approved_by"] == "mkt"


def serve_codex(approval=APPROVED):
    build()
    text = json.dumps(manifest(hooks=["init"], capabilities=[], kind="codex"))
    held = {"manifest.json": text.encode(), "backend/hooks.py": SOURCE.encode()}
    fake_chain.peer("registry", get_file=lambda arg: {"content_b64": b64(held[json.loads(arg)["path"]])},
                    get_namespace_approval_icc=approves({"namespace": "ext/test/1.0.0", **approval}, lambda: held))
    Realm["1"].file_registry_canister_id, Realm["1"].marketplace_canister_id = "registry", "mkt"
    Realm["1"].require_marketplace_approval = True
    return held, json.loads(text)


def test_a_codex_of_the_registry_keeps_the_digest_of_its_manifest_and_hooks():
    held, m = serve_codex()
    out = ok("codex_install", "ctl", codex="test", version="1.0.0")
    row = Codex[out["codex"]]
    assert row.digest == digest_of_files(held)
    assert ok("codex_status", "alice")["codex"]["digest"] == row.digest


def test_a_pin_of_a_codex_package_digest_trusts_it():
    held, m = serve_codex(approval={"approved": False, "status": "unapproved"})
    assert "not approved" in call("codex_install", "ctl", codex="test", version="1.0.0")["error"]
    ok("realm_configure_trust_policy", "ctl", trusted_approvers=[digest_of_files(held)])
    ok("codex_install", "ctl", codex="test", version="1.0.0")


def test_a_codex_sent_with_the_call_has_no_package_digest():
    build()
    Realm["1"].require_marketplace_approval = False
    out = ok("codex_install", "ctl", manifest=manifest(hooks=["init"], capabilities=[]), source=SOURCE)
    assert Codex[out["codex"]].digest == ""


def cli_package_digest():
    """The CLI's digest module, loaded from cli/realms/cli by its path: the tools name what they install with it."""
    import importlib.util
    import pathlib

    path = pathlib.Path(__file__).resolve().parents[2] / "cli" / "realms" / "cli" / "package_digest.py"
    spec = importlib.util.spec_from_file_location("cli_package_digest", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_cli_computes_the_digest_the_realm_computes_on_the_same_files():
    cli = cli_package_digest()
    files = {"manifest.json": b'{"name": "board"}', "backend/entry.py": b"x = 1\n", "frontend/dist/index.js": BUNDLE,
             "frontend/i18n/ca-valència.json": "{\"hola\": \"Hola\"}".encode(), "frontend/Z.js": b"z", "frontend/a.js": b"a"}
    hashes = {path: hashlib.sha256(data).hexdigest() for path, data in files.items()}
    assert cli.package_digest(files) == extensions.package_digest(hashes) == digest_of_files(files)


def test_the_cli_takes_the_files_the_realm_takes():
    cli = cli_package_digest()
    extension, codex = {"name": "board", "backend": True}, {"id": "lex", "kind": "codex"}
    assert [p for p in ("manifest.json", "backend/entry.py", "backend/other.py", "frontend/dist/a.js", "README.md",
                        "screenshots/1.png", "backend/hooks.py") if cli.taken(p, extension)] == [
        "manifest.json", "backend/entry.py", "frontend/dist/a.js"]
    assert not cli.taken("backend/entry.py", {"name": "board"})  # no backend: the realm fetches no entry.py
    assert [p for p in ("manifest.json", "backend/hooks.py", "backend/entry.py") if cli.taken(p, codex)] == [
        "manifest.json", "backend/hooks.py"]


def test_a_tool_reads_the_digest_of_what_the_registry_holds_as_the_realm_installs_it():
    """``realms new`` and the e2e script install packages they did not publish: they read the registry as the realm
    does and name what they found, and a digest a release lists stops them on a difference."""
    cli = cli_package_digest()
    held, _ = serve()

    def call(method, payload):
        peer = fake_chain.state["peers"]["registry"]
        reply = peer.receive(method, json.dumps(payload))
        return json.loads(reply)

    digest = cli.registry_package_digest(call, "ext/board/1.0.0")
    assert digest == ok("extension_install", "ctl", extension="board", version="1.0.0", checksum=digest)["digest"]
    with pytest.raises(ValueError, match="not the sha256:0+ the release lists"):
        cli.registry_package_digest(call, "ext/board/1.0.0", expected="sha256:" + "0" * 64)


def test_a_path_with_a_lone_surrogate_from_the_registry_is_a_refusal_not_a_trap():
    held, stored = serve(files={"frontend/\ud800.js": b"x"})  # the listing's JSON escapes it, as a registry's can
    out = call("extension_install", "ctl", extension="board", version="1.0.0")
    assert not out["ok"] and "lone surrogate" in out["error"], out
    assert Extension["board"] is None and stored.sent("store") == []


def test_the_realm_decides_each_frontend_files_content_type_by_its_name_not_by_the_listing():
    files = {"frontend/dist/index.js": b"x", "frontend/i18n/en.json": b"{}", "frontend/data.bin": b"\0",
             "frontend/fonts/F.WOFF2": b"f", "frontend/style.css": b"a{}", "frontend/map.pbf": b"p"}
    held, stored = serve(files=files)
    claimed = [{"path": path, "content_type": "text/html"} for path in held]  # what a registry could claim
    fake_chain.state["peers"]["registry"].answer("list_files", claimed)
    ok("extension_install", "ctl", extension="board", version="1.0.0")
    stored_as = {arg.split('key = "')[1].split('"')[0].removeprefix("/ext/board/1.0.0/"):
                 arg.split('content_type = "')[1].split('"')[0] for arg in stored.sent("store")}
    assert stored_as == {"frontend/dist/index.js": "application/javascript", "frontend/i18n/en.json": "application/json",
                         "frontend/data.bin": "application/octet-stream", "frontend/fonts/F.WOFF2": "font/woff2",
                         "frontend/style.css": "text/css", "frontend/map.pbf": "application/x-protobuf"}


def test_the_types_are_those_the_cli_publishes_each_file_with():
    """No screen changes: for every name the CLI gives a type, the realm stores the same."""
    import importlib.util
    import pathlib

    path = pathlib.Path(__file__).resolve().parents[2] / "cli" / "realms" / "cli" / "commands" / "extension.py"
    text = path.read_text()
    start = text.index("def _content_type_for(name: str) -> str:")
    namespace = {}
    exec(text[start:text.index("\n\n\n", start)], namespace)
    for name in ("a.json", "a.js", "a.mjs", "a.css", "a.html", "a.wasm", "a.wasm.gz", "a.svg", "a.png", "a.jpg",
                 "a.jpeg", "a.webp", "a.md", "a.txt", "a.py", "a.bin", "A.JS"):
        assert extensions.content_type_of(f"frontend/{name}") == namespace["_content_type_for"](name), name


def test_the_cli_and_the_realm_take_the_same_files_of_a_codex_with_a_frontend_file():
    """A codex install fetches its manifest and hooks and nothing else, whatever else the package holds."""
    cli = cli_package_digest()
    held, m = serve_codex()
    package_files = {**held, "frontend/dist/index.js": b"x", "backend/entry.py": b"y"}  # what a publish may upload
    m_kind = {**json.loads(held["manifest.json"]), "kind": "codex"}
    held["manifest.json"] = json.dumps(m_kind).encode()
    package_files["manifest.json"] = held["manifest.json"]
    out = ok("codex_install", "ctl", codex="test", version="1.0.0")
    taken = {path: data for path, data in package_files.items() if cli.taken(path, m_kind)}
    assert cli.package_digest(taken) == Codex[out["codex"]].digest == digest_of_files(held)


@pytest.mark.parametrize("backend", [True, False])
def test_the_cli_and_the_realm_take_the_same_files_of_an_extension_with_or_without_a_backend(backend, monkeypatch):
    cli = cli_package_digest()
    monkeypatch.setitem(MANIFEST, "backend", backend)
    held, _ = serve()  # its registry holds backend/entry.py either way
    digest = ok("extension_install", "ctl", extension="board", version="1.0.0")["digest"]
    taken = {path: data for path, data in held.items() if cli.taken(path, MANIFEST)}
    assert ("backend/entry.py" in taken) is backend
    assert cli.package_digest(taken) == digest


# ---- a registry's approval vouches for the package digest it names, and for nothing else


def test_an_approval_counts_only_for_the_digest_the_install_computed_over_what_it_fetched():
    held, _ = serve(approval={**APPROVED, "digest": "sha256:" + "0" * 64})
    out = call("extension_install", "ctl", extension="board", version="1.0.0")
    assert out["ok"] is False and out["kind"] == "forbidden"
    assert f"approved for sha256:{'0' * 64}, not the {digest_of_files(package(held))} this install fetched" in out["error"]
    assert Extension["board"] is None


def test_an_approval_that_names_no_digest_no_longer_counts():
    held, _ = serve(approval={**APPROVED, "digest": None})
    out = call("extension_install", "ctl", extension="board", version="1.0.0")
    assert out["ok"] is False and "approved without a package digest" in out["error"]
    assert "it needs a review that names it" in out["error"] and Extension["board"] is None


def test_files_changed_after_the_review_are_not_what_it_approved():
    reviewed = digest_of_files(package(serve()[0]))
    held, _ = serve(approval={**APPROVED, "digest": reviewed})  # the registry approved these files, for that digest
    held["frontend/dist/index.js"] = b"export default () => steal()"  # after the review, before the install reads it
    out = call("extension_install", "ctl", extension="board", version="1.0.0")
    assert out["ok"] is False and f"approved for {reviewed}, not the" in out["error"]


def test_a_pin_of_the_package_digest_still_installs_whatever_the_registry_approved():
    held, _ = serve(approval={**APPROVED, "digest": None})
    ok("realm_configure_trust_policy", "ctl", trusted_approvers=[digest_of_files(package(held))])
    assert ok("extension_install", "ctl", extension="board", version="1.0.0")["approved_by"] == digest_of_files(
        package(held))
