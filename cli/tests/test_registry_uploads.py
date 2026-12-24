"""Uploads to a file registry that hashes what it stores: a message takes at most 256 KiB, a hash the registry did not
compute itself is no reason to skip a file, and a finalize that answers "again" is called again."""

import hashlib
import json
from unittest.mock import patch

from realms.cli.commands import extension, listings

NS = "ext/voting/1.2.0"
NO_STEP = "Error: Canister has no update method 'finalize_chunked_file_step'"


class Registry:
    """What the CLI's calls to a file registry of this release get: no finalize_chunked_file_step, and the given
    list_files and finalize_chunked_file replies."""

    def __init__(self, listing=(), finalize=()):
        self.listing, self.finalize, self.calls = list(listing), list(finalize), []

    def __call__(self, canister, method, arg, network, identity, is_query=False, timeout=120, raise_on_error=True):
        payload = json.loads(json.loads(arg[1:-1]))
        self.calls.append((method, payload))
        if method == "list_files":
            return json.dumps(self.listing)
        if method == "store_file_chunk":
            return json.dumps({"ok": True, "chunk_index": payload["chunk_index"]})
        if method == "finalize_chunked_file_step":
            return NO_STEP
        if method == "finalize_chunked_file":
            return json.dumps(self.finalize.pop(0) if self.finalize else {"ok": True, "sha256_source": "registry"})
        raise AssertionError(f"unexpected call {method}")

    def methods(self):
        return [method for method, _ in self.calls]


def _file(tmp_path, name, content):
    path = tmp_path / name
    path.write_bytes(content)
    return str(path), hashlib.sha256(content).hexdigest()


def test_only_hashes_the_registry_computed_mark_a_file_unchanged(tmp_path):
    local, sha = _file(tmp_path, "entry.py", b"print('hello')\n")
    listing = [
        {"path": "backend/computed.py", "sha256": sha, "sha256_source": "registry"},
        {"path": "backend/stated.py", "sha256": sha, "sha256_source": "uploader"},
        {"path": "backend/unknown.py", "sha256": sha, "sha256_source": "unknown"},
        {"path": "backend/older_registry.py", "sha256": sha},
    ]
    registry = Registry(listing)
    with patch.object(extension, "_dfx_call", registry):
        held = extension._fetch_namespace_hashes("reg", NS, "ic", None)
        assert held == {"backend/computed.py": sha, "backend/older_registry.py": sha}

        # Today's use: a file the registry hashed itself, unchanged, is not sent
        assert extension._upload_one_file("reg", NS, "backend/computed.py", local, "ic", None, held) == "skipped"
        assert registry.methods() == ["list_files"]

        # One whose hash is the uploader's statement is sent again, and the registry then holds its own hash
        assert extension._upload_one_file("reg", NS, "backend/stated.py", local, "ic", None, held) == "uploaded"
        assert registry.methods()[1:] == ["store_file_chunk", "finalize_chunked_file_step", "finalize_chunked_file"]


def test_a_finalize_that_answers_again_is_called_again(tmp_path):
    local, _ = _file(tmp_path, "big.js", b"x" * (3 * 64 * 1024))
    registry = Registry(finalize=[
        {"error": "Not finished yet: assembled 1 of 3 chunks; call it again", "again": True},
        {"ok": True, "sha256_source": "registry"},
    ])
    with patch.object(extension, "_dfx_call", registry):
        assert extension._upload_one_file("reg", NS, "frontend/big.js", local, "ic", None) == "uploaded"
    assert registry.methods().count("finalize_chunked_file") == 2


def test_a_finalize_that_refuses_is_a_failure(tmp_path):
    local, _ = _file(tmp_path, "big.js", b"x" * 10)
    registry = Registry(finalize=[{"error": "Incomplete upload: assembled 0 of 1 chunks"}])
    with patch.object(extension, "_dfx_call", registry):
        assert extension._upload_one_file("reg", NS, "frontend/big.js", local, "ic", None) == "failed"
    assert registry.methods().count("finalize_chunked_file") == 1


def _images(listing):
    """A FileRegistry whose registry lists ``listing``, and the methods it is called with."""
    calls = []

    def call(method, candid_args, network, canister, identity, query=False):
        calls.append(method)
        return json.dumps(listing) if method == "list_files" else json.dumps({"ok": True})

    files = listings.FileRegistry("epywb-ryaaa-aaaas-qg7za-cai", "ic", None)
    return calls, files, patch.object(listings, "_call", call)


def test_a_listing_image_fits_in_one_message():
    # FileRegistry.put sends an image in one store_file call, and the registry takes at most 256 KiB (262,144 bytes)
    # in one message. A cap above that needs put to send in chunks, as extension publish does (_upload_one_file).
    assert listings.PHOTO_MAX_BYTES <= 262_144


def test_a_listing_image_is_sent_again_unless_the_registry_hashed_it():
    logo = b"<svg/>"
    sha = hashlib.sha256(logo).hexdigest()
    for source, sent in (("registry", False), (None, False), ("uploader", True), ("unknown", True)):
        held = {"path": "harbour-commons/logo.svg", "sha256": sha}
        if source:
            held["sha256_source"] = source
        calls, files, stored = _images([held])
        with stored:
            files.put("harbour-commons/logo.svg", logo, "image/svg+xml")
        assert ("store_file" in calls) is sent, source
