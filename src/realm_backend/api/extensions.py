import base64
import json

from core import chain
from core import packages
from core import sandbox
from core import surrogates
from core.change_list import read_json
from core import layered_codex
from core.frontend import EXT_HEADERS, commit, quote, store_files
from core.db import JSON_MAX, Conflict, Fail, Forbidden, Unavailable, find, page, view
from ggg import ChapterSource, Department, Extension, Realm, User, UserProfile
from core.op import WouldWait, dispatch, on_behalf, op, run
from api.proposals import acting_seats, realm_wide

SIDEBAR = ("show_in_sidebar", "sidebar_label", "categories", "icon")
# What the frontend needs from the installed manifest to host an extension.
HOST = ("description", "runtime", "sdk_version", "capabilities", "entry_access", "backend")
# Bytes of one frontend file the realm copies. The file goes to the realm's frontend in one ``store`` call, whose
# argument is the file and about 120 bytes more (the key and the content type add theirs): a call to a canister on
# another subnet may carry 2 MiB (2,097,152 bytes; one on the same subnet 10 MiB), so the limit stays 200 kB below the
# smaller. The message that builds the call costs 5.9 billion instructions for 1,056,837 bytes (maplibre-gl.js, the
# largest file of the extensions' bundles at the pin) and 11.2 billion at the limit, of the 40 billion a message may
# run (it traps between 5 and 7 MB).
FRONTEND_FILE_MAX = 1_900_000
CHUNK_MAX = 128 * 1024  # bytes the registry hands out per get_file_chunk
CHUNKS_MAX = FRONTEND_FILE_MAX // CHUNK_MAX + 1  # what a file of the most the realm copies takes
# The most files and bytes one install fetches and holds until it is approved: about 5 times the largest extension
# shipped at the pin, land_registry, whose 13 files are about 1.6 MB (maplibre-gl.js 1,056,837 bytes, h3-js.umd.js
# 188,853 and maplibre-gl.css 70,024 of them). The bytes are counted as each chunk arrives.
INSTALL_FILES_MAX = 100
INSTALL_BYTES_MAX = 8_000_000
# What the file registry's records say of a file's ``sha256`` when the registry hashed the bytes it holds itself; any
# other value ("uploader") is a hash that whoever uploaded the file stated, and vouches for nothing.
SHA256_BY_REGISTRY = "registry"
# The first line of the text a package's digest is the SHA-256 of (``package_digest``).
DIGEST_HEADER = "realms-gos/package-digest 1\n"
# The content type the realm stores a frontend file with, by the end of its name: decided here, not taken from the
# registry's listing, because the digest fixes a file's bytes and not the type it would be served as. These are the
# types `realms files publish` gives each file today (cli/realms/cli/commands/extension.py, _content_type_for), with
# the fonts, icons, source maps and web manifests a bundle may hold; any other file is application/octet-stream.
CONTENT_TYPES = {".js": "application/javascript", ".mjs": "application/javascript", ".json": "application/json",
                 ".css": "text/css", ".html": "text/html", ".svg": "image/svg+xml", ".png": "image/png",
                 ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif",
                 ".ico": "image/x-icon", ".woff": "font/woff", ".woff2": "font/woff2", ".ttf": "font/ttf",
                 ".wasm": "application/wasm", ".wasm.gz": "application/wasm", ".map": "application/json",
                 ".webmanifest": "application/manifest+json", ".pbf": "application/x-protobuf", ".txt": "text/plain",
                 ".md": "text/plain", ".py": "text/x-python"}


def registry():
    cid = Realm["1"].file_registry_canister_id
    if not cid:
        raise Unavailable("no file registry is configured")
    return cid


def checksum(manifest, source):
    return sandbox.sha256(json.dumps(manifest, sort_keys=True) + "\n" + source)


def content_type_of(path):
    """The content type the realm stores frontend file ``path`` with (``CONTENT_TYPES``)."""
    name = path.rsplit("/", 1)[-1].lower()
    return next((kind for end, kind in sorted(CONTENT_TYPES.items(), key=lambda item: -len(item[0]))
                 if name.endswith(end)), "application/octet-stream")


def package_path(namespace, path):
    """``path`` names one file of a package in one way only, or a Fail: the digest's text has a line per file with its
    path and a tab, so a path with a control character (a tab or a line break among them), a ``..`` or empty part, or
    a leading slash could make two packages read the same. A lone surrogate (U+D800 to U+DFFF) is no text: its UTF-8
    bytes, which the digest hashes, do not exist, and the hash would raise where the install runs."""
    parts = path.split("/") if isinstance(path, str) else [""]
    if any(ord(ch) < 0x20 or 0x7F <= ord(ch) <= 0x9F or 0xD800 <= ord(ch) <= 0xDFFF for ch in path or "\0") \
            or "" in parts or ".." in parts or "." in parts:
        raise Fail(f"{namespace} lists a file path the realm does not take: {str(path)[:200]!r} (no control "
                   "characters or lone surrogates, no empty, '.' or '..' part, no leading or trailing slash)")
    return path


def package_digest(hashes):
    """``sha256:`` and the SHA-256 of a package's files as one text: ``DIGEST_HEADER``, then a line per file, its path, a
    tab and the hex SHA-256 of its bytes, in the order of the paths' UTF-8 bytes. ``hashes`` maps path to that hash."""
    lines = "".join(f"{path}\t{hashes[path]}\n" for path in sorted(hashes, key=lambda path: path.encode()))
    return "sha256:" + sandbox.sha256(DIGEST_HEADER + lines)


class Package:
    """The files of one install as the realm fetched them: the hash of each, and the bytes of the frontend files, kept
    until the install is approved and then stored as they are (``store_frontend``). An install takes at most
    ``INSTALL_FILES_MAX`` files and ``INSTALL_BYTES_MAX`` bytes, a Fail as soon as it is over."""

    def __init__(self, namespace):
        self.namespace, self.hashes, self.frontend, self.size = namespace, {}, [], 0

    def count(self, more):
        """Count ``more`` bytes as they arrive."""
        self.size += more
        if self.size > INSTALL_BYTES_MAX:
            raise Fail(f"{self.namespace} is larger than the {INSTALL_BYTES_MAX} bytes the realm takes in one install")

    def add(self, path, data):
        """File ``path``, of bytes ``data`` already counted, hashed once."""
        package_path(self.namespace, path)
        if path in self.hashes:
            raise Fail(f"{self.namespace} lists {path} twice")
        if len(self.hashes) == INSTALL_FILES_MAX:
            raise Fail(f"{self.namespace} has more than the {INSTALL_FILES_MAX} files the realm takes in one install")
        self.hashes[path] = sandbox.sha256_of_bytes(data)

    def digest(self):
        return package_digest(self.hashes)


def registry_record(text, what, kind=dict):
    """The record the file registry's reply ``text`` to ``what`` holds (a list when ``kind`` is ``list``: ``list_files``
    answers one), or a Fail: a reply that is not JSON (or is nested too deep to parse) or is not a record raised in the
    parse or in the ``.get`` that read it, which is a trap: the vote or the timer that ran the install never
    concluded."""
    try:
        reply = json.loads(text)
    except Exception as e:  # noqa: BLE001  a ValueError, or a RecursionError on a reply nested too deep
        raise Fail(f"the file registry's reply to {what} is not JSON: {str(e)[:200]}")
    if not isinstance(reply, kind):
        raise Fail(f"the file registry's reply to {what} is not a {'record' if kind is dict else 'list'}")
    return reply


def registry_call(method, arg, what):
    """The text the file registry answers ``method`` with, or a Fail naming ``what`` it was asked for. A call that fails
    is a plain Exception, as ``chain.call`` raises it (the registry ran out of instructions on a large file, or went
    over the reply limit), and one whose reply holds a lone surrogate is refused as a failed call is
    (``core.surrogates.refuse_reply``). Left alone either traps, after the await that made it: a proposal that carried
    the install ended ``executed`` with no result, and nothing installed. A generator."""
    cid = registry()  # Unavailable when the realm has none
    try:
        return (yield from chain.call_text(cid, method, arg))
    except Exception as e:  # noqa: BLE001  the call failed: reject, trap or out of instructions at the registry
        raise Fail(f"the file registry's {method} for {what} failed: {str(e)[:200]}")


def ask(method, namespace, path):
    arg = json.dumps({"namespace": namespace, "path": path})
    what = f"{namespace}/{path}"
    return registry_record((yield from registry_call(method, arg, what)), f"{method} {what}")


def pinned(digest):
    """Whether the realm takes sent code of ``digest`` without asking anyone: it requires no approval, or pins the digest
    in its ``trusted_approvers``. Code that no namespace names (sent with the call) has no other way in (``trust``)."""
    realm = Realm["1"]
    return not realm.require_marketplace_approval or f"sha256:{digest}" in (realm.trusted_approvers or [])


def trust(digest, namespace=None, path=None, package=None, website=False):
    """I-EXT-3, I-ADM-3: code is accepted when the ``package`` digest of every file fetched (``package_digest``,
    ``sha256:<hex>``) is pinned in the realm's ``trusted_approvers``, or ``sha256:<digest>`` is, or when the file
    registry reports ``namespace`` approved by a trusted approver (the other entries, by default the marketplace) for the
    ``package`` digest itself (the approval's ``digest``), when there is one. A pin of ``digest`` alone, the older
    checksum of a manifest and a backend, covers no other file: it trusts a package with no ``website`` files (frontend
    files the realm serves from its own site) and no other, and a refusal then names the package digest to pin instead.
    With ``path``, that one file of ``namespace`` must hash to ``digest`` by the registry's own hash of the bytes it holds
    (``sha256_source`` "registry", not a hash an uploader stated): the registry's approval holds only while the
    namespace's files are the ones approved, but it does not say which hash that is.
    A generator; returns the pin or the approver ("" when the realm requires no approval)."""
    if not Realm["1"].require_marketplace_approval:
        return ""
    return (yield from vouched(digest, namespace, path, package, website))


def vouched(digest, namespace=None, path=None, package=None, website=False):
    """Who vouches for the code of ``digest``, whether or not the realm requires it (``trust``), or a Fail that says why
    nobody does. A generator."""
    realm = Realm["1"]
    pins = [a for a in realm.trusted_approvers or [] if a.startswith("sha256:")]
    approvers = [a for a in realm.trusted_approvers or [] if a not in pins] or [realm.marketplace_canister_id]
    if package is not None and package in pins:
        return package
    old_pin = f"sha256:{digest}" in pins
    if old_pin and not website:
        return f"sha256:{digest}"
    hint = (f"; its pin sha256:{digest} covers its manifest and backend, not its website files: pin its package "
            f"digest {package} to trust it" if old_pin else "")
    if namespace is None:
        raise Forbidden(f"code sha256:{digest} is neither allowlisted nor approved by the marketplace")
    if path is not None:
        held = yield from ask("get_file_size", namespace, path)
        found = held.get("sha256")
        if not found:
            raise Forbidden(f"the marketplace's file registry has no {namespace}/{path}: nobody vouches for "
                            f"sha256:{digest}")
        if found != digest:
            raise Fail(f"{namespace}/{path} is sha256:{found}, not sha256:{digest}")
        if held.get("sha256_source") != SHA256_BY_REGISTRY:
            raise Forbidden(f"the file registry did not hash {namespace}/{path} itself (sha256_source "
                            f"{held.get('sha256_source') or 'missing'}): nobody vouches for sha256:{digest}")
    approval = registry_record((yield from registry_call("get_namespace_approval_icc", namespace, namespace)),
                               f"get_namespace_approval_icc {namespace}")
    if not approval.get("approved"):
        raise Forbidden(f"{namespace} is not approved by the marketplace "
                        f"({approval.get('status') or approval.get('error') or 'unapproved'}){hint}")
    if approval.get("approver") not in approvers:
        raise Forbidden(f"{namespace} is approved by {approval.get('approver')}, whom this realm does not trust{hint}")
    if package is not None and approval.get("digest") != package:
        # The registry's approval names the package digest it checked against its files; the install's digest is the
        # one computed here over the bytes fetched. Only the two together say the approved bytes are the ones installed.
        approved = approval.get("digest")
        raise Forbidden(f"{namespace} is approved for {approved}, not the {package} this install fetched" if approved
                        else f"{namespace} is approved without a package digest, so not for the {package} this install "
                             "fetched: it needs a review that names it")
    return approval["approver"]


def listed_digest(files, manifest):
    """The package digest (``package_digest``) of a package named by its list: over the SHA-256 that the list gives each
    file an install takes (core.packages.taken), which is the rule the file registry's approval digest and the CLI
    follow. Each of those files is checked against that hash when it is fetched, and the realm stores no other file of
    the package, so the digest is that of every byte it installs."""
    return package_digest({path: entry["sha256"] for path, entry in files.items() if packages.taken(path, manifest)})


def package_vouched(checksum, namespace, files, manifest):
    """Who vouches for the package whose list has ``checksum`` (``sha256:<hex>``) and names ``files``, with
    ``manifest``, whether or not the realm requires it: the realm's pin of that checksum or of the package digest
    (``listed_digest``); or a trusted approver whose approval of ``namespace``, the package's own ``ext/<id>/<version>``,
    names that package digest. An approval without one vouches for nothing. A generator."""
    digest = listed_digest(files, manifest)
    pins = [a for a in Realm["1"].trusted_approvers or [] if a.startswith("sha256:")]
    for pin in (checksum, digest):
        if pin in pins:
            return pin
    named = f"ext/{manifest.get('id') or manifest.get('name')}/{manifest.get('version')}"
    if named != namespace:
        raise Forbidden(f"{namespace} holds the package of {named}: nobody vouches for it")
    return (yield from vouched(checksum.removeprefix("sha256:"), namespace, package=digest))


def trust_package(checksum, namespace, files, manifest):
    """``trust`` for a package named by its list (``package_vouched``). A generator; returns the pin or the approver ("" when
    the realm requires no approval)."""
    if not Realm["1"].require_marketplace_approval:
        return ""
    return (yield from package_vouched(checksum, namespace, files, manifest))


def place(url):
    """The namespace and path at which the file registry holds what it serves at ``url``. The host does not matter: the
    registry is asked itself which bytes it holds there, of the list and of every file the list names, so an address
    elsewhere can borrow no approval."""
    namespace, _, path = url.removeprefix("https://").partition("/")[2].partition("?")[0].rpartition("/")
    return namespace, path


@op("realm.data_view", only_reads=True)
def package_seal(c, args):
    """The marketplace's seal on a package or a change list: whether somebody this realm trusts for it (its marketplace,
    by default) vouches for the bytes of ``checksum`` that the file registry serves at ``url``. Returns ``sealed``,
    ``by`` (the approver, or the realm's own pin), the ``reason`` when nobody does, and whether this realm's trust policy
    ``required`` it of an extension or a single-file codex."""
    packages.check_named(args)
    required = bool(Realm["1"].require_marketplace_approval)
    namespace, path = place(args["url"])
    try:
        by = yield from sealed_by(args["checksum"], args["url"], namespace, path)
    except Fail as e:
        return {"sealed": False, "by": "", "reason": str(e), "required": required}
    return {"sealed": True, "by": by, "reason": "", "required": required}


def sealed_by(checksum, url, namespace, path):
    """Who vouches for the bytes of ``checksum`` that the file registry serves at ``url`` (``package_seal``): a package
    as its install would ask (``package_vouched``), a change list as ``vouched`` asks of one file. A generator."""
    pins = [a for a in Realm["1"].trusted_approvers or [] if a.startswith("sha256:")]
    if checksum in pins:
        return checksum
    try:
        listed = yield from fetch(namespace, path)
    except Fail as e:
        raise Forbidden(f"the marketplace's file registry does not serve {namespace}/{path} ({e}): nobody vouches for "
                        f"{checksum}")
    found = "sha256:" + sandbox.sha256(listed)
    if found != checksum:
        raise Fail(f"{namespace}/{path} is {found}, not {checksum}")
    if not packages.is_package(listed):
        return (yield from vouched(checksum.removeprefix("sha256:"), namespace, path))
    files = packages.parse(listed, url)
    text = yield from fetch(namespace, packages.MANIFEST)
    if sandbox.sha256(text) != files[packages.MANIFEST]["sha256"]:
        raise Fail(f"{namespace}/{packages.MANIFEST} is not the one its list names")
    return (yield from package_vouched(checksum, namespace, files, checked_manifest(text, namespace)))


def decoded_content(content, what):
    """The bytes of ``content``, the ``content_b64`` of a registry's reply, or a Fail naming ``what`` (not text, not
    base64)."""
    if not isinstance(content, str):
        raise Fail(f"{what}: content_b64 is not text")
    try:
        return base64.b64decode(content)
    except Exception as e:  # noqa: BLE001  binascii.Error here, whatever the canister's own base64 raises
        raise Fail(f"{what} is not base64: {str(e)[:200]}")


def fetch(namespace, path, package=None):
    """The text of file ``path`` of ``namespace``, counted and hashed in ``package`` when one is given. A generator."""
    reply = yield from ask("get_file", namespace, path)
    if "content_b64" not in reply:
        raise Fail(f"{namespace}/{path}: {reply.get('error')}")
    raw = decoded_content(reply["content_b64"], f"{namespace}/{path}")
    if package is not None:
        package.count(len(raw))
        package.add(path, raw)
    try:
        text = raw.decode()
    except UnicodeDecodeError as e:
        raise Fail(f"{namespace}/{path} is not UTF-8 text: {str(e)[:200]}")
    if path.endswith(".json") and surrogates.json_holds(text):  # a file comes inside the reply, base64, unseen by its scan
        raise Fail(f"{namespace}/{path}: holds a lone surrogate (U+D800 to U+DFFF), which is not text")
    return text


def fetch_frontend(package):
    """Fetch the registry's ``frontend/**`` files of the package's namespace into ``package``, bytes and hash, for
    ``store_frontend`` to copy once the install is approved. A generator.

    A file is read in chunks, each its own message. A registry that never says a file has ended would otherwise be asked
    for chunks until the realm's heap ran out, a canister that is stopping never stops while it keeps making calls, and
    the file that finally ended would be too large for the message that builds the store call, which traps. So a file
    is a Fail as soon as it is over ``FRONTEND_FILE_MAX`` bytes, the install as soon as it is over
    ``INSTALL_BYTES_MAX``, and a file when it is not over after ``CHUNKS_MAX`` chunks (a registry that sends a byte a
    chunk would take 1.9 million calls to pass the first bound). A chunk whose ``length`` is not the bytes it carries
    is a Fail too: one that says 128 KB and sends none would go on for ever. Each file is hashed once, in the message
    that brings its last chunk."""
    namespace = package.namespace
    files = registry_record((yield from registry_call("list_files", json.dumps({"namespace": namespace}), namespace)),
                            f"list_files {namespace}", list)
    for entry in files:
        listed = isinstance(entry, dict) and isinstance(entry.get("path"), str)
        if not listed or not isinstance(entry.get("content_type") or "", str):
            raise Fail(f"the file registry's list_files for {namespace} lists an entry without a path, or with a "
                       "content type that is not text")
    wanted = [entry for entry in files if entry["path"].startswith("frontend/")]
    if len(package.hashes) + len(wanted) > INSTALL_FILES_MAX:
        raise Fail(f"{namespace} has more than the {INSTALL_FILES_MAX} files the realm takes in one install")
    for entry in wanted:
        path = package_path(namespace, entry["path"])
        if path in package.hashes:
            raise Fail(f"{namespace} lists {path} twice")
        what = f"{namespace}/{path}"
        data, chunks, eof = b"", 0, False
        while not eof:
            arg = json.dumps({"namespace": namespace, "path": path, "offset": len(data)})
            reply = registry_record((yield from registry_call("get_file_chunk", arg, what)), f"get_file_chunk {what}")
            if "content_b64" not in reply:
                raise Fail(f"{what}: {reply.get('error')}")
            chunk = decoded_content(reply["content_b64"], what)
            length = reply.get("length")
            if not isinstance(length, int) or isinstance(length, bool) or length < 0 or "eof" not in reply:
                raise Fail(f"{what}: the reply to get_file_chunk has no length (a count) or no eof")
            if length != len(chunk):
                raise Fail(f"{what}: the reply to get_file_chunk says {length} bytes and carries {len(chunk)}")
            data, chunks, eof = data + chunk, chunks + 1, bool(reply["eof"]) or length == 0
            if len(data) > FRONTEND_FILE_MAX:
                raise Fail(f"{what} is larger than the {FRONTEND_FILE_MAX} bytes the realm copies to its frontend")
            package.count(len(chunk))
            if not eof and chunks == CHUNKS_MAX:
                raise Fail(f"{what} comes in more than {CHUNKS_MAX} chunks, the most a file of {FRONTEND_FILE_MAX} "
                           f"bytes takes at {CHUNK_MAX} bytes a chunk")
        package.add(path, data)
        package.frontend.append((path, content_type_of(path), data))  # never the type the listing claims


def store_frontend(package, prefix):
    """Copy the frontend files ``package`` holds, the bytes it hashed, into the realm's frontend under ``prefix``, where
    the realm frontend loads extension bundles from, in one batch (core.frontend.store_files) and served as a sandboxed
    page of their own (``EXT_HEADERS``). The realm holds ``Commit`` on its frontend for this. Nothing to do when the
    realm has no frontend of its own. A generator; returns how many files it copied."""
    frontend = Realm["1"].frontend_canister_id
    if not frontend or not package.frontend:
        return 0
    name, version = prefix.strip("/").split("/")[1:3]
    digest, keys = package.digest(), [prefix + path for path, *_ in package.frontend]
    owner, ext = folders_of(name).get(version), Extension["id", name]
    by_name = ext is not None and ext.status == "installed" and ext.version == version and not (ext.package or {}).get("url")
    if owner is not None and (owner["digest"] == digest or by_name):
        # The same files again, or the installed one by name replaced by other files at its version (a release's list that
        # names another digest for it): the note covers both until the old keys the new package has not are deleted.
        note_keys(name, version, digest, noted_keys(owner) + keys)
    else:
        claim_folder(name, version, digest, keys)
    try:
        yield from store_files(frontend, [(prefix + path, content_type, data)
                                          for path, content_type, data in package.frontend], EXT_HEADERS)
        if not renote(name, version, digest, noted_keys(folders_of(name).get(version)) or keys):
            raise Conflict(f"{name} was uninstalled while this install ran: its files under {prefix} are noted again, "
                           "for the next install or uninstall")
        extra = sorted(set(noted_keys(folders_of(name)[version])) - set(keys))
        if extra:
            yield from delete_keys(frontend, extra)
            note_keys(name, version, digest, keys)
    except Fail:
        raise
    except Exception as e:  # noqa: BLE001  the realm's frontend rejected it, or ran out of cycles
        raise Fail(f"the realm's frontend did not store the files under {prefix}: {str(e)[:200]}")
    return len(package.frontend)


CHECKSUM = "checksum is sha256:<64 hex digits>, the package digest"


def named_checksum(args):
    """The ``checksum`` ``args`` name, ``sha256:<64 hex digits>``, or None when they name none; a Fail for any other."""
    if "checksum" not in args:
        return None
    named = args["checksum"]
    if not (isinstance(named, str) and named.startswith("sha256:") and len(named) == 71
            and all(ch in "0123456789abcdef" for ch in named[7:])):
        raise Fail(CHECKSUM)
    return named


def the_package_asked_for(namespace, manifest, name_keys, name, version):
    """With a checksum, the manifest inside must be the package the call names: the first of ``name_keys`` it has
    (an extension names itself by ``name``, or ``id``; a codex by ``id``) and its ``version``."""
    called = next((manifest[key] for key in name_keys if key in manifest), None)
    if called != name or manifest.get("version") != version:
        raise Fail(f"{namespace}/manifest.json is {called!r} {manifest.get('version')!r}, not the {name!r} "
                   f"{version!r} the call names")


# The origins of a call that can be the setup authority's own: a call, the host's shell, and a call the founder
# confirmed from a pending action (it is then the founder's, signed as the founder).
SETUP_AUTHORITY = ("user", "shell", "confirmed")
# Why a delegate's install that names a checksum during setup is refused when the trust policy does not take it.
FOUNDER_APPROVES = ("a delegate's call does not approve a named checksum during setup, as it does not change the trust "
                    "policy: the founder can install it, or confirm it")


def setup_authority(c):
    """Whether ``c`` is the setup authority's own call: during setup, signed by the founder or by the realm's host (a
    controller: the installer, which holds every right until the launch), as the outermost call, not under a power
    of attorney. A call the founder confirmed from a pending action counts as theirs; a delegate's call under a
    grant, and a codex's, an extension's or a task's, do not."""
    from api import setup  # it imports this module

    if Realm["1"].status != "setup" or c.origin not in SETUP_AUTHORITY or c.root not in SETUP_AUTHORITY:
        return False
    if c.grant or c.delegated:
        return False
    return c.by == setup.draft().get("founder") or chain.is_controller(c.by)


def approve_named(c, named, digest, namespace):
    """An install that names a ``checksum`` runs only on a package of that digest, and the name is an approval of that
    digest and nothing else when it comes from a vote (the replay of a proposal whose action names it: GGG,
    "Decisions") or from the setup authority's own call (``setup_authority``): naming a checksum then is the same
    decision as pinning it in the trust policy. Returns the approval, or None when the call must still meet the trust
    policy (``trust``): a delegate's call in setup, a call after the launch under a policy that lets it run directly.
    A Fail names both digests when they differ."""
    if digest != named:
        raise Fail(f"{namespace} is {digest}, not the {named} the call names: nothing was installed")
    if c.origin == "replay" and c.proposal:
        return f"vote {c.proposal}"
    if setup_authority(c):
        return "setup"
    return None


def trusted_or_founder(c, named, digest, namespace, legacy_digest, website=False):
    """``trust`` for an install that no vote and no setup authority approved; a delegate's call in setup that names a
    checksum it refuses says that the founder can install it. ``website``: the package has frontend files. A
    generator; returns the approval."""
    try:
        return (yield from trust(legacy_digest, namespace, package=digest, website=website))
    except Forbidden as e:
        if named and Realm["1"].status == "setup" and (c.grant or c.delegated):
            raise Forbidden(f"{e}; {FOUNDER_APPROVES}")
        raise


ID_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789")


def one_part(text):
    """Whether ``text`` is one part of a registry namespace: letters, digits, '_', '-' and '.', starting with a letter
    or a digit, so never empty, '.' or '..', and never holding a '/'."""
    if not (isinstance(text, str) and text and text[0] in ID_CHARS):
        return False
    return all(c in ID_CHARS or c in "_-." for c in text)


def is_semver(text):
    """1.2.3, optionally followed by -pre or +build of letters, digits, '.' and '-'."""
    if not isinstance(text, str):
        return False
    cut = min([i for i in (text.find("-"), text.find("+")) if i >= 0], default=len(text))
    nums, suffix = text[:cut].split("."), text[cut + 1:]
    if len(nums) != 3 or not all(n and all(c in "0123456789" for c in n) for n in nums):
        return False
    return cut == len(text) or (bool(suffix) and all(c in ID_CHARS or c in ".-" for c in suffix))


def check_extension_args(args):
    """``extension_install``'s ``checksum``, when there, is a package digest (``named_checksum``), and its
    ``extension`` and ``version`` each make one part of the registry namespace ``ext/<extension>/<version>``, which is
    also where its frontend's files go: an extension's id, and a semver version."""
    named_checksum(args)
    if not one_part(args.get("extension")):
        raise Fail("extension is an id of letters, digits, '_', '-' and '.', starting with a letter or a digit")
    if not is_semver(args.get("version")):
        raise Fail("version is semver, such as 1.0.0 or 1.0.0-beta.1")


def installing_extension(user, args, grant):
    """What an ``extension_install`` does, in the realm's words: with a checksum, the digest the package must have."""
    named = args.get("checksum") if isinstance(args, dict) else None
    if not isinstance(named, str):
        return []
    return [{"label": "Package checksum", "value": named},
            {"label": "Checked against", "value": "the realm hashes every file it fetches and installs nothing unless "
                                                  "they have this digest"}]


def holds(principal):
    """The profiles, their own and those of their department seats, and the departments through which ``principal`` gets
    extensions."""
    user, seats = User["id", principal], [a.position for a in acting_seats(principal) if a.position.department]
    return ({p.id for p in user.profiles} if user else set()) | {p.profile.id for p in seats if p.profile}, \
        {p.department.id for p in seats}


def available(ext, held):
    """Whether ``held`` (from ``holds``) gets ``ext``. An extension open to no profile and no department, as one
    whose manifest lists no ``profiles`` (the public dashboard), is open to everyone, visitors included."""
    access, (profiles, departments) = ext.access or {}, held
    wanted, depts = set(access.get("profiles", [])), set(access.get("departments", []))
    return not (wanted or depts) or bool(profiles & wanted or departments & depts)


def new_access(manifest):
    """Who gets an extension that is installed for the first time: the profiles its manifest lists, no department."""
    return {"profiles": manifest.get("profiles", ["member"]), "departments": []}


def fits_a_row(namespace, field, value):
    """``value`` is what the extension's row can keep in its Json ``field`` (``JSON_MAX`` characters), or a Fail that
    names the manifest it comes from: the write that traps comes after the frontend is published."""
    size = len(json.dumps(value))  # as the field writes it
    if size > JSON_MAX:
        raise Fail(f"{namespace}/manifest.json is too large for the realm to keep: its {field} is {size} characters, "
                   f"at most {JSON_MAX}")


def extension_manifest(namespace, package=None):
    """The manifest of the extension in ``namespace``, a record whose ``operations`` and ``profiles``, when there, are lists
    of text (the install lists them as the extension's), that nests no deeper than a codex's manifest may
    (``codex.MANIFEST_DEPTH``) and that the extension's row can keep (a Json field holds ``JSON_MAX`` characters), or a
    Fail that names the file: what the registry sends is parsed here, and a manifest that is not JSON, is a list or
    null, lists a number, or is nested so deep that a dump of it raises a RecursionError (in process, at a depth that
    depends on the stack) raised in the install, which traps. So did one too large for its row: the write came after
    the frontend was published, and a vote or a timer that ran it concluded nothing. Its bytes are counted and hashed in
    ``package`` when one is given. A generator."""
    return checked_manifest((yield from fetch(namespace, "manifest.json", package)), namespace)


def checked_manifest(text, namespace):
    """The manifest in ``text``, the manifest.json of ``namespace``, as ``extension_manifest`` says it must be."""
    manifest = read_json(text, f"{namespace}/manifest.json", depth=None)  # nests_deeper_than below, the same limit
    if not isinstance(manifest, dict) or not manifest:
        raise Fail(f"{namespace}/manifest.json is a record that is not empty")
    from api import codex  # it imports this module

    if codex.nests_deeper_than(manifest, codex.MANIFEST_DEPTH):
        raise Fail(f"{namespace}/manifest.json nests lists or records more than {codex.MANIFEST_DEPTH} levels deep")
    for key in ("operations", "profiles"):
        if key in manifest and not (isinstance(manifest[key], list) and all(isinstance(i, str) for i in manifest[key])):
            raise Fail(f"{namespace}/manifest.json: {key} is a list of text")
    fits_a_row(namespace, "manifest", manifest)  # its operations and sidebar settings are parts of it: they fit too
    return manifest


def deciding(args):
    """Who decides an install: the department named, when it handles ``extension.install``, else the whole realm."""
    from api.members import in_charge  # it imports the codex module, which imports this one

    return in_charge("extension.install")(args)


def filed_install(args, proposal):
    """An install that could only fail is refused when it is filed, not when the vote has passed."""
    check_install_args(args)


def check_install_args(args):
    """An install names a package by its ``url`` and ``checksum``, or one of the file registry by its name and version
    (``check_extension_args``)."""
    if "url" in args:
        packages.check_named(args)
        for key in ("extension", "version"):  # what a vote on it is told it replaces, and what the package must be
            if not isinstance(args.get(key), str) or not packages.safe(args[key]):
                raise Fail(f"an install from an address names the {key} it installs, beside url and checksum: {key} "
                           "is text, one part of a path")
    else:
        check_extension_args(args)


# Where the realm keeps, in its ``manifest_data``, whose files its frontend holds under /ext/<name>/<version>/:
# ``{name: {version: {"digest": <package digest>, "keys": <checksum of the stored list of keys written>, "left": why an
# uninstall could not delete them, when it could not}}}``.
FOLDERS = "frontend_folders"


def folders_of(name):
    """The folders /ext/<name>/<version>/ the realm's frontend holds files of ``name`` in, by version."""
    return ((Realm["1"].manifest_data or {}).get(FOLDERS) or {}).get(name) or {}


def note_folder(name, version, entry):
    """Note ``entry`` for /ext/<name>/<version>/, or forget the folder when ``entry`` is None."""
    realm = Realm["1"]
    data = realm.manifest_data or {}
    folders = dict(data.get(FOLDERS) or {})
    versions = {**(folders.get(name) or {}), version: entry}
    if entry is None:
        del versions[version]
    folders[name] = versions
    if not versions:
        del folders[name]
    kept = {**data, FOLDERS: folders}
    if len(json.dumps(kept)) > JSON_MAX:
        raise Fail(f"the realm can note no more folders of its frontend: uninstall an extension it no longer uses")
    realm.manifest_data = kept


def claim_folder(name, version, digest, keys):
    """Before the first file of the package of ``digest`` goes to the realm's frontend under /ext/<name>/<version>/ (its
    ``keys``): refuse it when files of another package went there first, which the frontend keeps after an install that
    failed half way, and after an uninstall that could not delete them; it keeps an extension's files by its name and
    version, so a member's page would mix the two. The same files may go there again, from any list that names them.
    Otherwise the folder is now this package's, with the keys an uninstall deletes."""
    owner = folders_of(name).get(version)
    if owner is not None and owner["digest"] == digest:
        return
    if owner is not None:
        why = (f"an uninstall of {name} could not delete them ({owner['left']}): uninstall {name} again"
               if owner.get("left") else f"they stay after an install of it that failed: uninstall {name}")
        raise Conflict(f"the realm's frontend holds the files of another package of {name} {version} "
                       f"({owner['digest']}) under /ext/{name}/{version}/: {why}, which deletes the files of every "
                       "version of it, or give this package another version")
    note_keys(name, version, digest, keys)


def note_keys(name, version, digest, keys):
    """Note that /ext/<name>/<version>/ holds files of the package of ``digest``, and that ``keys`` are those that can lie
    there: the list of them is kept by its checksum, the note stays small."""
    text = json.dumps(sorted(set(keys)))
    ref = layered_codex.checksum(text)
    layered_codex.store_text(ref, text)
    note_folder(name, version, {"digest": digest, "keys": ref})


def noted_keys(entry):
    """The keys the note ``entry`` says can lie in its folder."""
    stored = ChapterSource["sha256", entry["keys"]] if entry else None
    return json.loads(stored.source) if stored is not None else []


def delete_keys(frontend, keys):
    """Delete ``keys`` from the realm's frontend, in one batch. A generator; raises when the frontend refuses."""
    yield from commit(frontend, [f"variant {{ DeleteAsset = record {{ key = {quote(key)} }} }}" for key in keys])


def renote(name, version, digest, keys):
    """After files went to /ext/<name>/<version>/: note them again when an uninstall forgot the folder meanwhile, so that
    the next install or uninstall deals with them. Returns whether the folder is still this package's."""
    entry = folders_of(name).get(version)
    if entry is None:
        note_keys(name, version, digest, keys)
    return entry is not None and entry["digest"] == digest


def clear_folders(name):
    """Delete from the realm's frontend the files of every folder of ``name`` the realm noted, one batch each, and forget
    each one cleared; one the frontend did not clear keeps its note, with the reason. A generator; returns the versions
    left."""
    frontend, left = Realm["1"].frontend_canister_id, []
    for version, entry in sorted(folders_of(name).items()):
        keys = noted_keys(entry)
        try:
            if frontend and keys:
                yield from delete_keys(frontend, keys)
        except Exception as e:  # noqa: BLE001  the realm's frontend refused, or ran out of cycles
            note_folder(name, version, {**entry, "left": str(e)[:200]})
            left.append(version)
            continue
        note_folder(name, version, None)
    return left


def refuse_overwrite(name, version, digest, checksum=None, job=""):
    """Refuse to put the files of ``name`` ``version`` where those of another package of that name and version are in use, or
    are being put by an install task: the frontend keeps them by name and version, so a member's page would mix the two.
    The same files, of package digest ``digest``, may go again, from any list. ``checksum`` is that of the package's
    list, None for one of the file registry by its name, which may replace an extension installed by name at its
    version (``store_frontend``); ``job`` its own task."""
    from api import installs  # it imports the codex module, which imports this one

    ext = Extension["id", name]
    if ext is not None and ext.status == "installed" and ext.version == version and not same_files(ext, digest, checksum):
        if checksum is not None or (ext.package or {}).get("url"):
            raise Conflict(f"{name} {version} is installed from other files: give the package another version, or "
                           f"uninstall {name} first")
    other = installs.publishing(name, version, digest, job)
    if other:
        raise Conflict(f"{other} is installing {name} {version} from other files")


def same_files(ext, digest, checksum):
    """Whether the row ``ext`` holds the files of package digest ``digest``: by its digest, or, for a row installed from an
    address before the realm kept an address install's digest, by the checksum of its list."""
    if ext.digest:
        return ext.digest == digest
    return checksum is not None and (ext.package or {}).get("checksum") == checksum


def adopt(name, version, manifest, source, package=None, digest=""):
    """The extension's row: ``name`` at ``version`` is installed, from ``package`` (``{url, checksum}``) when it was named
    by them, with the ``digest`` of the file registry's package (``package_digest``) when it came from there. An upgrade
    keeps who gets it and its place in the menu."""
    ext = Extension["id", name] or Extension(
        id=name, access=new_access(manifest), sidebar={k: manifest[k] for k in SIDEBAR if k in manifest})
    ext.version, ext.status, ext.manifest, ext.source = version, "installed", manifest, source
    ext.operations, ext.package, ext.digest = list(manifest.get("operations", [])), package or {}, digest
    return ext


@op("extension.install", governed=deciding, by_seat=True, fixes=filed_install, check=check_install_args,
    summary=installing_extension)
def extension_install(c, args):
    """Install or upgrade an extension. The whole realm decides, or the ``department`` named, which must handle
    ``extension.install``: whoever holds it through no seat in that department only proposes there.
    A package's ``url`` and ``checksum`` (``sha256:<hex>`` of its list, core.packages) install it from any https address:
    the install task (api.installs) fetches and checks every file, and the call returns its ``job``. ``extension`` and
    ``version`` may be given beside them, for those who read the proposal; the package must then be that one. If the
    realm requires marketplace approval, the list must be one the marketplace vouches for (``package_seal``).
    Without them, ``extension`` at ``version`` from the file registry (``ext/<extension>/<version>``).
    Its manifest's ``operations`` are the only realm operations its frontend and backend may call; its
    ``backend/entry.py`` is installed when the manifest sets ``backend``, and its ``frontend/`` files are copied
    to the realm's frontend under ``/ext/<extension>/<version>/``, the bytes the realm fetched and hashed, once the
    install is approved: nothing is copied for an install that is refused. Returns ``approved_by``: if the realm
    requires marketplace approval, its checksum must be pinned or an approver it trusts must have approved it; and
    ``digest``, the package's (``package_digest``: its manifest, its backend and every frontend file), which the
    extension's row keeps. Optional ``checksum`` beside ``extension`` and ``version``, with no ``url``, ``sha256:<hex>``:
    the install runs only if the package has that digest and its manifest names ``extension`` and ``version``; a vote
    that names it, or the founder's own call during setup (not a delegate's: ``setup_authority``), approves that digest
    and nothing else (``approve_named``), and any other call meets the trust policy too."""
    if "url" in args:
        from api import installs  # it imports the codex module, which imports this one

        return {"job": installs.start_extension(c.proposal, args).id}
    named = named_checksum(args)
    namespace = f"ext/{args['extension']}/{args['version']}"
    package = Package(namespace)
    manifest = yield from extension_manifest(namespace, package)
    if named:
        the_package_asked_for(namespace, manifest, ("name", "id"), args["extension"], args["version"])
    if Extension["id", args["extension"]] is None:  # an upgrade keeps the access its row has
        fits_a_row(namespace, "access", new_access(manifest))
    source = (yield from fetch(namespace, "backend/entry.py", package)) if manifest.get("backend") else ""
    yield from fetch_frontend(package)
    digest = package.digest()
    approver = approve_named(c, named, digest, namespace) if named else None
    if approver is None:
        approver = yield from trusted_or_founder(c, named, digest, namespace, checksum(manifest, source),
                                                 website=bool(package.frontend))
    refuse_overwrite(args["extension"], args["version"], digest)
    yield from store_frontend(package, f"/{namespace}/")
    ext = adopt(args["extension"], args["version"], manifest, source, digest=digest)
    return {"extension": ext.id, "version": ext.version, "approved_by": approver, "digest": digest}


@op("extension.uninstall", governed=realm_wide)
def extension_uninstall(c, args):
    """Remove ``extension``, with its access and menu settings, and delete from the realm's frontend the files of every
    version of it the realm wrote there, an install's that failed too: the same version may then be installed again,
    from other files. It also takes away the files a failed install left of an extension no longer installed. An install
    of it that is still running fails, with the reason: it would install the extension again when it ended. Returns
    ``left``: the versions whose files the frontend did not delete, which a next uninstall tries again. A generator."""
    from api import installs  # it imports the codex module, which imports this one

    name = args["extension"]
    ext = Extension["id", name]
    if ext is None and not folders_of(name):
        find(Extension, name)  # the refusal any lookup gives of what does not exist
    installs.stop_installs_of(name, f"{name} was uninstalled while this install ran")
    if ext is not None:
        ext.delete()
    return {"left": (yield from clear_folders(name))}


@op("extension.call")
def extension_call(c, args):
    """Run ``function`` of ``extension``'s backend with ``args`` (its keyword arguments); it can call only its declared
    operations, as you (I-EXT-1), in this one message: an operation that has to wait for another canister (a payment
    to a ledger, a vote whose action calls one) traps the message, so that nothing it or the backend did stands and the
    backend cannot catch it. Such a function cannot be a task's step or a proposal's action either: the schedule stops,
    the proposal stays open; cancel the task (``task_cancel``), withdraw the proposal (``proposal_withdraw``, its
    proposer) or vote it down, which run no action. Called by your delegate, it calls them as the delegate for you, so under the grant.
    The extension must be available to you, or you a controller, who holds every permission: a quarter's capital,
    the only principal a quarter it grew answers to, is no member there and has no profile. Returns ``result``."""
    ext = find(Extension, args["extension"])
    if not ext.source:
        raise Fail(f"{ext.id} has no backend")
    if not (chain.is_controller(c.user) or available(ext, holds(c.user))):
        raise Forbidden(f"{ext.id} is not available to you")
    declared = ext.operations

    def rpc(name, payload):
        # It acts for the member who called it, whoever it names: it holds no power of attorney to lend.
        args = {k: v for k, v in payload.items() if k != "on_behalf_of"}
        try:
            return json.loads(run(dispatch(name, json.dumps(on_behalf(c.user, c.by, args)), origin="extension",
                                           signer=c.by, declared=declared, root=c.root, extension=ext.id)))
        except WouldWait:  # it stopped at a wait this message cannot make, with what it wrote before still written
            chain.trap(f"{ext.id}: {name} has to wait for another canister, which an extension's backend cannot; "
                       "nothing of this call stands")

    return {"result": sandbox.execute(ext.source, args["function"], args.get("args") or {}, rpc, declared)}


@op("realm.configure", governed=realm_wide)
def extension_set_access(c, args):
    """Who gets ``extension``: ``profiles`` and ``departments``.
    Both lists replace the current ones; one left out becomes empty. Both empty opens it to everyone."""
    ext = find(Extension, args["extension"])
    profiles, departments = list(args.get("profiles", [])), list(args.get("departments", []))
    for p in profiles:
        find(UserProfile, p)
    for d in departments:
        find(Department, d)
    ext.access = {"profiles": profiles, "departments": departments}


@op("realm.configure", governed=realm_wide)
def sidebar_configure(c, args):
    """Where ``extension`` shows in the menu: ``sidebar`` (label, category, icon, order, show), merged into its
    current settings."""
    ext = find(Extension, args["extension"])
    ext.sidebar = {**ext.sidebar, **args["sidebar"]}


@op(None, read=True, public=True)
def extension_list(c, args):
    """Installed extensions with whether each is available to you (visitors included: the menu and the public
    dashboard need it) and the ``digest`` of the package installed (none for one installed before the realm kept it),
    ``count`` rows at a time (default 100, at most
    500) from row ``from`` (default 1). Returns ``extensions`` and ``next``, the ``from`` of the next page (null at the
    end)."""
    rows, nxt = page(Extension, args)
    held = holds(c.user)
    return {"extensions": [{**view(e, "id", "version", "status", "operations", "sidebar", "access", "package"),
                            **({"digest": e.digest} if e.digest else {}),
                            "manifest": {k: v for k, v in (e.manifest or {}).items() if k in HOST},
                            "available": available(e, held)} for e in rows], "next": nxt}
