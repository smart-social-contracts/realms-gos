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


def package_path(path: str) -> str:
    """``path`` as a realm takes the path of a package's file (``api.extensions.package_path``): one way only of naming
    one file, since the digest's text has a line per file with its path and a tab. A ValueError names a path that is
    not: one with a control character (a tab or a line break among them) or a lone surrogate, or with an empty, "." or
    ".." part, a leading or a trailing slash."""
    if not _package_path_ok(path):
        raise ValueError(f"{str(path)[:200]!r} is a file path a realm does not take (no control characters or lone "
                         "surrogates, no empty, '.' or '..' part, no leading or trailing slash)")
    return path


# The characters of one part of a path in a package's list, realms-package.json (src/realm_backend/core/packages.py,
# PATH_CHARS): a realm refuses a list that names any other.
LIST_PATH_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-@+")


def list_path(path: str) -> str:
    """``path`` as a realm takes it in a package's list (``core.packages.parse``): parts joined by "/", each not empty,
    not dots only, of A-Z a-z 0-9 . _ - @ +. A ValueError names a path that is not: a realm refuses the whole list."""
    parts = path.split("/") if isinstance(path, str) else [""]
    if any(not part or part.strip(".") == "" or not set(part) <= LIST_PATH_CHARS for part in parts):
        raise ValueError(f"{str(path)[:200]!r} is a path a realm does not take in a package's list (parts of A-Z a-z "
                         "0-9 . _ - @ +, none empty or dots only)")
    return path


def package_digest(files: Mapping[str, bytes]) -> str:
    """``sha256:<hex>`` of the package whose installed files are ``files`` (registry path → bytes); a ValueError for a
    path a realm does not take (``package_path``)."""
    for path in files:  # before the sort, which encodes each path: a lone surrogate has no UTF-8
        package_path(path)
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


def is_local_network(network: str) -> bool:
    """Whether ``network`` (a name or a replica's URL) is a local replica, where the file registry holds what its own
    operator published: the one place a digest taken from what the registry holds may stand in for a release's list."""
    from urllib.parse import urlsplit

    name = (network or "").strip().lower()
    if name == "local":
        return True
    try:
        host = urlsplit(name).hostname if "://" in name else None
    except ValueError:  # a malformed URL names no host
        return False
    return host in ("127.0.0.1", "localhost", "::1")  # the host itself: localhost.example.com is another machine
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


# ── the list of packages of a release ────────────────────────────────────────

LOCK_FORMAT = "realms-gos/packages-lock 1"
LOCK_NAME = "packages.lock.json"
LOCK_MAX = 512 * 1024  # bytes: a reader refuses a larger list
KINDS = ("codex", "extension")


def lock_namespace(gos_version: str) -> str:
    """Where a release's list lives in a file registry: ``release/<version>``, the version without a leading "v"."""
    return f"release/{gos_version}"


def bare_version(version: str) -> str:
    """``version`` as the list and the catalog write it: without one leading "v" (a realm's status says v0.8.3)."""
    return version[1:] if version.startswith("v") else version


def _valid_digest(digest) -> bool:
    return (isinstance(digest, str) and digest.startswith("sha256:") and len(digest) == 71
            and all(ch in "0123456789abcdef" for ch in digest[7:]))


def read_lock(data: bytes, gos_version: Optional[str] = None) -> dict:
    """The packages a release's list holds, ``{id: {"kind", "version", "digest"}}``, read with the installer's rules: a
    ValueError for a list larger than ``LOCK_MAX`` bytes, one that is not a JSON record, another ``format``, a package
    that is not a record, an id twice or empty, a kind other than codex or extension, an empty version, a digest that is
    not sha256: and 64 lowercase hex digits, an id or version holding a "/"; and, with ``gos_version``, a list of
    another version. Unknown keys are ignored."""
    if len(data) > LOCK_MAX:
        raise ValueError(f"the list is {len(data)} bytes, more than {LOCK_MAX}")
    try:
        lock = json.loads(data)
    except ValueError as e:
        raise ValueError(f"the list is not JSON: {e}") from None
    if not isinstance(lock, dict) or lock.get("format") != LOCK_FORMAT:
        raise ValueError(f"the list's format is not {LOCK_FORMAT!r}")
    if gos_version is not None and lock.get("gos_version") != gos_version:
        raise ValueError(f"the list is for {lock.get('gos_version')!r}, not {gos_version!r}")
    packages = lock.get("packages")
    if not isinstance(packages, list):
        raise ValueError("the list's packages are not a list")
    found: dict = {}
    for entry in packages:
        if not isinstance(entry, dict):
            raise ValueError("a package of the list is not a record")
        pid, kind, version, digest = (entry.get(k) for k in ("id", "kind", "version", "digest"))
        if not isinstance(pid, str) or not pid:
            raise ValueError("a package of the list has no id")
        if "/" in pid or (isinstance(version, str) and "/" in version):
            raise ValueError(f"{pid}: an id or a version holds a '/' (they name the namespace ext/<id>/<version>)")
        if pid in found:
            raise ValueError(f"the list names {pid} twice")
        if kind not in KINDS:
            raise ValueError(f"{pid}: kind {kind!r} is not codex or extension")
        if not isinstance(version, str) or not version:
            raise ValueError(f"{pid}: the version is empty")
        if not _valid_digest(digest):
            raise ValueError(f"{pid}: the digest is not sha256: and 64 lowercase hex digits")
        found[pid] = {"kind": kind, "version": version, "digest": digest}
    return found


def build_lock(packages: list, gos_version: str) -> bytes:
    """A release's list, ``packages`` being records of ``id``, ``kind``, ``version``, ``digest`` and, for a codex, the
    ``dependencies`` it names: each id once, every package a codex depends on listed, ``gos_version`` without a leading
    "v". A ValueError for anything else; what it returns reads back with ``read_lock``."""
    if not gos_version or gos_version.startswith("v"):
        raise ValueError(f"the list's version is written without a leading 'v' (0.8.3, main), not {gos_version!r}")
    ids = [p["id"] for p in packages]
    twice = sorted({i for i in ids if ids.count(i) > 1})
    if twice:
        raise ValueError(f"the release has {', '.join(twice)} twice")
    for p in packages:
        missing = [d for d in p.get("dependencies") or [] if d not in ids]
        if missing:
            raise ValueError(f"{p['id']} depends on {', '.join(missing)}, which the release does not offer")
    listed = [{k: p[k] for k in ("id", "kind", "version", "digest")}
              for p in sorted(packages, key=lambda p: (KINDS.index(p["kind"]), p["id"]))]
    data = (json.dumps({"format": LOCK_FORMAT, "gos_version": gos_version, "packages": listed}, indent=1) + "\n").encode()
    read_lock(data, gos_version)  # what the readers will accept
    return data


def registry_lock_file(call, version: str) -> Optional[bytes]:
    """The bytes of the list of the release ``version`` that a file registry holds, or None only where ``list_files``
    of release/<version> names no ``packages.lock.json``; any other answer is a ValueError."""
    namespace = lock_namespace(bare_version(version))
    listing = call("list_files", {"namespace": namespace})
    if not isinstance(listing, list):
        raise ValueError(f"list_files {namespace}: {listing}")
    if not any(isinstance(entry, dict) and entry.get("path") == LOCK_NAME for entry in listing):
        return None
    return registry_file(call, namespace, LOCK_NAME)


def registry_lock(call, version: str) -> Optional[dict]:
    """The list of the release ``version`` that a file registry holds (``read_lock``), or None only where ``list_files``
    of release/<version> names no ``packages.lock.json``. Any other answer is a ValueError: a list that exists and
    cannot be read stops the tool, so that it never falls back to the registry's newest versions."""
    data = registry_lock_file(call, version)
    return None if data is None else read_lock(data, bare_version(version))


# ── a release's packages as one file ─────────────────────────────────────────


def _package_path_ok(path: str) -> bool:
    """The realm's rule for a package file's path (``api.extensions.package_path``), and a release tar's names."""
    if not isinstance(path, str) or not path:
        return False
    parts = path.split("/")
    return ("" not in parts and ".." not in parts and "." not in parts
            and not any(ord(ch) < 0x20 or 0x7F <= ord(ch) <= 0x9F or 0xD800 <= ord(ch) <= 0xDFFF for ch in path))


def write_packages_tar(packages: Mapping, out) -> None:
    """``packages``, ``{(id, version): {path: bytes}}``, as a gzip tar of regular files named
    ``ext/<id>/<version>/<path>``: sorted, with no time, owner or mode of the machine, so the same files always give the
    same bytes."""
    import gzip
    import io
    import tarfile

    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for (pid, version), files in sorted(packages.items()):
            for path in sorted(files, key=str.encode):
                info = tarfile.TarInfo(f"ext/{pid}/{version}/{path}")
                info.size, info.mtime, info.mode, info.uid, info.gid = len(files[path]), 0, 0o644, 0, 0
                info.uname = info.gname = ""
                tar.addfile(info, io.BytesIO(files[path]))
    with open(out, "wb") as fh, gzip.GzipFile(fileobj=fh, mode="wb", mtime=0, filename="") as gz:
        gz.write(raw.getvalue())


def read_packages_tar(data: bytes) -> dict:
    """The packages a tar of ``write_packages_tar`` holds, ``{(id, version): {path: bytes}}``, read in memory: a
    ValueError for an entry that is not a regular file, a name not under ext/<id>/<version>/, an absolute path, an
    empty, "." or ".." part, a control character, or a name twice. Nothing is written to disk."""
    import io
    import tarfile

    found: dict = {}
    seen = set()
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as tar:
        for member in tar:
            if not member.isreg():
                raise ValueError(f"{member.name}: not a regular file")
            if member.name in seen:
                raise ValueError(f"{member.name}: in the tar twice")
            seen.add(member.name)
            parts = member.name.split("/")
            if not _package_path_ok(member.name) or len(parts) < 4 or parts[0] != "ext":
                raise ValueError(f"{member.name}: not a file under ext/<id>/<version>/")
            found.setdefault((parts[1], parts[2]), {})["/".join(parts[3:])] = tar.extractfile(member).read()
    return found


def lock_entries(packages: Mapping) -> list:
    """The entries of a release's list (``build_lock``) for ``packages``, ``{(id, version): {path: bytes}}``: the kind
    from each manifest (a codex must hold backend/hooks.py), the digest over the files a realm's install takes, and the
    ids a codex depends on. A ValueError for an id at more than one version, and for a package whose folder is not
    its manifest's id (``id``, else ``name``; one that names none keeps its folder's) and version."""
    entries = []
    ids = [pid for pid, _ in packages]
    twice = sorted({pid for pid in ids if ids.count(pid) > 1})
    if twice:
        raise ValueError(f"{', '.join(twice)} is in the packages at more than one version")
    for (pid, version), files in sorted(packages.items()):
        if "manifest.json" not in files:
            raise ValueError(f"{pid} {version} has no manifest.json")
        manifest = json.loads(files["manifest.json"])
        named = manifest.get("id") or manifest.get("name")  # a manifest that names none keeps its folder's name
        if (named and named != pid) or (manifest.get("version") or "0.0.0") != version:
            raise ValueError(f"ext/{pid}/{version} holds the manifest of {named or pid} "
                             f"{manifest.get('version') or '0.0.0'}: a package's folder is its manifest's id and version")
        kind = "codex" if manifest.get("kind") == "codex" else "extension"
        if kind == "codex" and "backend/hooks.py" not in files:
            raise ValueError(f"{pid}: a codex of a release is a package with \"kind\": \"codex\" and backend/hooks.py")
        deps = [d if isinstance(d, str) else str(d.get("id") or d.get("name") or "")
                for d in (manifest.get("dependencies") or [] if kind == "codex" else [])]
        digest = package_digest({path: data for path, data in files.items() if taken(path, manifest)})
        entries.append({"id": pid, "kind": kind, "version": version, "digest": digest, "dependencies": deps})
    return entries


def check_packages(packages: Mapping, listed: Mapping) -> None:
    """Every package of a release's list in ``packages``, at its listed version and with its listed digest, and nothing
    else: a ValueError names the first that is not."""
    entries = {e["id"]: e for e in lock_entries(packages)}
    for pid, entry in listed.items():
        held = entries.get(pid)
        if held is None:
            raise ValueError(f"{pid} {entry['version']} is listed and not in the packages")
        if (held["version"], held["digest"]) != (entry["version"], entry["digest"]):
            raise ValueError(f"{pid} is {held['version']} {held['digest']}, not the listed {entry['version']} "
                             f"{entry['digest']}")
    extra = sorted(set(entries) - set(listed))
    if extra:
        raise ValueError(f"{', '.join(extra)} not in the list")
