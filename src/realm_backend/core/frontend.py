"""The realm's frontend asset canister, where the realm holds Commit: what it writes there itself (an extension's
frontend files, api.extensions; its branding images, core.frontend_branding)."""

from core import chain
from core.candid import quote


def store(frontend, key, content_type, data, sha256=""):
    """Store ``data`` at ``key`` on ``frontend``. With ``sha256`` (hex), the frontend hashes the bytes and refuses others
    than those: the realm's own SHA-256 of bytes is Python and would cost more than a message may run. A generator;
    raises when the frontend refuses."""
    blob, expected = escaped(data.hex()), f'opt blob "{escaped(sha256)}"' if sha256 else "null"
    yield from chain.call(frontend, "store", f"(record {{ key = {quote(key)}; content_type = {quote(content_type)}; "
                                             f'content_encoding = "identity"; content = blob "{blob}"; sha256 = {expected} }})')


def escaped(hexed):
    """The bytes of ``hexed`` as the text of a Candid blob."""
    return "".join("\\" + hexed[i:i + 2] for i in range(0, len(hexed), 2))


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
