"""A change list (docs/codices/layered-codex.md §7) and the records that vouch for its chapters (§8): what the
install task checks before it fetches anything (``parse``, ``apply``) and once it has the records (``vouch``).

Plain data in, Fail out. Nothing here reads the database or calls a canister, so tests/ggg checks every rule
without a realm. ``layers_for`` turns the records the install task read (core.records) into what ``plan`` takes, and
``vouching`` says which record vouches for a release.
"""

import json

from core.db import Fail
from core.layered_codex import MAX_CHAPTER, canonical, checksum

KIND, FORMAT = "realms-gos/legislation-change", 1
MAX_CHAPTERS = 50
MAX_MIRRORS = 4  # every URL tried is an outcall the realm pays for
CALENDAR = "calendar"  # a layer's calendar.json is set under <source>/calendar (§7)
HEX = "0123456789abcdef"
URL_MAX = 2048  # characters of an address the realm fetches
URL_RULE = ("an https address: printable ASCII with no space or backslash, at most 2,048 characters, with a host and "
            "no user or password")


def https_address(url):
    """Whether ``url`` is an address the realm fetches (``URL_RULE``): it starts with ``https://``; every character is
    printable ASCII (0x21 to 0x7E) but the backslash, which a browser reads as a slash; it is at most ``URL_MAX``
    characters; and its host, the part after ``https://`` up to the first "/", "?" or "#", is not empty and has no "@",
    so names no user or password. The pages that show an install check the same (realms-extensions
    extensions/_shared/frontend/packages.ts, ``isHttps``), so an address reads the same to a voter and to the realm."""
    if not isinstance(url, str) or not url.startswith("https://") or len(url) > URL_MAX:
        return False
    if any(not 0x21 <= ord(ch) <= 0x7E or ch == "\\" for ch in url):
        return False
    host = url[len("https://"):]
    for end in "/?#":
        host = host.partition(end)[0]
    return bool(host) and "@" not in host


def parse(text):
    """The change list in ``text``, checked for shape and limits: its ``realm``, ``replaces``, ``set`` (each entry
    with its ``chapter`` id, the ``source`` in it, its ``urls``, the URL then its mirrors, its ``sha256`` as
    ``sha256:<hex>`` and its ``size``), ``remove``, ``release`` and ``summary``. A chapter of the release may give no
    URL and no size (``urls`` empty, ``size`` None): a realm serves its bytes, by checksum. An entry names no subject
    matter of its own: an install job stores entries across an upgrade, and the chapter id is in every version's."""
    try:
        data = json.loads(text, object_pairs_hook=no_repeats)
    except ValueError as e:
        raise Fail(f"the change list is not JSON: {e}")
    except RecursionError:
        raise Fail("the change list is nested too deep")
    if not isinstance(data, dict) or data.get("kind") != KIND or data.get("format") != FORMAT:
        raise Fail(f'the change list is not {{"kind": "{KIND}", "format": {FORMAT}}}')
    realm = data.get("realm")
    if not isinstance(realm, str) or not realm:
        raise Fail("realm names the realm's own source id")
    replaces = data.get("replaces")
    if replaces is not None and not isinstance(replaces, str):
        raise Fail("replaces is the active codex's checksum, or null")
    entries = data.get("set", [])
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        raise Fail("set is a list of chapters")
    if len(entries) > MAX_CHAPTERS:
        raise Fail(f"a change list sets at most {MAX_CHAPTERS} chapters, not {len(entries)}")
    release = data.get("release")
    if release is not None and not (isinstance(release, dict) and isinstance(release.get("source"), str)
                                    and isinstance(release.get("version"), str)):
        raise Fail('release is {"source": <source id>, "version": <version>}, or null')
    chapters = [_entry(e, release) for e in entries]
    names = [c["chapter"] for c in chapters]
    if len(set(names)) != len(names):
        raise Fail("set names a chapter twice")
    remove = data.get("remove", [])
    if not isinstance(remove, list) or not all(isinstance(r, str) for r in remove):
        raise Fail("remove is a list of chapter ids")
    both = sorted(set(names) & set(remove))
    if both:
        raise Fail(f"{both[0]} is both set and removed")
    summary = {} if data.get("summary") is None else data["summary"]
    if not isinstance(summary, dict) or not all(isinstance(v, str) for v in summary.values()):
        raise Fail('summary is {"<language>": "<text>"}')
    if not chapters and not remove and release is None:
        raise Fail("the change list changes nothing")
    return {"realm": realm, "replaces": replaces, "set": chapters, "remove": remove, "release": release,
            "summary": summary}


def names_release(args):
    """Whether ``codex_install``'s ``args`` name a release of a layer from above (GGG's ``CodexSource.Release``:
    ``source`` and ``version``), not a codex package, which has a ``source`` too, with its ``manifest``."""
    return isinstance(args, dict) and "source" in args and "manifest" not in args


def names_change_list(args):
    """Whether ``codex_install``'s ``args`` name what is at an address, a change list or a package's list
    (core.packages): a ``checksum`` with its ``url``, or with no ``codex``, and no release. A url makes it so whatever
    else the arguments carry: a ``codex`` and a ``version`` beside it are what the package must be, and a change list
    with them is refused (api.installs.check_change_list)."""
    return (isinstance(args, dict) and "checksum" in args and not names_release(args)
            and ("url" in args or "codex" not in args))


def names_package(args):
    """Whether ``codex_install``'s ``args`` name a codex package of the file registry, ``codex`` and ``version``, with a
    ``checksum`` or without: then a checksum is the package's digest, not a change list's."""
    return isinstance(args, dict) and "codex" in args and not names_release(args) and not names_change_list(args)


def names_package_and_list(args):
    """Whether ``codex_install``'s ``args`` name a codex of the file registry (``codex``) and a ``url`` with no
    ``checksum``: the realm would install the codex of the registry and never read the url, so a reader shown the url
    would be told another install. Refused where it is filed (api.codex.filed_install) and when it is called with no vote
    behind it (api.codex.codex_install)."""
    return (isinstance(args, dict) and "codex" in args and "url" in args and "checksum" not in args
            and not names_release(args))


def names_both(args):
    """Whether ``codex_install``'s ``args`` name a release (``source`` and ``version``) and a change list (``url`` or
    ``checksum``) at once. The realm installs the release then (``names_release``) and never reads the change list,
    while a reader that tests the checksum first describes a change list: the voters would be told one install and the
    realm run another. Refused when the install is filed (api.codex.filed_install) and when it is called with no vote
    behind it (api.installs.start); a proposal stored before that runs as the release, as it always did."""
    return names_release(args) and ("checksum" in args or "url" in args)


DEPTH_MAX = 100  # levels of objects and arrays a package's list or a manifest may nest, the top one counted as 1


def nests_deeper_than(value, limit):
    """Whether the JSON ``value`` nests objects and arrays more than ``limit`` levels deep, the top one counted as 1.
    Read without recursion."""
    todo = [(value, 1)]
    while todo:
        item, level = todo.pop()
        if isinstance(item, (dict, list)):
            if level > limit:
                return True
            todo.extend((child, level + 1) for child in (item.values() if isinstance(item, dict) else item))
    return False


def read_json(text, what, depth=DEPTH_MAX):
    """``text``, a package's list or a manifest, parsed by the rules the realm and the pages that show an install share
    (docs/architecture/trust-and-registry.md, "What the realm reads"), or a Fail that names ``what``. Refused: text
    that is not JSON, a control character in a string and anything after the first value among them; a number that is
    not finite (``NaN``, ``Infinity``, ``-Infinity``, or one such as ``1e400`` whose value overflows); an object that
    gives a key twice, at any depth; and more than ``depth`` levels of objects and arrays (None: the caller checks the
    same limit, api.codex.MANIFEST_DEPTH). Bytes that are not UTF-8 and lone surrogates are refused where the text is
    decoded (core.layered_codex.decoded)."""
    def constant(name):
        raise Fail(f"{what} holds {name}, which is not a number JSON writes")

    def finite(lexeme):
        value = float(lexeme)
        if value != value or value in (float("inf"), float("-inf")):
            raise Fail(f"{what} holds the number {lexeme[:40]}, which is not finite")
        return value

    try:
        data = json.loads(text, object_pairs_hook=lambda pairs: no_repeats(pairs, what), parse_constant=constant,
                          parse_float=finite, strict=True)  # core.fastjson honours all four, as CPython's json
    except Fail:
        raise
    except (ValueError, RecursionError) as e:
        raise Fail(f"{what} is not JSON: {str(e)[:200]}")
    if depth is not None and nests_deeper_than(data, depth):
        raise Fail(f"{what} nests lists or records more than {depth} levels deep")
    return data


def no_repeats(pairs, what="the change list"):
    """A JSON object whose keys are all different: one that repeats a key reads as its last value here and as its
    first in a tool that stops at the first, so what voters were shown could differ from what is installed. ``what``
    names the document in the refusal."""
    found = {}
    for key, value in pairs:
        if key in found:
            raise Fail(f"{what} repeats the key {key!r}")
        found[key] = value
    return found


def _entry(entry, release):
    chapter = entry.get("chapter")
    source, _ = chapter_id(chapter)
    sha256 = entry.get("sha256")
    if not isinstance(sha256, str) or len(sha256) != 64 or any(ch not in HEX for ch in sha256):
        raise Fail(f"{chapter}: sha256 is 64 hex digits")
    served_by_a_realm = release is not None and source == release["source"] and not {"url", "mirrors", "size"} & set(entry)
    urls, size = ([], None) if served_by_a_realm else (_urls(chapter, entry), _size(chapter, entry))
    return {"chapter": chapter, "source": source, "urls": urls, "sha256": "sha256:" + sha256, "size": size}


def _urls(chapter, entry):
    """The chapter's URL, then its mirrors."""
    mirrors = entry.get("mirrors") or []
    if not isinstance(mirrors, list):
        raise Fail(f"{chapter}: mirrors is a list of URLs")
    if len(mirrors) > MAX_MIRRORS:
        raise Fail(f"{chapter}: at most {MAX_MIRRORS} mirrors, not {len(mirrors)}")
    urls = [entry.get("url")] + mirrors
    for url in urls:
        if not https_address(url):
            raise Fail(f"{chapter}: a chapter is fetched from {URL_RULE}, not {str(url)[:200]!r}")
    return urls


def _size(chapter, entry):
    size = entry.get("size")
    if isinstance(size, bool) or not isinstance(size, int) or not 0 < size <= MAX_CHAPTER:
        raise Fail(f"{chapter}: size is between 1 and {MAX_CHAPTER} bytes ({MAX_CHAPTER // 1024} KB)")
    return size


def library():
    """``realms.legislation``, loaded whole before any of its modules is used: in the realm, a bundled module runs
    when something first reads it, and the package's own import order is the one that resolves the imports between
    its modules (a submodule read first would run the package in the middle of its own load)."""
    import realms.legislation

    realms.legislation.plan  # noqa: B018  the read that runs the package
    return realms.legislation


def source_name(source):
    """``source``, a source id such as ``eu/es/vc``; a Fail if it is not one."""
    errors = library().LegislationError
    from realms.legislation.codex import source_id

    try:
        return source_id(source)
    except errors as e:
        raise Fail(str(e))


def subject_matter_name(subject_matter):
    """``subject_matter``, a subject matter id; a Fail if it is not one. The library's ``subject_matter_id`` has the
    rule: the shape of the id, never a list, so that an id reaching a file name or a published record is a plain,
    bounded name."""
    errors = library().LegislationError
    from realms.legislation.codex import subject_matter_id

    try:
        return subject_matter_id(subject_matter)
    except errors as e:
        raise Fail(str(e))


def chapter_id(chapter):
    """``(source, subject_matter)`` of the chapter id ``<source id>/<subject_matter>``: the subject matter is any id
    ``subject_matter_name`` accepts, which includes ``calendar``, the name a layer's calendar is set under."""
    source, _, subject_matter = (chapter if isinstance(chapter, str) else "").rpartition("/")
    try:
        source_name(source)
        subject_matter_name(subject_matter)
    except Fail as e:
        raise Fail(f"{chapter!r} is not a chapter id: {e}")
    return source, subject_matter


def apply(change_list, realm, active_id, own):
    """Step 2 (§9.2): the change list against this realm. ``realm`` is the realm's own source id, or None before its
    first layered install, which sets it (the vote approved it); ``active_id`` the active codex's id, or None;
    ``own`` the realm's own layer in the active codex,
    ``{"chapters": {subject_matter: sha256}, "calendar": sha256 or None}``. Returns the realm's source id and its own
    layer after the change, in the same shape."""
    if realm is None:
        realm = change_list["realm"]
    elif change_list["realm"] != realm:
        raise Fail(f"the change list is for {change_list['realm']}; this realm is {realm}")
    if change_list["replaces"] != active_id:
        raise Fail(f"stale change list: it replaces {change_list['replaces'] or 'no codex'}, "
                   f"the active codex is {active_id or 'none'}")
    release = change_list["release"]
    if release is not None and release["source"] == realm:
        raise Fail("the realm's own layer has no releases: its proposals are its record")
    if release is not None and change_list["remove"]:
        raise Fail("a release install changes nothing else: remove is empty")
    for entry in change_list["set"]:
        if entry["source"] == realm:
            continue
        if release is None:
            raise Fail(f"{entry['chapter']} is a layer from above: it is installed whole, as a release")
        if entry["source"] != release["source"]:
            raise Fail(f"{entry['chapter']} is not part of the release of {release['source']}")
    chapters, calendar = dict(own.get("chapters") or {}), own.get("calendar")
    for chapter in change_list["remove"]:
        source, subject_matter = chapter_id(chapter)
        if source != realm:
            raise Fail(f"remove {chapter}: only the realm's own layer, {realm}, may be emptied")
        if subject_matter == CALENDAR and calendar:
            calendar = None
        elif subject_matter in chapters:
            del chapters[subject_matter]
        else:
            raise Fail(f"remove {chapter}: the codex has no such chapter")
    for entry in change_list["set"]:
        if entry["source"] == realm:
            subject_matter = entry["chapter"].rpartition("/")[2]
            if subject_matter == CALENDAR:
                calendar = entry["sha256"]
            else:
                chapters[subject_matter] = entry["sha256"]
    return realm, {"chapters": chapters, "calendar": calendar}


def vouch(change_list, realm, relays, own, vouchers):
    """Step 4 (§9.2): the change list against the layers the new codex will have (§8), ``relays`` in the shape ``plan``
    takes, with ``realm`` and ``own`` as ``apply`` returned them. ``vouchers`` says, for each layer from above, the
    source whose record vouches for it (``layers_for``).

    A release install must be whole: ``set`` holds exactly the release's chapters as the record lists it, with the
    record's checksums. Returns the ``Plan`` and, for every chapter and
    calendar of the new codex, the source that vouches for it; the realm's own are the realm's."""
    legislation = library()
    try:
        planned = legislation.plan(realm, relays, own)
    except legislation.LegislationError as e:
        raise Fail(str(e))
    if change_list["release"] is not None:
        _whole(change_list, realm, _record(relays, change_list["release"]))
    vouchers = {**vouchers, realm: realm}
    return planned, {chapter: vouchers[item["source"]] for chapter, item in named(planned)}


def sources_of(record):
    """The layers a record lists, top to bottom, each once: the layers it relays, then its own."""
    found = []
    for release in record["releases"]:
        if release["source"] not in found:
            found.append(release["source"])
    return found


def listed(record, source, version):
    """The record's release of layer ``source``: the one of ``version`` if it lists it, else the newest it lists, or
    None for a layer it does not list. A relayed layer has the one release the record relays."""
    found = [r for r in record["releases"] if r["source"] == source]
    return next((r for r in found if r["version"] == version), found[-1] if found else None)


def layers_for(installed, records, release):
    """What ``plan`` takes (§8) for an install that leaves the layers from above as they are and, for a ``release``
    ``{source, version}``, brings one: ``{relays, vouchers, vouching}``. ``installed`` are the layers from above the
    active codex runs, top to bottom, as it runs them (``{source, version, chapters, calendar, vouched_by}``);
    ``records`` the sync sources' records that were read, ``{key, source, releases}`` each.

    The layers keep the order the active codex runs them in, whatever a record says: a layer the realm runs takes the
    place of its earlier release, a new one goes right after the last layer the vouching record lists above it (or
    before the first it lists below it), and a record that puts two of the layers the other way round than the realm
    runs them is refused. They go to ``plan`` as one record, named by its last layer. Without a release nothing from
    outside is needed, and no record is read. A layer that no record lists (its link has ended) stays like the others."""
    layers = {layer["source"]: layer for layer in installed}
    vouchers = {layer["source"]: layer["vouched_by"] for layer in installed}
    order, found = list(layers), None
    if release is not None:
        found = vouching(records, release)
        order = _placed(order, release["source"], found)
        for record in records:
            _agrees(record, order)
        layers[release["source"]], vouchers[release["source"]] = found["release"], found["by"]
    relay = {"source": order[-1], "layers": [_plain(layers[source]) for source in order]} if order else None
    return {"relays": [relay] if relay else [], "vouchers": vouchers, "vouching": found}


def _plain(release):
    """A release as ``plan`` takes it (§8): its source, version, chapters and calendar."""
    return {key: release.get(key) for key in ("source", "version", "chapters", "calendar")}


def _placed(order, source, found):
    """``order``, the layers the realm runs, with the layer ``source`` the vouching record ``found`` lists: where it is
    already, or in the one place that record gives it: right after the last layer it lists above ``source`` and right
    before the first it lists below it. A layer that the record puts in neither relation lies between them and has no
    order against ``source``, which §3.3 refuses. A record that puts ``source`` below a layer the realm runs below the
    layers it puts it above contradicts the realm's order: ``_agrees`` refuses it, naming both."""
    if source in order:
        return order
    at = found["order"].index(source)
    above = [order.index(s) for s in found["order"][:at] if s in order]
    below = [order.index(s) for s in found["order"][at + 1:] if s in order]
    low = max(above) + 1 if above else 0
    high = min(below) if below else len(order)
    if low < high:
        raise Fail(f"the record of {found['by']} does not put {source} in order against {', '.join(order[low:high])}: "
                   f"layers that no record puts in order are refused (§3.3)")
    return order[:low] + [source] + order[low:]


def _agrees(record, order):
    """Refuse a record that puts two of the layers in ``order`` the other way round than the realm runs them."""
    listed_here = [source for source in sources_of(record) if source in order]
    for at, above in enumerate(listed_here):
        for below in listed_here[at + 1:]:
            if order.index(above) > order.index(below):
                raise Fail(f"the record of {record['source']} puts {above} above {below}, and this realm runs "
                           f"{below} above {above}")


def vouching(records, release):
    """The record that vouches for ``release`` ``{source, version}``: its publisher's, when the realm syncs from the
    publisher directly, else the first record that lists it (the order the links come in). Returns ``{key, by,
    release, order}``: the sync source's key, its layer, the release as it lists it, and the layers it lists, top to
    bottom. Refused: a release no record lists, and two records that list different releases of its layer, which only
    the realm's own legislation may choose between (§9.2 step 4)."""
    source, version = release["source"], release["version"]
    holders = [(r, listed(r, source, version)) for r in records]
    holders = [(record, entry) for record, entry in holders if entry is not None]
    if not holders:
        raise Fail(f"no sync source relays {source}: a layer from above comes through a link")
    exact = [(record, entry) for record, entry in holders if entry["version"] == version]
    if not exact:
        record, entry = holders[0]
        raise Fail(f"the record of {record['source']} relays {source} {entry['version']}, not {version}")
    record, entry = next((held for held in exact if held[0]["source"] == source), exact[0])
    for other, theirs in holders:
        if _plain(theirs) != _plain(entry):
            differ = (f"{entry['version']} and {theirs['version']}" if entry["version"] != theirs["version"]
                      else f"{version} with different checksums")
            raise Fail(f"{source}: sync sources {record['source']} and {other['source']} relay different releases "
                       f"({differ}). The realm's own legislation chooses which one it installs; until it does, the "
                       f"install is refused (layered-codex.md §9.2 step 4)")
    return {"key": record["key"], "by": record["source"], "release": entry, "order": sources_of(record)}


def layer_checksum(release):
    """The checksum of a layer as a follower reports it (GGG's ``ReportedLayer``, §11.8): of ``_plain`` as canonical
    JSON, with no calendar written ``""`` as ``legislation_releases`` publishes it (the follower reads it as None). The
    release a follower runs and the entry of a record that lists it have the same, so a sync source finds the layer by
    it in its own record."""
    return checksum(canonical({**_plain(release), "calendar": release.get("calendar") or ""}))


def of_release(realm, replaces, release):
    """The change list of a "Propose install" (§11.4), as ``parse`` returns one: ``release``, as the record that vouches
    for it lists it, installed whole, and the realm's own layer, ``realm``, unchanged. ``replaces`` is the active
    codex's id. Its chapters have no URLs and no size: their bytes come from the capital that vouches for them, by
    checksum, or are stored already (§9.2 step 3)."""
    source = release["source"]
    chapters = {f"{source}/{subject_matter}": sha for subject_matter, sha in release["chapters"].items()}
    if release.get("calendar"):
        chapters[f"{source}/{CALENDAR}"] = release["calendar"]
    entries = [{"chapter": chapter, "source": source, "urls": [], "sha256": sha, "size": None}
               for chapter, sha in sorted(chapters.items())]
    return {"realm": realm, "replaces": replaces, "set": entries, "remove": [],
            "release": {"source": source, "version": release["version"]}, "summary": {}}


def whole(own):
    """The change list of a quarter that runs no codex and takes its capital's whole (api.propagation.bring), as
    ``parse`` returns one: it replaces no codex and sets ``own``, the capital's own layer ``{source, chapters: {subject
    matter: sha256}, calendar}``; the layers from above come with the capital's message. Its chapters have no URLs and
    no size: a quarter takes every byte from its capital, by checksum."""
    if not (isinstance(own, dict) and isinstance(own.get("chapters"), dict)):
        raise Fail("own is {source, chapters: {subject matter: sha256}, calendar}")
    source = source_name(own.get("source"))
    sums = dict(own["chapters"])
    if own.get("calendar") is not None:
        sums[CALENDAR] = own["calendar"]
    entries = []
    for subject_matter, sha256 in sorted(sums.items()):
        chapter = f"{source}/{subject_matter}"
        chapter_id(chapter)
        if not (isinstance(sha256, str) and sha256.startswith("sha256:") and len(sha256) == 71
                and all(ch in HEX for ch in sha256[7:])):
            raise Fail(f"{chapter}: sha256 is sha256:<64 hex digits>")
        entries.append({"chapter": chapter, "source": source, "urls": [], "sha256": sha256, "size": None})
    return {"realm": source, "replaces": None, "set": entries, "remove": [], "release": None, "summary": {}}


def named(planned):
    """``(chapter id, plan entry)`` of every chapter and calendar of ``planned``, chapters first."""
    return [(f"{c['source']}/{c['subject_matter']}", c) for c in planned.chapters] + [
        (f"{c['source']}/{CALENDAR}", c) for c in planned.calendars]


def _record(relays, release):
    """The release as the record that relays its source lists it (every record agrees, or ``plan`` refused)."""
    for relay in relays:
        for listed in relay["layers"]:
            if listed["source"] == release["source"]:
                if listed["version"] != release["version"]:
                    raise Fail(f"the record of {relay['source']} relays {release['source']} {listed['version']}, "
                               f"not {release['version']}")
                return listed
    raise Fail(f"no sync source relays {release['source']}: a layer from above comes through a link")


def _whole(change_list, realm, listed):
    source = listed["source"]
    expected = {f"{source}/{d}": sha for d, sha in listed["chapters"].items()}
    if listed.get("calendar"):
        expected[f"{source}/{CALENDAR}"] = listed["calendar"]
    given = {e["chapter"]: e["sha256"] for e in change_list["set"] if e["source"] != realm}
    if set(given) != set(expected):
        raise Fail(f"a release is installed whole: {source} {listed['version']} is "
                   f"{', '.join(sorted(expected)) or 'no chapters'}; the change list sets "
                   f"{', '.join(sorted(given)) or 'none of them'}")
    for chapter in sorted(expected):
        if given[chapter] != expected[chapter]:
            raise Fail(f"{chapter}: the record says {expected[chapter]}, the change list {given[chapter]}")
