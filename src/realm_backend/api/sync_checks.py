"""The scheduled check of the sync sources (docs/codices/layered-codex.md §11.2, §11.6, §11.8).

From its first sync source on, the realm reads the record of each active one (core.records), one query per source,
every ``interval`` hours: 24 until the admins set another with ``codex_check_config``, and ``codex_check_now`` runs the
check at once. For each source it keeps on the link what it found: the realm's compliance against that record (core.
compliance), when, and the releases it could install from it. It logs the releases no check had found before
(``FoundRelease``), for the official journal, and reports to the capital of each realm it syncs from what it runs, a
``ReportedLayer`` per layer from above, its compliance against that source and its population. Each source is checked
on its own: one whose check fails, a record that cannot be read or is refused among the reasons, is ``unknown`` with
the reason, and the others are checked all the same. After every install and revert the flags are judged again from
the records kept.

Only the capital checks, as a quarter calls no other realm. Both operations are the admins' and reserved (§10.4): no
chapter hooks, guards or forbids them.
"""

from api import codex, installs, links, quarters
from core import chain, change_list, compliance, journal, records
from core import layered_codex as store
from core.db import Fail, each, first, page, put, view
from core.op import op
from ggg import FoundRelease, Realm, SourceRecord, SyncSource

HOUR = 3600
DEFAULT_INTERVAL, LEAST, MOST = 24, 1, 7 * 24  # hours between two checks
FOUND = ("source", "version", "published", "effective_from", "notes", "found_in", "found_at")
# The releases a check logs from one record, at most, and the most it logs ever from the records of one sync source (two
# whole records): each is a FoundRelease and an entry of the official journal, which are never removed.
FOUND_AT_ONCE, FOUND_PER_SOURCE = 100, 2 * records.MOST_RELEASES


# ---- When the realm checks


def settings():
    """``{interval, due}``, as the admins set them and the last check scheduled them, kept with the legislation."""
    return ((Realm["1"].manifest_data or {}).get("legislation") or {}).get("check") or {}


def remember(**values):
    row = Realm["1"]
    data = row.manifest_data or {}
    kept = data.get("legislation") or {}
    data["legislation"] = {**kept, "check": {**(kept.get("check") or {}), **values}}
    row.manifest_data = data


def interval():
    return settings().get("interval") or DEFAULT_INTERVAL


def schedule_view():
    return {"interval": interval(), "due": settings().get("due") or 0}


def schedule():
    """The next check, ``interval`` hours from now. One set before finds itself replaced when its time comes and does
    nothing, so the realm has one chain of checks."""
    seconds = interval() * HOUR
    due = chain.now() + seconds
    remember(due=due)
    chain.set_timer(seconds, lambda: scheduled(due))


def scheduled(due):
    """The check set for ``due``, unless another has replaced it. A generator."""
    if settings().get("due") == due:
        yield from check_and_schedule()


def check_and_schedule():
    """The next check scheduled first, so that one that fails leaves it set, then this one. A generator."""
    schedule()
    yield from check()


def arm():
    """The realm checks its sync sources from its first one on (api.links.sync_source_add)."""
    if not settings().get("due"):
        schedule()


def resume():
    """Timers do not survive an upgrade: the next check is set again for its time, at once if that has passed. A realm
    that had sync sources before it had checks starts them now."""
    due = settings().get("due")
    if due:
        chain.set_timer(max(due - chain.now(), 0), lambda: scheduled(due))
    elif first(SyncSource, "status", "active") is not None:
        schedule()


def valid_interval(args):
    hours = args.get("interval")
    if type(hours) is not int or not LEAST <= hours <= MOST:
        raise Fail(f"interval is a whole number of hours, from {LEAST} to {MOST}")


@op("realm.configure", check=valid_interval)
def codex_check_config(c, args):
    """Check the sync sources every ``interval`` hours (1 to 168; 24 until set), the next check that many hours from
    now; before the realm's first sync source the interval is only kept. The admins' setting, outside legislation: no
    chapter hooks, guards or forbids it. Returns ``interval`` and ``due``."""
    links.only_capital()
    remember(interval=args["interval"])
    if settings().get("due"):
        schedule()
    return schedule_view()


@op("realm.configure")
def codex_check_now(c, args):
    """Check the sync sources now, in the next message, and every ``interval`` hours from then. The admins' operation,
    outside legislation: no chapter hooks, guards or forbids it. ``codex_status`` shows what the check found."""
    links.only_capital()
    chain.set_timer(0, check_and_schedule)
    return {}


# ---- The check


def check():
    """Every active sync source checked, one after the other. A generator."""
    if quarters.federated():
        return
    for link in list(each(SyncSource, "status", "active")):
        try:
            yield from check_source(link.id)
        except Exception as e:  # noqa: BLE001  whatever fails for one source, the others are still checked
            failed(link.id, e)


def check_source(key):
    """Read the record of sync source ``key`` and keep what it says; report to its capital if it is a realm. A record
    that cannot be read, or is refused, raises Fail. A generator."""
    record = yield from records.read_record(key)
    link = SyncSource["id", key]
    link.checked_at, link.check_error = chain.now(), ""
    keep_found(record)
    judge(link, record)
    if links.is_realm(link):
        yield from report(key, compliance.of(link.compliance))


def failed(key, error):
    """The check of sync source ``key`` failed with ``error``: the realm's flag against it is ``unknown``, and why."""
    link = SyncSource["id", key]
    link.checked_at, link.compliance, link.check_error = chain.now(), compliance.valid("unknown"), str(error)[:300]


def layers_run():
    """The layers from above that the active codex runs, top to bottom (api.installs.installed_layers)."""
    return installs.installed_layers(codex.active(), store.own_source())


def running_layers():
    """The layers from above the realm runs, by source (``layers_run``), each with the time its publisher published the
    release (``published``): the one the codex kept at install, else, for a codex installed before it was kept, the one
    a check logged when it read that release in a record (``FoundRelease``, ``keep_found``), else None: a layer that no
    record can place against the releases it lists (core.compliance, §11.6)."""
    running = {}
    for layer in layers_run():
        published = layer["published"]
        if published is None:
            published = found_published(layer["source"], layer["version"])
        running[layer["source"]] = {**layer, "published": published}
    return running


def found_published(source, version):
    """When the publisher published release ``version`` of layer ``source``, as a check logged it when it read it in a
    record (``keep_found``), or None for a release no check has read."""
    found = FoundRelease['id', f"{source}@{version}"]
    return found.published if found is not None else None


def release_change(action):
    """How the release a proposal's ``action`` installs stands against the one the realm runs of that layer (§11.6), for
    the voters of a proposal and every reader of ``proposal_get``: ``{source, version, runs, published, runs_published,
    order, step_back}``. ``order`` is ``older`` (published strictly earlier than what the realm runs, and ``step_back``
    is true: installing it takes the realm back, whoever filed it and whatever the source lists), ``newer``, ``tied``
    or ``unknown`` (published at the same time, or a time that is not known: a note, no mark), or ``same`` (the release
    the realm runs now). None for an action that installs no release, and for a layer the realm runs none of."""
    args = action.get("args") if isinstance(action, dict) else None
    if not isinstance(args, dict) or action.get("op") != "codex_install" or not change_list.names_release(args):
        return None
    source, version = args.get("source"), args.get("version")
    layer = running_layers().get(source) if isinstance(source, str) and isinstance(version, str) else None
    if layer is None:
        return None
    published = found_published(source, version)
    order = "same" if layer["version"] == version else compliance.order_of(published, layer["published"])
    return {"source": source, "version": version, "runs": layer["version"], "published": published,
            "runs_published": layer["published"], "order": order, "step_back": order == "older"}


def judge(link, record):
    """The realm's flag against ``record``, the record of ``link``'s sync source, and what it could install from it."""
    running = running_layers()
    link.compliance = compliance.valid(compliance.judged(record, running, chain.now()))
    link.installable = compliance.installable(record, running)
    link.notes = compliance.notes(record, running)
    link.layer = record.get("source") or ""


def keep_found(record):
    """Log the releases of ``record`` that no check has found before, with the time it was read, and report each in the
    official journal (§9.6): in the order the record lists them, FOUND_AT_ONCE at most, the others at later checks, and
    none once the records of its sync source have given FOUND_PER_SOURCE, so that neither the rows nor the journal grow
    without end, whatever a source lists. A release that a record relaying its layer listed first takes, once, the
    times and notes that the record of its own layer gives (``placed_by_own_layer``): a relay does not set them for the
    layer's publisher. The journal keeps the first find."""
    room = min(FOUND_AT_ONCE, FOUND_PER_SOURCE - FoundRelease.count_by("found_in", record["key"]))
    for release in record["releases"]:
        key = f"{release['source']}@{release['version']}"
        found = FoundRelease["id", key]
        if found is None and room > 0:
            room -= 1
            found = FoundRelease(id=key, source=release["source"], version=release["version"],
                                 published=release["published"], effective_from=release["effective_from"],
                                 notes=release["notes"], found_in=record["key"], found_at=record["checked_at"])
            journal.release_found(found)
        elif found is not None and release["source"] == record["source"] and not placed_by_own_layer(found, record):
            put(found, published=release["published"], effective_from=release["effective_from"],
                notes=release["notes"], found_in=record["key"])


def placed_by_own_layer(found, record):
    """Whether the ``FoundRelease`` ``found`` has its figures from a record of its own layer: ``record``, or the record
    of the sync source it was found in, as that source's last check named its layer (``SyncSource.layer``)."""
    if found.found_in == record["key"]:
        return True
    link = SyncSource["id", found.found_in]
    return link is not None and link.layer == found.source


def population():
    """The realm's members: the capital's own, and those each of its quarters last reported."""
    return quarters.population() + sum(q.population for q in quarters.known())


def report(key, flag):
    """Tell the capital ``key`` what this realm runs, a ``ReportedLayer`` per layer from above, its ``flag`` against
    that source and its population (§11.8). A source that refuses it, such as one that has not accepted this realm,
    or does not answer, is told at the next check. A generator."""
    layers = [{"version": layer["version"], "checksum": change_list.layer_checksum(layer)} for layer in layers_run()]
    try:
        yield from records.ask_realm(key, "follower_report",
                                     {"layers": layers, "compliance": flag, "population": population()})
    except Fail:
        pass


def rejudge():
    """What the realm runs has changed, by an install or a revert (api.codex): its flag against each sync source is
    judged again from the record the last check kept, one source per message, as a record can be hundreds of
    kilobytes. A source whose record could not be read then stays ``unknown`` until a check reads it."""
    for link in each(SyncSource, "status", "active"):
        if compliance.of(link.compliance) != "unknown":
            chain.set_timer(0, lambda key=link.id: rejudge_source(key))


def rejudge_source(key):
    link, kept = SyncSource["id", key], SourceRecord["id", key]
    if link is not None and kept is not None and compliance.of(link.compliance) != "unknown":
        judge(link, {"source": kept.source, "releases": kept.releases})


# ---- What the checks found


def found():
    """What the last check found for each active sync source, as ``codex_status`` shows it."""
    return [{"source": link.id, "name": link.name, "compliance": compliance.of(link.compliance),
             "layer": link.layer, "checked_at": link.checked_at, "error": link.check_error,
             "installable": link.installable, "notes": link.notes}
            for link in each(SyncSource, "status", "active")]


@op(None, read=True, public=True, returns="releases")
def codex_releases_found(c, args):
    """The releases the checks of the sync sources have found, in the order found, ``count`` at a time (default 100, at
    most 500) from row ``from`` (default 1): each with its ``source``, ``version``, ``published`` and ``effective_from``
    times and ``notes``, as the record listed it, the sync source of that record (``found_in``: the first to list it, or
    the record of its own layer once that lists it) and when it was first found (``found_at``). What the official
    journal reports (§9.6). Returns ``releases`` and ``next``."""
    rows, nxt = page(FoundRelease, args)
    return {"releases": [view(row, *FOUND) for row in rows], "next": nxt}
