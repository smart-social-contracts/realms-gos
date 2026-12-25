"""Realm-local time (realms-gos#503): which day it is in the realm's time zone, and where that day starts and ends.

Timestamps stay UTC nanoseconds everywhere. A day is a day number (core.civil), with ``civil_from_days`` giving
its date. The realm keeps the zone of its own ``Realm.timezone`` and nothing else: ``use`` reads its zone file from
the release's tz database (core.zones), parses it once and keeps the result in memory. Without one the realm's time
is UTC. ``add_period`` counts a Period on that clock (realms-gos#505).

The parsed zone is lost on upgrade, and a query discards what it loads, so ``use`` runs where the realm starts
(``setup.start``, in ``init`` and ``post_upgrade``) and where the time zone is set, never in a query. A change of
time zone applies from the moment it is made: nothing stored is UTC-dependent, so nothing is rewritten.
"""

from core import chain, civil, tzif, zones

NS = 1_000_000_000
DAY = 86400

_zone = tzif.UTC
_name = "UTC"  # the zone in memory, by name; None when it was loaded from bytes


def load(zone_file):
    """Use ``zone_file``, the raw bytes of a TZif file, as the realm's time zone; None goes back to UTC."""
    global _zone, _name
    _zone, _name = tzif.parse(zone_file) if zone_file else tzif.UTC, None


def use(name):
    """Use the bundled zone ``name`` (``UTC`` or an IANA name, see core.zones) as the realm's time zone. The zone
    file is parsed only when ``name`` is not the zone already in memory."""
    global _name
    if name != _name:
        load(zones.zone_file(name) if name != "UTC" else None)
        _name = name


def local_day(ns):
    """``(day, offset)``: the realm-local day of UTC timestamp ``ns`` and the UTC offset in seconds at that time."""
    seconds = ns // NS
    offset = _zone.offset(seconds)
    return (seconds + offset) // DAY, offset


def today():
    """The realm-local date, YYYY-MM-DD."""
    return "%04d-%02d-%02d" % civil.civil_from_days(local_day(chain.now() * NS)[0])


def day_bounds(day):
    """``(start, end)`` in UTC ns of realm-local ``day``; the end is the start of the next day.

    A day lasts 23 or 25 hours when the clocks change in it."""
    return _day_start(day) * NS, _day_start(day + 1) * NS


def _day_start(day):
    """The first UTC second of ``day``. When the clocks change at midnight, midnight comes twice (the day starts
    at the first) or not at all (it starts at the change), so both offsets around it are tried."""
    midnight = day * DAY
    before, after = _zone.offset(midnight - DAY), _zone.offset(midnight + DAY)
    starts = [at for at in (midnight - before, midnight - after) if at + _zone.offset(at) == midnight]
    return min(starts) if starts else midnight - before


def add_period(ns, period, calendar):
    """``(day, start, end)``: the realm-local day reached by adding ``period`` to the local day of UTC timestamp
    ``ns``, as ``YYYY-MM-DD`` (the form ``Calendar`` writes), and the bounds of that day in UTC ns (``day_bounds``).

    Use ``start`` for a deadline that opens on the day ("at the earliest") and ``end``, the start of the next day, for
    one that closes with it ("by"): the last day counts in full (Ley 39/2015 Art. 30), so a silence that applies at the
    deadline is scheduled for ``end``, not ``start``.

    ``calendar`` does the counting, working days included (realms-gos#505), on the realm's own clock. Which clock
    counts is layered-codex.md §4.5: the capital's for a realm-wide matter, a quarter's for its own department, each in
    the canister whose zone it is. A count into a year the calendar has no entries for raises its LegislationError,
    naming the year: a guard that depends on the date denies.
    """
    # Reading the library's names compiles it (about 40M instructions for the calendar alone, measured on PocketIC):
    # that is paid when a codex first counts, not at every start of the realm, where this module is imported.
    from realms.legislation.calendar import format_day, parse_day

    today, _ = local_day(ns)
    reached = calendar.add(format_day(*civil.civil_from_days(today)), period)
    start, end = day_bounds(civil.days_from_civil(*parse_day(reached)))
    return reached, start, end


# ---- GGG's Date: a day in the realm's time zone, written YYYY-MM-DD (GGG 0.3.1). Realms GOS keeps a date as the
# second it starts or, for a day something is due by, the second after it ends (the start of the next day), so that
# whatever is due on a date is due until the end of that day and comparisons stay ``now < due``.

# The dates that are a day's start; every other date is a day something is due by, or lasts until, and is kept as
# the day's end.
STARTS = frozenset(("starts_at", "date_of_birth", "assessed_at", "published_at", "at"))
# The last day of a contract, which Realms GOS has always kept as that day's start: the procurement extension writes a
# contract's days as their starts and api.proposals.contracting reads its end as the day of that second. Read as an end,
# every stored contract would end a day early. A fiscal period's end is the start of the next day, as treasury reads it
# (starts_at <= t < ends_at). Each pair is a GGG record and its field.
LAST_DAYS = frozenset((record, "ends_at") for record in ("Contract", "ContractTerms", "ContractCreateArgs",
                                                          "ContractAmendArgs"))


def kept_as_start(field, record=""):
    """Whether the date ``field`` of GGG record ``record`` is kept as its day's start, not as the next day's."""
    return field in STARTS or (record, field) in LAST_DAYS


def day_number(text):
    """The day number of ``text``, a real date written ``YYYY-MM-DD``; ValueError for anything else."""
    if not (isinstance(text, str) and len(text) == 10 and text[4] == text[7] == "-"
            and (text[:4] + text[5:7] + text[8:]).isdigit()):
        raise ValueError(f"{text!r} is not a date written YYYY-MM-DD")
    year, month, day = int(text[:4]), int(text[5:7]), int(text[8:])
    days = civil.days_from_civil(year, month, day)
    if not 1 <= month <= 12 or civil.civil_from_days(days) != (year, month, day):
        raise ValueError(f"{text} is not a real date")
    return days


def date_seconds(text, field, record=""):
    """The second the date ``text`` is kept as, for the date ``field`` of GGG record ``record``: its start for one
    ``kept_as_start``, else the start of the next day."""
    start, end = day_bounds(day_number(text))
    return (start if kept_as_start(field, record) else end) // NS


def date_text(seconds, field, record=""):
    """The date, YYYY-MM-DD, that the second ``seconds`` keeps for the date ``field`` of GGG record ``record``
    (``date_seconds``'s inverse). A day kept as its end is the day before that second."""
    day, _ = local_day((int(seconds) - (0 if kept_as_start(field, record) else 1)) * NS)
    return "%04d-%02d-%02d" % civil.civil_from_days(day)
