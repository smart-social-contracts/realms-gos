"""The digest a realm computes over the files an install takes (``api.extensions.package_digest`` in the realm), computed
here over the files this tool published itself: never from what a registry reports holding.

The files a realm takes from ``ext/<id>/<version>``: of an extension, ``manifest.json``, ``backend/entry.py`` when the
manifest sets ``backend``, and every ``frontend/**`` file; of a codex (``"kind": "codex"``), ``manifest.json`` and
``backend/hooks.py``, nothing else (``taken``). The digest is
``sha256:`` and the SHA-256 of a header line, then a line per file, its path, a tab and the hex SHA-256 of its bytes,
in the order of the paths' UTF-8 bytes.
"""

import base64
import hashlib
import json
from typing import Mapping, Optional

HEADER = "realms-gos/package-digest 1\n"


def package_digest(files: Mapping[str, bytes]) -> str:
    """``sha256:<hex>`` of the package whose installed files are ``files`` (registry path → bytes)."""
    lines = "".join(
        f"{path}\t{hashlib.sha256(files[path]).hexdigest()}\n" for path in sorted(files, key=str.encode)
    )
    return "sha256:" + hashlib.sha256((HEADER + lines).encode()).hexdigest()


def taken(path: str, manifest: Mapping) -> bool:
    """Whether a realm's install takes the file at registry ``path`` of a package with ``manifest``: of a codex
    (``"kind": "codex"``), ``manifest.json`` and ``backend/hooks.py`` and nothing else, as ``codex_install`` fetches; of
    an extension, ``manifest.json``, ``backend/entry.py`` when the manifest sets ``backend``, and every ``frontend/**``
    file, as ``extension_install`` fetches."""
    if path == "manifest.json":
        return True
    if manifest.get("kind") == "codex":
        return path == "backend/hooks.py"
    return path.startswith("frontend/") or (path == "backend/entry.py" and bool(manifest.get("backend")))


def digest_of_published(published: Mapping[str, str]) -> str:
    """The digest of a package from what was published, registry path → local file, as a realm will take it."""
    with open(published["manifest.json"], "rb") as fh:
        manifest_bytes = fh.read()
    manifest = json.loads(manifest_bytes)
    files = {}
    for path, local in published.items():
        if taken(path, manifest):
            with open(local, "rb") as fh:
                files[path] = fh.read()
    return package_digest(files)


FROM_REGISTRY = "digest computed from what the registry holds, not compared with a release"
# What a tool says, and stops on, when the realm it installs on is of a release that ignores ``checksum``: it neither
# turns approval off nor claims a check the realm does not make.
UNCHECKED = "this realm's release does not check a package's checksum: use the CLI of that release to install on it"


def checks_checksums(status: Mapping) -> bool:
    """Whether the realm whose ``status`` reply this is checks the ``checksum`` an install names."""
    return bool(isinstance(status, Mapping) and status.get("installs_by_checksum"))


def registry_file(call, namespace: str, path: str) -> bytes:
    """The bytes of ``path`` in ``namespace``, read in chunks as the realm reads them (``call(method, payload)`` is the
    registry's JSON reply to a query)."""
    data, eof = b"", False
    while not eof:
        reply = call("get_file_chunk", {"namespace": namespace, "path": path, "offset": len(data)})
        if not isinstance(reply, dict) or "content_b64" not in reply:
            raise ValueError(f"{namespace}/{path}: {reply.get('error') if isinstance(reply, dict) else reply}")
        chunk = base64.b64decode(reply["content_b64"])
        data += chunk
        eof = bool(reply.get("eof")) or not chunk
    return data


def registry_package_digest(call, namespace: str, expected: Optional[str] = None) -> str:
    """The package digest of what the registry holds in ``namespace`` now, over the files a realm's install takes, read
    and hashed here as the realm will: for a tool that installs a package it did not publish. That proves nothing about
    where the package comes from (``FROM_REGISTRY``). ``expected``, the digest a release lists for the package, stops
    the install on a difference."""
    listing = call("list_files", {"namespace": namespace})
    if not isinstance(listing, list):
        raise ValueError(f"list_files {namespace}: {listing}")
    manifest_bytes = registry_file(call, namespace, "manifest.json")
    manifest = json.loads(manifest_bytes)
    files = {"manifest.json": manifest_bytes}
    for entry in listing:
        path = entry.get("path") if isinstance(entry, dict) else None
        if isinstance(path, str) and path != "manifest.json" and taken(path, manifest):
            files[path] = registry_file(call, namespace, path)
    digest = package_digest(files)
    if expected is not None and digest != expected:
        raise ValueError(f"{namespace} is {digest} in the registry, not the {expected} the release lists")
    return digest


def registry_caller(registry: str, network: str, identity: Optional[str]):
    """``call(method, payload)`` for ``registry_package_digest``: a query to the file registry with the icp CLI."""
    from .commands.extension import _dfx_call

    def call(method, payload):
        text = json.dumps(payload)
        arg = '("' + text.replace("\\", "\\\\").replace('"', '\\"') + '")'
        return json.loads(_dfx_call(registry, method, arg, network, identity, is_query=True, timeout=120))

    return call
