"""The realm's frontend asset canister, where the realm holds Commit: what it writes there itself (an extension's
frontend files, api.extensions; its branding images, core.frontend_branding)."""

from core import chain
from core.candid import quote


# The headers the realm's own files are served with. An extension's files (/ext/) run as a sandboxed page of their own
# even when one is opened directly, as the iframe that shows an extension runs them; the realm's branding images
# (/custom/) are served as the type they were stored with and nothing else.
EXT_HEADERS = (("Content-Security-Policy", "sandbox allow-scripts allow-modals"), ("X-Content-Type-Options", "nosniff"))
CUSTOM_HEADERS = (("X-Content-Type-Options", "nosniff"),)


def store_files(frontend, files, headers):
    """Store ``files`` (``(key, content_type, data)`` each) on ``frontend``, each served with ``headers``, in one batch:
    a call to open it, one a file for its bytes and one to commit it, which puts every file and its headers in place
    at once. The asset canister certifies the headers with the content when it commits (a lone
    ``set_asset_properties`` leaves its certification stale, and the gateway refuses the file). A file already at a key
    is replaced. A generator; raises when the frontend refuses."""
    batch = only_nat((yield from chain.call(frontend, "create_batch", "(record {})")))
    served = "; ".join(f"record {{ {quote(name)}; {quote(value)} }}" for name, value in headers)
    operations = []
    for key, content_type, data in files:
        reply = yield from chain.call(frontend, "create_chunk",
                                      f"(record {{ batch_id = {batch} : nat; content = {blob(data)} }})")
        chunk = only_nat(reply)
        operations += [f"variant {{ DeleteAsset = record {{ key = {quote(key)} }} }}",
                       f"variant {{ CreateAsset = record {{ key = {quote(key)}; content_type = {quote(content_type)}; "
                       f"headers = opt vec {{ {served} }} }} }}",
                       f"variant {{ SetAssetContent = record {{ key = {quote(key)}; content_encoding = \"identity\"; "
                       f"chunk_ids = vec {{ {chunk} : nat }}; sha256 = null }} }}"]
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
