"""The GGG interface: every method of ggg.did (ggg_methods) calls its operation here, through ``dispatch``.

Each call converts the GGG arguments to the operation's JSON, runs the operation (so permissions, governance
and the audit log apply as for ``read`` and ``run``), and builds the GGG reply from the operation's own reply: a record
holds what the operation showed this caller and nothing else, its values typed from the rows the operation touched
(``record``). The conversion follows the types of ggg_did: GGG has nanoseconds, principals, variants,
references as records, where Realms GOS has seconds, text, lower-case text and ``Kind:id``. Ratios are
in hundred-millionths on both sides. Types are ggg_did.SCHEMA's type expressions (``"opt vec Ref"``): the canister's
Python keeps no types at run time. tests/ggg/test_candid.py checks the methods against ggg.did.

A GGG Date (``YYYY-MM-DD``, a day in the realm's time zone) is the second Realms GOS keeps it as: the day's start, or for
a day something is due by, the start of the next day (core.localtime.date_seconds, which names the exceptions). GGG's Entitlement is the row Realms
GOS calls License, which keeps its name so that stored licences stay where they are.
"""
import json

from basilisk import Principal  # tests replace it, to accept their names for principals

import ggg
import ggg_did
from api import crypto, links, tasks
from api.treasury import EPOCHS
from api.setup import VERSION, public_facts
from core import auth, chain, change_list, compliance, db, legislation, localtime, pending
from core.candid import Principal as ParsedPrincipal, Reader, idl_hash, quote
from core.op import dispatch, ops, run as drive
from ggg_did import METHODS, SCHEMA

NS = 1_000_000_000
STANDARDS = (("ICRC-10", "https://github.com/dfinity/ICRC/blob/main/ICRCs/ICRC-10/ICRC-10.md"),
             ("GGG", f"https://github.com/smart-social-contracts/ggg/blob/v{ggg_did.VERSION}/ggg.did"))
# GGG fields Realms GOS names otherwise.
RENAME = {("DelegationGrantArgs", "scope"): "operations", ("DelegationRequestArgs", "scope"): "operations",
          ("DelegationDecideArgs", "scope"): "operations", ("QuarterRegisterArgs", "canister"): "quarter",
          ("ResolutionQueryArgs", "search"): "text", ("Land", "zones"): "lies_in",
          # The member a delegate calls for is not who the call_for operation acts as: the delegate acts as itself.
          ("CallForArgs", "on_behalf_of"): "grantor", ("ReadForArgs", "on_behalf_of"): "grantor",
          # GGG 0.3.1 renamed licences entitlements; the rows keep their fields' names (api.entitlements).
          ("Court", "entitlement"): "license", ("NFTToken", "required_entitlement"): "required_license",
          ("NFTTokenRegisterArgs", "required_entitlement"): "required_license",
          ("Calendar", "entitlement_review_cycle"): "license_review_cycle", ("FilingMessage", "from"): "sender",
          ("FederalVoteLeg", "voter"): "quarter"}
# GGG times that Realms GOS rounds up to the second, where it rounds every other time down: a time something must not
# precede (a proposal's effective_at), not one it must not outlast (an expiry, a deadline).
CEIL = {("ProposalCreateArgs", "effective_at")}
# GGG lists of pairs that Realms GOS keeps as a map, with the fields holding the key and the value.
MAPS = {("TenderCreateArgs", "rubric"): ("criterion", "weight"), ("Tender", "rubric"): ("criterion", "weight"),
        ("CredentialIssueArgs", "fields"): (0, 1), ("CredentialIssued", "header"): (0, 1),
        ("CredentialVerifyArgs", "header"): (0, 1), ("KeyGrantArgs", "keys"): ("principal", "wrapped_dek"),
        ("DocumentStoreArgs", "keys"): ("principal", "wrapped_dek"),
        ("DocumentShareArgs", "keys"): ("principal", "wrapped_dek"), ("BidScoreArgs", "scores"): ("criterion", "score"),
        ("Fund", "balances"): ("symbol", "amount"), ("Release", "chapters"): ("subject_matter", "checksum"),
        ("QuarterReportArgs", "zones"): (0, 1)}
# GGG lists of records that Realms GOS keeps as a map from one field to the rest.
KEYED = {("BidsRevealArgs", "openings"): "bid"}
# GGG entities that are Realms GOS rows of another name, and the other way: a Ref names the GGG entity.
ENTITIES = {"Entitlement": "License"}
REF_KINDS = {row: entity for entity, row in ENTITIES.items()}
# Fields GGG requires that the realm's own reply does not show to every caller: to one it does not show them to, a
# GGG reply gives the empty value of their type (GGG wishes: make them optional).
NOT_SHOWN = {("Bid", "payload_ref"),  # a sealed bid's encrypted reference, until bidding has closed
             ("Entitlement", "applied_at"), ("Entitlement", "conditions"),  # no read of the realm shows them
             ("Land", "registered_by"), ("Land", "metadata"), ("Zone", "metadata")}
# GGG Dates that Realms GOS keeps as the date's text, not as a second.
TEXT_DATES = {"date_of_birth"}
# Set to a list by the tests: every required field a reply had no value for is added to it.
STRICT = None
KINDS = {}


class BadArgument(Exception):
    pass


# ---- Types


# Types of other canisters' interfaces that the realm encodes by type (to_binary), by names ggg.did does not use: the
# ICRC-7 ledger's mint argument (ic-tokens' nft_backend.did, as src/declarations/file_registry/file_registry.did has it),
# whose metadata mixes Nat, Int and Text values that Candid text could not carry (api.assets.mint_arg).
OUTSIDE = {
    "NftMintArg": ("record", {"token_id": "opt nat", "owner": "NftAccount",
                              "metadata": "opt vec (text, NftMetadataValue)"}),
    "NftAccount": ("record", {"owner": "principal", "subaccount": "opt blob"}),
    "NftMetadataValue": ("variant", {"Int": "int", "Nat": "nat", "Blob": "blob", "Text": "text"}),
}


def kind(t):
    """A type expression as ``(kind, detail)``: ``opt`` or ``vec`` and the inner type, ``tuple`` and its types,
    ``time``, ``record`` or ``variant`` and the name, or ``prim`` and the Candid type."""
    if t not in KINDS:
        if t.startswith(("opt ", "vec ")):
            KINDS[t] = (t[:3], t[4:])
        elif t.startswith("("):
            KINDS[t] = ("tuple", t[1:-1].split(", "))
        elif t in ("Timestamp", "Duration"):
            KINDS[t] = ("time", t)
        elif t == "Date":
            KINDS[t] = ("date", t)
        else:
            named = SCHEMA.get(t) or OUTSIDE.get(t)
            KINDS[t] = (named[0], t) if named else ("prim", t)
    return KINDS[t]


def fields(t):
    return (SCHEMA.get(t) or OUTSIDE[t])[1]


def is_record(t):
    return t is not None and kind(t)[0] == "record"


def is_variant(t):
    return t is not None and kind(t)[0] == "variant"


def unwrap(t):
    return t[4:] if t.startswith("opt ") else t


def camel(text):
    return "".join(part.capitalize() for part in str(text).split("_"))


def snake(name):
    return "".join("_" + ch.lower() if ch.isupper() else ch for ch in name).lstrip("_")


def entity(t):
    """The ggg entity class a GGG record type stands for, or None."""
    cls = getattr(ggg, ENTITIES.get(t, t), None) if is_record(t) else None
    return cls if isinstance(cls, type) and hasattr(cls, "load_some") else None


# ---- Realms GOS to GGG


# The rows a reply has read, held until it is built: ic-python-db keeps a row in memory only while something refers to it,
# and a record reads a row's relation for FIX and again to compare it with the operation's view. reply() empties it.
HELD = []


def get(x, name):
    if x is None:
        return None
    if isinstance(x, dict):
        return x.get(name)
    v = getattr(x, name, None)
    if hasattr(v, "_id"):
        HELD.append(v)
    return v


def ident(x):
    if isinstance(x, (str, int)):
        return str(x)
    if isinstance(x, dict):
        return str(x.get("id", ""))
    return str(getattr(x, "id", None) or getattr(x, "_id", ""))


def principal(x):
    return Principal.from_str(ident(x))


def many(x):
    if x is None or x == "":
        return []
    if isinstance(x, dict):
        return list(x.values())
    return list(x)


def blob(x):
    if isinstance(x, bytes):
        return x
    try:
        return bytes.fromhex((x or "").removeprefix("sha256:"))
    except ValueError:
        return x.encode()


def value(x):
    """Any JSON-like data as an ICRC-3 value."""
    if isinstance(x, bool):
        return {"Nat": int(x)}
    if isinstance(x, int):
        return {"Nat": x} if x >= 0 else {"Int": x}
    if isinstance(x, bytes):
        return {"Blob": x}
    if isinstance(x, (list, tuple)):
        return {"Array": [value(i) for i in x]}
    if isinstance(x, dict):
        return {"Map": [(str(k), value(v)) for k, v in x.items()]}
    if x is None:
        return {"Map": []}
    return {"Text": x if isinstance(x, str) else ident(x) if hasattr(x, "_id") else str(x)}


def ref(x):
    if isinstance(x, dict):
        return {"kind": str(x.get("kind", "")), "id": str(x.get("id", ""))}
    if hasattr(x, "_id"):
        return {"kind": REF_KINDS.get(type(x).__name__, type(x).__name__), "id": ident(x)}
    kind, _, key = str(x or "").rpartition(":")
    if not kind and key:  # a bare id names a user, as Realms GOS reads it; an organization is written Organization:<id>
        kind = "User"
    return {"kind": REF_KINDS.get(kind, kind), "id": key}


def unset(x, t):
    return x is None or x == "" or (x == 0 and kind(t)[0] in ("time", "date"))


def date_out(x, field, record=""):
    """The GGG Date that Realms GOS keeps as ``x`` for the date ``field`` of GGG record ``record``: a second, or the
    date's text."""
    if isinstance(x, str) and not x.isdigit():
        return x
    return localtime.date_text(int(x or 0), field, record)


def date_in(x, field, record=""):
    """A GGG Date as Realms GOS takes it, for the date ``field`` of GGG record ``record``; BadArgument for a text that
    is no real date."""
    try:
        seconds = localtime.date_seconds(x, field, record)
    except ValueError as e:
        raise BadArgument(str(e))
    return x if field in TEXT_DATES else seconds


def to_ggg(x, t):
    """Realms GOS data (a row, a dict, text, seconds) as a value of GGG type ``t``."""
    k, detail = kind(t)
    if k == "time":
        return int(EPOCHS.get(x, x) or 0) * NS  # Realms GOS names some periods ("monthly")
    if k == "date":
        return date_out(x, "")
    if k == "opt":
        return None if unset(x, detail) else to_ggg(x, detail)
    if k == "vec":
        return [to_ggg(i, detail) for i in many(x)]
    if k == "tuple":
        return tuple(to_ggg(i, a) for i, a in zip(x, detail))
    if t == "Value":
        return value(x)
    if t == "Ref":
        return ref(x)
    if k == "record":
        if STORED and STORED[-1] and isinstance(x, str):
            x = Partial(id=x)  # a kept reply's id: the view shows the id alone (encoded)
        # An operation's view of a row, or its id. From a view, the record holds what the view shows and nothing else: a
        # GGG reply never gives a caller more than the operation's own reply does. Its values come from the row, for
        # their types (a relation is a Ref, a time a Timestamp), unless the view shows one otherwise.
        row = load(t, x) if entity(t) and isinstance(x, (str, dict)) else None
        return record(row or x, t, x if row is not None and isinstance(x, dict) else None)
    if k == "variant":
        return variant(x, t)
    if t == "principal":
        return principal(x)
    if t == "bool":
        return bool(x)
    if t == "blob":
        return blob(x)
    if t == "text":
        return "" if x is None else ident(x)
    if t == "null":
        return None
    return len(x) if isinstance(x, list) else int(x or 0)  # a count, where the operation lists what it counted


def plain(v):
    """A value as a reply writes it: a row as its id, a number as its digits."""
    if hasattr(v, "_id"):
        return ident(v)
    if isinstance(v, (list, tuple)):
        return [plain(i) for i in v]
    if isinstance(v, dict):
        return {k: plain(i) for k, i in v.items()}
    if isinstance(v, bool) or v is None:
        return v
    return str(v) if isinstance(v, int) else v


def same(raw, seen):
    """Whether the row's value ``raw`` is the value the operation's reply shows as ``seen``."""
    return plain(raw) == plain(seen) or (raw in (None, "") and seen in (None, ""))


def left_out(ft):
    """The empty value of GGG type ``ft``, for a field a Partial view leaves out on purpose: no value is missing."""
    global STRICT
    strict, STRICT = STRICT, None
    try:
        return None if kind(ft)[0] == "opt" or unwrap(ft) == "Date" else to_ggg(None, ft)
    finally:
        STRICT = strict


def record(x, name, view=None):
    """GGG record ``name`` of ``x``, a row or a dict. With ``view``, the operation's reply for the row ``x``: a field
    the view does not show is not shown (null, an empty list, or for a field GGG requires the empty value of its type,
    NOT_SHOWN), and one the view shows otherwise than the row holds it is as the view shows it (``same``). A field
    ``FIX`` works out from the row stays, unless the view shows the row's field otherwise."""
    shown_fix = view is not None and name in FIX_FIELDS and set(FIX_FIELDS[name]) <= set(view)
    source = view if view is not None and name in FIXED_FROM_VIEW else x
    # what the view shows already is not worked out again
    fixed = FIX[name](source) if name in FIX and not shown_fix else {}
    out = {}
    for w, ft in fields(name).items():
        field = RENAME.get((name, w), w)
        if isinstance(view, Partial) and field not in view and w not in fixed:
            out[w] = left_out(ft)
            continue
        if view is not None and field in view and not same(get(x, field), view[field]):
            raw = view[field]  # the operation shows it otherwise: masked, translated, worked out for this caller
        elif w in fixed:
            raw = fixed[w]
        elif view is not None and field not in view:
            raw = None
        else:
            raw = get(x, field)
        if (name, w) in KEYED and isinstance(raw, dict):
            raw = [{KEYED[name, w]: key, **val} for key, val in raw.items()]
        if (name, w) in MAPS and isinstance(raw, dict):
            k, v = MAPS[name, w]
            raw = [(key, val) if k == 0 else {k: key, v: val} for key, val in raw.items()]
        if STRICT is not None and raw is None and kind(ft)[0] not in ("opt", "vec") and not (
                view is not None and ((name, w) in NOT_SHOWN or isinstance(view, Partial))):
            STRICT.append(f"{name}.{w}")
        if unwrap(ft) == "Date":
            out[w] = None if ft != "Date" and unset(raw, "Date") else date_out(raw, w, name)
        else:
            out[w] = to_ggg(raw, ft)
    return out


def variant(x, name):
    cases = fields(name)
    if name in FIX:
        x = FIX[name](x)
    if isinstance(x, dict) and len(x) == 1 and next(iter(x)) in cases:
        case, payload = next(iter(x.items()))
        return {case: to_ggg(payload, cases[case])}
    case = camel(x)
    if case not in cases:
        if STRICT is not None:
            STRICT.append(f"{name}: {x!r}")
        case = next(iter(cases))
    return {case: to_ggg(None if cases[case] == "null" else x, cases[case])}


# The values a GGG record has where the Realms GOS row has none, or another shape (docs/ggg/spec.md §1).
def realm_fix(r):
    """A Realm record's facts beyond its row, as the realm's own realm_info shows them (api.setup.public_facts)."""
    facts = public_facts(r)
    return {k: facts[k] for k in ("member_count", "voting_threshold", "voting_quorum", "casting_vote", "installed_version",
                                  "accounting_currency_rounding")} | {
        "sync_sources": list(links.sources()), "memberships": list(links.links_of(links.Membership)),
        "accounting_currency_decimals": get(r, "accounting_currency_decimals") if get(r, "accounting_currency") else None}


# The fields a costly FIX works out, which an operation's view may show already (realm_info shows a Realm's).
# What FIX works out from the operation's view rather than the row, when the reply gives one: a pending action's call
# and result as its card shows them to this caller (core.pending.card), which blanks the secrets for other readers.
FIXED_FROM_VIEW = {"PendingAction"}
FIX_FIELDS = {"Realm": ("member_count", "voting_threshold", "voting_quorum", "casting_vote", "installed_version",
                        "accounting_currency_rounding", "sync_sources", "memberships", "accounting_currency_decimals")}


def realm_record():
    """GGG's realm_info: the realm's own realm_info reply, with its sync sources and memberships, in GGG's shape."""
    out = local("realm_info")
    shown = {**(out.get("realm") or {}), "sync_sources": out.get("sync_sources", []),
             "memberships": out.get("memberships", [])}
    return to_ggg(shown if shown.get("id") else ggg.Realm["1"], "Realm")


def rounding(stored, decimals):
    """A token's rounding as GGG has it: the stored one, or 2 (the cent, at most its decimals), which legislation rounds
    to when none is stored (api.treasury.rounding_of)."""
    return stored if stored is not None else min(2, int(decimals or 0))


# Whether the caller is on a department's staff, (department, caller) -> bool, for the length of one reply: a page of
# documents asks it of each, and building a reply writes nothing, so the answer cannot change under it. reply() empties it.
STAFF = {}


def reads_document(d):
    """crypto.reads_ciphertext for the caller, asking after the staff of the document's department once per reply."""
    caller, department = chain.caller(), get(d, "department")
    if crypto.holds_key(d, caller):
        return True
    if (department, caller) not in STAFF:
        STAFF[department, caller] = crypto.on_staff(department, caller)
    return STAFF[department, caller]


def scheduled_task(t):
    """A task of the realm's scheduler as GGG's Task, which is one operation at a time: the task's first step and
    first schedule. The tasks the realm itself schedules, such as a proposal's run, are the realm's."""
    t = t if isinstance(t, dict) else tasks.summary(t)
    step, when = (t["steps"] or [{}])[0], (t["schedules"] or [{}])[0]
    by = "Realm:1" if t["creator"] == chain.self_id() else f"User:{t['creator']}"
    return {"id": t["name"], "op": step.get("op", ""), "args": step.get("args"), "at": when.get("run_at", 0),
            "reason": step.get("reason"), "status": tasks.STATUS[t["status"]], "scheduled_by": by,
            "event": t["event"]}


def dispatch_status(d):
    """A dispatch's status as GGG's variant: confirmed with when and the receipt, or failed with the reason."""
    status = get(d, "status")
    if status == "confirmed":
        return {"Confirmed": {"at": get(d, "outcome_at"), "receipt": get(d, "receipt")}}
    return {"Failed": get(d, "failure")} if status == "failed" else {"Queued": None}


def action(a):
    """A Realms GOS proposal action, ``{op, args}``, as a GGG ProposalAction: a call of the operation's ggg_ method
    with its arguments in Candid. An operation GGG lacks keeps its name, with its JSON arguments."""
    a = a or {}
    if isinstance(a, dict) and len(a) == 1 and next(iter(a)) in ("Motion", "Call", "Code"):
        return a
    if not a.get("op"):
        return {"Motion": None}
    op, args = a["op"], a.get("args") or {}
    if not isinstance(args, dict):  # stored before a filing refused it: kept as the operation's name with its JSON
        return {"Call": {"method": str(op), "arg": json.dumps(args, sort_keys=True).encode()}}
    # An install that names a release runs as one, whatever change list it carries beside it (core.change_list).
    if op == "codex_install" and args.get("checksum") and change_list.names_change_list(args):
        return {"Code": {"url": args.get("url", ""), "checksum": args["checksum"]}}
    # A codex package named with its checksum: GGG's CodexSource.Registry has no checksum, so the call keeps its JSON
    # arguments, as an operation GGG lacks does, rather than lose the digest the vote approves.
    if op == "codex_install" and "checksum" in args and change_list.names_package(args):
        return {"Call": {"method": op, "arg": json.dumps(args, sort_keys=True).encode()}}
    return {"Call": call_record(op, args)}


def call_record(op, args):
    """An operation's call as GGG's ``Call``: its ggg_ method with its arguments in Candid. An operation GGG lacks keeps
    its name, with its JSON arguments, and so does a call whose arguments do not have the types of its method: one
    stored before a filing refused such a call (``call_refusal``)."""
    if op not in METHODS:
        return {"method": op, "arg": json.dumps(args, sort_keys=True).encode()}
    try:
        return candid_call(op, args)
    except Exception:
        return {"method": op, "arg": json.dumps(args, sort_keys=True).encode()}


def candid_call(op, args):
    """The call of operation ``op`` (one GGG has) with ``args`` as GGG's ``Call``; raises when ``args`` do not have the
    types of its method."""
    arg_t = METHODS[op][0]
    return {"method": f"ggg_{op}", "arg": to_binary(ggg_args(op, args) if arg_t else None, arg_t)}


def call_refusal(op, args):
    """Why a call of ``op`` with ``args`` cannot be kept to run later (a proposal's action, a pending action), or None:
    its arguments do not have the types of the operation's GGG method, so no GGG reader could show it. A call that
    names no operation by its name is refused where its operation is looked up, not here."""
    if not isinstance(op, str) or op not in METHODS or not isinstance(args, dict):
        return None
    global STRICT
    strict, STRICT = STRICT, None  # arguments are converted here, not a reply: one left out takes its default
    try:
        candid_call(op, args)
    except Exception as e:
        return f"the arguments of {op} do not have the types its GGG method takes: {str(e)[:200]}"
    finally:
        STRICT = strict
    return None


def scope(row, key):
    s = get(row, "scope")
    return s.get(key) if isinstance(s, dict) else None


GROUP = "group:"


def pending_action(a):
    """A pending action's call, in Candid, and, once the call ran, its reply, Candid-encoded with the method's own type:
    as its card shows them to the caller, or from the row with their secrets blank and the summary without their lines
    (core.pending.without_secrets), since only the grantor and the delegate, calling in person, read those."""
    method, args, result = get(a, "method"), get(a, "args"), get(a, "result")
    out = {}
    if hasattr(a, "_id"):
        shown = pending.without_secrets(method, {"args": args or {}, "result": result, "summary": get(a, "summary") or []})
        args, result, out["summary"] = shown["args"], shown["result"], shown["summary"]
    ran = get(a, "status") == "done" and result and result.get("ok")
    kept = encoded(method, args, {k: v for k, v in result.items() if k != "ok"}, stored=True) if ran else None
    return {**out, "call": call_record(method, args), "result": kept}


STORED = []  # set while a stored reply is encoded (``encoded``): a record it names by its id shows the id alone


class Partial(dict):
    """A view that shows a record in part on purpose (a kept reply's id alone, a federal vote's outcome, an invoice's
    status): what it leaves out is not shown, and no value is missing."""


def encoded(op, args, out, stored=False):
    """The reply ``out`` of operation ``op`` called with ``args`` as GGG's ``Ok`` value, Candid-encoded with the method's own
    type. An operation GGG lacks replies in JSON, as its arguments are. A ``stored`` reply, a pending action's kept
    result, is shown as it was kept: a record it names by its id is the id alone, never the row as it is now, which may
    hold what the reply did not."""
    if op not in METHODS:
        return json.dumps(out, sort_keys=True).encode()
    ok_t = fields(METHODS[op][1])["Ok"]
    STORED.append(stored)
    try:
        return to_binary(ok_value(op, args, out, ok_t), ok_t)
    finally:
        STORED.pop()


class Shown:
    """A record built from what a reply holds, not from the row: the approval of a pending action shows the reply with its
    secrets, which the row never keeps."""

    def __init__(self, fields):
        self.__dict__.update(fields)


def named(row):
    """A grant's or request's ``scope`` in GGG: its groups as ``group:<id>``, or the permissions it names."""
    groups = scope(row, "groups")
    return [GROUP + g for g in groups] if groups else scope(row, "operations") or []


def status_of_link(m):
    """The status of a membership link, from its row or from a list that already has it as GGG does."""
    return links.link_status(m) if hasattr(m, "ended_by") else get(m, "status")


FIX = {
    "Realm": realm_fix,
    "Token": lambda t: {"rounding": rounding(get(t, "rounding"), get(t, "decimals"))},
    "SyncSource": lambda s: {"source": links.source_ref(s), "status": links.link_status(s)},
    "Follower": lambda f: {"capital": get(f, "id"), "status": links.link_status(f),
                           "compliance": compliance.of(get(f, "compliance"))},
    "Membership": lambda m: {"realm": get(m, "id") or get(m, "realm"), "status": status_of_link(m)},
    "MemberRealm": lambda m: {"capital": get(m, "id"), "status": status_of_link(m)},
    # A quarter left splitting or merging by a release before 0.8.3 is active to GGG 0.3.1, which has neither.
    "Quarter": lambda q: {"compliance": compliance.of(get(q, "compliance")),
                          "status": "active" if get(q, "status") in ("splitting", "merging") else get(q, "status")},
    "Member": lambda m: {"user": get(m, "user") or ident(m)},
    "User": lambda u: {"private_data": get(u, "private_data") if ident(u) == chain.caller() else None},
    "ProposalAction": lambda a: action(legislation.carried(a)),  # a federal vote's too: no secret its call carries
    "Mandate": lambda m: {"max_value": get(m, "max_value") or scope(m, "max_value"),
                          "symbol": get(m, "symbol") or scope(m, "symbol")},
    "FederalVote": lambda v: {"title": get(v, "title") or (get(v, "action") or {}).get("title", ""),
                              "voters": get(v, "voters") or "quarters"},
    "Event": lambda e: {"agent": bool(get(e, "agent"))},
    # The ciphertext of a document stays with its staff and key holders (I-PRV-4), as in crypto.document_get.
    "Document": lambda d: {} if reads_document(d) else crypto.CONCEALED,
    "Task": scheduled_task,
    "Dispatch": lambda d: {"status": dispatch_status(d)},
    "Proposal": lambda p: proposal_fix(p),
    "Invite": lambda i: invite_fix(i),
    # The replayed operation's JSON reply stands in for a Candid one.
    "ProposalResult": lambda r: r if "Reply" in r or "Error" in r else {"Error": r.get("error", "")}
    if not r.get("ok", True) else {"Reply": json.dumps(r, sort_keys=True).encode()},
    "DelegableOperation": lambda d: {"operation": get(d, "operation") or get(d, "op")},
    "Delegation": lambda d: {"scope": named(d)},
    "DelegationRequest": lambda d: {"scope": named(d)},
    "PendingAction": lambda a: pending_action(a),
    "Policy": lambda p: {"m": get(p, "m") or 1, "n": get(p, "n") or 1, "veto": get(p, "veto") or [],
                         "quorum": int(get(p, "quorum") or 0)},
    "UserEntry": lambda e: entry(get(e, "user") or e),
    "Verdict": lambda v: {"issued_by": get(v, "issued_by") or ""},
    # The department an application is with is the one that issues it; an application filed before 0.8.3 was filed by
    # its holder.
    "Entitlement": lambda e: {"department": ident(get(e, "issued_by")) or None, "by": get(e, "by") or get(e, "holder")},
    "CodexSource": lambda c: c if "Package" in c or "Registry" in c or "Release" in c else
    {"Package": c} if "manifest" in c else {"Registry": c} if "codex" in c else {"Release": c},
    "SetupStep": lambda s: s if len(s) == 1 else {camel(s.get("step")): {k: v for k, v in s.items() if k != "step"}},
    "DepartmentEditArgsHead": lambda h: h if isinstance(h, dict) else {"Set": h} if h else {"Clear": None},
}


def invite_fix(invite):
    """An invite is named by its handle, as invite_list names it: its id, the code's digest, is no reply's to give."""
    from api import members

    return {"id": members.handle(invite)} if hasattr(invite, "_id") else {}


# What invite_list shows of an invite (api.members.invite_list): never who redeemed it, nor its code
INVITE_SHOWN = ("profile", "department", "position", "max_uses", "uses", "expires_at", "revoked", "created_by")


def invite_shown(name):
    """The invite ``name`` (its handle) names, as invite_list shows it, for the replies that name an invite by it."""
    from api import members

    return {**db.view(members.invite_named(name), *INVITE_SHOWN), "id": name}


def proposal_fix(p):
    """A proposal's carried call and its result as anyone who reads them sees them (legislation.proposal_shown): without
    what the operation keeps secret (``secret=``), so that a record built from the row, where a reply gives only the
    proposal's id, shows no more than proposal_get does. A realm-wide proposal names no department."""
    stored = get(p, "action")
    out = {"action": action(legislation.carried(stored)),
           "department": None if getattr(get(p, "department"), "is_root", False) else get(p, "department")}
    if isinstance(stored, dict) and get(p, "result") is not None:
        out["result"] = legislation.kept(stored.get("op"), get(p, "result"))
    return out


def entry(user):
    """A UserEntry: the User, and the Member where there is one, as a card (members.card) shows them when it is one, else
    their rows. A caller with no User row (the controller) is a User of its principal alone."""
    uid = ident(user)
    member = ggg.Member["id", uid]
    if isinstance(user, dict) and member is not None and "status" in user:
        member = {"id": uid, "user": uid, "status": user["status"], "joined_at": user.get("joined_at")}
    shown = user if isinstance(user, dict) else ggg.User["id", uid] or {"id": uid}
    return {"user": shown, "member": member}


def unaction(case, payload):
    if case == "Code":
        return {"op": "codex_install", "args": payload}
    if case != "Call":
        return None
    method, data = payload["method"], bytes.fromhex(payload["arg"])
    op = method.removeprefix("ggg_")
    if method.startswith("ggg_") and op in METHODS:
        if not data.startswith(b"DIDL"):
            raise BadArgument(f"the arguments of {method} are not Candid")
        try:
            values = Reader(chain.candid_decode(data)).args()
        except ValueError as e:
            raise BadArgument(f"the arguments of {method} do not decode: {e}")
        arg_t = METHODS[op][0]
        if len(values) != (1 if arg_t else 0):
            raise BadArgument(f"{method} takes {1 if arg_t else 0} argument(s), not {len(values)}")
        return {"op": op, "args": request(op, arg_t, from_candid(values[0], arg_t)) if arg_t else {}}
    if op != method and op in ops():  # an operation only Realms GOS has, with JSON arguments
        return {"op": op, "args": json.loads(data or b"{}")}
    raise BadArgument(f"this realm has no method {method}")


# Variants Realms GOS writes otherwise, from their GGG case and its converted payload.
UNFIX = {
    "ProposalAction": unaction,
    "CodexSource": lambda case, payload: payload,
    "SetupStep": lambda case, payload: {"step": snake(case), **payload},
    # Named for the first inline `variant { Set : principal; Clear }` in ggg.did (department_edit's head): every copy of
    # the shape is this class, so governance_update's casting_vote is a principal, or "", as well.
    "DepartmentEditArgsHead": lambda case, payload: payload or "",
}


def ggg_args(op, args):
    """An operation's JSON arguments as the GGG argument of its method: the other way from ``request``."""
    arg_t, args = METHODS[op][0], dict(args or {})
    if arg_t is None:
        return None
    if not is_record(arg_t):
        return to_ggg(args if is_variant(arg_t) else args.get(KEY.get(op, op.split("_")[0])), arg_t)
    hints, key = fields(arg_t), KEY.get(op, op.split("_")[0])
    if "id" in hints and key in args:
        args["id"] = args.pop(key)
    if "cursor" in hints and "from" in args:
        args["cursor"] = str(args.pop("from"))
    if "limit" in hints and "count" in args:
        args["limit"] = args.pop("count")
    global STRICT
    strict, STRICT = STRICT, None  # an argument left out takes its default: not a reply missing a value
    try:
        return to_ggg(args, arg_t)
    finally:
        STRICT = strict


def to_candid(v, t):
    """A GGG value of type ``t`` as candid text, with every field named by its number."""
    k, detail = kind(t)
    if k == "time":
        return f"({v} : nat64)"  # parenthesised, so that `opt` takes the number and not the annotation
    if k == "date":
        return quote(v)
    if k == "opt":
        return "null" if v is None else f"opt {to_candid(v, detail)}"
    if k == "vec":
        return "vec { " + "; ".join(to_candid(i, detail) for i in v) + " }"
    if k == "tuple":
        return "record { " + "; ".join(to_candid(i, a) for i, a in zip(v, detail)) + " }"
    if k == "record":
        return "record { " + "; ".join(f"{idl_hash(f)} = {to_candid(v[f], ft)}" for f, ft in fields(t).items()) + " }"
    if k == "variant":
        case, payload = next(iter(v.items()))
        return f"variant {{ {idl_hash(case)} = {to_candid(payload, fields(t)[case])} }}"
    if t == "text":
        return quote(v)
    if t == "bool":
        return "true" if v else "false"
    if t == "principal":
        return f"principal {quote(v.to_str() if hasattr(v, 'to_str') else str(v))}"
    if t == "blob":
        return 'blob "' + "".join(f"\\{b:02x}" for b in v) + '"'
    return "null" if t == "null" else f"({v} : {t})"



# ---- GGG to binary Candid


PRIMITIVE_CODES = {"null": -1, "bool": -2, "nat": -3, "int": -4, "nat8": -5, "nat16": -6, "nat32": -7, "nat64": -8,
                   "int8": -9, "int16": -10, "int32": -11, "int64": -12, "text": -15, "reserved": -16, "principal": -24}
FIXED_SIZE = {"nat8": 1, "nat16": 2, "nat32": 4, "nat64": 8, "int8": 1, "int16": 2, "int32": 4, "int64": 8}
OPT, VEC, RECORD, VARIANT = -18, -19, -20, -21


def to_binary(v, t):
    """``v``, a GGG value of type ``t`` (no type: no argument), as a binary Candid message typed by ``t`` itself.

    Not Candid text through ``chain.candid_encode``: the IC encodes text by inferring each value's type, so a list takes
    its first element's type and a variant inferred from one case has that case alone. Every element of a list of
    variants then reads as the first element's case: all of a proposal's votes as the first voter's choice."""
    types = BinaryTypes()
    codes = [types.code(t)] if t else []
    body = types.value(v, t) if t else b""
    return (b"DIDL" + leb128(len(types.entries)) + b"".join(types.entries) + leb128(len(codes))
            + b"".join(sleb128(c) for c in codes) + body)


class BinaryTypes:
    """The type table of one binary Candid message, built as its values are written. A named type has one entry,
    which may refer to itself."""

    def __init__(self):
        self.entries, self.index = [], {}

    def code(self, t):
        k, detail = kind(t)
        if k == "time":
            return PRIMITIVE_CODES["nat64"]
        if k == "date":
            return PRIMITIVE_CODES["text"]
        if k == "prim" and t != "blob":
            return PRIMITIVE_CODES[t]
        if t not in self.index:
            self.index[t] = len(self.entries)  # before its contents, which may name it
            self.entries.append(b"")
            self.entries[self.index[t]] = self.entry(t, k, detail)
        return self.index[t]

    def entry(self, t, k, detail):
        if t == "blob":
            return sleb128(VEC) + sleb128(PRIMITIVE_CODES["nat8"])
        if k in ("opt", "vec"):
            return sleb128(OPT if k == "opt" else VEC) + sleb128(self.code(detail))
        cases = layout(t)
        return (sleb128(VARIANT if k == "variant" else RECORD) + leb128(len(cases))
                + b"".join(leb128(i) + sleb128(self.code(ft)) for i, _, ft in cases))

    def value(self, v, t):
        k, detail = kind(t)
        if k == "time":
            return int(v).to_bytes(8, "little")
        if k == "date":
            return primitive(v, "text")
        if k == "opt":
            return b"\x00" if v is None else b"\x01" + self.value(v, detail)
        if k == "vec":
            return leb128(len(v)) + b"".join(self.value(x, detail) for x in v)
        if k == "variant":
            case, payload = next(iter(v.items()))
            cases = layout(t)
            index = [name for _, name, _ in cases].index(case)
            return leb128(index) + self.value(payload, cases[index][2])
        if k in ("record", "tuple"):
            return b"".join(self.value(v[name], ft) for _, name, ft in layout(t))
        return primitive(v, t)


def layout(t):
    """A record's, tuple's or variant's ``(id, key, type)`` in the order of their ids, as Candid lays them out: a named
    field's id is the hash of its name, a tuple's its position."""
    k, detail = kind(t)
    if k == "tuple":
        return [(i, i, ft) for i, ft in enumerate(detail)]
    return sorted((idl_hash(name), name, ft) for name, ft in fields(t).items())


def primitive(v, t):
    if t in ("null", "reserved"):
        return b""
    if t == "bool":
        return b"\x01" if v else b"\x00"
    if t == "text":
        raw = str(v).encode()
        return leb128(len(raw)) + raw
    if t == "blob":
        return leb128(len(v)) + bytes(v)
    if t == "principal":
        raw = Principal.from_str(v.to_str() if hasattr(v, "to_str") else str(v)).bytes
        return b"\x01" + leb128(len(raw)) + raw
    if t in FIXED_SIZE:
        return int(v).to_bytes(FIXED_SIZE[t], "little", signed=t.startswith("int"))
    return leb128(int(v)) if t == "nat" else sleb128(int(v))


def leb128(n):
    out = bytearray()
    while True:
        byte, n = n & 0x7F, n >> 7
        if not n:
            return bytes(out + bytes([byte]))
        out.append(byte | 0x80)


def sleb128(n):
    out = bytearray()
    while True:
        byte, n = n & 0x7F, n >> 7
        if (n == 0 and not byte & 0x40) or (n == -1 and byte & 0x40):
            return bytes(out + bytes([byte]))
        out.append(byte | 0x80)

def from_candid(v, t):
    """A parsed candid value (core.candid.Reader) as a GGG value of type ``t``; BadArgument if it is not one."""
    k, detail = kind(t)
    if k == "opt":
        return None if v is None else from_candid(v, detail)
    if k == "vec" and isinstance(v, list):
        return [from_candid(i, detail) for i in v]
    if k == "tuple" and isinstance(v, dict):
        return tuple(from_candid(v.get(i), a) for i, a in enumerate(detail))
    if k in ("record", "variant") and isinstance(v, dict):
        named = {idl_hash(f): f for f in fields(t)}
        got = {named.get(key, key): val for key, val in v.items()}
        if k == "variant":
            case = next(iter(got), None)
            if len(got) != 1 or case not in fields(t):
                raise BadArgument(f"not a {t}: {v!r}")
            return {case: from_candid(got[case], fields(t)[case])}
        return {f: from_candid(got.get(f), ft) for f, ft in fields(t).items()}
    if t == "principal" and isinstance(v, ParsedPrincipal):
        return Principal.from_str(v)
    if (t == "text" or k == "date") and isinstance(v, str) and not isinstance(v, ParsedPrincipal):
        return v
    if (t == "blob" and isinstance(v, bytes)) or (t == "bool" and isinstance(v, bool)) or (t == "null" and v is None):
        return v
    if k in ("time", "prim") and isinstance(v, int) and not isinstance(v, bool) and t not in ("text", "blob", "bool"):
        return v
    raise BadArgument(f"not a {t}: {v!r}")


# ---- GGG to Realms GOS


def unvalue(v):
    case, x = next(iter(v.items()))
    if case == "Array":
        return [unvalue(i) for i in x]
    if case == "Map":  # ICRC-3 has no null: Realms GOS's null travels as an empty map
        return {k: unvalue(i) for k, i in x} or None
    return x.hex() if case == "Blob" else x


def to_realms(x, t):
    """A GGG value of type ``t`` as the JSON an operation takes."""
    if x is None:
        return None
    k, detail = kind(t)
    if k == "time":
        return int(x) // NS
    if k == "date":
        return date_in(x, "")
    if k == "opt":
        return to_realms(x, detail)
    if k == "vec":
        return [to_realms(i, detail) for i in x]
    if k == "tuple":
        return [to_realms(i, a) for i, a in zip(x, detail)]
    if t == "Value":
        return unvalue(x)
    if t == "Ref":
        return f"{ENTITIES.get(x['kind'], x['kind'])}:{x['id']}"
    if k == "record":
        out = {}
        for w, ft in fields(t).items():
            v = x.get(w)
            if v is None:
                continue
            if unwrap(ft) == "Date":
                out[RENAME.get((t, w), w)] = date_in(v, w, t)
            elif (t, w) in CEIL:
                out[w] = -(-int(v) // NS)
            elif (t, w) in KEYED:
                key = KEYED[t, w]
                out[w] = {item[key]: {f: v2 for f, v2 in item.items() if f != key} for item in to_realms(v, ft)}
            elif (t, w) in MAPS:
                key, val = MAPS[t, w]
                out[w] = {pair[key]: pair[val] for pair in to_realms(v, ft)}
            else:
                out[RENAME.get((t, w), w)] = to_realms(v, ft)
        return out
    if k == "variant":
        case, payload = next(iter(x.items()))
        payload = to_realms(payload, fields(t)[case])
        if t in UNFIX:
            return UNFIX[t](case, payload)
        return snake(case) if payload is None else {case: payload}
    if hasattr(x, "to_str"):
        return x.to_str()
    if isinstance(x, bytes):
        return x.hex()
    return x


def request(op, arg_t, arg):
    """The JSON arguments of ``op`` for a GGG argument of type ``arg_t``."""
    arg_t = unwrap(arg_t) if arg_t else None  # an optional record is asked as the record; none given, as no arguments
    if arg_t is None:
        args = {}
    elif is_record(arg_t) or is_variant(arg_t):
        args = to_realms(arg, arg_t) or {}
        if "id" in args:  # GetArgs and the like: the operation names the id after what it finds
            args[KEY.get(op, op.split("_")[0])] = args.pop("id")
    else:
        args = {KEY.get(op, op.split("_")[0]): to_realms(arg, arg_t)}
    cursor = args.pop("cursor", None)
    if cursor is not None:
        if not str(cursor).isdigit():
            raise BadArgument(f"malformed cursor '{cursor}'")
        args["from"] = int(cursor)
    if "limit" in args and op not in KEEP_LIMIT:
        args["count"] = args.pop("limit")
    if op in PAGE_CAP and (args.get("count") or 0) > PAGE_CAP[op]:
        args["count"] = PAGE_CAP[op]
    return ARGS[op](args, arg) if op in ARGS else args


# ---- Calls


def refused(op, e):
    """An argument that does not convert: but a caller who must sign in first is told that first."""
    if chain.caller() == chain.ANONYMOUS and not ops()[op]["public"]:
        return {"Err": {"Unauthenticated": None}}
    return {"Err": {"InvalidArgument": str(e)}}


def asks_call_for(op, args):
    """GGG D28: a call in its confirm form that a delegate makes through its own method is refused, for the method's reply
    has no place for a pending action: it is filed with ``call_for``. None if the call is not one."""
    behalf = args.get("on_behalf_of")
    if behalf and pending.asked_under(behalf, chain.caller(), ops()[op], args):
        return {"Err": {"Forbidden": {"permission": None,
                                      "message": f"{op} needs the member's approval: file it with ggg_call_for"}}}
    return None


def read(op, arg_t, arg, reply_t):
    if op in LOCAL:
        return LOCAL[op](arg)
    if op == "user_get" and user_get(arg):
        return user_get(arg)
    try:
        args = request(op, arg_t, arg)
    except BadArgument as e:
        return refused(op, e)
    with db.Listing():
        return asks_call_for(op, args) or reply(op, args, json.loads(drive(dispatch(op, json.dumps(args), query=True))),
                                                reply_t)


def run(op, arg_t, arg, reply_t):
    if op in LOCAL:
        return LOCAL[op](arg)
    try:
        args = request(op, arg_t, arg)
    except BadArgument as e:
        return refused(op, e)
    filed = asks_call_for(op, args)
    if filed:
        return filed
    out = yield from dispatch(op, json.dumps(args))
    return reply(op, args, json.loads(out), reply_t)


def error(out):
    """The GggError for a refusal: dispatch names its kind (core.db.Fail)."""
    kind, message = out.get("kind", "invalid_argument"), out.get("error", "")
    if kind == "forbidden":
        return {"Forbidden": {"permission": out.get("permission"), "message": message}}
    if kind in ("not_found", "unauthenticated"):
        return {camel(kind): None}
    return {camel(kind): message}


def reply(op, args, out, reply_t):
    ok_t = fields(reply_t)["Ok"]
    if not out.pop("ok"):
        err = error(out)
        if "NotFound" in err and ok_t.startswith("opt "):
            return {"Ok": None}
        return {"Err": err}
    try:
        return {"Ok": ok_value(op, args, out, ok_t)}
    finally:
        STAFF.clear()
        HELD.clear()


def ok_value(op, args, out, ok_t):
    """The ``Ok`` value of type ``ok_t`` that GGG replies for the reply ``out`` of operation ``op``."""
    raw = BUILD[op](out, args) if op in BUILD else result(op, out, ok_t)
    return to_ggg(raw, ok_t)


def load(t, key):
    cls = entity(t)
    if cls is None or key in (None, ""):
        return None
    if isinstance(key, dict):
        key = key.get("id")
    row = (db.LISTING or {}).get((cls, str(key))) or db.named(cls, key)  # a row the operation just listed is not read again
    if row is None and t == "Invite":  # a reply names an invite by its handle (members.handle)
        from api import members

        try:
            row = members.invite_named(key)
        except db.NotFound:
            row = None
    if row is not None:
        HELD.append(row)
    return row


def result(op, out, t):
    """The model's result in an operation's reply: under the key its @op ``returns`` names (a record by id, a page's
    list, a value, the id a governed operation created), or the reply itself."""
    key, optional, t = ops()[op]["returns"], t.startswith("opt "), unwrap(t)
    if t == "Governed":
        return {"Proposed": out["proposal"]} if out.get("requires_vote") else {"Done": out.get(key) if key else None}
    if key is None:
        return out
    if key not in out and STRICT is not None and not optional:
        STRICT.append(f"{op} returns {key}")
    if is_record(t) and "items" in fields(t) and "next" in fields(t):
        return {**out, "items": out.get(key) or [], "next": nxt(out)}
    return out.get(key)


def user_get(p):
    """A caller is always answered about itself; anyone else needs ``user.view``."""
    me = chain.caller()
    if to_realms(p, "principal") != me:
        return None
    return {"Ok": None if me == chain.ANONYMOUS or not ggg.User[me] else to_ggg(me, "UserEntry")}


LOCAL = {
    "icrc10_supported_standards": lambda _: [{"name": n, "url": u} for n, u in STANDARDS],
    "realm_info": lambda _: realm_record(),
}
# The argument key of an operation whose GGG method takes one bare value (or an ``id``), when it isn't the
# operation's first word.
KEY = {"crypto_envelope": "scope", "crypto_derive_key": "transport_public_key", "private_data_update": "private_data",
       "federal_vote_finalize": "vote", "federal_vote_cancel": "vote", "tax_policy_propose": "policy",
       "budget_extend": "period",
       "allocation_rule_propose": "rule", "representative_remove": "appointment", "document_get": "document",
       "dispute_get": "dispute", "report_view": "report", "legislation_chapter": "chapter"}
# Operations that take ``limit`` as such, not as a page size.
KEEP_LIMIT = {"document_delete"}
# Operations whose GGG method returns at most this many items a page, whatever ``limit`` asks (the reply's ``next`` goes
# on from the last): each item is a whole GGG record, built from a row, and the page is Candid on top of that. A page of
# 500 proposals came to 4.5 billion instructions in the shell and trapped as a query, which may spend 5; the operation's
# own page is up to 500.
PAGE_CAP = {"proposal_list": 200}


def seat_owner(args):
    a = ggg.Appointment[args.get("appointment", "")]
    org = a and a.position and a.position.organization
    return {**args, "organization": ident(org)} if org else args


def delegations(out, args):
    side = "grantor" if args.get("role") == "grantor" else "delegate"
    nxt = (out.get("next") or {}).get(side)
    return {"items": out.get(f"as_{side}", []), "requests": out.get("requests", []),
            "next": None if nxt is None else str(nxt)}


def me(out, args):
    mine = out.get("delegations") or {}
    return {**entry(out["user"]), "permissions": out.get("permissions", []),
            "delegations": mine.get("as_grantor", []) + mine.get("as_delegate", []), "requests": mine.get("requests", [])}


def treasury(out, args):
    details = out.get("fund_details") or {}
    treasury = {"id": "1", "config": out.get("config"), "debt_outstanding": out.get("debt_outstanding")} \
        if ggg.Treasury["1"] else None
    return {"treasury": treasury, "tokens": out.get("tokens", []), "nft_tokens": out.get("nft_tokens", []),
            "funds": [{"id": fid, "balances": balances, **details.get(fid, {})} for fid, balances in (out.get("funds") or {}).items()],
            "next": None if out.get("next") is None else str(out["next"])}


def federal_vote(out, args):
    """The vote, or on a quarter, whose capital holds it, what the quarter knows of it."""
    from api import quarters

    row = ggg.FederalVote[out.get("vote", "")]
    out.setdefault("deadline", chain.now() + quarters.published_rule()["window"])
    return row or {"id": out.get("vote"), "title": args.get("title"), "action": {**args["action"], "title": args["title"]},
                   "origin_quarter": chain.self_id(), "status": "open", "deadline": out.get("deadline"),
                   "hash": out.get("hash", ""), "rule": {}, "tally": {}}


# What finalizing a federal vote answers a caller who does not read the realm's members' view (auth.sees_members_view),
# anonymous included: the vote's outcome. Its action, rule and tally are what federal_vote_list shows, to that view.
# The title GGG gives a vote is worked out from its action (FIX), so it is not among them either.
FEDERAL_OUTCOME = ("id", "origin_quarter", "status", "deadline", "hash")


def federal_vote_finalized(out, args):
    """The vote ``federal_vote_finalize`` settled or reported, as its caller may read it: the whole record for one who
    reads the members' view, its outcome (FEDERAL_OUTCOME) for anyone else."""
    row = ggg.FederalVote[out.get("vote", "")]
    if row is None or auth.sees_members_view(chain.caller()):
        return row or {"id": out.get("vote")}
    return Partial({name: get(row, name) for name in FEDERAL_OUTCOME})


def page_of(key, item=None):
    def build(out, args):
        rows = out.get(key) or []
        nxt = out.get("next")
        return {**out, "items": [item(r) for r in rows] if item else rows, "next": None if nxt is None else str(nxt)}
    return build


def grouped(args, g):
    """A grant's scope as Realms GOS takes it: ``group:<id>`` entries are ``groups``, anything else permissions."""
    names = args.get("operations")
    if names is None or not any(n.startswith(GROUP) for n in names):
        return args
    if not all(n.startswith(GROUP) for n in names):
        raise BadArgument("a grant names groups or permissions, not both")
    return {**{k: v for k, v in args.items() if k != "operations"}, "groups": [n.removeprefix(GROUP) for n in names]}


# Argument and reply adapters, for operations whose shapes differ beyond names and units.
ARGS = {
    "delegation_grant": grouped, "delegation_request": grouped, "delegation_request_decide": grouped,
    "department_set_policy": lambda a, g: {**{k: v for k, v in a.items() if k != "policy"}, **a.get("policy", {})},
    "treasury_configure": lambda a, g: {"config": a},
    "representative_remove": lambda a, g: seat_owner(a),
    "delegation_list": lambda a, g: {"from_" + a.get("role", "delegate"): a.get("from"), "count": a.get("count")},
    "notification_read": lambda a, g: {**a, "all": True} if "notification" not in a else a,
    "call_for": lambda a, g: called_for(a), "read_for": lambda a, g: called_for(a),
}


def called_for(args):
    """call_for's and read_for's arguments as the operations take them: the operation a ggg_ method stands for and its
    arguments, decoded with the method's own type."""
    if not args["method"].startswith("ggg_") or args["method"].removeprefix("ggg_") not in METHODS:
        raise BadArgument(f"this realm has no method {args['method']}")
    call = unaction("Call", {"method": args["method"], "arg": args["arg"]})
    return {**{k: v for k, v in args.items() if k not in ("method", "arg")}, "method": call["op"], "args": call["args"]}


def chart(out, args):
    c = out["chart"]
    return {"department": {**c, "id": c["department"]}, "positions": len(c.get("positions", [])),
            "seats": c.get("seats", 0), "filled": c.get("filled", 0),
            "children": [{**x, "id": x["department"]} for x in c.get("children", [])], "next": None}


def proposal_detail(out, args):
    shown = out["proposal"]
    pid = shown["id"]
    return {"proposal": shown, "votes": [{**v, "id": f"{pid}:{v['voter']}", "proposal": pid} for v in out.get("votes", [])],
            "next": None if out.get("next") is None else str(out["next"]), "replaced_by": shown.get("replaced_by") or None}


def voted(out, args):
    """proposal_vote's reply: the ballot cast, which the reply holds, since the vote that completed a tied first vote
    opened a second one that has none."""
    return Shown({**out, "id": out["vote"], "proposal": args["proposal"]})


def nxt(out):
    return None if out.get("next") is None else str(out["next"])


def detail(kind, out):
    """A department or organization with its seats: each position and its holders."""
    return {kind: out[kind], "next": None,
            "seats": [{"position": p, "holders": p.get("holders", [])} for p in out.get("positions", [])]}


def directory(out):
    return {"capital": out.get("capital"), "items": out.get("quarters", []), "next": None}


def synced(out, args):
    """quarter_sync's reply. The capital answers with the directory it sends its quarters and the zones the realm
    defines, and the reply is those. The counts it keeps of a quarter's zones are for placing members and go in no
    reply, since a small count singles out a person. A quarter's own call returns a summary, so its reply is its view
    of the directory, which defines nothing."""
    if "directory" not in out:
        return directory(local("quarter_directory"))
    return {**directory({"capital": chain.self_id(), "quarters": out["directory"]}), "zones": out["zones"],
            "sweep": out.get("sweep")}


def local(name, **args):
    """Another operation's reply, as the caller."""
    from core.op import call

    return call(name, args, user=chain.caller())


def called(out, args):
    """call_for's reply as GGG's: the pending action the call became, the proposal it filed, or the method's own reply."""
    if "approve_link" in out:
        return {"Pending": ggg.PendingAction[out["pending"]]}
    if out.get("requires_vote"):
        return {"Proposed": out["proposal"]}
    return {"Done": encoded(args["method"], args["args"], out)}


BUILD = {
    "call_for": called,
    "read_for": lambda o, a: encoded(a["method"], a["args"], o),
    "action_approve": lambda o, a: Shown(o["action"]),
    "zone_clear": lambda o, a: Shown(o["cleared"]),  # the cell as it was cleared: its row is deleted (api.assets.left)
    "action_collect": lambda o, a: encoded(o["method"], o["args"], {k: v for k, v in o["result"].items() if k != "ok"}),
    "invite_create": lambda o, a: {"invite": invite_shown(o["invite"]["id"]), "code": o["invite"]["code"]},
    "invite_revoke": lambda o, a: invite_shown(o["invite"]),
    "me": me,
    "delegation_list": delegations,
    "my_invoices": page_of("invoices", lambda i: {"invoice": i, "pay_to": i["pay_to"]}),
    # A verdict's penalties are shown inside it, so each is the verdict's without naming it.
    "resolution_query": page_of("verdicts", lambda v: {"verdict": v, "penalties": [
        {**pen, "verdict": v["id"]} for pen in v.get("penalties", [])]}),
    "treasury_view": treasury,
    "department_get": lambda o, a: detail("department", o),
    "organization_get": lambda o, a: detail("organization", o),
    "contract_get": lambda o, a: {"contract": o["contract"], "amendments": o["amendments"], "next": nxt(o)},
    "tender_get": lambda o, a: {"tender": o["tender"], "bids": o["tender"].get("bids", []), "next": None},
    # The invoices as the operation's reply shows them, an id and a status each: not the rows, which hold the payer
    "invoice_refresh": lambda o, a: {"items": [Partial(id=i, status=status)
                                               for i, status in (o.get("invoices") or {}).items()], "next": nxt(o)},
    "quarter_directory": lambda o, a: directory(o),
    "quarter_sync": synced,
    "federal_vote_propose": federal_vote,
    "federal_vote_finalize": federal_vote_finalized,
    "department_chart": chart,
    "proposal_get": proposal_detail,
    "proposal_vote": voted,
    # The event the call wrote, as its reply names it (core.op.RECORDED_IN_LOG): the newest one may be another's
    "enforcement_record": lambda o, a: ggg.Event[str(o["event"])],
    "external_report": lambda o, a: ggg.Event[str(o["event"])],
    "notification_send": lambda o, a: {"Dispatch": o["dispatch"]} if "dispatch" in o else {"Notification": o["notification"]},
    "credential_verify": lambda o, a: {"valid": o.get("valid"), **(o.get("checks") or {})},
    "legislation_chapter": lambda o, a: o["text"].encode(),
    "codex_status": lambda o, a: {**o, "checksum": (o.get("codex") or {}).get("id"),
                                  "history": [h["id"] for h in o.get("history", [])], "signing": signing()},
}


def signing():
    """The signing policy this realm enforces. Its guardrails keep every signing act with a human acting for
    themselves, whatever a codex says (core.auth.GUARDRAILS), so no signing permission is open to an agent or to a
    delegate. ``delegable_operations`` lists what a power of attorney can cover."""
    return {"agents": [], "delegable": [], "supervision": "required"}


# ---- read and run, in GGG's JSON

def json_reply(op, out, args=None):
    """``out``, the reply of operation ``op`` to ``read`` or ``run``, with what ``ggg.did`` types as Money or SignedMoney
    as a string of digits, and as a Date as the day in the realm's time zone (``YYYY-MM-DD``), as GGG's JSON writes
    them: a number in JavaScript is exact only up to 2^53. The rest of a reply is Realms GOS's own and stays as it is,
    times in seconds included. Only the replies that leave the canister change: an operation called from Python (a
    codex, an extension's backend, a task, a replay) is given the numbers it computes with. ``call_for`` and
    ``read_for`` reply what their ``method`` replies."""
    if op in ("call_for", "read_for") and isinstance((args or {}).get("method"), str):
        return json_reply(args["method"], out, args.get("args") if isinstance(args.get("args"), dict) else {})
    if op in REPLIES:
        return {**out, **{key: as_json(out[key], t) if isinstance(t, str) else t(out[key])
                          for key, t in REPLIES[op].items() if key in out}}
    reply_t = METHODS.get(op, (None, None))[1]
    if op in LOCAL or not is_variant(reply_t) or "Ok" not in fields(reply_t):  # realm_info replies its own record
        return out
    t = unwrap(fields(reply_t)["Ok"])
    if t == "Governed":  # what a governed operation replies under its key is the id of what it made
        return out
    key = None if op in BUILD else ops()[op]["returns"]
    if key is None:
        return as_json(out, t)
    if key not in out:
        return out
    if is_record(t) and "items" in fields(t) and "next" in fields(t):
        t = fields(t)["items"]
    if is_record(t) and not isinstance(out[key], dict):  # the id of the record, and some of its fields beside it
        return {**as_json(out, t), key: out[key]}
    return {**out, key: as_json(out[key], t)}


def budget_funds(funds):
    """budget_view's funds: each a Fund, with the Budgets in force in the period chosen."""
    return [{**as_json(f, "Fund"), "budgets": as_json(f.get("budgets"), "vec Budget")} if isinstance(f, dict) else f
            for f in funds]


def fund_balances(funds):
    """treasury_view's funds: each fund's balances, a map of symbol to amount."""
    return {k: {symbol: digits(amount) for symbol, amount in b.items()} if isinstance(b, dict) else b
            for k, b in funds.items()} if isinstance(funds, dict) else funds


def treasury_config(config):
    """The treasury's settings: its sweep rules carry money."""
    return {**config, "sweep": as_json(config["sweep"], "vec SweepRule")} \
        if isinstance(config, dict) and isinstance(config.get("sweep"), list) else config


def verdicts(rows):
    """resolution_query's verdicts: each with its penalties."""
    return [{**v, "penalties": as_json(v["penalties"], "vec Penalty")} if isinstance(v, dict) and "penalties" in v
            else v for v in rows] if isinstance(rows, list) else rows


def tender(t):
    """tender_get's tender, with its bids."""
    return {**as_json(t, "Tender"), "bids": as_json(t["bids"], "vec Bid")} if isinstance(t, dict) and "bids" in t \
        else as_json(t, "Tender")


# What the operations without a ggg.did method, and those whose reply is not the shape of their GGG type
# (ggg_api.BUILD), reply with money or days in it: each part, by its GGG type, or a function that converts it.
REPLIES = {
    "license_list": {"licenses": "vec Entitlement"},
    "license_verify": {"license": "opt Entitlement"},
    "contract_list": {"contracts": "vec Contract"},
    "invoice_collect": {"invoice": "Invoice"},
    "budget_view": {"funds": budget_funds, "periods": "vec FiscalPeriod", "config": treasury_config},
    "tax_policy_view": {"declarations": "vec TaxDeclaration", "policy": "opt TaxPolicy", "drafts": "vec TaxPolicy"},
    "my_invoices": {"invoices": "vec Invoice"},
    "resolution_query": {"verdicts": verdicts},
    "tender_get": {"tender": tender},
    "treasury_view": {"funds": fund_balances, "tokens": "vec Token", "config": treasury_config},
}


def as_json(x, t, field="", record=""):
    """``x``, Realms GOS data that stands for a value of GGG type ``t`` (in field ``field`` of GGG record ``record``),
    in GGG's JSON."""
    k, detail = kind(t)
    if k == "opt":
        return None if x is None or (kind(detail)[0] == "date" and unset(x, detail)) \
            else as_json(x, detail, field, record)
    if k == "vec":
        return [as_json(i, detail, field, record) for i in x] if isinstance(x, list) else x
    if k == "date":
        return date_out(x, field, record) if isinstance(x, (int, str)) and not isinstance(x, bool) else x
    if k == "record" and isinstance(x, dict):
        return {**x, **{RENAME.get((t, w), w): part(x[RENAME.get((t, w), w)], t, w, ft)
                        for w, ft in fields(t).items() if RENAME.get((t, w), w) in x}}
    if k == "variant" and isinstance(x, dict) and len(x) == 1 and next(iter(x)) in fields(t):
        case, payload = next(iter(x.items()))
        return {case: part(payload, t, case, fields(t)[case])}
    return x


def part(x, t, w, ft):
    """Field (or case) ``w`` of type ``ft`` of a value of GGG type ``t``, in GGG's JSON."""
    if w in ggg_did.MONEY.get(t, ()):
        return digits(x)
    each = unwrap(ft)[4:] if unwrap(ft).startswith("vec ") else None
    if each and isinstance(x, dict) and (t, w) in MAPS and MAPS[t, w][1] != 1:  # a list of pairs kept as a map
        value = MAPS[t, w][1]
        return {key: part(v, each, value, fields(each)[value]) for key, v in x.items()}
    if each and isinstance(x, dict) and (t, w) in KEYED:  # a list of records kept as a map from one field
        return {key: as_json(v, each) for key, v in x.items()}
    return as_json(x, ft, w, t)


def digits(x):
    """Money as GGG's JSON writes it: a string of digits, with a minus sign if it is SignedMoney below zero."""
    if isinstance(x, list):
        return [digits(i) for i in x]
    return str(x) if isinstance(x, int) and not isinstance(x, bool) else x
