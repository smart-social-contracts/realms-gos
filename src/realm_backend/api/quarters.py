import hashlib
import json
import math

from core import chain
from core import compliance
from core import letters
from core import picture
from core import sandbox, sync_log
from api import assets, members, proposals
from core.db import Conflict, Fail, Forbidden, Unavailable, each, find, next_id, page, put, view
from core.ic_keys import TEST_NETWORKS
from ggg import (CensusRecord, Department, Forward, GuestUser, HomeQuarter, Human, LayeredCodex, Member, Proposal,
                 Quarter, Realm, Token, User, UserProfile, Zone)
from api import codex as runtime
from core.op import filing, op, run
from core.pending import quoted
from core.ratio import ONE, PERCENT

CAPACITY, TEST_CAPACITY, SCALE_AT = 2000, 10, 0.9
# The networks whose quarters are small by default, so that a test fills one fast. Not a demo's: a demo realm runs on
# mainnet, where each quarter is a canister paid in cycles, and shows quarters of full size.
SMALL_QUARTERS = tuple(n for n in TEST_NETWORKS if n != "demo")
GUEST = ["self.data_view", "realm.data_view"]
# A full sync (the first of a quarter after it starts) carries the whole directory, so a federation has a fixed most quarters.
MAX_QUARTERS = 500
# GGG 0.3.1 dropped splitting and merging, which nothing ever did: a quarter a release before 0.8.3 put in one of them
# is still listed, and still goes back to active, but none goes into them.
STATUSES = ("setup", "active", "suspended", "splitting", "merging")
CODEX_NAME_MAX = 256  # characters of the codex id and version a quarter reports
# A realm's stages (GGG's RealmStatus), as the realm keeps them: the ones a capital's settings may give its quarters.
STAGES = ("setup", "alpha", "beta", "production", "deprecation", "terminated")
MOVES = {"setup": {"active"}, "active": {"suspended"}, "suspended": {"active"}, "splitting": {"active"},
         "merging": {"active"}}
RULE = {"kind": "majority_of_quarters", "threshold": ONE // 2, "absent": "wait"}
# How long after a federal vote's deadline the capital takes its quarters' legs (``grace``), and how much longer a vote
# whose rule says ``absent: wait`` waits for the legs still missing (``wait_at_most``; null: for as long as it takes),
# unless the realm's rule says otherwise. A vote opened before a release kept them waits as its rule said, with the
# grace (api.federation.reporting_ends, waiting_ends).
GRACE, WAIT_AT_MOST, LONGEST = 24 * 3600, 7 * 86400, 365 * 86400
KINDS, ABSENT = ("majority_of_quarters", "majority_of_members"), ("wait", "no", "ignore")
FIELDS = ("id", "name", "index", "status", "population", "codex_id", "codex_version", "compliance", "last_sync")
# What of a directory row the quarters are told of when it changes. ``last_sync`` is left out: it moves at every sync, so a
# row that carried it would change at every sync, and the capital's own row of the quarter is the one that stays exact.
# ``population`` is told only once it has moved by POPULATION_STEP from the one the row last carried (``drifted``), and the
# rows sent to the quarters carry that one (``announced``), so that what a quarter shows is within a step of the truth:
# every quarter reports every hour, and no quarter acts on a population to the member.
NOTABLE = ("name", "index", "status", "codex_id", "codex_version", "compliance")
POPULATION_STEP = 100  # a quarter's population is told when it has moved by one in this many of the quarter's capacity
# Seconds between looks at the conductor while Casals builds a quarter quarter_add asked for.
ADOPT_EVERY = 60
INSTALL_AGAIN = 24 * 3600  # seconds after which an install that failed in a new quarter is tried again: once a day
# What adopt() does for a quarter Casals has built, in order.
ADOPTION = ("join", "configure", "register", "sync", "furnish", "launch")
# The canisters a quarter installs code from, which ``furnish`` gives it from its capital's own settings. The others of
# realm_configure_infrastructure (frontend, installer, baton, conductor, stand) are the quarter's own.
FURNISHED_INFRASTRUCTURE = ("file_registry_canister_id", "marketplace_canister_id")
# A quarter's own settings that the realm may also set for it by a realm-wide vote (quarter_configure). The capital
# sends them to the quarter in a federation_message of this topic, which only the capital's quarter_configure sends. A
# new quarter starts from its capital's where it still has the default, which means not yet chosen.
LOCAL = ("timezone", "welcome_message")
LOCAL_SETTINGS = "quarter.local_settings"
DEFAULTS = {"timezone": "UTC", "welcome_message": ""}
# Seconds between a quarter's catch-up syncs with its capital, which sets them (quarter_configure ``sync_every``). The
# capital pushes its synced settings when they change and a quarter syncs when it starts after an upgrade, so this only
# catches up what a quarter missed while it was down; each sync carries what changed on the capital since the last one
# (core.sync_log), which is almost nothing for a federation that was idle.
SYNC_EVERY, SYNC_MIN, SYNC_MAX = 3600, 3600, 7 * 24 * 3600
# A quarter that starts after an upgrade syncs within this many seconds, at a moment its canister id sets: the quarters
# of a federation upgraded together do not all call their capital in the same round.
RESUME_SPREAD = 120
# Whether this heap has armed the catch-up timer: one chain of them, armed again after an upgrade (resume).
_catch_up = {"armed": False}
# What a heap knows of its own syncs, not stored, so that it is gone with an upgrade: whether this quarter has synced since
# it started (its first sync is a full one), and when it last did.
_synced = {"since_start": False, "at": 0}
# Whether this heap has armed a report of a quarter that just filled (``report_if_full``): one at a time.
_full_report = {"armed": False}
# On a capital, whether the next report has it check if a new quarter is wanted, whatever the quarter reports: it starts
# true, and a change of the capacity or of auto-scaling (``quarter_configure``) sets it again.
_scale = {"check": True}
# The settings a capital keeps in sync for its quarters (the last section of this module), sent in messages of
# SETTINGS_TOPIC, which only the capital sends. ``network`` and ``can_test_mode`` are the capital's install facts, which
# no vote changes: a quarter runs on its capital's network and as its capital was installed (one that Casals builds is
# installed with neither), and they choose the threshold key it signs with (core.ic_keys) and whether a test build takes
# test settings and test proofs from it (build_variant.test_flags_allowed).
SYNCED = ("name", "manifesto", "terms", "logo_url", "background_image_url", "primary_color", "accounting_currency",
          "accounting_currency_decimals", "languages", "status", "identity_verifiers", "network", "can_test_mode",
          "email_senders", "email_epoch", "email_topics", "shared_tokens_json")
SYNCED_IMAGES = ("logo_url", "background_image_url")
SETTINGS_TOPIC = "realm.settings"
# The operations that set a synced field, as the action of a federal vote: only the capital replays such an action.
SETTING_OPS = ("realm_configure", "realm_configure_branding", "realm_configure_tokens", "realm_configure_trust_policy",
               "setup_step", "setup_launch", "realm_stage_set")
# manifest_data key on the capital: the sha256 of each image as it is now, so that a sync does not hash ~1 MB each time.
DIGESTS = "image_digests"


def realm():
    return Realm["1"]


def digest(data):
    return "sha256:" + hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def federated():
    """True on a quarter of someone else's federation; False on a capital or an independent realm."""
    r = realm()
    return r.is_quarter and not r.is_capital


def is_capital():
    """True on the capital of a federation: a realm with quarters of its own."""
    return realm().is_quarter and realm().is_capital


def capital():
    return realm().federation_realm_id if federated() else chain.self_id()


def of_this_realm(cid):
    """Whether ``cid`` is one of this realm's quarters: its capital, this canister, or a quarter its directory lists."""
    return cid in (capital(), chain.self_id()) or Quarter["id", cid] is not None


def population():
    """The active members here, but for those on the move to another quarter: that quarter counts them once it has
    taken them in."""
    return Member.count_by("status", "active") - sum(1 for m in on_the_move() if m.status == "active")


def codex():
    """The codex this realm runs, as ``id`` and ``version``. A layered codex has no version: its checksum names it and
    stands for both, so a quarter on another layered codex drifts."""
    x = runtime.active()
    if x is None:
        return {"id": "", "version": ""}
    if isinstance(x, LayeredCodex):
        return {"id": x.id, "version": x.id}
    return {"id": (x.manifest or {}).get("id", x.id.split("@")[0]), "version": x.version}


def capital_codex():
    return (realm().sync_state or {}).get("codex", {}) if federated() else codex()


def report_if_full():
    """On a quarter, once members were added: when that makes it full by its capital's measure (``scale_at``, which each
    sync answer carries) and its last report did not say so, sync with the capital now rather than at the next catch-up,
    up to an hour away. Until then the capital keeps sending joiners here and does not grow the next quarter. Once a
    report said it is full, more members do not report again: the catch-up carries them."""
    if not federated() or _full_report["armed"]:
        return
    state = realm().sync_state or {}
    at = int(state.get("scale_at") or 0)
    if at and population() >= at > int(state.get("reported") or 0):
        _full_report["armed"] = True
        chain.set_timer(0, report_full)


def report_full():
    """The sync ``report_if_full`` asked for. A sync that fails is tried again by the next members added, or by the
    catch-up; its error is kept as the catch-up's is."""
    _full_report["armed"] = False
    if not federated():
        return
    try:
        yield from sync()
        error = ""
    except Exception as e:  # noqa: BLE001  a capital that is down or upgrading
        error = str(e)[:300]
    remember(catch_up_error=error)


def joined():
    """Members were added to this realm, by a join or by an import: a capital checks whether it needs another quarter,
    a quarter whether it has just filled."""
    if federated():
        report_if_full()
    else:
        want_quarter()


def drifting(version):
    return version != capital_codex().get("version", "")


def report():
    mine = codex()
    return {"population": population(), "codex_id": mine["id"], "codex_version": mine["version"]}


def own_compliance():
    """This realm's own flag. The capital is compliant by definition; a quarter does not judge itself: its capital does,
    from what it reports (``propagation.judge``), and the quarter shows the flag it was given at its last sync."""
    if not federated():
        return compliance.valid("compliant")
    return (realm().sync_state or {}).get("compliance") or compliance.valid("unknown")


def me():
    """This realm's row of the directory. A quarter's name there is its label, the one its capital registered it under,
    which it learns at each sync: ``Realm.name`` is the realm's."""
    r, state = realm(), realm().sync_state or {}
    return {"id": chain.self_id(), "name": state.get("label", r.name) if federated() else r.name,
            "index": state.get("index", 0) if federated() else 0,
            "status": "setup" if r.status == "setup" else "active", "last_sync": _synced["at"], **report(),
            "compliance": own_compliance()}


def known():
    for status in STATUSES:
        yield from each(Quarter, "status", status)


def zones_held():
    """The zones of the realm that members live in here, each with how many: what a quarter reports to its capital,
    which places new members by it and tells no one else, since a small count singles out a person."""
    return assets.populated()


def zone_definition(z):
    return {"zone": z.id, "name": z.name, "kind": z.kind}


def zone_definitions():
    """The zones of the realm as ``zone_define`` takes them: what the capital sends its quarters, without a population."""
    return [zone_definition(z) for z in assets.defined_zones()]


def zones_of(cid):
    """The zones ``cid`` holds members of: this realm's own, or what the quarter last reported; None where this realm
    is a quarter and knows only itself. Only the capital's placement reads them. The decision is one of privacy: a small
    count singles out a person, so no reply carries one."""
    if cid == chain.self_id():
        return zones_held()
    return None if federated() else Quarter["id", cid].zones


def flagged(row):
    """A directory row with whether it is the capital's and whether its codex drifts from the capital's."""
    row["capital"], row["drifting"] = row["id"] == capital(), drifting(row["codex_version"])
    return row


def directory():
    return [flagged(row) for row in [me()] + [view(q, *FIELDS, "last_activity_at") for q in known()]]


def shown_population(q):
    """The population the row of quarter ``q`` shows the quarters: the one it last told, which is within a step of the
    quarter's own. A row that told none shows the quarter's own until the quarter reports (``drifted``): a row from before
    this release."""
    return q.told_population or q.population


def announced(q):
    """The row of quarter ``q`` as its capital sends it to the quarters, in a full answer and in a delta alike."""
    row = view(q, *FIELDS)
    row["population"] = shown_population(q)
    return flagged(row)


def published_rule():
    return {**RULE, "grace": GRACE, "wait_at_most": WAIT_AT_MOST, "window": proposals.window(),
            **(realm().manifest_data or {}).get("federation", {}).get("rule", {})}


def capacity():
    """The members one quarter takes: the realm's own figure, else its network's default."""
    r = realm()
    return int((r.manifest_data or {}).get("scaling", {}).get("quarter_capacity")
               or (TEST_CAPACITY if r.network in SMALL_QUARTERS else CAPACITY))


def scale():
    """Quarter populations against the capacity per quarter; whether a new quarter is ``wanted``; ``in_flight`` once
    one is proposed or being built, and the ``pending`` one Casals is building."""
    r, n = realm(), capacity()
    pops = {row["id"]: row["population"] for row in directory()}
    at = scale_at(n)
    return {"populations": pops, "capacity": n, "scale_at": at, "enabled": r.auto_scale_enabled,
            "wanted": r.auto_scale_enabled and emptiest_open() >= at,
            "in_flight": r.scale_in_flight, "requested_at": r.scale_requested_at, "pending": pending(),
            "request": scaling().get("request")}


def ask(cid, name, payload):
    """Run operation ``name`` on another realm canister. A call to a canister of this federation, the capital or a
    quarter, carries the checksum of the codex this realm runs, so that the receiver can tell which legislation the
    sender ran while a switch is under way (§9.5)."""
    if Quarter["id", cid] is not None:
        payload = {**payload, "codex": codex()["id"]}
    reply = yield from chain.call_op(cid, name, payload)
    return json.loads(reply or '{"ok": false, "error": "no reply"}')


def registered(principal):
    q = Quarter["id", principal]
    if q is None:
        raise Forbidden(f"{principal} is not a registered quarter canister")
    return q


def from_capital(c):
    if not federated() or c.by != capital():
        raise Forbidden("only this quarter's capital may send this")


def record(c, args):
    """A quarter's report reaches the capital: population, codex and optionally a federal vote leg. Returns the quarter's
    row and whether the report changed anything worth a note: a report that did not leaves no audit event, since every
    quarter reports every hour (``Call.quiet``). The row's ``last_sync``, a population that moved by less than a step and
    the census of the zones are written every time, which is no change."""
    if federated():
        raise Conflict("quarters report to their capital")
    q = registered(c.by)
    for key in ("codex_id", "codex_version"):  # shown to anyone by quarter_directory
        if key in args and not (isinstance(args[key], str) and len(args[key]) <= CODEX_NAME_MAX):
            raise Fail(f"{key} is a text of at most {CODEX_NAME_MAX} characters")
    from api import federation, propagation  # they import this module, propagation through the install task

    leg_recorded = bool(args.get("leg")) and federation.record_leg(q, args["leg"])

    now, shown = chain.now(), shown_population(q)  # what its row shows the quarters until this report
    changed = put(q, population=int(args.get("population", q.population)),
                  codex_id=args.get("codex_id", q.codex_id), codex_version=args.get("codex_version", q.codex_version),
                  compliance=propagation.judge(q, args.get("codex_id"), propagation.required()),
                  status="active" if q.status == "setup" else q.status)
    put(q, last_sync=now, last_activity_at=now)
    if "zones" in args:  # a report keeps the realm's zones only: it is no way to store other keys
        known = q.zones  # a zone the realm defined stays defined: only the others need a look
        changed += put(q, zones={zone: int(n) for zone, n in args["zones"].items() if zone in known or held_zone(zone)})
    propagation.correct(q, args.get("codex_id"))
    federation.tell_owed(q)  # how the federal votes it has not taken ended
    notable = bool(set(changed) & set(NOTABLE)) or drifted(q, shown)
    if notable:
        announce(q)
    full = scale_at(capacity())
    if _scale["check"] or q.population >= full or population() >= full:  # a quarter, or the capital, is full
        want_quarter()
    return q, notable or leg_recorded


def drifted(q, shown):
    """Whether the population of ``q`` has moved from the one its row last carried to the quarters by a step, or is the
    first it has to tell: a row that told none (a quarter that reports for the first time, an active one before it did, a
    row from before this was kept) tells the population it has, so that it carries one that stays, and tells 0 when it
    showed some and has none now. ``shown`` is the population the row showed before this report."""
    if not q.told_population:
        return q.population > 0 or shown > 0
    return abs(q.population - q.told_population) >= max(1, capacity() // POPULATION_STEP)


def announce(q):
    """Tell the quarters that ``q``'s row of the directory changed: it carries the population it has now."""
    put(q, told_population=q.population)
    sync_log.note("quarter", q.id)


def held_zone(zone_id):
    """Whether the realm defines ``zone_id``: a report keeps no other."""
    z = Zone["id", zone_id]
    return z is not None and z.defined


def emptiest_open():
    """The population of the quarter joiners are sent to: the least populated active quarter, the capital only until
    sub-quarters exist (``join_targets``), counting one still being set up, which takes joiners once it is active. Once
    it is full, no quarter has room, and that is when the realm needs another. A quarter that is full while another has
    room needs none: the next joiners go to the one with room."""
    rows = [q for q in directory() if q["status"] in ("active", "setup")]
    pool = [q for q in rows if not q["capital"]] or rows
    return min(q["population"] for q in pool) if pool else 0


def scale_at(n):
    """The population at which a quarter counts as full, and the realm wants another, for ``n`` members a quarter."""
    return math.ceil(SCALE_AT * n)


def want_quarter():
    """On the capital, once no quarter has room (``emptiest_open`` is full): the realm proposes its next quarter itself
    and the members decide (quarter_add). Checked when a member joins or is added to the capital, whenever a quarter or
    the capital reports itself full, and when what decides it changes (``_scale``). A report of less than full, with the
    capital not full, cannot make every quarter full, so it does not have the capital read every quarter. Until
    28 Nov 2026 the fullest quarter decided, so a full quarter asked for another at each report while a new one stood
    empty, and a realm kept growing quarters nobody was sent to."""
    _scale["check"] = False
    r = realm()
    if r.scale_in_flight and not pending() and not asking():
        r.scale_in_flight = False  # its proposal closed and brought no quarter: ask again if none has room
    if federated() or r.scale_in_flight or not r.auto_scale_enabled:
        return
    if emptiest_open() >= scale_at(capacity()):
        r.scale_in_flight, r.scale_requested_at = True, chain.now()
        filed = proposals.file_replay(asked_for(), chain.self_id(), chain.self_id())
        set_scaling("request", filed["proposal"])


def asked_for():
    """The proposal the realm files for its next quarter, titled and explained for the members who vote on it. Until
    28 Nov 2026 it read ``quarter_add {}``, with no description."""
    n, cap = next_index(), capacity()
    asked = filing("quarter_add", {}, proposals.root())
    asked["title"] = f"Add Quarter {n}"
    asked["description"] = (f"Every quarter of the realm has {scale_at(cap):,} members or more, of the {cap:,} one "
                            f"quarter takes, so the realm asks for another. Once you accept, Casals builds Quarter {n} "
                            f"and the realm makes it a quarter, with the capital's extensions; new members then join it.")
    return asked


OPEN = ("draft", "voting", "accepted", "execution_scheduled")


def asking():
    """Whether the quarter_add the realm filed for its next quarter may still bring one: it is open, or accepted and
    not yet run. One that closed without running it (rejected, expired, failed, withdrawn) brings none, nor does one
    that ran (Casals' build is then ``pending``). Until 28 Nov 2026 ``scale_in_flight`` stayed set after such a close,
    and a realm whose members turned down one quarter never asked for another. A realm that filed before then kept no
    proposal id: it asks again too."""
    asked = scaling().get("request")
    p = Proposal["id", asked] if asked else None
    return p is not None and p.status in OPEN


def apply_reply(reply):
    """On a quarter, take what the capital's answer carries: its directory, the zones it defines, its sweep rules and what
    this quarter learns of itself and of the capital. A full answer is the whole of each; one that is ``delta`` holds only
    what changed since the cursor this quarter presented, and a part it does not carry is as the quarter has it. A
    capital on the previous release sends every part, and no ``delta``."""
    delta = bool(reply.get("delta"))
    state = (realm().sync_state or {}) if delta else {}
    index, flag, label = apply_directory(reply, state)
    apply_zones(reply.get("zones") or [])
    if "sweep" in reply:  # a capital on the previous release sends none
        from api import sweeps  # it imports this module

        sweeps.keep(reply["sweep"])
    remember(codex=reply["codex"], index=index, compliance=flag, label=label,
             sync_every=reply.get("sync_every", SYNC_EVERY),
             official_timezone=reply.get("official_timezone", ""),  # a capital on the previous release sends none
             scale_at=reply.get("scale_at", 0))  # and none of this


def apply_directory(reply, state):
    """The rows of ``reply``'s directory, each written only where it differs, and the quarters it no longer has deleted:
    all those the answer does not name when it is a full one, those it lists in ``removed`` when it is a delta. Returns
    what this quarter's own row says of it: its index, the flag its capital gave it and its label, as ``state`` (what a
    delta that does not carry the row leaves) says otherwise."""
    seen, index, flag, label = set(), state.get("index", 0), state.get("compliance"), state.get("label", realm().name)
    for row in reply["directory"]:
        if row["id"] == chain.self_id():
            index, flag, label = row["index"], row.get("compliance"), row["name"]
            continue
        q = Quarter["id", row["id"]] or Quarter(id=row["id"])
        put(q, **{k: row.get(k, getattr(q, k)) for k in FIELDS[1:]})  # a capital on the previous release sends no compliance
        seen.add(q.id)
    gone = reply.get("removed", []) if reply.get("delta") else [q.id for q in known() if q.id not in seen]
    for cid in gone:
        q = Quarter["id", cid]
        if q is not None:
            q.delete()
    return index, flag, label


def apply_zones(definitions):
    """Define the capital's zones here, by id: the realm's codex defines its districts on the capital alone, and a zone
    this quarter has already is redefined in place. A zone the quarter defined itself stays; a member's home cell under
    the id becomes the realm's zone, and its member is told (assets.define_zone)."""
    for d in definitions:
        assets.define_zone(d["zone"], d["name"], d["kind"])


def remember(**values):
    """Keep ``values`` in this quarter's ``sync_state``, written only if one differs: it is a save of the realm's whole
    row, the branding images in it too."""
    r = realm()
    state = r.sync_state or {}
    if any(k not in state or state[k] != v for k, v in values.items()):
        r.sync_state = {**state, **values}


@op("quarter.register", governed=proposals.realm_wide, returns="quarter")
def quarter_register(c, args):
    """On the capital, add canister ``quarter`` to the federation, with optional ``name`` (default "Quarter <index>").
    Returns ``quarter`` and its ``index``."""
    if federated():
        raise Forbidden("only the capital registers quarters")
    return register(args["quarter"], args.get("name"))


def register(cid, name=None):
    if Quarter["id", cid] or cid == chain.self_id():
        raise Conflict(f"{cid} is already part of this federation")
    if Quarter.count() >= MAX_QUARTERS:
        raise Conflict(f"a federation has at most {MAX_QUARTERS} quarters")
    index = next_index()
    Quarter(id=cid, name=name or f"Quarter {index}", index=index, last_activity_at=chain.now())
    r = realm()
    r.is_quarter, r.scale_in_flight = True, False
    sync_log.note("quarter", cid)
    return {"quarter": cid, "index": index}


def next_index():
    return max([q.index for q in known()] + [0]) + 1


def casals():
    return (realm().manifest_data or {}).get("casals", {})


def pending():
    return scaling().get("pending")


def scaling():
    return (realm().manifest_data or {}).get("scaling") or {}


def set_scaling(key, value):
    r = realm()
    data = r.manifest_data or {}
    data["scaling"] = {**(data.get("scaling") or {}), key: value}
    r.manifest_data = data


def set_pending(value):
    set_scaling("pending", value)


@op("quarter.register", governed=proposals.realm_wide, returns="member")
def quarter_add(c, args):
    """On the capital, ask Casals for a new quarter, optionally called ``name``: the next ``<stand>-quarter-<n>``
    of the stand the realm runs on. Casals builds it on its own; the capital then makes it a quarter and registers
    it (see ``scale_status``). Returns ``member``, the canister Casals is building."""
    if federated():
        raise Forbidden("only the capital adds quarters")
    cas = casals()
    if not (cas.get("conductor_canister_id") and cas.get("casals_stand")):
        raise Unavailable("this realm does not know the Casals conductor and stand it runs on")
    if pending():
        raise Conflict(f"{pending()['member']} is still being built")
    n = next_index()
    member = f"{cas['casals_stand']}-quarter-{n}"
    arg = json.dumps({"stand": cas["casals_stand"], "members": [member]})
    reply = json.loads((yield from chain.call_text(cas["conductor_canister_id"], "stand_grow", arg)) or "{}")
    if not reply.get("ok"):
        raise Fail(f"Casals did not add {member}: {reply.get('error') or 'no reply'}")
    set_pending({"member": member, "name": args.get("name") or f"Quarter {n}", "requested_at": chain.now()})
    r = realm()
    r.scale_in_flight, r.scale_requested_at = True, chain.now()
    chain.set_timer(ADOPT_EVERY, adopt)
    return {"member": member}


def adopt():
    """Once Casals has built the pending quarter, make it a quarter of this capital (the capital is one of its
    controllers): it joins, takes the capital's ``open_registration`` so that the members it is offered to can join it,
    is registered, syncs, which brings it the realm's name and stage, and launches on that stage. Until Casals has built
    it, and after a step that failed, look again in ADOPT_EVERY seconds; a step already done is not done again."""
    p = pending()
    if not p:
        return
    try:
        cid = p.get("canister") or (yield from built(p["member"]))
        if not cid:
            chain.set_timer(ADOPT_EVERY, adopt)
            return
        for step in ADOPTION:
            if step not in p.get("done", []):
                yield from adoption_step(step, cid, p["name"])
                p = {**p, "canister": cid, "done": [*p.get("done", []), step]}
                set_pending(p)
        set_pending(None)
    except Exception as e:
        set_pending({**(pending() or p), "error": str(e)[:300]})
        chain.set_timer(ADOPT_EVERY, adopt)


def built(member):
    """The canister id of ``member`` once Casals reports it ready, else None. A generator."""
    cas = casals()
    arg = json.dumps({"stand": cas["casals_stand"]})
    view_ = json.loads((yield from chain.call_text(cas["conductor_canister_id"], "orchestra_get", arg)) or "{}")
    row = next((x for x in view_.get("canisters", []) if x.get("name") == member), None)
    return row["canister_id"] if row and row.get("status") == "ready" and row.get("canister_id") else None


def furnished_root_policy():
    """The root department's policy a new quarter starts from: the capital's, without its veto holders, who hold no
    seat in the quarter."""
    return {k: v for k, v in (proposals.root().policy or {}).items() if k != "veto"}


def adoption_step(step, cid, name):
    """One step of ``adopt`` for the quarter ``cid``, registered here as ``name``: it fails unless the quarter says it
    is done. A generator."""
    if step == "register":
        if not Quarter["id", cid]:
            register(cid, name)
        return
    if step == "furnish":
        yield from furnish(cid)
        return
    registration ={"step": "realm", "open_registration": bool(realm().open_registration)}
    operation, args = {"join": ("quarter_join_federation", {"capital": chain.self_id()}),
                       "configure": ("setup_step", registration),
                       "sync": ("quarter_sync", {}),
                       "launch": ("setup_launch", {})}[step]
    reply = json.loads((yield from chain.call_op(cid, operation, args)) or "{}")
    if not reply.get("ok") and not (step == "join" and "already belongs" in str(reply.get("error"))):
        raise Fail(f"{cid} did not {step}: {reply.get('error')}")


# Why a quarter is not furnished with an extension the capital installed before it kept package digests: nothing would
# say which bytes the quarter should run, and what the registry holds now is not what the capital's vote approved.
UNRECORDED = ("extension {extension} has no recorded digest on the capital: reinstall {extension} {version} with its "
              "checksum (a vote), then the quarter is furnished at the next look")


def furnish(cid):
    """Give the quarter ``cid`` what its capital has and no other step of ``adopt`` gives it: the file registry and
    marketplace it installs code from, the capital's trust policy, the capital's voting rules and its root department's
    policy to start from (a quarter does not launch without a quorum, and changes both later by its own vote; the root's
    veto holders are left out, as they hold no seat in the quarter), and every extension
    the capital has installed, at the capital's version and named by the package digest the capital's row keeps, so
    that the quarter, approval on, installs exactly the code the capital runs; a row installed before the capital kept
    digests fails the step until it is reinstalled with its checksum (``UNRECORDED``). One the capital installed from an
    address is named by that address and checksum, which pin every byte of it: it is an install task in the quarter, the
    step is not done until the task is, and a later look asks how it went (``jobs``). Without it the quarter's members
    see none of the realm's
    screens. It runs before the quarter launches, while its root department still decides alone, so that each call runs
    at once instead of becoming a proposal in a quarter that has no members yet. An extension the quarter already has
    at that version is left as it is, so a retried step installs only what is missing. A generator."""
    from ggg import Extension

    r = realm()
    infrastructure = {k: getattr(r, k) for k in FURNISHED_INFRASTRUCTURE if getattr(r, k, "")}
    trust = {"require_marketplace_approval": bool(r.require_marketplace_approval),
             "trusted_approvers": list(r.trusted_approvers or []),
             "trusted_principals": list(r.trusted_principals or [])}
    rule = proposals.realm_rule()
    voting = {"voting_threshold": rule["threshold"], "voting_quorum": rule["quorum"], "voting_window": proposals.window()}
    policy = {"department": proposals.root().id, **furnished_root_policy()}
    for operation, args in (("realm_configure_infrastructure", infrastructure),
                            ("realm_configure_trust_policy", trust), ("governance_update", voting),
                            ("department_set_policy", policy)):
        if args:
            yield from furnished(cid, operation, args)
    listed = yield from furnished(cid, "extension_list", {"count": 500})
    has = {e["id"]: e.get("version") for e in listed.get("extensions") or []}
    start, jobs = 1, {}
    while start is not None:
        rows, start = page(Extension, {"from": start, "count": 500})
        for e in rows:
            if e.status == "installed" and e.version and has.get(e.id) != e.version:
                if e.package:  # installed from an address: its url and checksum name every byte the capital runs
                    # A job is the install of these files at this version: another version or package is another job.
                    key = f"{e.id} {e.version} {e.package['checksum']}"
                    job = (pending().get("jobs") or {}).get(key) or (yield from furnished(
                        cid, "extension_install", {"extension": e.id, "version": e.version, **e.package})).get("job")
                    if job:
                        jobs[key] = job
                    continue
                if not e.digest:
                    raise Fail(UNRECORDED.format(extension=e.id, version=e.version))
                yield from furnished(cid, "extension_install",
                                     {"extension": e.id, "version": e.version, "checksum": e.digest})
    if jobs:
        set_pending({**pending(), "jobs": jobs})
    for name, job in jobs.items():
        state = (yield from furnished(cid, "install_job", {"job": job}))["job"]
        if state["status"] == "failed" and chain.now() - state["finished_at"] >= INSTALL_AGAIN:
            set_pending({**pending(), "jobs": {n: j for n, j in pending()["jobs"].items() if n != name}})
        if state["status"] != "done":
            raise Fail(f"{cid} has not installed {name.partition(' ')[0]}: {state['error'] or state['status']}")


def furnished(cid, operation, args):
    """Run ``operation`` on the quarter ``cid`` for ``furnish``; it fails unless the quarter says it is done, and a call
    the quarter filed as a proposal is not done. A generator that returns the reply."""
    reply = json.loads((yield from chain.call_op(cid, operation, args)) or "{}")
    if not reply.get("ok") or reply.get("requires_vote"):
        raise Fail(f"{cid} did not furnish {operation}: {reply.get('error') or reply}")
    return reply


def resume():
    """Timers do not survive an upgrade: keep looking for a quarter Casals is still building, and on a quarter, sync
    with the capital now and catch up from then on. A capital starts a new epoch of its log of changes."""
    if pending():
        chain.set_timer(ADOPT_EVERY, adopt)
    if is_capital():
        sync_log.restart()
        chain.set_timer(0, offices_step)  # a quarter ends them at its catch-ups
    if federated():
        catch_up_in(sum(chain.self_id().encode()) % RESUME_SPREAD)
        from api import sweeps  # it imports this module

        sweeps.resume()


def catch_up_in(seconds):
    """Arm this quarter's next catch-up sync in ``seconds``, unless it is armed already."""
    if not _catch_up["armed"]:
        _catch_up["armed"] = True
        chain.set_timer(seconds, catch_up)


def catch_up():
    """A quarter's catch-up sync with its capital, every ``sync_every`` seconds the capital sets, for as long as it is a
    quarter. A sync that fails is tried again at the next; its error is kept in ``sync_state`` until one succeeds."""
    _catch_up["armed"] = False
    if not federated():
        return
    catch_up_in((realm().sync_state or {}).get("sync_every", SYNC_EVERY))
    try:
        yield from sync()
        error = ""
    except Exception as e:  # noqa: BLE001  a capital that is down or upgrading: the next catch-up tries again
        error = str(e)[:300]
    remember(catch_up_error=error)  # so that a quarter stuck behind shows why
    try:
        yield from list_homes()
        error = ""
    except Exception as e:  # noqa: BLE001  as the sync: the next catch-up goes on from where this one stopped
        error = str(e)[:300]
    remember(homes_error=error)
    try:
        yield from settle_moves()
        error = ""
    except Exception as e:  # noqa: BLE001  as the sync: a move not ended now is ended at the next catch-up
        error = str(e)[:300]
    remember(moves_error=error)
    try:
        end_offices_of_movers()
        error = ""
    except Exception as e:  # noqa: BLE001  as the sync: the next catch-up goes on from where this one stopped
        error = str(e)[:300]
    remember(offices_error=error)


@op("quarter.deregister", governed=proposals.realm_wide)
def quarter_deregister(c, args):
    """On the capital, remove ``quarter`` from the federation."""
    if federated():
        raise Forbidden("only the capital deregisters quarters")
    find(Quarter, args["quarter"]).delete()
    sync_log.note("quarter", args["quarter"])


def federal_rule(args):
    """The federal vote ``rule`` of a ``quarter_configure`` call, refused if it is not one. A threshold of 1 to 99 is the
    previous release's whole percent: it would count as almost none, so it is refused, and every threshold under 100 that
    is stored is an old one (core.ratio.upgrade_federal_rule)."""
    rule = args.get("rule")
    if not rule:
        return
    if isinstance(rule, dict) and rule.get("voters") == "member_realms":
        from api import member_realms  # it imports this module

        member_realms.valid_rule(rule)
        return
    threshold = int(rule.get("threshold", RULE["threshold"]))
    if 0 < threshold < 100:
        raise Fail(f"the threshold is in hundred-millionths: 60 % is {60 * PERCENT}")
    if rule.get("kind", RULE["kind"]) not in KINDS or rule.get("absent", "wait") not in ABSENT or not 0 <= threshold < ONE:
        raise Fail(f"a federal rule has kind {KINDS}, absent {ABSENT} and a threshold below {ONE} (100 %)")
    window = rule.get("window", 1)
    if not (type(window) is int and 0 < window <= LONGEST):
        raise Fail(f"a federal rule's window is the seconds a federal vote is open: above 0, up to {LONGEST} (a year)")
    for key in ("grace", "wait_at_most"):
        value = rule.get(key, 0)
        if not (value is None and key == "wait_at_most") and not (type(value) is int and 0 <= value <= LONGEST):
            raise Fail(f"a federal rule's {key} is a number of seconds up to {LONGEST} (a year)"
                       + (", or null to wait for as long as it takes" if key == "wait_at_most" else ""))


def local_settings(args):
    """The quarter's own settings a ``quarter_configure`` call sets (``LOCAL``)."""
    return {k: args[k] for k in LOCAL if k in args}


def configuring(args):
    """The check of ``quarter_configure``: its federal ``rule``, its ``sync_every``, and the settings it sets for one
    quarter, which need the ``quarter`` and pass ``realm_configure``'s own test (a zone this release has data for)."""
    from api import setup  # it imports this module

    federal_rule(args)
    if "sync_every" in args and not SYNC_MIN <= int(args["sync_every"]) <= SYNC_MAX:
        raise Fail(f"sync_every is in seconds, from {SYNC_MIN} (an hour) to {SYNC_MAX} (a week)")
    local = local_settings(args)
    if local and not args.get("quarter"):
        raise Fail(f"{', '.join(local)} is set for one quarter: name it with quarter")
    setup.valid_values(local)


def set_for_quarter(q, settings):
    """Send ``settings``, the quarter's own, to quarter ``q`` to apply. A quarter that refuses or cannot be reached
    fails the call, and so does one that does not say it applied them: a quarter on an older release answers ``ok`` to a
    topic it does not know, and applies nothing. A generator."""
    try:
        reply = yield from ask(q.id, "federation_message", {"topic": LOCAL_SETTINGS, "body": settings})
    except Exception as e:  # noqa: BLE001  chain.call raises for a quarter that is down: the call fails, it does not trap
        raise Unavailable(f"{q.name} ({q.id}) cannot be reached: {e}")
    if not reply.get("ok"):
        raise Fail(f"{q.name} ({q.id}) refused {', '.join(settings)}: {reply.get('error')}")
    if not set(settings) <= set(reply.get("configured") or ()):
        raise Conflict(f"{q.name} ({q.id}) did not apply {', '.join(settings)}: upgrade it to this release first")


@op("quarter.configure", governed=proposals.realm_wide, check=configuring)
def quarter_configure(c, args):
    """Set ``quarter``'s ``name`` (its label) or ``status`` (setup→active, active⇄suspended) and its own ``timezone`` and ``welcome_message``, which the quarter applies, and realm-wide
    ``capacity``, ``auto_scale_enabled``, ``quarter_join_mode``, ``federation_codex``, ``sync_every`` (the seconds
    between a quarter's catch-up syncs, an hour to a week) and the federal vote ``rule``: kind majority_of_quarters or
    majority_of_members, absent wait, no or ignore, threshold below 100 % (100000000), in hundred-millionths, ``grace``
    (the seconds after the deadline in which the quarters report, a day unless set) and ``wait_at_most`` (how much
    longer a vote that waits for absent quarters waits, a week unless set; null for as long as it takes). A ``rule``
    with ``voters`` ``member_realms`` is the one of the votes of member realms (api.member_realms.valid_rule), none of
    which opens before the realm has voted it: it states the ``window`` in seconds, what an ``absent`` realm counts as,
    and, unless the codex decides which votes pass, the shares they must reach. A quarter
    that refuses its own settings, does not apply them (an older release) or cannot be reached fails the call, and
    nothing changes."""
    q = find(Quarter, args["quarter"]) if args.get("quarter") else None
    status, rule, of_members = args.get("status"), args.get("rule"), None
    if isinstance(rule, dict) and rule.get("voters") == "member_realms":
        from api import member_realms  # it imports this module

        rule, of_members = None, member_realms.valid_rule(rule)
    if status and (q is None or status not in MOVES.get(q.status, ())):
        raise Conflict(f"a {q.status if q else 'missing'} quarter cannot become {status}")
    local = local_settings(args)
    if local:  # first: what this message writes before an await is kept even if the quarter then refuses
        yield from set_for_quarter(q, local)
        q = find(Quarter, q.id)  # read again after the call: the quarter's own sync may have written its row
    if q is not None and set(put(q, name=args.get("name", q.name), status=status or q.status)) & set(NOTABLE):
        announce(q)
    r = realm()
    for k in ("auto_scale_enabled", "quarter_join_mode", "federation_codex"):
        if k in args:
            setattr(r, k, args[k])
    data = r.manifest_data or {}
    if "capacity" in args:
        data["scaling"] = {**data.get("scaling", {}), "quarter_capacity": int(args["capacity"])}
    _scale["check"] = _scale["check"] or "capacity" in args or "auto_scale_enabled" in args
    if rule:
        data["federation"] = {**data.get("federation", {}), "rule": {**RULE, **rule}}
    if of_members:
        data["federation"] = {**data.get("federation", {}), "member_rule": of_members}
    if "sync_every" in args:
        data["federation"] = {**data.get("federation", {}), "sync_every": int(args["sync_every"])}
    r.manifest_data = data
    return {"quarter": view(q, *FIELDS) if q else None, "rule": of_members or published_rule()}


@op("quarter.configure", governed=proposals.realm_wide, returns="result")
def quarter_extension_call(c, args):
    """On the capital, run ``function`` of ``extension`` on its quarter ``quarter`` with ``args``, as the capital, which
    is a controller of each quarter it grows. A quarter the realm grew by itself has no members and no administrator of
    its own, so nobody else can start what an extension runs there, such as demo_simulator's schedule. Returns the
    extension's ``result``; a quarter that refuses fails the call."""
    if federated():
        raise Forbidden("only the capital calls the extensions of its quarters")
    q = find(Quarter, args["quarter"])  # a capital's Quarter rows are its quarters: itself it calls with extension_call
    try:
        reply = yield from ask(q.id, "extension_call", {"extension": args["extension"], "function": args["function"],
                                                        "args": args.get("args") or {}})
    except Exception as e:  # noqa: BLE001  chain.call raises for a quarter that is down: the call fails, it does not trap
        raise Unavailable(f"{q.name} ({q.id}) cannot be reached: {e}")
    if not reply.get("ok"):
        raise Fail(f"{q.name} ({q.id}) {args['extension']}.{args['function']}: {reply.get('error') or reply}")
    return {"result": reply.get("result")}


@op("quarter.secede", governed=proposals.realm_wide)
def quarter_secede(c, args):
    """On a quarter, leave the federation: tell the capital, then run as an independent realm. Returns ``left``, the
    former capital."""
    if not federated():
        raise Forbidden("only a quarter of a federation can secede")
    old = capital()
    yield from ask(old, "federation_message", {"topic": "quarter.secede", "body": {}})
    from api import federation  # it imports this module

    federation.end_copies()  # its capital's votes, which it no longer hears the end of
    r = realm()
    r.is_quarter, r.is_capital, r.federation_realm_id, r.sync_state = False, True, "", {}
    for q in list(known()):
        q.delete()
    return {"left": old}


@op("quarter.join_federation", governed=proposals.realm_wide)
def quarter_join_federation(c, args):
    """Make this independent realm a quarter of ``capital`` (its canister id), known here as ``name`` (default
    "capital"). The capital registers this realm separately. A realm with a link that has not ended, to a sync source
    or from a follower, cannot join: a quarter makes no call to another realm. Nor can a realm whose accounting
    currency differs from the capital's. The join reads the capital's ``realm_info``: a realm that has not chosen its
    time zone, welcome message or currency starts on the capital's. Returns ``capital``."""
    cid = args["capital"]
    refuse_join(cid)
    profile = yield from capital_profile(cid)
    refuse_join(cid)  # again: the realm may have changed while the capital answered
    refuse_currency(profile)
    take_defaults(profile)
    r = realm()  # after take_defaults: a row read before it would write the capital's settings back over (#761)
    r.is_quarter, r.is_capital, r.federation_realm_id = True, False, cid
    # The capital becomes a known quarter so its calls are accepted (I-FED-4).
    Quarter(id=cid, name=args.get("name", "capital"), index=0, status="active")
    catch_up_in(SYNC_EVERY)
    return {"capital": cid}


def refuse_join(cid):
    """Refuse to join ``cid`` as a quarter: this realm belongs to a federation already, or has a link that has not
    ended, to a sync source or from a follower; a quarter makes no call to another realm, so it could not end them
    (I-NEST-3)."""
    from api import links  # it imports this module

    if realm().is_quarter or cid == chain.self_id():
        raise Conflict("this realm already belongs to a federation")
    open_links = links.open_links()
    if open_links:
        raise Conflict(f"end this realm's links before it becomes a quarter: {', '.join(open_links)}")


def capital_profile(cid):
    """The public profile (``realm_info``) of the capital ``cid`` this realm joins. A generator."""
    try:
        reply = yield from ask(cid, "realm_info", {})
    except Exception as e:  # noqa: BLE001  chain.call raises for a canister that cannot be reached
        raise Unavailable(f"the capital {cid} cannot be reached: {e}")
    if not reply.get("ok"):
        raise Fail(f"{cid} is not a realm: {reply.get('error')}")
    return reply["realm"]


def refuse_currency(profile):
    """A realm whose accounting currency differs from the capital's, in its code or its decimals, cannot join: amounts
    are integers in units of 10**decimals, so taking the capital's would rescale its books. A blank code has not been
    chosen."""
    r = realm()
    mine = (r.accounting_currency, r.accounting_currency_decimals)
    theirs = (profile.get("accounting_currency"), profile.get("accounting_currency_decimals"))
    if r.accounting_currency and mine != theirs:
        raise Conflict(f"this realm keeps its accounts in {mine[0]} with {mine[1]} decimals and the capital in "
                       f"{theirs[0]} with {theirs[1]}: change this realm's accounting currency first, through its own "
                       f"governance")


def take_defaults(profile):
    """A new quarter starts from its capital's settings where it has not chosen its own: its own settings (``LOCAL``)
    still at their default (``DEFAULTS``: ``UTC`` means no zone chosen, GGG I-ADM-4), and a blank accounting currency,
    which takes the capital's code and decimals. Read once: after that its own settings are its own, and the capital
    keeps the currency in sync."""
    from api import setup  # it imports this module

    r = realm()
    unchosen = [k for k in LOCAL if getattr(r, k) == DEFAULTS[k]]
    taken = {k: profile[k] for k in unchosen if profile.get(k, DEFAULTS[k]) != DEFAULTS[k]}
    if not r.accounting_currency and profile.get("accounting_currency"):
        taken.update({k: profile[k] for k in ("accounting_currency", "accounting_currency_decimals")})
    if taken:
        setup.configure(tuple(taken), taken)
    if "accounting_currency" in taken:
        take_currency(taken)


def on_local_settings(c, body):
    """From the capital: this quarter's own settings, as a realm-wide vote set them (``quarter_configure``)."""
    from api import setup  # it imports this module

    from_capital(c)
    return setup.configure(LOCAL, body)


@op(None, read=True, public=True)
def quarter_directory(c, args):
    """The capital and every quarter with its status, population and codex, whether that codex drifts from the
    capital's, and the ``compliance`` the capital gives it. On a quarter, another quarter's ``last_sync`` is as of the last
    change of its row, not of its last sync: the capital's list keeps it exact. Returns ``capital`` and ``quarters``."""
    return {"capital": capital(), "quarters": directory()}


def joiner_zone(c, args):
    """The district the joiner states (``home_zone``), else the home zone of a member already known here, else None. It
    is only used to place them: no reply carries it."""
    user = User["id", c.user]
    return args.get("home_zone") or (user.home_zone if user else "") or None


@op(None, read=True, public=True)
def join_targets(c, args):
    """Least-populated active quarter; the capital only takes joins until sub-quarters exist. A layered codex's
    ``compute_realm_join`` may choose among the quarters below capacity, by the optional ``home_zone`` of the joiner
    and the ``zones`` each quarter holds members of; capacity decides before it does, so a full quarter is never offered
    while another has room."""
    active = [q for q in directory() if q["status"] == "active"]
    pool = [q for q in active if not q["capital"]] or active
    best = min(pool, key=lambda q: (q["population"], -q["index"]))["id"] if pool else ""
    chosen = run(runtime.hook("assign_quarter", {"user": c.user, "quarters": pool}))
    if chosen and chosen.get("ok") and (chosen.get("result") or {}).get("quarter") in [q["id"] for q in pool]:
        best = chosen["result"]["quarter"]
    limit = capacity()
    room = [{**q, "zones": zones_of(q["id"])} for q in pool if q["population"] < limit]
    if room:
        placed = run(runtime.compute("realm_join", {"user": c.user, "home_zone": joiner_zone(c, args), "quarters": room}))
        if placed in [q["id"] for q in room]:
            best = placed
    return {"default": best, "targets": [q["id"] for q in pool], "mode": realm().quarter_join_mode}


@op(None, read=True, public=True)
def scale_status(c, args):
    """Quarter populations against the capacity per quarter, and whether a new quarter is wanted or being set up."""
    return scale()


def moving(user, args, grant):
    """What a move changes for ``user``: they become a guest here and lose their profiles in this quarter, and the seats
    and headships they hold in its departments end; a passport proof stays here."""
    dest = Quarter["id", str(args.get("quarter"))]
    return ([{"label": "Moves you to", "value": quoted(dest.name)}] if dest and dest.name else []) + [
        {"label": "What changes", "value": "You become a guest here and your profiles in this quarter are deleted"}] + (
        office_lines(user)) + (
        [{"label": "Your passport proof", "value": "It stays with this quarter: the verifier does not give it again "
                                                   "for the quarter you move to"}] if passport_proof(user) else [])


def office_lines(user):
    """What a move ends of ``user``'s office here, in the words of the move's confirmation (orgs.office_of)."""
    from api import orgs  # it imports api.members, which this module imports

    seats, headed = orgs.office_of(user)
    lines = []
    own = [a for a in seats if a.user == user]
    if own:
        named = ", ".join(f"{quoted(a.position.title or a.position.id)} of {quoted(a.position.department.id)}"
                          for a in own)
        lines.append({"label": "Your seats here", "value": f"They end: {named}"})
    agents = [a for a in seats if a.user != user]
    if agents:
        lines.append({"label": "Agents you supervise", "value": "Their seats end: " + ", ".join(
            f"{quoted(a.user)} in {quoted(a.position.department.id)}" for a in agents)})
    if headed:
        lines.append({"label": "Departments you head", "value": "You head them no more: " + ", ".join(
            quoted(d.id) for d in headed)})
    return lines


def passport_proof(user):
    """Whether ``user`` holds an identity here that a verifier the realm trusts has given (core.verifiers): it gives one
    answer per passport for the whole realm, whose capital is the one requester."""
    human = next(each(Human, "user", user), None)
    return any(i.status == "verified" and i.subject for i in (human.identities if human else []))


@op("self.change_quarter", returns="forward", summary=moving, title="Move to another quarter")
def self_change_quarter(c, args):
    """Move your membership to ``quarter``, another active quarter of the federation; here you become a guest.
    Returns ``forward`` and ``home_quarter``. You are on the move from the first call to the end of the move: a second
    move waits and you vote nowhere (members.may_act_now). The move ends with the answer of the quarter you move to,
    or, when there is none, as the realm's directory of homes says: at once if the capital answers, else with
    move_cancel or at a catch-up an hour on."""
    dest = args["quarter"]
    member, user = Member["id", c.user], User["id", c.user]
    if member is not None and not members.may_act_now(c.user):
        raise Conflict(f"your move to {member.moving_to} is under way: it ends with its answer, or with move_cancel")
    if member is None or member.status != "active" or user is None:
        raise Forbidden("only an active member of this quarter can move")
    q = Quarter["id", dest]
    if q is None or q.status != "active":
        raise Fail(f"{dest} is not an active quarter of this federation")
    moved_at = chain.now()
    start_move(member, dest, moved_at)  # before any call: it holds even if no answer ever comes
    try:
        yield from let_move(c.user, dest)
    except Fail:
        member = Member["id", c.user]
        if on_this_move(member, dest, moved_at):
            stop_move(member)
        raise
    # Read again: a suspension, a ban, a removal or move_cancel may have come in meanwhile.
    member = Member["id", c.user]
    if not on_this_move(member, dest, moved_at) or member.status != "active":
        yield from take_move_back(c.user)
        member = Member["id", c.user]
        if on_this_move(member, dest, moved_at):
            stop_move(member)
        raise Forbidden("only an active member of this quarter can move")
    body = {"user": c.user, "nickname": user.nickname, "avatar": members.held_picture(user), "from": chain.self_id(),
            "moved_at": moved_at, "signature": move_signature(c.user, dest, moved_at)}
    try:
        reply = yield from ask(dest, "federation_message", {"topic": "user.arrive", "body": body,
                                                            "census": letters.carried(c.user)})
    except Exception as e:  # noqa: BLE001  a reject: whether they were taken in there is the directory's to say
        reply = {"ok": False, "error": NO_ANSWER, "reason": str(e)[:120]}
    member = Member["id", c.user]
    if not on_this_move(member, dest, moved_at):
        return ended_meanwhile(c.user, moved_at)
    if reply.get("ok"):
        f, seats = end_move(member, dest)
        if not reply.get("home_taken"):
            yield from tell_moved(c.user, dest)
        return {"forward": f.id, "home_quarter": dest, "seats_ended": seats}
    try:
        where = yield from where_now(c.user)
    except Unavailable:
        raise Unavailable(f"{dest} did not answer, nor did the realm's capital: your move stays under way until "
                          "move_cancel, or a catch-up an hour on, ends it")
    member = Member["id", c.user]
    if not on_this_move(member, dest, moved_at):
        return ended_meanwhile(c.user, moved_at)
    f, seats = end_move(member, where)
    if f is None and reply.get("error") == NO_ANSWER:
        raise Unavailable(f"{dest} did not answer ({reply.get('reason', '')}): the move has ended, and you live here "
                          "still")
    if f is None:
        raise Fail(f"{dest} refused the move: {reply.get('error')}")
    return {"forward": f.id, "home_quarter": where, "seats_ended": seats}


@op("self.change_quarter", returns="home_quarter", title="End a move that has had no answer")
def move_cancel(c, args):
    """End your move to another quarter while it has no answer: the realm's directory of homes says where you live now.
    Still here, the move ends and you act here again; taken in there already, the move is made. Returns
    ``home_quarter`` and, for a move made, ``forward``."""
    member = Member["id", c.user]
    if member is None or not member.moving_to:
        raise Conflict("you have no move under way")
    moved_at = member.moving_since
    where = yield from where_now(c.user)
    member = Member["id", c.user]
    if member is None or member.moving_since != moved_at or not member.moving_to:
        return ended_meanwhile(c.user, moved_at)
    f, seats = end_move(member, where)
    return {"home_quarter": where, **({"forward": f.id, "seats_ended": seats} if f else {})}


# ---- A member on the move (Member.moving_to), from the first call of a move to its end. The capital's directory of
# homes keeps the order of what happens to them: a move ends where it says they live, so that until the quarter they
# move to has taken them in they are a member here alone, and from then on a member there alone.

NO_ANSWER = "no reply"  # what ask answers for a call with no reply, and self_change_quarter for a reject
MOVE_WAIT = 3600  # a move with no answer after this many seconds is ended at a catch-up, as the directory says
SETTLED_AT_ONCE = 20  # the moves one catch-up ends at most: each is a call to the capital


def move_signature(who, dest, moved_at):
    return digest({"subject": f"User:{who}", "from": chain.self_id(), "to": dest, "moved_at": moved_at})


def moves_to():
    """The quarters members here are on the move to, whether the directory of quarters still has them or not."""
    return list((realm().sync_state or {}).get("moves_to", []))


def on_the_move():
    """The members here on the move to another quarter."""
    for cid in moves_to():
        yield from each(Member, "moving_to", cid)


def on_this_move(member, dest, moved_at):
    return member is not None and member.moving_to == dest and member.moving_since == moved_at


def start_move(member, dest, moved_at):
    member.moving_to, member.moving_since = dest, moved_at
    if dest not in moves_to():
        remember(moves_to=moves_to() + [dest])


def stop_move(member):
    dest = member.moving_to
    member.moving_to, member.moving_since = "", 0
    if dest and not Member.count_by("moving_to", dest):
        remember(moves_to=[d for d in moves_to() if d != dest])


def where_now(who):
    """Where the realm's directory has ``who``, on the move from here, living now; it ends their move there unless the
    quarter they move to has taken them in already (step cancel). Here when the capital keeps no directory (one of the
    release before) or refuses: nothing says they left. Raises Unavailable when it does not answer. A generator."""
    if not (federated() or is_capital()):
        return chain.self_id()
    try:
        reply = yield from home_step("cancel", user=who)
    except Unavailable:
        raise
    except Fail:
        return chain.self_id()
    if reply.get("kept") is False:
        return chain.self_id()
    return reply.get("quarter") or chain.self_id()


def end_move(member, where):
    """End the move of ``member`` as the directory says: they stay here, or they live in ``where`` now and are a guest
    here, whose department seats and headships here end (orgs.end_office_of). Returns the Forward of a move made, None
    for one that ended here, and the seats it ended."""
    moved_at = member.moving_since
    stop_move(member)
    if where == chain.self_id():
        return None, []
    who, here = member.id, chain.self_id()
    from api import orgs  # it imports api.members, which this module imports

    seats, _ = orgs.end_office_of(who)
    q = Quarter["id", where]
    f = Forward(id=next_id(Forward, "FWD"), subject=f"User:{who}", origin=here, destination=where, moved_at=moved_at,
                signature=move_signature(who, where, moved_at), codex=codex()["id"],
                **({"compliance": q.compliance} if q is not None else {}))
    member.delete()
    user = User["id", who]
    if user is not None:
        assets.leave_home(user)
        # The picture went with the member; a guest here could not remove a copy left behind.
        members.forget_picture(user)
        # The address is encrypted with this canister's key, which the destination's is not: it is given again there.
        from api import email  # it imports this module

        email.forget(who)
        user.home_quarter, user.profiles = where, []
    guest = GuestUser["id", who] or GuestUser(id=who)
    guest.home_quarter, guest.permissions = where, GUEST
    return f, seats


def tell_moved(who, dest):
    """``who`` moved from here to ``dest``, a quarter of the release before, which takes nobody in at the directory: this
    quarter, which let them go there, tells the capital that they live there now. A generator."""
    if not (federated() or is_capital()):
        return
    try:
        yield from home_step("moved", user=who, to=dest)
    except Unavailable:  # told again at each catch-up (tell_moves)
        remember(moved=list((realm().sync_state or {}).get("moved", [])) + [[who, dest]])
    except Fail:  # refused: the directory has moved on since, by a removal or the destination's own word
        pass


def tell_moves():
    """On a quarter, at each catch-up: tell the capital of the moves to quarters of the release before that it did not
    hear of (``tell_moved``), SETTLED_AT_ONCE at most. A generator."""
    told = []
    for who, dest in list((realm().sync_state or {}).get("moved", []))[:SETTLED_AT_ONCE]:
        try:
            yield from home_step("moved", user=who, to=dest)
        except Unavailable:
            break
        except Fail:
            pass
        told.append([who, dest])
    queued = (realm().sync_state or {}).get("moved", [])  # read again: a move may have been queued meanwhile
    left = [m for m in queued if m not in told]
    if left != queued:
        remember(moved=left)


OFFICES_AT_ONCE = 200  # the Forward rows one step of end_offices_of_movers reads


def end_offices_of_movers():
    """Once after the upgrade, OFFICES_AT_ONCE Forward rows at a time from where the last step stopped: end the
    department offices (orgs.end_office_of) of those who moved from here under a release that left them, which a move
    now ends: a Forward from here, and no membership here now. Notes the departments it leaves with nobody acting in
    their seats, for realm_monitor (``vacated_notes``). Returns whether it is done."""
    from api import orgs  # it imports api.members, which this module imports

    state = realm().sync_state or {}
    if state.get("offices_done"):
        return True
    rows, more = page(Forward, {"from": int(state.get("offices_after") or 1), "count": OFFICES_AT_ONCE})
    here, vacated = chain.self_id(), list(state.get("vacated", []))
    for f in rows:
        who = f.subject.split(":", 1)[-1]
        if f.origin != here or Member["id", who] is not None:
            continue
        seats, _ = orgs.end_office_of(who)
        for d in sorted({s["department"] for s in seats}):
            department = Department["id", d]
            if department is not None and not proposals.acting_holders(department) and d not in vacated:
                vacated.append(d)
    remember(offices_after=more or 0, offices_done=more is None, vacated=vacated)
    return more is None


def offices_step():
    """On the capital, which has no catch-up: one step of ``end_offices_of_movers``, and a timer for the next until it is
    done."""
    if is_capital() and not end_offices_of_movers():
        chain.set_timer(1, offices_step)


def vacated_notes():
    """For realm_monitor: the departments whose seats all ended at the upgrade, since those who held them live in other
    quarters, while nobody acts in them still."""
    out = []
    for d in (realm().sync_state or {}).get("vacated", []):
        department = Department["id", d]
        if department is not None and not proposals.acting_holders(department):
            out.append(f"nobody acts in the seats of {d}: those who held them live in other quarters, and their seats "
                       "here ended with this release; fill them with org_appoint")
    return out


def ended_meanwhile(who, moved_at):
    """The reply to a move that something else ended while it waited for an answer: move_cancel, a catch-up, a change
    of status or a removal."""
    f = next((f for f in each(Forward, "subject", f"User:{who}") if f.moved_at == moved_at), None)
    if f is not None:
        return {"forward": f.id, "home_quarter": f.destination}
    if Member["id", who] is None:
        raise Conflict("your membership here ended while the move waited for an answer")
    raise Conflict("the move ended while it waited for an answer: you live here still")


def status_on_the_move(member):
    """``member``, on the move, has just been given another status here: the move ends now unless the quarter they move
    to has taken them in already, as the directory says, and no answer from there can undo that; taken in there, they
    live there, and the status here ended with their membership. Returns "" or a sentence that says how it ended. A
    generator."""
    who, moved_at = member.id, member.moving_since
    try:
        where = yield from where_now(who)
    except Unavailable:
        return ("the realm's capital did not answer: the move ends at a catch-up, as its directory says, and the "
                "status holds here until then")
    member = Member["id", who]
    if member is None or member.moving_since != moved_at or not member.moving_to:
        return ""
    if end_move(member, where)[0] is None:
        return ""
    return f"{who} lives in {where} now: the membership here ended with the move, and their seats here with it"


def settle_moves():
    """On a quarter, at each catch-up: end the moves that have had no answer for MOVE_WAIT seconds, SETTLED_AT_ONCE at
    most, as the directory says, and tell the capital of the moves it did not hear of (``tell_moves``). A generator."""
    yield from tell_moves()
    due = [m.id for m in on_the_move() if chain.now() - m.moving_since >= MOVE_WAIT][:SETTLED_AT_ONCE]
    for who in due:
        moved_at = Member["id", who].moving_since
        where = yield from where_now(who)
        member = Member["id", who]
        if member is not None and member.moving_to and member.moving_since == moved_at:
            end_move(member, where)
    left = [d for d in moves_to() if Member.count_by("moving_to", d)]  # a removal ends a move without stop_move
    if left != moves_to():
        remember(moves_to=left)


@op("quarter.sync")
def quarter_sync(c, args):
    """On a quarter: report to the capital and take what changed there: its directory, the zones the realm defines and
    the settings it keeps in sync; a quarter may run it at any time, besides its catch-up timer. On the capital: answer
    that call, which carries ``population``, ``codex_id``, ``codex_version``, optionally the ``zones`` its members live
    in (zone id to how many), a federal vote ``leg`` and the ``have`` cursor of what the quarter has taken from the
    capital (core.sync_log); the answer carries the synced ``settings``, ``sync_every`` and the capital's
    ``official_timezone``, with everything the quarter has not got: all of it when it presents no cursor."""
    if federated():
        yield from sync()
        return {"quarters": Quarter.count() + 1, "drifting": drifting(codex()["version"])}
    q, changed = record(c, args)
    c.quiet = not changed
    return answer(q, args.get("have"))


def answer(q, have):
    """The capital's answer to the sync of quarter ``q``, which has taken what the capital changed up to the cursor
    ``have``: the changes since, or everything when it has no cursor or the log cannot serve it (``sync_log.since``). The
    answer always carries the codex in force, the quarter's index, how often to catch up, the capital's time zone and
    the capital's own row of the directory, which are small and which no change is noted for; ``rev`` is the cursor to
    present next time. ``registered_row`` is the capital's row of the quarter: another one when it is registered again,
    whose directory of homes it lists its members for again (``listing_for``)."""
    from api import propagation  # it imports the install task, which imports this module

    from api import sweeps  # it imports this module

    reply = {"rev": sync_log.cursor(), "codex": propagation.in_force(), "index": q.index, "sync_every": sync_every(),
             "official_timezone": realm().timezone, "scale_at": scale_at(capacity()), "registered_row": int(q._id)}
    changes = sync_log.since(have, reply["rev"])
    if changes is None:
        return {**reply, "directory": [flagged(me())] + [announced(q) for q in known()],
                "zones": zone_definitions(), "settings": synced_values(), "sweep": sweeps.rules_for_quarters()}
    rows = {cid: Quarter["id", cid] for cid in changes.get("quarter", [])}
    zones = [Zone["id", zone] for zone in changes.get("zone", [])]
    reply.update(delta=True, directory=[flagged(me())] + [announced(q) for q in rows.values() if q],
                 removed=[cid for cid, q in rows.items() if q is None],
                 zones=[zone_definition(z) for z in zones if z and z.defined])
    if "settings" in changes:
        reply["settings"] = synced_values()
    if "sweep" in changes:
        reply["sweep"] = sweeps.rules_for_quarters()
    return reply


def sync():
    """On a quarter: report to the capital, and take back what changed there since it last synced: the directory, the
    zones the realm defines, the settings it keeps in sync and how often to catch up. It presents the cursor of what it
    has taken, which the capital answers with the changes since; it presents none, and so takes everything, in the first
    sync after it started. Its zone census goes with the report only when a population changed, or in that first sync.
    A generator; returns the capital's answer."""
    generation = assets.census["generation"]
    request = report()
    if generation != assets.census["taken"]:
        request["zones"] = zones_held()
    cursor = (realm().sync_state or {}).get("rev")
    if cursor and _synced["since_start"]:
        request["have"] = cursor
    reply = yield from ask(capital(), "quarter_sync", request)
    if not reply.get("ok"):
        raise Fail(f"the capital refused to sync: {reply.get('error')}")
    apply_reply(reply)
    listing_for(reply)
    taken = {}
    if "settings" in reply:  # a capital on the previous release sends none
        taken = yield from apply_settings(reply["settings"])
    if "zones" in request:
        assets.census["taken"] = generation  # a member who moved while the call was out is another generation
    unread = taken.get("images_error") or taken.get("join_screen_error")
    if "rev" in reply and not unread:  # what was not read is asked for again: from the old cursor
        remember(rev=reply["rev"])
    _synced.update(since_start=True, at=chain.now())
    remember(reported=request["population"])
    return reply


def listing_for(reply):
    """On a quarter: list its members for the directory of homes again (``list_homes``) when the capital's answer comes
    from another capital, or from one that registered this quarter again: the directory there does not have them. A
    capital of the release before keeps no directory, and says nothing of it."""
    if "registered_row" not in reply:
        return
    listing = f"{capital()} {reply['registered_row']}"
    if (realm().sync_state or {}).get("homes_for") != listing:
        remember(homes_for=listing, homes_listed=False, homes_after=0)


def official_timezone():
    """The zone of the realm's official time (docs/codices/layered-codex.md §4.5): the capital's. A quarter keeps the one
    its capital named at its last sync, its own until the first, and so learns a change of the capital's at its next sync.
    The zone is not a synced setting: the quarter's own stays its own."""
    own = realm().timezone
    if not federated():
        return own
    return (realm().sync_state or {}).get("official_timezone") or own


def sync_every():
    """On the capital, the seconds between its quarters' catch-up syncs (quarter_configure ``sync_every``)."""
    return int((realm().manifest_data or {}).get("federation", {}).get("sync_every", SYNC_EVERY))


def reporting_quarter(args, proposal=""):
    """The fact of a quarter_report call that is not one of its arguments (GGG's derived facts): the compliance of the
    quarter reporting."""
    return {"follower_compliance": compliance.of_reporting_quarter()}


@op("quarter.sync", derived=reporting_quarter)
def quarter_report(c, args):
    """On the capital, record a quarter's ``population``, ``codex_id``, ``codex_version``, ``zones`` (zone id to how many
    of its members live there) and optional federal vote ``leg``. Returns the ``quarter`` and ``drifting``: whether its
    codex differs from the capital's."""
    q, changed = record(c, args)
    c.quiet = not changed
    return {"quarter": q.id, "drifting": drifting(q.codex_version)}


# ---- The settings the realm keeps in sync for its quarters (realms-gos#528; "What the realm sets for its quarters" in
# docs/architecture/quarters-and-federation.md): its identity and its shared foundations, one face for the whole realm.
#
# The capital owns them. It pushes them to every active quarter whenever an operation changes one (push_settings), and
# its answer to quarter_sync carries them for a quarter that missed a push. A quarter refuses to set one itself
# (refuse_synced) and writes what its capital sends directly (apply_settings), never through realm_configure. The voting
# rules are not among them: they belong in the codex, which reaches every quarter at one switch time.
#
# The branding images are data URLs of up to setup.IMAGE_MAX characters each, too big for every push and sync and for
# the record of a message: those carry each image's sha256 instead, and a quarter whose image differs reads the images
# once from the capital's realm_info.


def synced_values():
    """Every synced field of this realm, each image as its digest (``images``) and the join screen as its checksum: what
    the capital sends its quarters."""
    from api import join_screen  # it imports this module

    r = realm()
    texts = {k: getattr(r, k) for k in SYNCED if k not in SYNCED_IMAGES}
    return {**texts, "images": {k: image_digest(k) for k in SYNCED_IMAGES}, "join_screen": join_screen.checksum(),
            "token_canister_id": r.token_canister_id}


def image_digest(image):
    """The sha256 of the capital's ``image``, "" for none; computed once after each change (``forget_digests``)."""
    r = realm()
    known = (r.manifest_data or {}).get(DIGESTS, {})
    if image not in known:
        value = getattr(r, image)
        known = {**known, image: sandbox.sha256(value) if value else ""}
        r.manifest_data = {**(r.manifest_data or {}), DIGESTS: known}
    return known[image]


def forget_digests(values):
    """The images in ``values`` are being set: their digests are taken again when next needed."""
    r = realm()
    known = (r.manifest_data or {}).get(DIGESTS, {})
    if any(image in known for image in values):
        r.manifest_data = {**r.manifest_data, DIGESTS: {k: v for k, v in known.items() if k not in values}}


def push_settings():
    """On a capital, once an operation has changed a synced field: send them all to every active quarter, each in a
    message of its own, so that a quarter that cannot be reached holds up no other and the record of its message says
    so (propagation.tell_all). The capital's values stand whatever a quarter answers. The message always carries the
    whole set, so a repeated or late one does no harm."""
    from api import propagation  # it imports the install task, which imports this module

    sync_log.note("settings")
    propagation.tell_all(SETTINGS_TOPIC, synced_values(), recorded=settings_reply)


def settings_reply(reply):
    """A quarter's reply to a settings push, as the capital records it. A quarter of a release before this one answers
    ``ok`` to a topic it does not know and applies nothing; one of this release or later refuses it, naming it
    (``unknown_topic``, federation.UnknownTopic). Either is a Conflict that says to upgrade it."""
    if (reply.get("ok") and "configured" not in reply) or (not reply.get("ok") and reply.get("unknown_topic")):
        return {"ok": False, "kind": Conflict.kind, "error": "it applied nothing: upgrade it to this release first"}
    return reply


def refuse_synced(values):
    """On a quarter, refuse a call that sets a synced field: the capital owns it."""
    synced = sorted(set(values) & set(SYNCED))
    if synced and federated():
        raise Forbidden(f"{', '.join(synced)} is kept in sync from the capital {capital()}: the realm changes it "
                        f"there, by a realm-wide vote")


def changes_synced(action):
    """Whether a federal vote's ``action`` changes a synced field: a quarter skips its replay, since the capital replays
    it and pushes the change."""
    op, args = action.get("op"), action.get("args") or {}
    return op in SETTING_OPS and (op in ("setup_launch", "realm_stage_set") or bool(set(args) & set(SYNCED)))


def on_settings(c, body):
    """From the capital: the synced settings, pushed when one changed."""
    from_capital(c)
    return (yield from apply_settings(body))


def apply_settings(values):
    """On a quarter, the capital's synced settings (a push, or its answer to ``quarter_sync``): written directly. A
    quarter still in ``setup`` keeps its stage and remembers the capital's for its own ``setup_launch``; a launched one
    takes the capital's and runs its codex's ``on_stage_change`` when it changes, but never goes back to ``setup``: its
    launch stands. A stage that is none of STAGES is not taken. The images and the join screen come last, so that one
    that cannot be read now holds up none of the rest. Returns what it ``configured``, ``images`` and ``join_screen`` among
    them once they are the capital's, else the ``images_error`` and the ``join_screen_error``. A generator."""
    r = realm()
    configured = [k for k in SYNCED if k in values and k != "status"]
    if values.get("accounting_currency", r.accounting_currency) != r.accounting_currency:
        take_currency(values)
    put(r, **{k: values[k] for k in configured})
    stage = values.get("status")
    if stage in STAGES:
        configured.append("status")
        remember(stage=stage)
        if r.status not in ("setup", stage) and stage != "setup":
            from api import setup  # it imports this module's own importers

            r.status = stage
            setup.note_stage(stage)
            yield from runtime.hook("on_stage_change", {"stage": stage})
    failed = {}
    if "images" in values:
        error = yield from take_images(values["images"])
        configured += [] if error else ["images"]
        failed = {"images_error": error} if error else {}
    if "join_screen" in values:  # a capital on the previous release sends none
        from api import join_screen  # it imports this module

        error = yield from join_screen.take(values["join_screen"])
        configured += [] if error else ["join_screen"]
        failed.update({"join_screen_error": error} if error else {})
    return {"configured": sorted(configured), **failed}


def take_currency(values):
    """The quarter's currency becomes that of its capital (``values``): its token here is active, and the quarter's ledger
    is that token's, or the capital's when there is none."""
    r, token = realm(), Token["id", values["accounting_currency"] or ""]
    if token:
        token.active = True
    r.token_canister_id = token.ledger if token else values.get("token_canister_id", r.token_canister_id)


def take_images(digests):
    """Take each of the capital's images whose digest differs from the one this quarter last took, one read a call
    (``realm_image``). An image that cannot be read keeps its old digest, so the next sync tries again. Returns the
    first error, "" when every image is the capital's. A generator."""
    for image in SYNCED_IMAGES:
        digest = digests.get(image, "")
        if ((realm().sync_state or {}).get("images") or {}).get(image) == digest:
            continue
        try:
            value = (yield from read_image(image)) if digest else ""
        except Fail as e:
            return f"{image}: {e}"
        r = realm()  # after the read, which ended the message: a row read before it would write back the old digests
        put(r, **{image: value})
        forget_digests((image,))  # a quarter that secedes and becomes a capital takes them again
        remember(images={**((r.sync_state or {}).get("images") or {}), image: digest})
    return ""


def read_image(image):
    """The capital's ``image``, read with its ``realm_image``. A generator."""
    try:
        reply = yield from ask(capital(), "realm_image", {"image": image})
    except Exception as e:  # noqa: BLE001  chain.call raises for a capital that cannot be reached
        raise Unavailable(f"the capital {capital()} cannot be reached: {e}")
    if not reply.get("ok"):
        raise Fail(f"the capital did not give its {image}: {reply.get('error')}")
    return reply["value"]


def on_arrive(c, body):
    """A member of the quarter ``c.by`` moves here (its self_change_quarter), and the realm's directory of homes has
    them moving from there to here. Someone who is a member here already keeps their profiles and membership: an
    active one stays as they are, an inactive one is active again from now (as user_set_status would make them), and a
    suspension or a ban here refuses the move. Anyone else arrives as a new active member with the member profile
    alone. A generator."""
    who = body["user"]
    if body.get("from", c.by) != c.by or body["signature"] != digest(
            {"subject": f"User:{who}", "from": c.by, "to": chain.self_id(), "moved_at": body["moved_at"]}):
        raise Forbidden("the forward's signature does not match")
    m = Member["id", who]
    if m is not None and m.status in ("banned", "suspended"):
        raise Forbidden(f"{who} is {m.status} here")
    guest = GuestUser["id", who]
    if m is None and guest is not None and guest.home_quarter not in ("", c.by):
        raise Forbidden(f"{who} lives in {guest.home_quarter}, not in {c.by}")
    carried = body.get("census") or {}
    census_held = yield from take_in(who, c.by, carried.get("record", ""))
    if m is not None:
        if m.status == "inactive":
            m.status, m.active_since = "active", chain.now()  # a vote open now does not count them (in_electorate)
        return {"member": who, "home_taken": True}
    user = User["id", who] or User(id=who, nickname=body.get("nickname", ""))
    members.carried_picture(user, body.get("avatar", ""))
    user.home_quarter, user.profiles = chain.self_id(), [UserProfile["member"]]
    Member(id=who, joined_at=chain.now())  # a membership of its own: a vote open now does not count it (in_electorate)
    if guest is not None:
        guest.delete()
    if carried.get("record") and census_held:  # the capital, which made the letter, says it is theirs
        letters.verify(who, carried["record"], carried.get("verified_at"))
    return {"member": who, "home_taken": True}  # the directory has them here; a quarter of the release before says nothing


# ---- The directory of homes (HomeQuarter): on a capital, the quarter each member of its quarters lives in. GGG gives a
# member one home quarter, and has the capital place new members; the capital keeps that home one across its
# canisters. A quarter asks it before it takes a member in (a join, an addition, an arrival) and tells it when one
# leaves the realm; a move is the capital changing the home, on the word of the quarter they live in. A quarter of
# the release before keeps no directory: its members are listed by the first catch-up of the new one, and until it has
# listed them all a member the directory does not know counts as living there. A realm without quarters keeps none.

HOME_PAGE = 500  # the people one claim or release names at most


def counted(cid):
    """On a capital: whether ``cid`` holds homes: this canister, or a quarter registered now. One deregistered holds
    none: the people its rows name may join another quarter."""
    return cid == chain.self_id() or Quarter["id", cid] is not None


def note_also(row, held):
    """The quarters besides its home that hold a membership of ``row``'s person are ``held``."""
    row.also, row.noted = list(held), 1 if held else 0


def holds(cid, who):
    """On a capital: whether quarter ``cid`` holds a membership of ``who``, as far as the directory knows: their home, one
    noted besides, or, before ``cid`` has listed its members, that of anyone the directory does not know."""
    row = row_of(who)
    if row is not None:
        return row.quarter == cid or cid in row.also
    return home_of(who) == "" and not listed(cid)


def known_people(cid):
    """On a capital: the people its directory of homes has in quarter ``cid``: living there, or noted as members there
    besides. All of them once ``cid`` has listed its members."""
    return HomeQuarter.count_by("quarter", cid) + sum(1 for row in each(HomeQuarter, "noted", 1) if cid in row.also)


def took(cid):
    """The directory has taken someone into quarter ``cid``."""
    q = Quarter["id", cid]
    if q is not None:
        q.homes_taken += 1


def counted_before(cid):
    """On a capital, before it asks quarter ``cid`` to open a federal vote: what it knows of the people there, to bound
    the leg by once the quarter has answered (``leg_bound``)."""
    q = Quarter["id", cid]
    listed_then = q is not None and bool(q.homes_listed)
    return {"listed": listed_then, "known": known_people(cid) if listed_then else 0,
            "taken": q.homes_taken if q is not None else 0}


def leg_bound(cid, before, named=None):
    """On a capital: the most voters quarter ``cid``'s leg of a federal vote may count, which it fixed when it opened its
    leg, between the capital's ``before`` (counted_before) and now. For a quarter that had listed its members, the people
    the directory had there before, and everyone it took in there since: one who left meanwhile is still counted. For
    one that had not, the voters it ``named`` when it opened its leg, at most what one quarter takes; one of the release
    before names none, and gets that much."""
    q = Quarter["id", cid]
    if q is None:
        return 0
    if before["listed"]:
        return before["known"] + max(0, q.homes_taken - before["taken"])
    return min(named, capacity()) if type(named) is int and named >= 0 else capacity()


def bound_now(cid):
    """On a capital: the most voters it takes from a leg of quarter ``cid`` of a vote that opened before the capital kept
    a bound: as many as one quarter takes, or the people its directory has there now if they are more."""
    q = Quarter["id", cid]
    return max(capacity(), known_people(cid) if q is not None and q.homes_listed else 0)


def kept(row):
    """``row`` as the directory keeps it: none for one of the capital's own members whom no quarter holds besides."""
    if row.quarter == chain.self_id() and not row.also:
        row.delete()
        return None
    return row


def next_home(row):
    """The home of ``row`` ends: the first quarter of ``also`` that still holds homes becomes it, and with none the row
    goes. Returns the row, or None."""
    held = [q for q in row.also if counted(q)]
    if not held:
        row.delete()
        return None
    row.quarter, row.moving_to, row.since = held[0], "", chain.now()
    note_also(row, held[1:])
    return kept(row)


def row_of(principal):
    """On a capital: ``principal``'s row of the directory, moved on to their next home (``next_home``) when the quarter
    it names was deregistered."""
    row = HomeQuarter["id", principal]
    return row if row is None or counted(row.quarter) else next_home(row)


def home_of(principal):
    """On a capital: the quarter ``principal`` lives in, this canister for one of its own members, "" for nobody."""
    row = row_of(principal)
    if row is not None:
        return row.quarter
    return chain.self_id() if Member["id", principal] is not None else ""


def listed(cid):
    """On a capital: whether the quarter ``cid`` has listed all its members, so that the directory knows them all."""
    q = Quarter["id", cid]
    return cid == chain.self_id() or (q is not None and bool(q.homes_listed))


def names(value):
    if not (isinstance(value, list) and len(value) <= HOME_PAGE and all(chain.is_principal(p) for p in value)):
        raise Fail(f"users is a list of at most {HOME_PAGE} principals")
    return value


def claim(cid, users, listing=False, done=False):
    """``users`` join ``cid``, or are listed by it as its members from before (``listing``): each with no home lives there
    from now on. A join is refused whole, recording nothing, when one of them lives elsewhere. A listing answers those
    in ``elsewhere`` and notes ``cid`` on their row for the realm's people to settle: nobody is moved or removed.
    ``done``: ``cid`` has listed all its members."""
    elsewhere = {}
    for p in names(users):
        where = home_of(p)  # a row that names a deregistered quarter moves on, or goes, first (row_of)
        if where in ("", cid):
            if cid != chain.self_id() and HomeQuarter["id", p] is None:  # the capital's own members need no row
                HomeQuarter(id=p, quarter=cid, since=chain.now())
                took(cid)
            continue
        if not listing:
            raise Conflict(f"{p} is a member of the quarter {where} already: a move from there brings them here")
        elsewhere[p] = where
        row = HomeQuarter["id", p] or HomeQuarter(id=p, quarter=where, since=chain.now())
        if cid not in row.also:
            note_also(row, list(row.also) + [cid])
            took(cid)
    if done and Quarter["id", cid] is not None:
        Quarter["id", cid].homes_listed = chain.now()
    return {"elsewhere": elsewhere}


def let_go(cid, who, to):
    """``cid``, where ``who`` lives, lets them move to ``to``, which takes them in with ``take_in``."""
    where = home_of(who) or ("" if listed(cid) else cid)
    if where != cid:
        raise Forbidden(f"the realm's directory has {who} living in {where or 'no quarter'}, not in {cid}")
    if to != chain.self_id() and (Quarter["id", to] is None or Quarter["id", to].status != "active"):
        raise Fail(f"{to} is not an active quarter of this federation")
    row = HomeQuarter["id", who] or HomeQuarter(id=who, quarter=cid, since=chain.now())
    row.moving_to = to
    return {"quarter": cid}


def come_in(cid, who, source, census=""):
    """``who`` moves into ``cid`` from ``source``, which let them go there. Refused for a move the directory does not
    have, but from another quarter registered here that has not listed its members yet. ``census``: the fingerprint of
    the census record the move carries; the answer's ``census`` says whether it is the one ``who`` joined the realm with
    (core.letters)."""
    row = row_of(who)
    if row is None and source != cid and Quarter["id", source] is not None and not listed(source):
        row = HomeQuarter(id=who, quarter=source, moving_to=cid, since=chain.now())
    if row is None or row.quarter != source or row.moving_to != cid:
        raise Forbidden(f"the realm's directory has no move of {who} from {source} to {cid}")
    row.quarter, row.moving_to, row.since = cid, "", chain.now()
    note_also(row, [q for q in row.also if q != cid])
    took(cid)
    kept(row)  # the capital's own members need no row of their own: its Member rows answer for them
    if not census:
        return {"quarter": cid}
    record = CensusRecord["id", census]
    if record is not None and record.user == who:
        record.quarter = cid
    return {"quarter": cid, "census": record is not None and record.user == who}


def moved_on(cid, who, to):
    """``cid``, where ``who`` lives, let them go ``to``, a quarter registered here, which took them in without asking the
    directory, as a quarter of the release before does: they live there now. Taken in there already, it changes
    nothing."""
    if Quarter["id", to] is None:
        raise Forbidden(f"{to} is not a registered quarter of this federation")
    row = row_of(who)
    if row is not None and row.quarter == to and not row.moving_to:
        return {"quarter": to}
    if row is None or row.quarter != cid or row.moving_to != to:
        raise Forbidden(f"the realm's directory has no move of {who} from {cid} to {to}")
    return come_in(to, who, cid)


def take_back(cid, who):
    """``cid`` takes back the move of ``who``. Answers ``quarter``, where they live now: the quarter they moved to, when it
    took them in already."""
    row = row_of(who)
    if row is not None and row.quarter == cid:
        row.moving_to = ""
        row = kept(row)
    return {"quarter": row.quarter if row is not None else home_of(who)}


def release(cid, users):
    """``users`` left the realm from ``cid``. Where it was their home, the next quarter that holds a membership of theirs
    (``also``) becomes it (``next_home``); where it was not, it is no longer noted."""
    for p in names(users):
        row = row_of(p)
        if row is not None and row.quarter == cid:
            next_home(row)
        elif row is not None and cid in row.also:
            note_also(row, [q for q in row.also if q != cid])
            kept(row)
    return {}


STEPS = {"claim": lambda cid, a: claim(cid, a.get("users"), bool(a.get("listing")), bool(a.get("done"))),
         "move": lambda cid, a: let_go(cid, a.get("user"), a.get("to")),
         "arrive": lambda cid, a: come_in(cid, a.get("user"), a.get("from"), a.get("census") or ""),
         "cancel": lambda cid, a: take_back(cid, a.get("user")),
         "moved": lambda cid, a: moved_on(cid, a.get("user"), a.get("to")),
         "release": lambda cid, a: release(cid, a.get("users"))}


@op("quarter.sync")
def quarter_home(c, args):
    """On the capital, for one of its quarters (the caller): keep the realm's directory of homes. ``step``: ``claim``
    ``users`` (at most HOME_PAGE) who join there, refused whole when one lives in another quarter, or who are its
    members from before (``listing``), answering in ``elsewhere`` those who live in another quarter (``done``: it has
    listed all its members); ``move`` ``user`` ``to`` another quarter, from the caller, where
    they live; ``arrive`` ``user`` ``from`` the quarter that let them go to the caller; ``moved``: ``user``, whom the
    caller let go ``to`` a quarter of the release before, lives there now; ``cancel`` ``user``'s move, which answers
    ``quarter``, where they live now; ``release`` ``users`` (at most HOME_PAGE) who left the realm there."""
    if federated():
        raise Forbidden("only the capital keeps the directory of homes")
    q = registered(c.by)
    step = STEPS.get(args.get("step"))
    if step is None:
        raise Fail(f"step is one of {', '.join(STEPS)}")
    return step(q.id, args)


@op("user.view", read=True, returns="homes")
def home_conflicts(c, args):
    """On the capital: one page (``from``, ``count``) of the people more than one quarter holds a membership of, each with
    the quarter the realm's directory has them living in (``quarter``) and the others (``also``). The realm removes
    nobody by itself: its people settle each one. Returns ``homes`` and ``next``."""
    rows, more = page(HomeQuarter, args, lambda h: len(holding(h)) > 1)
    return {"homes": [{**view(h), "quarter": holding(h)[0], "also": holding(h)[1:]} for h in rows], "next": more}


def holding(row):
    """The quarters that hold a membership of ``row``'s person, the home first, but for those deregistered: what
    ``row_of`` keeps of it, read without a write."""
    return [q for q in [row.quarter] + list(row.also) if counted(q)]


def keep_home(step, **args):
    """On a quarter: ask the capital to keep the directory of homes (quarter_home). Raises Unavailable when it does not
    answer; a capital of the release before keeps none, and the answer is then ``kept`` false. A generator."""
    try:
        reply = yield from ask(capital(), "quarter_home", {"step": step, **args})
    except Exception as e:  # noqa: BLE001  a capital that is stopped or upgrading: the caller says to try again
        raise Unavailable(f"the realm's capital did not answer ({str(e)[:120]}): try again in a moment")
    if not reply.get("ok") and "unknown operation 'quarter_home'" in reply.get("error", ""):
        return {"ok": True, "kept": False}
    if reply.get("error") == "no reply":
        raise Unavailable("the realm's capital did not answer: try again in a moment")
    return reply


def home_step(step, **args):
    """Run directory step ``step`` for this canister: here, on a capital; at the capital, from a quarter. Raises Forbidden
    with the capital's reason when it refuses. A generator."""
    if not federated():
        return STEPS[step](chain.self_id(), args)
    reply = yield from keep_home(step, **args)
    if not reply.get("ok"):
        raise Forbidden(reply.get("error") or "the realm's capital refused it")
    return reply


def take_home(principal):
    """Before ``principal`` becomes a member here, by a join or an addition: the realm's directory gives them this home.
    Raises Conflict when they live in another quarter, Unavailable when the capital does not answer. A realm without
    quarters asks nobody. A generator."""
    yield from take_homes([principal])


def take_homes(principals):
    """``take_home`` for at most HOME_PAGE ``principals`` at once, all or none. A generator."""
    if federated() or is_capital():
        yield from home_step("claim", users=principals)


def let_move(principal, to):
    """``principal`` moves from here to ``to``: the directory lets them go. A generator."""
    if federated() or is_capital():
        yield from home_step("move", user=principal, to=to)


def take_move_back(principal):
    """``principal``'s move was refused: the directory keeps them here. A generator."""
    if federated() or is_capital():
        yield from home_step("cancel", user=principal)


def take_in(principal, source, census=""):
    """``principal`` moves in from ``source``, which the directory must have let them leave for here. Returns whether
    the census record ``census`` (a fingerprint) the move carries is the one they joined the realm with: as before when
    the capital keeps no directory, which cannot tell. A generator."""
    if not (federated() or is_capital()):
        return True
    reply = yield from home_step("arrive", user=principal, **{"from": source}, **({"census": census} if census else {}))
    return reply.get("kept") is False or bool(reply.get("census"))


def leave_home(principal):
    """``principal`` left the realm from here: ``leave_homes``. A generator."""
    return (yield from leave_homes([principal]))


def leave_homes(principals):
    """``principals`` left the realm from here, or are no members here after all. Leaving never waits for the capital:
    a quarter whose capital does not answer, or refuses, tells it again at each catch-up. Returns "", or the sentence
    that says so. A generator."""
    if not principals or not (federated() or is_capital()):
        return ""
    try:
        yield from home_step("release", users=principals)
        return ""
    except Fail as e:  # Unavailable, or a refusal such as that of a capital that deregistered this quarter
        remember(released=list((realm().sync_state or {}).get("released", [])) + list(principals))
        return f"the realm's capital has not let go of the home yet ({e}): this quarter tells it at each catch-up"


def refused_after_claim(principals):
    """A join or an addition here claimed the homes of ``principals`` and was then refused: the directory lets go again
    of those of them who are no members here after all. Only a trap, which undoes this canister's writes but not the
    capital's, leaves a home behind. A generator."""
    yield from leave_homes([p for p in principals if Member["id", p] is None])


def list_homes():
    """On a quarter, at each catch-up: tell the capital those who left while it did not answer, and list this quarter's
    members for the directory of homes, HOME_PAGE at a time from where the last catch-up stopped, until all are. A
    capital of the release before keeps no directory. A generator."""
    sent = [p for p in (realm().sync_state or {}).get("released", []) if Member["id", p] is None][:HOME_PAGE]
    told = set()
    if sent:  # those back since are members here again, and keep the home
        reply = yield from keep_home("release", users=sent)
        told = set(sent) if reply.get("ok") else told
    queued = (realm().sync_state or {}).get("released", [])  # read again: a removal may have come in meanwhile
    left = [p for p in queued if Member["id", p] is None and p not in told]
    if left != queued:
        remember(released=left)
    state = realm().sync_state or {}
    if state.get("homes_listed"):
        return
    after, listing = int(state.get("homes_after", 0)), state.get("homes_for")
    rows = Member.load_some(after + 1, HOME_PAGE)
    done = len(rows) < HOME_PAGE
    reply = yield from keep_home("claim", users=[m.id for m in rows], listing=True, done=done)
    if reply.get("kept") is False or not reply.get("ok"):
        return
    if (realm().sync_state or {}).get("homes_for") == listing:  # not started again for another capital meanwhile
        remember(homes_after=int(rows[-1]._id) if rows else after, homes_listed=done)


def arrival_record(body):
    """What the record of a ``user.arrive`` keeps of its body: the picture by its reference only, so that a picture the
    member removes is gone from this realm."""
    avatar = body.get("avatar", "")
    return {**body, "avatar": picture.reference(avatar)} if picture.is_data_url(avatar) else body


def on_secede(c, body):
    find(Quarter, c.by).delete()
    sync_log.note("quarter", c.by)
    return {"removed": c.by}
