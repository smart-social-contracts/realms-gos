"""The realm's frontend asset canister, where the realm holds Commit: what it writes there itself (an extension's
frontend files, api.extensions; its branding images, core.frontend_branding)."""

from core import chain
from core.candid import quote


def store(frontend, key, content_type, data):
    """Store ``data`` at ``key`` on ``frontend``. A generator; raises when the frontend refuses."""
    hexed = data.hex()
    blob = "".join("\\" + hexed[i:i + 2] for i in range(0, len(hexed), 2))
    yield from chain.call(frontend, "store", f"(record {{ key = {quote(key)}; content_type = {quote(content_type)}; "
                                             f'content_encoding = "identity"; content = blob "{blob}"; sha256 = null }})')


def delete(frontend, key):
    """Delete ``key`` from ``frontend``. A generator; raises when the frontend refuses."""
    yield from chain.call(frontend, "delete_asset", f"(record {{ key = {quote(key)} }})")
