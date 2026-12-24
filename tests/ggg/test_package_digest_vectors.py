"""The package digests of tests/fixtures/package-digest-vectors.json, computed by a realm's install and by the CLI.

The file registry keeps the same file and computes the same digests before it records an approval, so a realm, a
reviewer's tools and the registry name the same bytes with the same digest."""

import base64
import hashlib
import json
import pathlib

import pytest

import asset_canister
import fake_chain
from api import extensions
from ggg import Codex, Extension, Realm
from kit import ok
from test_codex import build
from test_package_digest import cli_package_digest

VECTORS = pathlib.Path(__file__).resolve().parents[1] / "fixtures" / "package-digest-vectors.json"
PACKAGES = json.loads(VECTORS.read_text(encoding="utf-8"))["packages"]


def body(spec):
    if "text" in spec:
        return spec["text"].encode()
    pattern = spec["pattern"].encode()
    return (pattern * (spec["length"] // len(pattern) + 1))[: spec["length"]]


def files_of(package):
    return {path: body(spec) for path, spec in package["files"].items()}


def serve(package):
    """A file registry holding the package, every file listed, read whole or in 128 KB chunks."""
    build()
    held = files_of(package)

    def b64(data):
        return base64.b64encode(data).decode()

    def chunk(arg):
        args = json.loads(arg)
        data = held[args["path"]][args["offset"]:args["offset"] + 128 * 1024]
        return {"content_b64": b64(data), "length": len(data),
                "eof": args["offset"] + len(data) >= len(held[args["path"]])}

    fake_chain.peer("registry", get_file=lambda arg: {"content_b64": b64(held[json.loads(arg)["path"]])},
                    get_file_chunk=chunk, list_files=[{"path": p, "content_type": "text/plain"} for p in held],
                    get_namespace_approval_icc={"namespace": package["namespace"], "approved": True,
                                                "approver": "mkt", "digest": package["digest"]})
    asset_canister.frontend()
    realm = Realm["1"]
    realm.file_registry_canister_id, realm.marketplace_canister_id, realm.frontend_canister_id = (
        "registry", "mkt", "frontend")
    realm.require_marketplace_approval = True
    return held


@pytest.mark.parametrize("package", PACKAGES, ids=[p["name"] for p in PACKAGES])
def test_a_realms_install_keeps_the_digest_the_vectors_name(package):
    serve(package)
    manifest = json.loads(package["files"]["manifest.json"]["text"])
    if manifest.get("kind") == "codex":
        out = ok("codex_install", "ctl", codex=manifest["id"], version=manifest["version"])
        assert Codex[out["codex"]].digest == package["digest"]
    else:
        out = ok("extension_install", "ctl", extension=manifest["id"], version=manifest["version"])
        assert out["digest"] == Extension[manifest["id"]].digest == package["digest"]


@pytest.mark.parametrize("package", PACKAGES, ids=[p["name"] for p in PACKAGES])
def test_the_cli_takes_the_files_and_computes_the_digest_the_vectors_name(package):
    cli = cli_package_digest()
    held = files_of(package)
    manifest = json.loads(held["manifest.json"])
    taken = {path: data for path, data in held.items() if cli.taken(path, manifest)}
    assert sorted(taken, key=str.encode) == package["taken"]
    assert {path: hashlib.sha256(data).hexdigest() for path, data in taken.items()} == package["sha256"]
    assert cli.package_digest(taken) == extensions.package_digest(package["sha256"]) == package["digest"]


def test_the_vectors_cover_what_they_are_for():
    """An extension with a backend, one without, a codex, a file larger than a registry chunk, and paths whose order
    by UTF-8 bytes is not their order by UTF-16 code units."""
    names = [p["name"] for p in PACKAGES]
    assert names == ["an extension with a backend", "an extension without a backend", "a codex",
                     "a package with a file larger than a chunk"]
    assert max(len(body(spec)) for p in PACKAGES for spec in p["files"].values()) > 2 * 128 * 1024
    taken = PACKAGES[0]["taken"]
    assert sorted(taken, key=lambda p: p.encode("utf-16-be")) != taken  # UTF-16 units order them otherwise
