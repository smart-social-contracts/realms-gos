"""The realm's branding images on its own frontend, where the readers that cannot ask the realm look for them: the tab
icon and loading screen (realm_frontend app.html) and a portal's realm card (gos-as-a-service RealmCard) read
``/custom/logo.png`` and ``/custom/background.png``. The realm keeps its images as data URLs, so a branding change
writes them there too (local València was a "V" on the portal's globe with its coat of arms set, 2 Dec 2026). An image
cleared, or given as a URL, is removed. The branding is set whatever the frontend does."""

import base64

from core import frontend
from ggg import Realm

PATHS = {"logo_url": "/custom/logo.png", "background_image_url": "/custom/background.png"}


def publish(values):
    """Write or remove the images ``values`` sets (``logo_url``, ``background_image_url``). A generator."""
    canister = Realm["1"].frontend_canister_id
    for field, path in PATHS.items():
        if not canister or field not in values:
            continue
        value = values[field] or ""
        try:
            if value.startswith("data:image/") and ";base64," in value:
                kind, body = value[len("data:"):].split(";base64,", 1)
                yield from frontend.store(canister, path, kind, base64.b64decode(body))  # not validate=True: needs re
            else:
                yield from frontend.delete(canister, path)
        except Exception:  # noqa: BLE001  the frontend refused or ran out of cycles, or the body is not base64
            pass
