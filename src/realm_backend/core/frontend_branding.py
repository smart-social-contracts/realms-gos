"""The realm's branding images on its own frontend, at the paths the readers that cannot ask the realm look for them.

The realm keeps its logo and background as data URLs (``Realm.logo_url`` and ``background_image_url``, api.setup).
Three readers do not ask the realm and read fixed paths of its frontend instead: the browser's tab icon and the loading
screen before the app starts (realm_frontend's app.html names ``/custom/logo.png``), and a portal's realm card
(gos-as-a-service RealmCard: ``/custom/logo.png`` and ``/custom/background.png`` of the frontend its registry names). A
realm made from the portal has images there from its deployment. A realm that set them later, or changed them, showed
the template's or none in all three: the local València of the Episode 3 demo was a "V" on the portal's globe
(2 Dec 2026). So a branding change writes them there too:

- a base64 data URL of an image is stored at its path, through the frontend's ``store``, which takes it from the realm
  because the realm holds Commit there, as it does to install extension frontends (api.extensions);
- an empty value, or a URL, deletes what is stored at the path: the realm cannot fetch a URL, and an https one reaches
  a registry with the realm's listing instead (api.listing);
- a frontend that refuses, or a realm without one, changes nothing in the realm: the branding is set either way, and
  ``publish`` says what the frontend did, path by path.
"""

import base64

from core import chain
from core.candid import quote
from ggg import Realm

PATHS = {"logo_url": "/custom/logo.png", "background_image_url": "/custom/background.png"}
B64 = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=")


def image(value):
    """``(content type, bytes)`` of a base64 data URL of an image, else None."""
    if not value.startswith("data:image/") or "," not in value:
        return None
    head, body = value[len("data:"):].split(",", 1)
    kind, _, encoding = head.partition(";")
    if encoding != "base64":
        return None
    # Checked by hand: b64decode(validate=True) needs `re`, which the canister's stdlib does not have (2 Dec 2026, local
    # València: every image was taken for "not an image" and deleted).
    if not body or not set(body) <= B64:
        return None
    try:
        return kind, base64.b64decode(body)
    except Exception:  # noqa: BLE001  binascii.Error here, whatever the canister's own base64 raises (api.extensions)
        return None


def store_arg(path, kind, content):
    """The Candid text of the asset canister's ``store`` for ``content`` at ``path``."""
    hexed = content.hex()
    blob = "".join("\\" + hexed[i:i + 2] for i in range(0, len(hexed), 2))
    return (f"(record {{ key = {quote(path)}; content_type = {quote(kind)}; content_encoding = \"identity\"; "
            f"content = blob \"{blob}\"; sha256 = null }})")


def publish(values):
    """Write the branding images among ``values`` (``logo_url``, ``background_image_url``) to the realm's frontend. A
    generator; returns ``{path: "stored" | "removed" | why not}`` for each image ``values`` set."""
    frontend = Realm["1"].frontend_canister_id
    done = {}
    for field, path in PATHS.items():
        if field not in values:
            continue
        if not frontend:
            done[path] = "not changed: the realm has no frontend"
            continue
        found = image(values[field] or "")
        try:
            if found:
                yield from chain.call(frontend, "store", store_arg(path, *found))
                done[path] = "stored"
            else:
                yield from chain.call(frontend, "delete_asset", f"(record {{ key = {quote(path)} }})")
                done[path] = "removed"
        except Exception as e:  # noqa: BLE001  the frontend refused, or ran out of cycles: the branding is set anyway
            done[path] = f"not changed: {str(e)[:200]}"
    return done
