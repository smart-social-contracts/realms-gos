"""A member's picture: a data URL of a small JPEG, PNG or WebP, checked by its bytes (api.members keeps it).

The browser crops a picture to a square of 256 pixels and encodes it before it sends it, so the realm never decodes an
image: it reads the format and the size from the first bytes and refuses everything else. An SVG is text that can carry
script and links, so it is never a picture. Nor is an image whose header claims more than ``MAX_SIDE`` pixels a side:
a small file can unpack to a huge one, and every member's browser that shows it would.
"""
import base64

from core.db import Fail

# A 256-pixel picture is 10 to 25 KB as WebP or JPEG, so 40 KiB leaves room for a PNG; base64 makes it 54,616 characters.
# The canister's base64 is Python: checking a 30 KB picture costs about 180 million instructions.
MAX_BYTES = 40 * 1024
MAX_SIDE = 512
LONGEST_PREFIX = len("data:image/jpeg;base64,")
MAX_TEXT = LONGEST_PREFIX + 4 * -(-MAX_BYTES // 3)
# What User.avatar holds for a picture the realm keeps: this prefix and 8 hex digits of a fingerprint of the picture
# (``reference``). A page reads the picture itself with user_picture; a new picture gives a new reference, which tells a
# browser that its copy is old.
REFERENCE = "picture:"
JPEG_FRAMES = set(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}  # the start-of-frame markers, which hold the size
BASE64_DIGITS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/")


def is_data_url(value):
    return value.startswith("data:")


def reference(data_url):
    """The reference of the picture ``data_url``. Its fingerprint is Python's own ``hash``, not sha256: the canister's
    hashlib is Python too, and hashing a 30 KB picture with it costs 3.4 billion instructions. A reference only has to
    tell a picture from the one before it. The canister's ``hash`` has 32 bits (wasm32), so CPython's is cut to them."""
    return REFERENCE + format(hash(data_url) & 0xFFFFFFFF, "08x")


def check(data_url):
    """Refuse ``data_url`` unless it is a base64 data URL of a JPEG, PNG or WebP of at most ``MAX_BYTES`` and
    ``MAX_SIDE`` pixels a side, whose bytes are of the type it declares."""
    if len(data_url) > MAX_TEXT:
        raise Fail(f"the picture is above {MAX_BYTES // 1024} KiB: the realm keeps a small picture of 256 pixels")
    declared, _, payload = data_url.partition(",")
    raw = decoded(payload)
    if not declared.endswith(";base64") or not raw:
        raise Fail("the picture is not a base64 data URL of an image")
    kind = image_type(raw)
    if kind is None:
        raise Fail("the picture is no JPEG, PNG or WebP image")
    if declared != f"data:{kind};base64":
        raise Fail(f"the picture says it is {declared[5:-7] or 'nothing'} but its bytes are {kind}")
    if len(raw) > MAX_BYTES:
        raise Fail(f"the picture is above {MAX_BYTES // 1024} KiB: the realm keeps a small picture of 256 pixels")
    size = image_size(kind, raw)
    if size is None:
        raise Fail(f"the picture's {kind} header gives no size")
    if max(size) > MAX_SIDE:
        raise Fail(f"the picture is {size[0]} by {size[1]} pixels; the realm keeps at most {MAX_SIDE} a side")


def decoded(payload):
    """The bytes ``payload`` encodes, b"" unless it is base64. The canister's base64 takes no ``validate`` and turns any
    character into bits, so the alphabet and the padding are checked here."""
    digits = payload.rstrip("=")
    if not payload or len(payload) % 4 or len(payload) - len(digits) > 2 or not set(digits) <= BASE64_DIGITS:
        return b""
    return base64.b64decode(payload)


def image_type(raw):
    if raw[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    return None


def image_size(kind, raw):
    """(width, height) as the header of an image of type ``kind`` gives them, None when it gives none."""
    if kind == "image/png":
        return png_size(raw)
    if kind == "image/webp":
        return webp_size(raw)
    return jpeg_size(raw)


def png_size(raw):
    if raw[12:16] != b"IHDR" or len(raw) < 24:
        return None
    return int.from_bytes(raw[16:20], "big"), int.from_bytes(raw[20:24], "big")


def webp_size(raw):
    """From the first chunk: lossy (VP8), lossless (VP8L), or extended (VP8X, which a picture with transparency is)."""
    chunk = raw[12:16]
    if chunk == b"VP8 " and raw[23:26] == b"\x9d\x01\x2a" and len(raw) >= 30:
        return int.from_bytes(raw[26:28], "little") & 0x3FFF, int.from_bytes(raw[28:30], "little") & 0x3FFF
    if chunk == b"VP8L" and raw[20:21] == b"\x2f" and len(raw) >= 25:
        bits = int.from_bytes(raw[21:25], "little")
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if chunk == b"VP8X" and len(raw) >= 30:
        return int.from_bytes(raw[24:27], "little") + 1, int.from_bytes(raw[27:30], "little") + 1
    return None


def jpeg_size(raw):
    """From the frame header, the first segment that gives the size; None if the scan starts before it."""
    i = 2
    while i + 4 <= len(raw) and raw[i] == 0xFF:
        marker = raw[i + 1]
        if marker == 0xFF:  # a fill byte before the marker
            i += 1
        elif marker == 0x01 or 0xD0 <= marker <= 0xD7:  # markers without a segment
            i += 2
        elif marker in JPEG_FRAMES:
            if i + 9 > len(raw):
                return None
            return int.from_bytes(raw[i + 7:i + 9], "big"), int.from_bytes(raw[i + 5:i + 7], "big")
        elif marker in (0xD9, 0xDA):  # the end of the image, or its scan: no frame header came first
            return None
        else:
            i += 2 + int.from_bytes(raw[i + 2:i + 4], "big")
    return None
