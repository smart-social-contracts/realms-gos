"""The rules of a layered codex's storage (docs/codices/layered-codex.md §9.1): its id, the texts of its chapters,
and the one install job at a time. The install task (§9.2) writes through these, and fetches a text by HTTPS with
``fetched`` and ``decoded``."""

import json

from core import chain
from core import sandbox
from core import surrogates
from core.db import Conflict, Fail, each, latest, next_id
from ggg import ChapterSource, InstallJob, Realm

MAX_CHAPTER = 256 * 1024  # bytes (§7)
# The replica counts a reply's headers and its framing against max_response_bytes, not only its body: room for them,
# so that a chapter of exactly 256 KB arrives. The body itself is held to the limit (``decoded``).
HEADROOM = 8 * 1024
# The characters a screen does not show as what they are, which no chapter or calendar holds, as
# realms.legislation.subset.HIDDEN_CHARACTERS lists them and says why. Written here too because the realm compiles the
# library only when an install checks a change list (a test keeps them equal).
HIDDEN_CHARACTERS = frozenset(map(chr, (
    *range(0x00, 0x09), *range(0x0B, 0x20), *range(0x7F, 0xA0),  # control characters, but \t and \n
    0x2028, 0x2029,  # line and paragraph separators
    0x00AD, 0x180E, 0x200B, *range(0x2060, 0x2065), 0xFEFF, *range(0xE0000, 0xE0080),  # invisible format characters
    0x061C, 0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x206A),  # bidirectional controls
)))  # fmt: skip


def canonical(value):
    """Sorted keys, no spaces, UTF-8 (§9.1)."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def checksum(text):
    """``sha256:`` and the hex digest of the text's UTF-8 bytes."""
    return "sha256:" + sandbox.sha256(text)


def codex_id(layers, layer_paths, chapters):
    """The id of the codex with these layers, layer paths and ``chapters`` (``{chapter id: {sha256, ...}}``): the
    checksum of the legislation it runs, which a change list's ``replaces`` names. Where and when the texts were
    fetched, and who vouched for them, are this realm's own history and stay out of it: a capital and its
    quarters, or two realms, that run the same legislation have the same id."""
    sums = {chapter: entry["sha256"] for chapter, entry in chapters.items()}
    return checksum(canonical({"layers": layers, "layer_paths": layer_paths, "chapters": sums}))


def store_chapter(sha256, text):
    """Keep the text of a chapter or of a ``calendar.json`` under ``sha256``, as ``store_text`` does. Refused besides: a
    text that holds a character that does not show as what it is (HIDDEN_CHARACTERS), which no chapter or calendar
    holds."""
    if not HIDDEN_CHARACTERS.isdisjoint(text):
        char = next(char for char in text if char in HIDDEN_CHARACTERS)
        named, hint = (", a carriage return,", "; its lines end with \\n alone, not \\r\\n") if char == "\r" else (",", "")
        raise Fail(f"{sha256} holds U+{ord(char):04X}{named} which does not show as what it is: no chapter or calendar "
                   f"holds one{hint}")
    return store_text(sha256, text)


def store_text(sha256, text):
    """Keep ``text``, a change list or a text ``store_chapter`` checked, under ``sha256``, once. Refused: a text above
    256 KB, and a text that is not the one ``sha256`` names."""
    if len(text.encode()) > MAX_CHAPTER:
        raise Fail(f"{sha256} is above {MAX_CHAPTER // 1024} KB")
    found = checksum(text)
    if found != sha256:
        raise Fail(f"the text is {found}, not {sha256}")
    return ChapterSource["sha256", sha256] or ChapterSource(sha256=sha256, source=text)


def own_source():
    """The realm's own source id (§7): set by the first layered codex that becomes active, from its own layer (the
    change list's ``realm``, which the vote approved), and fixed afterwards; None before that."""
    return ((Realm["1"].manifest_data or {}).get("legislation") or {}).get("source")


def remember_source(realm):
    row = Realm["1"]
    data = row.manifest_data or {}
    if (data.get("legislation") or {}).get("source") != realm:
        data["legislation"] = {**(data.get("legislation") or {}), "source": realm}
        row.manifest_data = data


def in_force_since():
    """When the codex in force took effect, seconds: its switch time T, or the revert that restored it. None before the
    realm recorded it."""
    return ((Realm["1"].manifest_data or {}).get("legislation") or {}).get("since")


def remember_in_force(at):
    row = Realm["1"]
    data = row.manifest_data or {}
    data["legislation"] = {**(data.get("legislation") or {}), "since": at}
    row.manifest_data = data


def of_extension(job):
    """Whether ``job`` installs an extension (``extension_install``), not a codex."""
    return "extension" in job.change_list


def live_job():
    """The codex's install job that is running or paused, if there is one. An extension's job holds no place: several
    run at once, and beside a codex's."""
    return next((job for status in ("running", "paused") for job in each(InstallJob, "status", status)
                 if not of_extension(job)), None)


def newest_job():
    """The latest install job of a codex, among the last hundred jobs."""
    return next((job for job in latest(InstallJob) if not of_extension(job)), None)


def start_job(proposal, change_list):
    """Begin the install of ``change_list`` (``{url, checksum}``) for ``proposal``. A codex's is refused while another is
    running or paused (a paused one waits for an admin, a staged one for its switch time, §9.2)."""
    if "extension" not in change_list and live_job() is not None:
        raise Conflict("an install is running")
    return InstallJob(id=next_id(InstallJob, "J"), proposal=proposal, change_list=change_list, started_at=chain.now())


def fetched(url, most):
    """``(status, body)`` of a GET of ``url`` by HTTPS outcall, for a body of at most ``most`` bytes; a call that fails
    is a Fail naming the URL."""
    try:
        return (yield from chain.http_get(url, most + HEADROOM))
    except Exception as e:  # a failed call is a plain Exception, as chain.call raises it
        raise Fail(f"{url}: {e}")


def decoded(url, status, body, most, is_json=False):
    """The text of a reply: a 200 of at most ``most`` bytes of UTF-8. A body that is JSON (``is_json``) must hold no lone
    surrogate once parsed; code (a chapter) is no JSON, and a ``"\\ud800"`` in it is an escape of Python's."""
    if status != 200:
        raise Fail(f"{url}: HTTP {status}")
    if len(body) > most:
        raise Fail(f"{url}: {len(body)} bytes is above {most // 1024} KB")
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        raise Fail(f"{url}: not UTF-8")
    if is_json and surrogates.json_holds(text):
        raise Fail(f"{url}: holds a lone surrogate (U+D800 to U+DFFF), which is not text")
    return text
