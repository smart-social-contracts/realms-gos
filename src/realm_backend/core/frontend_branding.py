"""The realm's branding images on its own frontend, where the readers that cannot ask the realm look for them: the tab
icon and loading screen (realm_frontend app.html) and a portal's realm card (gos-as-a-service RealmCard) read
``/custom/logo.png`` and ``/custom/background.png``. The realm keeps its images as data URLs, so a branding change
writes them there too (local València was a "V" on the portal's globe with its coat of arms set, 2 Dec 2026). An image
cleared, or given as a URL, is removed. The branding is set whatever the frontend does.

The website holds raster images only: a PNG, JPEG, WebP or GIF, known by its first bytes and served as the type they
say, whatever type the data URL names. Anything else, such as an SVG, is not published there (the path is cleared), and
the call that set it says so (``publish``'s sentences)."""

import base64

from core import chain, frontend
from ggg import Realm

PATHS = {"logo_url": "/custom/logo.png", "background_image_url": "/custom/background.png"}
NAMES = {"logo_url": "The logo", "background_image_url": "The background image"}

# The first bytes of each image type the website takes; WebP is checked apart (RIFF....WEBP).
SIGNATURES = ((b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg"),
              (b"GIF87a", "image/gif"), (b"GIF89a", "image/gif"))


def image_type(data):
    """The content type of ``data`` when it is a PNG, JPEG, WebP or GIF image, else None."""
    for signature, kind in SIGNATURES:
        if data.startswith(signature):
            return kind
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def image_of(value):
    """``(content type, bytes)`` of a base64 data URL holding a PNG, JPEG, WebP or GIF image, else None."""
    if not value.startswith("data:") or ";base64," not in value:
        return None
    try:
        data = base64.b64decode(value.split(";base64,", 1)[1])  # not validate=True: needs re, which the canister lacks
    except Exception:  # noqa: BLE001  not base64
        return None
    kind = image_type(data)
    return (kind, data) if kind else None


def publish(values):
    """Write or remove the images ``values`` sets (``logo_url``, ``background_image_url``). A generator; returns one
    sentence for each data URL it did not publish because it is no PNG, JPEG, WebP or GIF image."""
    canister = Realm["1"].frontend_canister_id
    refused = []
    for field, path in PATHS.items():
        if not canister or field not in values:
            continue
        value = values[field] or ""
        image = image_of(value)
        if value.startswith("data:") and not image:
            refused.append(f"{NAMES[field]} is not on the realm's website (its tab icon and portal card): only a PNG, "
                           f"JPEG, WebP or GIF image is published there.")
        try:
            if image:
                yield from frontend.store_files(canister, [(path, image[0], image[1])], frontend.CUSTOM_HEADERS)
            else:
                yield from frontend.delete(canister, path)
        except Exception:  # noqa: BLE001  the frontend refused or ran out of cycles
            pass
    return refused


def unpublishable():
    """The image settings that are data URLs of no PNG, JPEG, WebP or GIF image."""
    realm = Realm["1"]
    return [field for field in PATHS
            if (getattr(realm, field) or "").startswith("data:") and not image_of(getattr(realm, field))]


def remove_unpublishable():
    """Clear the path of each image ``unpublishable`` names, which a release before this rule may have published there
    as it was (an SVG). A generator; an image that may stay is left as it is."""
    yield from publish({field: "" for field in unpublishable()})


def after_start():
    """At each start (setup.start), once a timer can call out: clear what ``unpublishable`` names, if anything."""
    if Realm["1"].frontend_canister_id and unpublishable():
        chain.set_timer(0, remove_unpublishable)
