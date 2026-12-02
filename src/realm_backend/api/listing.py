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
- Only what the registry takes: the name, the members, the stage and an https logo (the registry refuses any other, and the
  realm keeps its images as data URLs). ``last_activity_at`` is the time of the last change in those figures, never the
  clock's, so it is not one of the figures that are compared.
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
FIRST = 120  # seconds from the start of the canister to its first look; its id adds up to SPREAD, so that realms do not call together
SPREAD = 600
NAME_MAX, LOGO_MAX, ZONE_NAME_MAX = 128, 512, 80  # the longest a registry takes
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
    ``active_since``, how far back that count reaches (the audit log keeps the latest EVENTS_KEPT events, so a busy
    realm's reaches less far); its ``departments`` (``name``, ``description``); the ``zones`` it defined, as a registry
    shows them; its ``tenders_open`` (calls open for bids) and its court ``cases``. A demo realm that shows a head count
    of its own (``demo_population``) gives it as ``members``, with ``members_simulated`` true and the members it counts as
    ``members_counted``."""
    active, since = acted_lately()
    real = counted()
    shown = build_variant.population(Realm["1"], real)
    out = {"members": shown, "proposals": Proposal.count(), "votes": Vote.count(),
            "proposals_open": Proposal.count_by("status", "voting"), "active": active, "active_since": since,
            "departments": [{"name": d.id, "description": d.description} for d in every(Department)],
            "zones": zones(), "tenders_open": sum(1 for t in every(Tender) if t.status == "open"),
            "cases": Case.count()}
    if shown != real:
        out.update(members_counted=real, members_simulated=True)
    return out


def every(cls):
    """Every row of ``cls``, a page at a time: a realm has few departments and calls."""
    args = {"from": 1}
    while args["from"]:
        rows, args["from"] = page(cls, args)
        yield from rows


def acted_lately():
    """How many members acted in the last ACTIVE_DAYS days, and since when the audit log tells: the cut-off, or the time
    of its oldest event when it does not reach that far. A member acted when an operation ran for them (``user``)."""
    cutoff = chain.now() - ACTIVE_DAYS * DAY
    newest = Event.max_id()
    who, since = set(), cutoff
    for i in range(newest, max(newest - EVENTS_KEPT, 0), -1):
        e = Event[str(i)]
        if e is None:
            continue
        if e.at < cutoff:
            break
        since = e.at
        if e.user and Member[e.user]:
            who.add(e.user)
    else:
        return len(who), max(since, cutoff)
    return len(who), cutoff


def figures():
    """What the realm shows a registry of itself; the registry keeps what is left out."""
    realm = Realm["1"]
    shown = {"name": (realm.name or "")[:NAME_MAX], "users_count": members(), "stage": realm.status, "zones": zones()}
    logo = realm.logo_url or ""
    if logo.startswith("https://") and len(logo) <= LOGO_MAX:
        shown["logo"] = logo
    return shown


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
        if kept().get(registry, {}).get("sent") == held:
            continue
        try:
            reply = yield from chain.call_text(registry, "listing_publish",
                                               json.dumps({**shown, "last_activity_at": chain.now()}))
            said = json.loads(reply or "{}")
            error = "" if said.get("success") else str(said.get("error"))[:300]
        except Exception as e:  # noqa: BLE001  a registry that is down, or has no such method: the next look tells it again
            error = str(e)[:300]
        keep(registry, at=chain.now(), error=error, **({} if error else {"sent": held}))


def publish_soon():
    """Publish in a message of its own: whoever asked does not wait for a registry."""
    chain.set_timer(0, publish)


def join(registry):
    """A registry lists this realm: the realm keeps its listing there up to date from now on, and publishes it at once."""
    if not chain.is_principal(registry):
        raise Fail(f"registry is the canister id of a realm registry, not '{registry}'")
    if Registry[registry] is None:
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
