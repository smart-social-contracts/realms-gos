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
