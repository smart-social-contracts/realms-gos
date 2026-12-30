"""The files a realm writes on its own frontend carry their headers (core.frontend.store_files): an extension's files are
served as a sandboxed page of their own, so one opened directly, outside the iframe that shows the extension, still
runs with no hold on the realm's origin."""

import asset_canister
import fake_chain
from core import frontend
from ggg import Extension
from kit import call, ok
from test_package_digest import serve
from test_packages import realm  # noqa: F401  the fixture: a realm in setup that asks nobody to vouch for code

POLICY = ("sandbox allow-scripts allow-modals; default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
          "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'none'; frame-src 'none'; object-src 'none'; "
          "base-uri 'none'; form-action 'none'")
SANDBOXED = (f'opt vec {{ record {{ "Content-Security-Policy"; "{POLICY}" }}; '
             'record { "X-Content-Type-Options"; "nosniff" } }')
FILES = {"frontend/dist/index.html": b"<script src=index.js></script>", "frontend/dist/index.js": b"x()",
         "frontend/dist/page.html": b"<p>a page</p>", "frontend/i18n/en.json": b"{}"}


def test_an_extensions_files_are_served_as_a_sandboxed_page_of_their_own():
    _, stored = serve(files=FILES)
    ok("extension_install", "ctl", extension="board", version="1.0.0")
    files = asset_canister.stored(stored)
    assert {f["key"] for f in files} >= {"/ext/board/1.0.0/" + path for path in FILES}
    assert {f["headers"] for f in files} == {SANDBOXED}


def test_an_extensions_sandboxed_page_loads_its_own_sites_files_only_and_sends_nothing():
    directives = dict((d.split()[0], d.split()[1:]) for d in frontend.EXT_POLICY.split("; "))
    assert directives.pop("sandbox") == ["allow-scripts", "allow-modals"]  # still no same origin, no top navigation
    assert directives == {
        "default-src": ["'none'"], "script-src": ["'self'"], "style-src": ["'self'", "'unsafe-inline'"],
        "img-src": ["'self'", "data:", "blob:"], "font-src": ["'self'", "data:"], "connect-src": ["'none'"],
        "frame-src": ["'none'"], "object-src": ["'none'"], "base-uri": ["'none'"], "form-action": ["'none'"],
    }


def test_the_bytes_go_up_first_then_three_batches_commit():
    _, stored = serve(files=FILES)
    ok("extension_install", "ctl", extension="board", version="1.0.0")
    files = asset_canister.stored(stored)
    methods = [method for method, _ in stored.calls]
    assert methods == ["create_batch", *["create_chunk"] * len(files),
                       "create_batch", "commit_batch", "create_batch", "commit_batch", "commit_batch"]


def test_each_batch_holds_one_kind_of_operation_which_a_candid_text_list_can_carry():
    """chain.call encodes Candid text, which types a list by its first item: a list that mixed kinds of operation
    reached the asset canister as no argument at all, and it trapped."""
    _, stored = serve(files=FILES)
    ok("extension_install", "ctl", extension="board", version="1.0.0")
    n = len(asset_canister.stored(stored))
    assert asset_canister.kinds(stored) == [["DeleteAsset"] * n, ["CreateAsset"] * n, ["SetAssetContent"] * n]


def test_a_file_already_there_is_deleted_before_it_is_created_again_with_its_headers():
    _, stored = serve(files=FILES)
    ok("extension_install", "ctl", extension="board", version="1.0.0")
    deleted, created, _ = stored.sent("commit_batch")
    keys = [f["key"] for f in asset_canister.stored(stored)]
    assert [k.split('key = "', 1)[1].split('"', 1)[0] for k in deleted.split("DeleteAsset")[1:]] == keys
    assert created.count(SANDBOXED) == len(keys)


def test_a_frontend_that_refuses_the_batch_fails_the_install():
    serve(files=FILES)
    asset_canister.frontend(commit_batch=fake_chain.rejects("Caller does not have Commit permission"))
    out = call("extension_install", "ctl", extension="board", version="1.0.0")
    assert not out["ok"] and "did not store the files under /ext/board/1.0.0/" in out["error"]
    assert Extension["board"] is None


def test_the_number_a_reply_holds_is_read_whatever_its_field_is_called():
    assert frontend.only_nat("(record { batch_id = 7 : nat })") == 7
    assert frontend.only_nat("(record { 4_175_284_093 = 1_024 : nat })") == 1024


def test_an_upload_that_fails_leaves_the_files_already_there_as_they_are():
    _, stored = serve(files=FILES)
    installed = ok("extension_install", "ctl", extension="board", version="1.0.0")["digest"]
    stored.calls.clear()
    stored.answer("create_chunk", fake_chain.rejects("the canister is out of cycles"))
    out = call("extension_install", "ctl", extension="board", version="1.0.0")
    assert not out["ok"] and "did not store the files under /ext/board/1.0.0/" in out["error"]
    assert stored.sent("commit_batch") == []  # nothing was deleted, created or replaced
    assert Extension["board"].digest == installed


# ---- a package installed from an address goes through the same writer, and the frontend checks each file's bytes


def address_install(more):
    """Install the extension ``voting`` from an address, with ``more`` files beside its manifest and backend, onto an
    asset canister that takes every batch. Returns the canister, played by the test, and the job's final state."""
    from test_packages import job, voting
    from test_installs import run_job
    from ggg import Realm

    Realm["1"].frontend_canister_id = "frontend"
    peer = asset_canister.frontend()
    ok("extension_install", "ctl", **voting(more=more))
    run_job()
    return peer, job()


def test_a_package_from_an_address_is_served_as_a_sandboxed_page_and_each_file_carries_its_checksum(realm):
    from test_packages import SCRIPT, sha

    page = b"<script src=index.js></script>"
    peer, done = address_install({"frontend/dist/index.js": SCRIPT, "frontend/dist/index.html": page})
    assert done["status"] == "done", done
    files = asset_canister.stored(peer)
    assert {f["key"] for f in files} == {"/ext/voting/2.1.0/frontend/dist/index.js", "/ext/voting/2.1.0/frontend/dist/index.html"}
    assert {f["headers"] for f in files} == {SANDBOXED}
    contents = " ".join(batch for batch in peer.sent("commit_batch") if "SetAssetContent" in batch)
    for body in (SCRIPT, page):
        expected = "".join("\\" + sha(body)[i:i + 2] for i in range(0, 64, 2))
        assert f'sha256 = opt blob "{expected}"' in contents


def test_a_file_the_frontend_finds_other_bytes_in_fails_the_install_and_installs_nothing(realm):
    """The realm does not hash a package's frontend files: the asset canister does, against the checksum the list gives
    each, and refuses the batch when they differ."""
    from test_packages import SCRIPT

    from ggg import Realm
    from test_packages import job, voting
    from test_installs import run_job

    Realm["1"].frontend_canister_id = "frontend"
    asset_canister.frontend(commit_batch=lambda arg: fake_chain.traps("sha256 mismatch") if "SetAssetContent" in arg
                            else "()")
    ok("extension_install", "ctl", **voting(more={"frontend/dist/index.js": SCRIPT}))
    run_job()
    done = job()
    assert done["status"] == "failed" and "sha256 mismatch" in done["error"], done
    assert Extension["voting"] is None
