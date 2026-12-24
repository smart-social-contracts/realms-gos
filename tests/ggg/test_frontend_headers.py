"""The files a realm writes on its own frontend carry their headers (core.frontend.store_files): an extension's files are
served as a sandboxed page of their own, so one opened directly, outside the iframe that shows the extension, still
runs with no hold on the realm's origin."""

import asset_canister
import fake_chain
from core import frontend
from ggg import Extension
from kit import call, ok
from test_package_digest import serve

SANDBOXED = ('opt vec { record { "Content-Security-Policy"; "sandbox allow-scripts allow-modals" }; '
             'record { "X-Content-Type-Options"; "nosniff" } }')
FILES = {"frontend/dist/index.html": b"<script src=index.js></script>", "frontend/dist/index.js": b"x()",
         "frontend/dist/page.html": b"<p>a page</p>", "frontend/i18n/en.json": b"{}"}


def test_an_extensions_files_are_served_as_a_sandboxed_page_of_their_own():
    _, stored = serve(files=FILES)
    ok("extension_install", "ctl", extension="board", version="1.0.0")
    files = asset_canister.stored(stored)
    assert {f["key"] for f in files} >= {"/ext/board/1.0.0/" + path for path in FILES}
    assert {f["headers"] for f in files} == {SANDBOXED}


def test_the_files_go_in_one_batch_one_call_a_file_and_two_more():
    _, stored = serve(files=FILES)
    ok("extension_install", "ctl", extension="board", version="1.0.0")
    files = asset_canister.stored(stored)
    methods = [method for method, _ in stored.calls]
    assert methods == ["create_batch", *["create_chunk"] * len(files), "commit_batch"]


def test_each_file_replaces_the_one_at_its_key_and_goes_live_with_its_headers():
    _, stored = serve(files=FILES)
    ok("extension_install", "ctl", extension="board", version="1.0.0")
    [batch] = stored.sent("commit_batch")
    operations = [op.split(" = record", 1)[0] for op in batch.split("variant { ")[1:]]
    assert operations == ["DeleteAsset", "CreateAsset", "SetAssetContent"] * len(asset_canister.stored(stored))


def test_a_frontend_that_refuses_the_batch_fails_the_install():
    serve(files=FILES)
    asset_canister.frontend(commit_batch=fake_chain.rejects("Caller does not have Commit permission"))
    out = call("extension_install", "ctl", extension="board", version="1.0.0")
    assert not out["ok"] and "did not store the files under /ext/board/1.0.0/" in out["error"]
    assert Extension["board"] is None


def test_the_number_a_reply_holds_is_read_whatever_its_field_is_called():
    assert frontend.only_nat("(record { batch_id = 7 : nat })") == 7
    assert frontend.only_nat("(record { 4_175_284_093 = 1_024 : nat })") == 1024
