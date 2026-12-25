import base64
import json

from core import chain
from core import packages
from core import sandbox
from core import surrogates
from core.frontend import store
from core.db import JSON_MAX, Conflict, Fail, Forbidden, Unavailable, find, page, view
from ggg import Department, Extension, Realm, User, UserProfile
from core.op import dispatch, on_behalf, op, run
from api.proposals import appointed, realm_wide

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


def registry():
    cid = Realm["1"].file_registry_canister_id
    if not cid:
        raise Unavailable("no file registry is configured")
    return cid


def checksum(manifest, source):
    return sandbox.sha256(json.dumps(manifest, sort_keys=True) + "\n" + source)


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


def trust(digest, namespace=None, path=None, files=None):
    """I-EXT-3, I-ADM-3: code is accepted when ``sha256:<digest>`` is pinned in the realm's ``trusted_approvers``,
    or when the file registry reports ``namespace`` approved by a trusted approver (the other entries, by default
    the marketplace). With ``path``, that file of ``namespace`` must hash to ``digest``: the registry's approval
    holds only while the namespace's files are the ones approved, but it does not say which hash that is. ``files`` are
    those that a package's list at ``path`` names: they must be the namespace's own (``holds_package``).
    A generator; returns the pin or the approver ("" when the realm requires no approval)."""
    if not Realm["1"].require_marketplace_approval:
        return ""
    return (yield from vouched(digest, namespace, path, files))


def vouched(digest, namespace=None, path=None, files=None):
    """Who vouches for the code of ``digest``, whether or not the realm requires it (``trust``), or a Fail that says why
    nobody does. A generator."""
    realm = Realm["1"]
    pins = [a for a in realm.trusted_approvers or [] if a.startswith("sha256:")]
    approvers = [a for a in realm.trusted_approvers or [] if a not in pins] or [realm.marketplace_canister_id]
    if f"sha256:{digest}" in pins:
        return f"sha256:{digest}"
    if namespace is None:
        raise Forbidden(f"code sha256:{digest} is neither allowlisted nor approved by the marketplace")
    if path is not None:
        found = (yield from ask("get_file_size", namespace, path)).get("sha256")
        if not found:
            raise Forbidden(f"the marketplace's file registry has no {namespace}/{path}: nobody vouches for "
                            f"sha256:{digest}")
        if found != digest:
            raise Fail(f"{namespace}/{path} is sha256:{found}, not sha256:{digest}")
        if files:  # before the approval, which ends when the namespace changes: what is compared here is what it covers
            yield from holds_package(namespace, files)
    approval = registry_record((yield from registry_call("get_namespace_approval_icc", namespace, namespace)),
                               f"get_namespace_approval_icc {namespace}")
    if not approval.get("approved"):
        raise Forbidden(f"{namespace} is not approved by the marketplace "
                   f"({approval.get('status') or approval.get('error') or 'unapproved'})")
    if approval.get("approver") not in approvers:
        raise Forbidden(f"{namespace} is approved by {approval.get('approver')}, whom this realm does not trust")
    return approval["approver"]


def holds_package(namespace, files):
    """Refuse a package whose ``files``, as its list names them, are not those ``namespace`` holds in the file registry, or
    whose manifest names another package than the namespace. The marketplace approves the files it finds there, and a list
    among them can name any others. A generator."""
    reply = registry_record((yield from registry_call("list_files", json.dumps({"namespace": namespace}), namespace)),
                            f"list_files {namespace}", list)
    held = {e.get("path"): e.get("sha256") for e in reply if isinstance(e, dict)}
    for path, entry in files.items():
        if held.get(path) != entry["sha256"]:
            raise Forbidden(f"the package's {path} is not the one {namespace} holds: nobody vouches for it")
    manifest = yield from extension_manifest(namespace)
    named = f"ext/{manifest.get('id') or manifest.get('name')}/{manifest.get('version')}"
    if named != namespace:
        raise Forbidden(f"{namespace} holds the package of {named}: nobody vouches for it")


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
        by = yield from vouched(args["checksum"].removeprefix("sha256:"), namespace, path)
        if by != args["checksum"]:  # an approval, not a pin: it covers the files of the namespace and no others
            listed = yield from fetch(namespace, path)
            if packages.is_package(listed):
                yield from holds_package(namespace, packages.parse(listed, args["url"]))
    except Fail as e:
        return {"sealed": False, "by": "", "reason": str(e), "required": required}
    return {"sealed": True, "by": by, "reason": "", "required": required}


def decoded_content(content, what):
    """The bytes of ``content``, the ``content_b64`` of a registry's reply, or a Fail naming ``what`` (not text, not
    base64)."""
    if not isinstance(content, str):
        raise Fail(f"{what}: content_b64 is not text")
    try:
        return base64.b64decode(content)
    except Exception as e:  # noqa: BLE001  binascii.Error here, whatever the canister's own base64 raises
        raise Fail(f"{what} is not base64: {str(e)[:200]}")


def fetch(namespace, path):
    reply = yield from ask("get_file", namespace, path)
    if "content_b64" not in reply:
        raise Fail(f"{namespace}/{path}: {reply.get('error')}")
    raw = decoded_content(reply["content_b64"], f"{namespace}/{path}")
    try:
        text = raw.decode()
    except UnicodeDecodeError as e:
        raise Fail(f"{namespace}/{path} is not UTF-8 text: {str(e)[:200]}")
    if path.endswith(".json") and surrogates.json_holds(text):  # a file comes inside the reply, base64, unseen by its scan
        raise Fail(f"{namespace}/{path}: holds a lone surrogate (U+D800 to U+DFFF), which is not text")
    return text


def publish_frontend(namespace, prefix):
    """Copy the registry's ``frontend/**`` files of ``namespace`` into the realm's frontend under ``prefix``, where
    the realm frontend loads extension bundles from. The realm holds ``Commit`` on its frontend for this. Nothing to
    do when the realm has no frontend of its own. A generator; returns how many files it copied.

    A file is read in chunks, each its own message, and stored in one call. A registry that never says a file has ended
    would otherwise be asked for chunks until the realm's heap ran out, a canister that is stopping never stops while it
    keeps making calls, and the file that finally ended would be too large for the message that builds the store call,
    which traps. So a file is a Fail as soon as it is over ``FRONTEND_FILE_MAX`` bytes, and when it is not over after
    ``CHUNKS_MAX`` chunks (a registry that sends a byte a chunk would take 1.9 million calls to pass the first bound).
    A chunk whose ``length`` is not the bytes it carries is a Fail too: one that says 128 KB and sends none would go on
    for ever."""
    frontend = Realm["1"].frontend_canister_id
    if not frontend:
        return 0
    files = registry_record((yield from registry_call("list_files", json.dumps({"namespace": namespace}), namespace)),
                            f"list_files {namespace}", list)
    copied = 0
    for entry in files:
        listed = isinstance(entry, dict) and isinstance(entry.get("path"), str)
        if not listed or not isinstance(entry.get("content_type") or "", str):
            raise Fail(f"the file registry's list_files for {namespace} lists an entry without a path, or with a "
                       "content type that is not text")
        if not entry["path"].startswith("frontend/"):
            continue
        what = f"{namespace}/{entry['path']}"
        data, chunks, eof = b"", 0, False
        while not eof:
            arg = json.dumps({"namespace": namespace, "path": entry["path"], "offset": len(data)})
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
            if not eof and chunks == CHUNKS_MAX:
                raise Fail(f"{what} comes in more than {CHUNKS_MAX} chunks, the most a file of {FRONTEND_FILE_MAX} "
                           f"bytes takes at {CHUNK_MAX} bytes a chunk")
        try:
            yield from store(frontend, prefix + entry["path"], entry.get("content_type") or "application/octet-stream",
                             data)
        except Exception as e:  # noqa: BLE001  the realm's frontend rejected it, or ran out of cycles
            raise Fail(f"the realm's frontend did not store {prefix + entry['path']}: {str(e)[:200]}")
        copied += 1
    return copied


def holds(principal):
    """The profiles and departments through which ``principal`` gets extensions."""
    user = User[principal]
    return ({p.id for p in user.profiles} if user else set(),
            {a.position.department.id for a in appointed(principal) if a.position.department})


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


def extension_manifest(namespace):
    """The manifest of the extension in ``namespace``, a record whose ``operations`` and ``profiles``, when there, are lists
    of text (the install lists them as the extension's), that nests no deeper than a codex's manifest may
    (``codex.MANIFEST_DEPTH``) and that the extension's row can keep (a Json field holds ``JSON_MAX`` characters), or a
    Fail that names the file: what the registry sends is parsed here, and a manifest that is not JSON, is a list or
    null, lists a number, or is nested so deep that a dump of it raises a RecursionError (in process, at a depth that
    depends on the stack) raised in the install, which traps. So did one too large for its row: the write came after
    the frontend was published, and a vote or a timer that ran it concluded nothing. A generator."""
    return checked_manifest((yield from fetch(namespace, "manifest.json")), namespace)


def checked_manifest(text, namespace):
    """The manifest in ``text``, the manifest.json of ``namespace``, as ``extension_manifest`` says it must be."""
    try:
        manifest = json.loads(text)
    except Exception as e:  # noqa: BLE001  a ValueError, or a RecursionError on a manifest nested too deep
        raise Fail(f"{namespace}/manifest.json is not JSON: {str(e)[:200]}")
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
    """An install names a package by its ``url`` and ``checksum``, or one of the file registry by its name and version."""
    if "checksum" in args or "url" in args:
        packages.check_named(args)
    for key in ("extension", "version"):
        if key in args and not isinstance(args[key], str):
            raise Fail(f"{key} is text")


def refuse_overwrite(name, version, checksum=None, job=""):
    """Refuse to put the files of ``name`` ``version`` where those of another package of that name and version are in use, or
    are being put by an install task: the frontend keeps them by name and version, so a member's page would mix the two.
    ``checksum`` is that of the package's list, None for one of the file registry by its name; ``job`` its own task."""
    from api import installs  # it imports the codex module, which imports this one

    ext = Extension[name]
    if ext is not None and ext.status == "installed" and ext.version == version and (ext.package or {}).get(
            "checksum") != checksum:
        raise Conflict(f"{name} {version} is installed from other files: give the package another version, or uninstall "
                       f"{name} first")
    other = installs.publishing(name, version, checksum, job)
    if other:
        raise Conflict(f"{other} is installing {name} {version} from other files")


def adopt(name, version, manifest, source, package=None):
    """The extension's row: ``name`` at ``version`` is installed, from ``package`` (``{url, checksum}``) when it was named
    by them. An upgrade keeps who gets it and its place in the menu."""
    ext = Extension[name] or Extension(
        id=name, access=new_access(manifest), sidebar={k: manifest[k] for k in SIDEBAR if k in manifest})
    ext.version, ext.status, ext.manifest, ext.source = version, "installed", manifest, source
    ext.operations, ext.package = list(manifest.get("operations", [])), package or {}
    return ext


@op("extension.install", governed=deciding, by_seat=True, fixes=filed_install, check=check_install_args)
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
    to the realm's frontend under ``/ext/<extension>/<version>/``. Returns ``approved_by``: if the realm
    requires marketplace approval, its checksum must be pinned or an approver it trusts must have approved it."""
    if "checksum" in args:
        from api import installs  # it imports the codex module, which imports this one

        return {"job": installs.start_extension(c.proposal, args).id}
    namespace = f"ext/{args['extension']}/{args['version']}"
    manifest = yield from extension_manifest(namespace)
    if Extension[args["extension"]] is None:  # an upgrade keeps the access its row has
        fits_a_row(namespace, "access", new_access(manifest))
    source = (yield from fetch(namespace, "backend/entry.py")) if manifest.get("backend") else ""
    approver = yield from trust(checksum(manifest, source), namespace)
    refuse_overwrite(args["extension"], args["version"])
    yield from publish_frontend(namespace, f"/{namespace}/")
    ext = adopt(args["extension"], args["version"], manifest, source)
    return {"extension": ext.id, "version": ext.version, "approved_by": approver}


@op("extension.uninstall", governed=realm_wide)
def extension_uninstall(c, args):
    """Remove ``extension``, with its access and menu settings."""
    find(Extension, args["extension"]).delete()


@op("extension.call")
def extension_call(c, args):
    """Run ``function`` of ``extension``'s backend with ``args`` (its keyword arguments); it can call only its declared
    operations, as you (I-EXT-1). Called by your delegate, it calls them as the delegate for you, so under the grant.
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
        return json.loads(run(dispatch(name, json.dumps(on_behalf(c.user, c.by, args)), origin="extension",
                                       signer=c.by, declared=declared, root=c.root)))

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
    dashboard need it), ``count`` rows at a time (default 100, at most
    500) from row ``from`` (default 1). Returns ``extensions`` and ``next``, the ``from`` of the next page (null at the
    end)."""
    rows, nxt = page(Extension, args)
    held = holds(c.user)
    return {"extensions": [{**view(e, "id", "version", "status", "operations", "sidebar", "access", "package"),
                            "manifest": {k: v for k, v in (e.manifest or {}).items() if k in HOST},
                            "available": available(e, held)} for e in rows], "next": nxt}
