"""A package named by an address and a checksum: what ``extension_install`` and ``codex_install`` take as ``url`` and
``checksum``, for an extension and for a single-file codex alike (docs/architecture/trust-and-registry.md).

The address is that of the package's list, ``realms-package.json``, and the checksum that of the list's exact bytes. The
list names every file of the package with its own checksum, and the files are beside it, at their paths:

    {"kind": "realms-gos/package", "format": 1,
     "files": [{"path": "manifest.json", "sha256": "<hex>", "size": 412}, ...]}

So the one checksum a vote approves pins every byte the realm installs, wherever it is served from, and the same list
names the same package on a file registry, on GitHub or on any other host.
"""

import json

from core import layered_codex as store
from core.change_list import HEX, URL_RULE, https_address, read_json
from core.db import Fail

KIND, FORMAT = "realms-gos/package", 1
MANIFEST, ENTRY, HOOKS = "manifest.json", "backend/entry.py", "backend/hooks.py"
MAX_FILES = 300  # every file is an outcall the realm pays for
PATH_CHARS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-@+"
TYPES = {"json": "application/json", "js": "application/javascript", "mjs": "application/javascript",
         "css": "text/css", "html": "text/html", "wasm": "application/wasm", "svg": "image/svg+xml",
         "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp", "txt": "text/plain",
         "md": "text/plain", "woff2": "font/woff2"}


def taken(path, manifest):
    """Whether an install takes the file ``path`` of a package whose manifest is ``manifest``: of a codex (``"kind":
    "codex"``), ``manifest.json`` and ``backend/hooks.py``; of an extension, ``manifest.json``, ``backend/entry.py`` when
    the manifest sets ``backend``, and every ``frontend/`` file. The same rule as the CLI's (cli/realms/cli/package_digest.py
    ``taken``) and the file registry's, so that the package digest the realm computes over these files
    (api.extensions.package_digest) is the one an approval names."""
    if path == MANIFEST:
        return True
    if manifest.get("kind") == "codex":
        return path == HOOKS
    return path.startswith("frontend/") or (path == ENTRY and bool(manifest.get("backend")))


def check_named(args):
    """The ``url`` and ``checksum`` of a call that names a package or a change list by them, or a Fail."""
    checksum, url = args.get("checksum"), args.get("url")
    if not (isinstance(checksum, str) and checksum.startswith("sha256:") and len(checksum) == 71
            and all(ch in HEX for ch in checksum[7:])):
        raise Fail("checksum is sha256:<64 hex digits>")
    if not https_address(url):
        raise Fail(f"url is {URL_RULE}")


def is_package(text):
    """Whether ``text`` is a package's list and not a layered codex's change list, whose checks refuse anything else."""
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return False
    return isinstance(data, dict) and data.get("kind") == KIND


def whole(value, equal=None):
    """Whether ``value`` was written as a whole number: an int that is no bool, and no float such as ``1.0`` or ``1e0``,
    which Python's ``==`` takes for one; equal to ``equal`` when given."""
    return type(value) is int and (equal is None or value == equal)


def safe(segment):
    """Whether ``segment`` can be one part of a path: an id, a version, or a folder's or file's name."""
    return bool(segment) and segment.strip(".") != "" and all(ch in PATH_CHARS for ch in segment)


def parse(text, url):
    """The files of the list ``text``, read from ``url``: ``{path: {url, sha256, size}}``."""
    data = read_json(text, "the package list")
    if not isinstance(data, dict) or data.get("kind") != KIND or not whole(data.get("format"), FORMAT):
        raise Fail(f'the package list is not {{"kind": "{KIND}", "format": {FORMAT}}}, the format written as a whole '
                   'number')
    entries = data.get("files")
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        raise Fail("files is a list of files")
    if len(entries) > MAX_FILES:
        raise Fail(f"a package has at most {MAX_FILES} files, not {len(entries)}")
    folder, files = url.partition("?")[0].rpartition("/")[0], {}
    for entry in entries:
        path, sha256, size = entry.get("path"), entry.get("sha256"), entry.get("size")
        if not isinstance(path, str) or not all(safe(part) for part in path.split("/")):
            raise Fail(f"{path!r} is not the path of a file of the package")
        if path in files:
            raise Fail(f"the package list names {path} twice")
        if not isinstance(sha256, str) or len(sha256) != 64 or any(ch not in HEX for ch in sha256):
            raise Fail(f"{path}: sha256 is 64 hex digits")
        if not whole(size) or size < 0:
            raise Fail(f"{path}: size is its bytes, a whole number written without a fraction or an exponent")
        files[path] = {"url": f"{folder}/{path}", "sha256": sha256, "size": size}
    if MANIFEST not in files:
        raise Fail(f"the package has no {MANIFEST}")
    return files


def fetch(files, path, most):
    """The bytes of the package's file ``path``, of at most ``most`` and of the size its list gives. Whoever keeps them
    checks them against its ``sha256``: core.layered_codex.store_chapter, or the realm's frontend (core.frontend.store_files).
    A file is asked for twice before it fails: an outcall can fail for a moment, and the vote that approved the package is
    over. A generator."""
    if path not in files:
        raise Fail(f"the package has no {path}")
    entry = files[path]
    if entry["size"] > most:
        raise Fail(f"{path} is larger than the {most} bytes the realm takes")
    try:
        return (yield from fetch_once(entry))
    except Fail:
        return (yield from fetch_once(entry))


def fetch_once(entry):
    url = entry["url"]
    status, body = yield from store.fetched(url, entry["size"])
    if status != 200:
        raise Fail(f"{url}: HTTP {status}")
    if len(body) != entry["size"]:
        raise Fail(f"{url}: {len(body)} bytes, the package list says {entry['size']}")
    return body


def content_type(path):
    return TYPES.get(path.rpartition(".")[2].lower(), "application/octet-stream")
