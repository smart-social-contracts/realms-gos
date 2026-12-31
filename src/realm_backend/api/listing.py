"""What a realm tells the outside about itself: its counts, and its listing in the realm registries that list it.

``realm_numbers`` is the realm's own count of its members, proposals and votes, how many members acted lately, its
departments, its zones, and its open tenders and court cases. It is public, and the public dashboard shows it: nothing
in it is personal (a count, a department's name, a zone the realm defined).
A demo realm of a test build may show a head count of its own instead of the members it counts, for a city
whose people are no rows (``Realm.demo_population``, core.build_variant.population); ``realm_numbers`` then says so
(``members_simulated``) and gives the count too (``members_counted``). The registry's listing takes the head count.

A realm registry lets only the realm change the figures of its own listing (gos-as-a-service ``publish_listing``), so a realm
that never publishes leaves the portal showing it as it was made: no members and no logo (realms-gos#736). The realm
publishes, and what that costs is bounded:

- Never on a join. A realm publishes when it launches, when it is told a registry (``host_registry``, ``realm_register``),
  and from one timer that looks once a day (``DAY``) and calls a registry only if the figures it holds now differ from the
  ones that registry last took. A realm that has not changed makes no call, and a busy one makes one a day to each
  registry. The call costs the realm a few million cycles, and the registry one update. A look reads every zone the realm
  defined, some 1.5 million instructions a zone.
- Only what the registry takes: the name, the members, the stage, whether the realm is ``unlisted`` (kept off the
  registry's directory and globe, Realm.unlisted, when it is true or that registry has taken it before:
  ``unlisted_for``) and an https logo and background (the registry refuses any other). A realm keeps its images as
  data URLs, and a portal finds those on the realm's frontend instead (core.frontend_branding). ``last_activity_at`` is
  the time of the last change in those figures, never the clock's, so it is not one of the figures that are compared.
- The zones the realm defined, which put it on the registry's globe: each one's h3 cell and name, never a member's home
  cell and never how many live in a zone (``zones``).
- A quarter publishes nothing: its capital is the listing, with the members of every quarter.
- A registry that refuses, or does not answer, is told again at the next look, and what it said is kept in
  ``manifest_data["listing"]``.
"""

import json

from api import assets, quarters
from core import build_variant, chain, sandbox
from core.db import Fail, page
from core.op import EVENTS_KEPT, op
from ggg import Case, Department, Event, Member, Proposal, Realm, Registry, Tender, Vote

DAY = 86400
ACTIVE_DAYS = 30  # "how active" the members are: those who acted in this many days
# The instructions a message may have run before the active count stops reading the audit log: a billion short of the 5
# billion a query may run, for the reply. realm_numbers counts the active members last, so the rest of the read is in it.
ACTIVE_UNTIL = 4_000_000_000
FIRST = 120  # seconds from the start of the canister to its first look; its id adds up to SPREAD, so that realms do not call together
SPREAD = 600
NAME_MAX, LOGO_MAX, ZONE_NAME_MAX = 128, 512, 80  # the longest a registry takes (LOGO_MAX: either image's URL)
ZONES_MAX = 1000  # the most zones a registry takes: it refuses a listing with more
HEX = frozenset("0123456789abcdef")
MAX_REGISTRIES = 10
KEY = "listing"
# Whether this heap has armed the look. Timers do not survive an upgrade, which empties the heap too.
_timer = {"armed": False}


def counted():
    """The active members of the realm and of its quarters, as ``quarter_directory`` shows them."""
    return sum(int(row["population"]) for row in quarters.directory())


def members():
    """The members the realm shows: the ones it counts, or a demo realm's head count (core.build_variant.population)."""
    return build_variant.population(Realm["1"], counted())


@op(None, read=True, public=True)
def realm_numbers(c, args):
    """The realm's counts, for anyone: its ``members`` (the active ones, in all its quarters), its ``proposals``,
    ``proposals_open`` (in their vote) and ``votes``; ``active``, the members who acted in the last ACTIVE_DAYS days, and
    ``active_since``, how far back that count reaches (every one of the latest EVENTS_KEPT events is in the audit log, and a query
    runs a bounded number of instructions, so a busy realm's reaches less far); its ``departments`` (``name``,
    ``description``); the ``zones`` it defined, as a registry shows them; its ``tenders_open`` (calls open for bids) and
    its court ``cases``. A demo realm that shows a head count of its own (``demo_population``) gives it as ``members``,
    with ``members_simulated`` true and the members it counts as ``members_counted``. The active count comes last: it
    reads as far back as the instructions the rest left allow (``acted_lately``)."""
    real = counted()
    shown = build_variant.population(Realm["1"], real)
    out = {"members": shown, "proposals": Proposal.count(), "votes": Vote.count(),
           "proposals_open": Proposal.count_by("status", "voting"),
           "departments": [{"name": d.id, "description": d.description} for d in every(Department)],
           "zones": zones(), "tenders_open": sum(1 for t in every(Tender) if t.status == "open"),
           "cases": Case.count()}
    if shown != real:
        out.update(members_counted=real, members_simulated=True)
    out["active"], out["active_since"] = acted_lately()
    return out


def every(cls):
    """Every row of ``cls``, a page at a time: a realm has few departments and calls."""
    args = {"from": 1}
    while args["from"]:
        rows, args["from"] = page(cls, args)
        yield from rows


def acted_lately():
    """How many members acted in the last ACTIVE_DAYS days, and since when the count tells: the cut-off, or the time of
    the oldest event it read when it does not reach that far. A member acted when an operation ran for them (``user``).

    It reads the audit log from the newest event back, and stops at the cut-off, after the
    latest EVENTS_KEPT events, which the log always holds, or once the message has run ACTIVE_UNTIL instructions: a busy realm's count then reaches less
    far back, and says so, where the read used to fail. What it reads is bounded per event too: the stored row, not an
    Event built from it, and each user's membership once (``is_member``). Measured on the local capital of 85 quarters,
    2 Dec 2026: an Event built from its row costs about 2.1 million instructions, the row alone 0.33 million, and
    ``Member[user]`` 0.8 million; the 2,000 events read as Events, with a check per event, took 4.7 billion and the
    whole read ran out of a query's 5 billion."""
    cutoff = chain.now() - ACTIVE_DAYS * DAY
    db, kind = Event.db(), Event.get_full_type_name()
    newest = Event.max_id()
    seen, active, since = set(), 0, None
    for i in range(newest, max(newest - EVENTS_KEPT, 0), -1):
        if chain.instructions() > ACTIVE_UNTIL:
            return active, chain.now() if since is None else since
        row = db.load(kind, str(i))
        if row is None:
            continue
        at = int(row.get("at") or 0)
        if at < cutoff:
            return active, cutoff
        since = at
        user = row.get("user") or ""
        if user and user not in seen:
            seen.add(user)
            active += is_member(user)
    return active, cutoff if since is None else max(since, cutoff)


def is_member(principal):
    """Whether ``Member[principal]`` finds a member, from the stored keys alone: a row whose id is ``principal``, or one
    the alias of its ``id`` names. No Member is built."""
    db, kind = Member.db(), Member.get_full_type_name()
    if db.load(kind, principal) is not None:
        return True
    row_id = db.load(Member._alias_key(), principal)
    return bool(row_id) and db.load(kind, row_id) is not None


def figures():
    """What the realm shows every registry of itself; the registry keeps what is left out. ``unlisted`` depends on what
    each registry took before, and ``publish`` adds it (``unlisted_for``)."""
    realm = Realm["1"]
    shown = {"name": (realm.name or "")[:NAME_MAX], "users_count": members(), "stage": realm.status, "zones": zones()}
    for field, key in (("logo_url", "logo"), ("background_image_url", "background")):
        url = getattr(realm, field) or ""
        if url.startswith("https://") and len(url) <= LOGO_MAX:
            shown[key] = url
    return shown


def unlisted_for(last):
    """``unlisted`` as one registry is told it, given what that registry took last (``last``): ``{"unlisted": ...}``,
    or nothing, and the registry keeps what it holds. True always goes, and so does false once the registry has taken
    the key, so a realm listed again says so. A realm upgraded from a release without the setting (v0.8.1 and earlier)
    holds false and never sent the key, while its registry may hold the true its installer registered it with, which
    that release refused to keep: sending that false would put it on the directory and the globe with no vote."""
    unlisted = bool(Realm["1"].unlisted)
    return {"unlisted": unlisted} if unlisted or "unlisted" in last else {}


def zones():
    """The zones the realm defined, as the registry's globe paints them: each one's h3 cell and name. No count of who
    lives in a zone, since a small count singles out a person (``quarters.zones_of``), and never a member's home cell,
    which is personal. Only ids the registry takes as h3 cells, and no more zones than it takes: it refuses the whole
    listing for one it does not."""
    cells = sorted((z for z in assets.defined_zones() if is_h3(z.id)), key=lambda z: z.id)
    return [{"h3_index": z.id, "name": (z.name or "")[:ZONE_NAME_MAX]} for z in cells[:ZONES_MAX]]


def is_h3(zone_id):
    """Whether the registry takes ``zone_id`` as an h3 cell: 15 or 16 hex digits, in either case."""
    return 15 <= len(zone_id) <= 16 and set(zone_id.lower()) <= HEX


def kept_as(shown):
    """What the realm keeps of the figures it sent, to compare with the next: the zones as their checksum, since a
    thousand of them would fill the realm's ``manifest_data``, where it keeps them."""
    return {**shown, "zones": sandbox.sha256(json.dumps(shown["zones"], sort_keys=True))}


def listed():
    """Whether the realm tells registries about itself: once it has launched (a realm in setup has no stage a registry
    knows), and never a quarter, which is listed through its capital."""
    return Realm["1"].status != "setup" and not quarters.federated()


def registries():
    return [row.id for row in page(Registry, {"count": MAX_REGISTRIES})[0]]


def kept():
    """What the realm last told each registry (``sent``), when (``at``) and what that registry answered (``error``)."""
    return (Realm["1"].manifest_data or {}).get(KEY, {})


def keep(registry, **fields):
    realm, told = Realm["1"], kept()
    realm.manifest_data = {**realm.manifest_data, KEY: {**told, registry: {**told.get(registry, {}), **fields}}}


def publish():
    """Tell each registry that lists the realm what it holds now, unless that is what it took last. A generator."""
    if not listed():
        return
    shown = figures()
    held = kept_as(shown)
    for registry in registries():
        last = kept().get(registry, {}).get("sent") or {}
        unlisted = unlisted_for(last)
        if last == {**held, **unlisted}:
            continue
        try:
            reply = yield from chain.call_text(registry, "listing_publish",
                                               json.dumps({**shown, **unlisted, "last_activity_at": chain.now()}))
            said = json.loads(reply or "{}")
            error = "" if said.get("success") else str(said.get("error"))[:300]
        except Exception as e:  # noqa: BLE001  a registry that is down, or has no such method: the next look tells it again
            error = str(e)[:300]
        keep(registry, at=chain.now(), error=error, **({} if error else {"sent": {**held, **unlisted}}))


def publish_soon():
    """Publish in a message of its own: whoever asked does not wait for a registry."""
    chain.set_timer(0, publish)


def join(registry):
    """A registry lists this realm: the realm keeps its listing there up to date from now on, and publishes it at once."""
    if not chain.is_principal(registry):
        raise Fail(f"registry is the canister id of a realm registry, not '{registry}'")
    if Registry["id", registry] is None:
        Registry(id=registry, principal_id=registry, description=Realm["1"].name)
    publish_soon()


def resume():
    """Arm the daily look, unless it is armed. Timers do not survive an upgrade, so this runs when the canister starts
    (setup.start), and a realm upgraded onto this release publishes within minutes, not a day later."""
    if not _timer["armed"]:
        arm(FIRST + sum(chain.self_id().encode()) % SPREAD)


def arm(delay):
    _timer["armed"] = True
    chain.set_timer(delay, look)


def look():
    """The timer: arm the next look first, so that one that fails is not the last, then publish."""
    _timer["armed"] = False
    arm(DAY)
    yield from publish()
