"""The realm's frontend asset canister, where the realm holds Commit: what it writes there itself (an extension's
frontend files, api.extensions; its branding images, core.frontend_branding)."""

from core import chain
from core.candid import quote


# The headers the realm's own files are served with. An extension's files (/ext/) run as a sandboxed page of their own
# even when one is opened directly, as the iframe that shows an extension runs them; the realm's branding images
# (/custom/) are served as the type they were stored with and nothing else.
#
# A sandboxed extension's page loads only its own site's scripts, styles, fonts and images, and has nothing to send what
# it reads with: no fetch or socket (connect-src 'none'; it reaches the realm through the bridge, by postMessage, which no
# directive governs), no frame, plugin, form or base of its own. 'self' is the site the page is served from, also in the
# frame's opaque origin. Styles allow 'unsafe-inline' for the style attributes a Svelte page sets. The policy of a
# response only governs a document or a worker started from it: an in-page extension's module, which the realm's page
# imports, and a worker it starts from a blob: URL run under the realm page's policy, as before.
EXT_POLICY = ("sandbox allow-scripts allow-modals; default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
              "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'none'; frame-src 'none'; object-src 'none'; "
              "base-uri 'none'; form-action 'none'")
EXT_HEADERS = (("Content-Security-Policy", EXT_POLICY), ("X-Content-Type-Options", "nosniff"))
CUSTOM_HEADERS = (("X-Content-Type-Options", "nosniff"),)


def store_files(frontend, files, headers):
    """Store ``files`` (``(key, content_type, data)`` each, or ``(key, content_type, data, sha256)`` with the hex SHA-256
    the bytes must have, which the frontend checks before it serves them; the realm's own SHA-256 costs about 780
    instructions a byte on basilisk 0.15.2, so a file of FRONTEND_FILE_MAX bytes hashes well within a message,
    tests/deployed/test_registry_path.py) on ``frontend``, each served with ``headers``, through the
    asset canister's batches, which certify the headers with the content (a lone ``set_asset_properties`` leaves its
    certification stale, and the gateway refuses the file). Each batch holds one kind of operation, as a Candid text
    list can (chain.call types a list by its first item).

    The bytes go up first, into the batch that will set them: an upload that fails, the likeliest step to, fails before
    anything is changed, and the files already there stay served. Then three commits, one after the other: what is at
    those keys is deleted, each file is created with its type and headers, and each gets its bytes. A file is never
    served without its headers: between the first and the last commit, a key of these files answers nothing. Two calls
    a batch and one a file for its bytes. A generator; raises when the frontend refuses."""
    batch = yield from open_batch(frontend)
    contents = []
    for key, _, data, *sha256 in files:
        reply = yield from chain.call(frontend, "create_chunk",
                                      f"(record {{ batch_id = {batch} : nat; content = {blob(data)} }})")
        expected = f"opt {blob(bytes.fromhex(sha256[0]))}" if sha256 and sha256[0] else "null"
        contents.append(f"variant {{ SetAssetContent = record {{ key = {quote(key)}; content_encoding = \"identity\"; "
                        f"chunk_ids = vec {{ {only_nat(reply)} : nat }}; sha256 = {expected} }} }}")
    yield from commit(frontend, [f"variant {{ DeleteAsset = record {{ key = {quote(key)} }} }}" for key, *_ in files])
    served = "; ".join(f"record {{ {quote(name)}; {quote(value)} }}" for name, value in headers)
    yield from commit(frontend, [f"variant {{ CreateAsset = record {{ key = {quote(key)}; content_type = {quote(kind)}; "
                                 f"headers = opt vec {{ {served} }} }} }}" for key, kind, *_ in files])
    # The batch of the bytes expires about five minutes after its last use, when another batch is opened: the two
    # commits above open two, seconds after the last upload.
    yield from commit(frontend, contents, batch)


def open_batch(frontend):
    """A new batch on ``frontend``, by its id. A generator."""
    return only_nat((yield from chain.call(frontend, "create_batch", "(record {})")))


def commit(frontend, operations, batch=None):
    """Commit ``operations``, all of one kind, in ``batch`` or a new one. A generator."""
    batch = (yield from open_batch(frontend)) if batch is None else batch
    yield from chain.call(frontend, "commit_batch",
                          f"(record {{ batch_id = {batch} : nat; operations = vec {{ {'; '.join(operations)} }} }})")


def blob(data):
    """``data`` as a Candid text blob."""
    hexed = data.hex()
    return 'blob "' + "".join("\\" + hexed[i:i + 2] for i in range(0, len(hexed), 2)) + '"'


def only_nat(reply):
    """The one number of a reply that holds one, such as create_batch's ``batch_id`` or create_chunk's ``chunk_id``
    (``(record { batch_id = 7 : nat })``; Candid decoded without the type may name the field by its hash)."""
    value = str(reply).split("=", 1)[1].split(":", 1)[0]
    return int("".join(ch for ch in value if ch.isdigit()))


# The folders the realm writes on its frontend at runtime: extension bundles (api.extensions.publish_frontend) and its
# branding images (core.frontend_branding). A website deploy replaces every file its bundle does not hold; the frontend
# asset canister (ic-frontend, Casals' fork of certified-assets) keeps what is under a pinned prefix.
PINNED = ("/ext/", "/custom/")


def pin(frontend):
    """Pin PINNED on ``frontend``, so that a website deploy keeps the files the realm wrote there. Pinning a pinned prefix
    changes nothing. A generator; returns the prefixes the frontend lists as pinned, and raises when it refuses (a
    frontend without pinning, as DFINITY's stock asset canister, has no ``pin_directory``)."""
    for prefix in PINNED:
        yield from chain.call(frontend, "pin_directory", f"(record {{ prefix = {quote(prefix)} }})")
    listed = yield from chain.call(frontend, "list_pinned_directories", "()")
    return pinned_list(listed)


def pinned_list(reply):
    """The prefixes in a ``list_pinned_directories`` reply (Candid text: ``(vec { "/ext/"; "/custom/" })``)."""
    out, rest = [], str(reply)
    while '"' in rest:
        _, _, rest = rest.partition('"')
        text, _, rest = rest.partition('"')
        out.append(text)
    return out


def delete(frontend, key):
    """Delete ``key`` from ``frontend``. A generator; raises when the frontend refuses."""
    yield from chain.call(frontend, "delete_asset", f"(record {{ key = {quote(key)} }})")
