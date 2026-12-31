import json
import sys

from core import auth
from core import chain
from core import it_team
from core import pending
from core import poa
from core import ranges
from core import surrogates
from core import texts
from core.db import Fail, Forbidden, bounded, each, indexed_ids, writes

OPS = {}
MODULES = ("actions", "assets", "codex", "crypto", "delegation", "email", "entitlements", "extensions", "external",
           "federation", "filings", "installs", "join_screen", "journal", "justice", "links", "listing", "member_realms", "members", "notifications",
           "orgs", "procurement", "propagation", "proposals", "quarters", "requests", "setup", "signing", "sweeps",
           "sync_checks", "tasks", "taxes", "treasury", "update_rules")
SECRET = {"code", "private_data", "payload", "ciphertext"}
# Operations whose audit event is their record (api.external, api.justice): their reply names it, ``event``
RECORDED_IN_LOG = ("external_report", "enforcement_record")
# Operations audited at every call, whatever they changed (dispatch)
ALWAYS_AUDITED = ("shell",) + RECORDED_IN_LOG
# Operations that run another operation, named by ``method``, for a member: a log hides that operation's secrets too.
FORWARDING = ("call_for", "read_for")
EVENTS_KEPT = 2000  # of each of the audit log's RINGS
RINGS = ("open", "codex", "given")
RELAYED = ("quarter.sync", "link.sync", "email.deliver")  # what a canister or a sender reports of what members did
BY_STAFF = ("filing_route", "filing_assign")  # public operations that ask themselves whether the caller handles filings
# The longest the arguments of a call may be, as JSON, for the audit log to keep them: it keeps only their names past it.
AUDIT_ARGS_MAX = 2000
ARGS_MAX = 400_000  # of a call by one who is not auth.entrusted: room for a text of texts.LONG, each character escaped
ANONYMOUS_MAX = 10_000  # of an anonymous call: what anyone may call takes ids and dates
TOO_LONG = "the call is longer than {} bytes, the most the realm takes from {}"
# The canister's methods but ``read``, ``run`` and GGG's (``ggg_<operation>``), with the operation each runs, "" for none.
METHODS = {"set_join_screen": "host_join_screen", "frontend_pin": "frontend_pin", "__shell__": "shell",
           "hook_effects": "", "icrc10_supported_standards": "", "http_transform": "", "__get_candid_interface_tmp_hack": ""}
# Basilisk stubs the `types` module.
GENERATOR = type((lambda: (yield))())


class Call:
    """``user`` is who acts; ``by`` signed the message (the user, or their delegate); ``proposal`` is the
    accepted proposal whose replay this is, if any; ``grant`` is the power of attorney a delegate acts under;
    ``legacy`` marks an effect of a legacy codex, which acts for the realm (api.members.within): only the legacy
    hook path (core.sandbox.call) sets it, and a call without it holds nothing of the realm's. ``prepared_by`` is the
    delegate that prepared the call, when the member approved it from a pending action: the call is the member's own.
    ``root`` is the origin of the outermost call: what a task's step runs through the shell or an extension is still a
    task's. ``quiet`` is set by an operation that found nothing to change, which leaves no audit event: the quarters' hourly
    reports would otherwise fill the log, which keeps EVENTS_KEPT events of a kind, with reports that changed nothing. A call from
    an extension's backend names the ``extension`` and the operations it ``declared``."""

    def __init__(self, user, by, origin, proposal="", grant="", legacy=False, prepared_by="", root=""):
        self.user, self.by, self.origin, self.proposal, self.grant = user, by, origin, proposal, grant
        self.legacy, self.prepared_by, self.root = legacy, prepared_by, root or origin
        self.quiet = False
        self.extension, self.declared = "", ()
        self.event = None  # the id of the audit event the call wrote, once it wrote one

    @property
    def delegated(self):
        return self.user != self.by


def op(perm, read=False, delegable=False, governed=None, signing=False, parties=None, public=False, perm_for=None,
       returns=None, check=None, private=(), derived=None, secret=(), fixes=None, releases=None, summary=None,
       title=None, lists=None, delivers=(), only_reads=False, names=None, unfiled=None, by_seat=False):
    """Register an operation.

    governed(args) -> the Department whose policy governs the call; a policy that is not direct turns
    the call into a proposal. parties(args) -> principals with a stake, who may not perform it.
    perm_for(args) -> the permission this call needs, when it depends on the arguments (``perm`` otherwise).
    returns -> the key of the reply holding the model's result: the record (by id), the list of a page, the value,
    or for a governed operation the id of the record it created. Without it, the reply itself is the result.
    check(args) -> raises Fail for arguments the operation would refuse whatever the state of the realm, or by a state
    of it, such as a setting a quarter's capital keeps in sync. It runs before ``governed`` turns the call into a
    proposal, so a call that cannot succeed files nothing; the operation refuses again when it runs, since the state can
    change during a vote.
    delegable -> only for an operation that GGG's tiers (ggg_delegation) and core.poa.OWN do not classify, a test's: a
    classified operation is delegable when its tier is direct.
    private -> the arguments that hold personal data or key material: the audit log never keeps them (I-ALL-5).
    derived(args, proposal) -> the facts of the call that are not its arguments, computed from the realm's records (GGG's
    ``derived`` facts, such as the totals of a budget), for the rules that read the call's facts. ``proposal`` is the
    proposal whose replay the call is, "" for any other call.
    secret -> the arguments and reply fields that are key material, credentials or a member's home cell (a code,
    keys, private data, a request's body and reply, the cell of zone_set): the legislation never sees them, at any
    depth (I-PRV-1), and nor does the audit log.
    Personal data the audit keeps out (``private``) still reaches the legislation that decides on it.
    names(args) -> the arguments with what the call acts on named, for a call that leaves it to the state of the realm (a
    revert names the codex it restores): a governed call is filed as a proposal with these, so that what the vote
    approves is what runs.
    by_seat -> the department that ``governed`` gives, when it is not the root, decides directly only through a holder of
    ``perm`` by a seat in it (api.members.decides_alone); a call of anyone else is filed as a proposal of that department.
    delivers -> the ``secret`` reply fields that the member's approval hands to the delegate that prepared the call: the
    pending action keeps them in its result, where the member and that delegate read them (core.pending.blank). Nothing
    else keeps them, and a name in SECRET is never kept.
    unfiled(args, department) -> for a governed operation whose GGG reply has no Proposed: the reason the call is
    refused (Forbidden) where it would be filed as a proposal of ``department``, which says how to file one by hand.
    fixes(args, proposal) -> runs when a proposal that carries the call is filed, by the governed call or by
    ``proposal_create``, before the proposal is written: it refuses a call that has nothing to carry and ties the records
    the call will act on to ``proposal``, so that no other proposal takes them.
    releases(args, proposal) -> runs when that proposal ends without the call having run: it frees what ``fixes`` tied.
    summary(user, args, grant) -> lines (``{label, value}``) about what the call does for ``user``, in the realm's words, for
    an operation that asks the member each time (core.pending): the member reads them before approving. ``grant`` is the
    power of attorney the delegate prepares it under, whose delegate the lines may name (core.pending.named).
    title -> the operation's plain name as the member reads it, the heading of a pending action ("Add a payout
    account"). The realm writes it, never the delegate; an operation that can be prepared for the member has one.
    lists -> for each list of GGG's facts that is not one of the call's arguments, ``{list: fn(args)}`` giving its
    elements (GGG's form), such as the saved policy's entries that ``tax_policy_propose`` names by id; the forbids that
    range over the list judge each of them.
    only_reads -> for an update that changes nothing: it calls another canister, which a ``read`` (a query) cannot. It
    is authorized like any call, but it leaves no audit event and runs no legislation, as a read does: a page that reads
    through it at every view must not fill the audit log, which keeps only EVENTS_KEPT events of a kind.
    """
    def wrap(fn):
        if fn.__name__ in OPS:  # a second registration would replace the first one's secret=, permission, governed= silently
            raise ValueError(f"{fn.__name__} is registered twice")
        OPS[fn.__name__] = {"fn": fn, "perm": perm, "read": read, "delegable": delegable, "governed": governed,
                            "signing": signing, "parties": parties, "public": public, "perm_for": perm_for,
                            "returns": returns, "check": check, "private": private, "derived": derived,
                            "secret": tuple(secret), "fixes": fixes, "releases": releases, "summary": summary,
                            "title": title, "lists": lists or {}, "delivers": tuple(delivers),
                            "only_reads": only_reads, "names": names, "unfiled": unfiled, "by_seat": by_seat}
        poa.classify(OPS[fn.__name__], fn.__name__)
        return fn
    return wrap


def ops():
    """Every registered operation. Read this, not OPS, when looking an operation up by name."""
    # Basilisk imports modules lazily and runs one only when a name it has not yet defined is read.
    for name in MODULES:
        __import__(f"api.{name}")
        getattr(sys.modules[f"api.{name}"], "op", None)
    return OPS


# GGG 0.3.1 renamed the licence operations entitlement_*, and their ``license`` argument ``entitlement``. A call a
# release before 0.8.3 stored, such as a proposal's action or a task's step, still names the old one: it runs as the
# new one. license_list and license_verify are registered as they were (api.entitlements), for the extensions.
RENAMED = {f"license_{verb}": f"entitlement_{verb}" for verb in ("apply", "renew", "decide", "suspend", "revoke")}


def renamed(name, arg):
    """The operation and arguments a call to ``name`` with ``arg`` (JSON text or a dict) makes in this release."""
    if name not in RENAMED:
        return name, arg
    try:
        args = json.loads(arg or "{}") if isinstance(arg, str) else arg
    except ValueError:
        return RENAMED[name], arg  # refused as the new operation refuses it
    if isinstance(args, dict) and "license" in args:
        args = {("entitlement" if k == "license" else k): v for k, v in args.items()}
    return RENAMED[name], args


def dispatch(fn, arg, origin="user", signer=None, declared=(), query=False, proposal="", legacy=False, prepared=None,
             note="", bound=None, root=None, outward=False, extension="", ingress=False):
    """Run an operation; ``query`` when called through the ``read`` endpoint, whose changes are discarded; ``legacy``
    marks a legacy codex's effect (``Call.legacy``). A delegate's call that asks the member each time is filed as a
    pending action with the delegate's ``note`` instead of run (core.pending), unless a task makes it; ``prepared`` is
    the pending action whose approval this call is, which the audit log names. A delegate acts under the grant it holds
    now, or under ``bound`` (a Delegation) when the call carries out something it wrote under that grant: a task.
    ``root`` is the origin of the outermost call that led here (``origin`` when none did): a call made through the shell
    or an extension by a task is a task's, and asks nobody. ``outward`` marks the reply of the ``read`` and ``run``
    endpoints, which leave the canister: they write money and GGG Dates as GGG's JSON does (ggg_api.json_reply), where
    a call from Python is given the numbers the operation computes with. ``extension`` names the extension whose
    backend makes the call (origin "extension"). ``ingress`` marks a call of the ``run`` endpoint: a public read sent
    there by anyone but a canister is refused, as ``read`` answers it as a query, which the realm does not pay for.

    A refusal replies ``ok`` false with the ``error`` for people and its ``kind`` for programs: GGG's error in
    snake case (``not_found``, ``forbidden``, ``conflict``, ...), see core.db.Fail."""
    name, arg = renamed(fn if isinstance(fn, str) else fn.__name__, arg)
    spec = OPS.get(name) or ops().get(name)
    if spec is None:
        return json.dumps({"ok": False, "error": f"unknown operation '{name}'", "kind": Fail.kind})
    if query and not spec["read"]:
        return json.dumps({"ok": False, "error": f"{name} changes the realm: call it with run, not read",
                           "kind": Fail.kind})
    if (isinstance(arg, str) and len(arg) > ARGS_MAX and origin == "user" and signer is None
            and not auth.entrusted(chain.caller())):
        return json.dumps({"ok": False, "error": TOO_LONG.format(ARGS_MAX, "a caller who holds no permission"),
                           "kind": Fail.kind})
    # Another realm calls through run (chain.call_op), and pays for it; a person or the anonymous principal reads by read
    if ingress and spec["read"] and spec["public"] and not chain.is_canister(signer or chain.caller()):
        return json.dumps({"ok": False, "error": f"{name} only reads: call it with read, not run",
                           "kind": Fail.kind})
    try:
        args = json.loads(arg or "{}") if isinstance(arg, str) else dict(arg)
        args = {} if args is None else args
        if not isinstance(args, dict):  # a vote can carry what a filing now refuses: it fails, it does not trap
            raise Fail(f"the arguments of {name} are a record, not {type(args).__name__}")
        if not isinstance(arg, str) or surrogates.may_hold(arg):  # a text that says no escape has none to look for
            refuse_lone_surrogates(args)
        from core import legislation

        legislation.carried_calls(name, args)  # a call carried through too many votes is no valid argument
        refuse_non_finite(args)
        args = ranges.dated(name, args)  # a GGG Date, YYYY-MM-DD, as the seconds the operation keeps it in
        args = ranges.in_units(name, args)  # GGG Money, a string of digits, as the integer the operation keeps
        by = signer or chain.caller()
        claimed = args.pop("on_behalf_of", None)
        if claimed == by and spec["tier"] == "member":  # not even for oneself: a member's own act takes no claim
            raise Forbidden(f"{name} is the member's own act: it takes no on_behalf_of")
        # A replay runs what a vote accepted, as its recorded signer. Stored args name no one else.
        user = by if origin == "replay" else claimed or by
        asking = origin in poa.ASKING_ORIGINS and (root or origin) in poa.ASKING_ORIGINS and user != by and not query
        asked = pending.asked_under(user, by, spec, args) if asking else None
        if asked:
            return json.dumps({"ok": True, **pending.prepare(asked, user, by, name, spec, args, note, origin, declared)})
        if origin == "codex" or root == "codex":  # a codex's call, or one another operation runs for it
            it_team.refuse_change(name, args)
        grant = auth.authorize(user, by, name, spec, args, origin, declared, bound)
        # The facts of a call are its arguments as GGG defines them, and ``on_behalf_of`` is one: a forbid may refuse a
        # delegate's vote. ``claimed`` was taken out of ``args`` above, for the operations never read it; a claim of
        # oneself is no delegation, and the call a member approves from a pending action is the delegate's, so it
        # states the member as it was prepared.
        acting = (claimed if claimed != by else None) or (user if origin == "confirmed" else None)
        stated = {**args, "on_behalf_of": acting} if acting else args
        auth.refuse_forbidden(user, name, spec, stated, proposal)
        ranges.check(name, args)
        texts.check(name, args)  # a text longer than a filing takes, before anything is written or filed
        if spec["check"]:
            spec["check"](args)
        refuse_untyped(pending.carried_call(name, args))  # an action a vote or a member runs later
        governing = spec["governed"](args) if spec["governed"] and origin not in ("replay", "codex") else None
        from core import legislation

        call = Call(user, by, origin, proposal, grant, legacy, prepared.delegate if prepared else "", root)
        call.extension, call.declared = extension, tuple(declared)
        reading = spec["read"] or spec["only_reads"]
        mark, calls, waited = writes(), chain.outbound(), []

        def audited(out):
            # A call that wrote nothing, called no other canister, set no timer and handed out nothing the log keeps
            # secret changed nothing: it leaves no audit event, whoever made it, so that repeating it cannot push real
            # events out of the log, which keeps EVENTS_KEPT of a kind. The shell's is always kept: the code it runs may
            # read anything.
            changed = waited or writes() != mark or chain.outbound() != calls
            if not call.quiet and (changed or name in ALWAYS_AUDITED or redacted(name, out, args) != out):
                call.event = acted(name, user, by, origin, args, out, grant, prepared)

        record = None if reading else audited
        # A delegate's governed call is always a proposal: where the department decides directly, the member's own
        # vote is what lets it through. So is the call of a holder the department does not decide through (decides),
        # and, for an operation decided by seat (by_seat), of one who holds the permission through no seat in that
        # department itself. The filing is a proposal_create to the legislation.
        needed = auth.permission_needed(spec, args)
        if governing is not None and (grant or not decides(governing, user, needed) or (
                spec["by_seat"] and not decides_alone(user, governing, needed))):
            if spec["unfiled"]:  # GGG's reply for this operation has no Proposed to answer the filing with
                raise Forbidden(spec["unfiled"](args, governing))
            from api import proposals

            refuse_untyped((name, args))  # the proposal's action
            pargs = filing(name, args, governing)
            auth.refuse_forbidden(user, "proposal_create", OPS["proposal_create"],
                                  {**pargs, "on_behalf_of": acting} if acting else pargs, "")
            out = yield from watched(legislation.run(
                "proposal_create", call, pargs, None,
                lambda: proposals.file_replay(pargs, user, by, grant, call.prepared_by), record), waited)
        else:
            out = yield from watched(legislation.run(name, call, args, governing, lambda: spec["fn"](call, args),
                                                     record, reading), waited)
        if name in RECORDED_IN_LOG and call.event:
            out = {**out, "event": call.event}
        if outward:
            import ggg_api

            out = ggg_api.json_reply(name, out, args)
        return json.dumps({"ok": True, **out})
    except auth.Denied as e:
        return json.dumps({"ok": False, "error": str(e), "kind": e.kind, "permission": e.permission, "denied": True})
    except Fail as e:
        return json.dumps({"ok": False, "error": str(e), "kind": e.kind, **e.fields})
    except KeyError as e:
        return json.dumps({"ok": False, "error": f"missing {e}", "kind": Fail.kind})
    except Exception as e:
        chain.trap(f"{name}: {e}")


def watched(gen, waited, item=None):
    """What ``yield from gen`` gives, noting in ``waited`` each time ``gen`` waits for another canister. ``item`` is what
    ``gen`` waits for already, when it was started before."""
    try:
        item = gen.send(None) if item is None else item
    except StopIteration as stop:
        return stop.value
    while True:
        waited.append(item)
        try:
            sent = yield item
        except GeneratorExit:
            gen.close()
            raise
        except BaseException as e:
            try:
                item = gen.throw(e)
            except StopIteration as stop:
                return stop.value
            continue
        try:
            item = gen.send(sent)
        except StopIteration as stop:
            return stop.value


def refuse_untyped(call):
    """Refuse a call that is kept to run later, ``(op, args)`` or None, whose arguments do not have the types of its GGG
    method: a proposal's action, a federal vote's, a pending action. Every GGG reader of it shows it."""
    import ggg_api

    refused = ggg_api.call_refusal(*call) if call else None
    if refused:
        raise Fail(refused)


def refuse_lone_surrogates(args):
    """Refuse a call whose arguments hold a lone surrogate, in any text at any depth, whichever the operation (see
    core.surrogates): it would trap where it first met a write, a reply or a guard of the codex, naming no argument."""
    name = surrogates.culprit(args)
    if name is not None:
        raise Fail(f"argument {name!r} holds a lone surrogate (U+D800 to U+DFFF), which is not text")


def refuse_non_finite(args):
    """Refuse a call whose arguments hold a number that is not finite (NaN or an infinity, which JSON reads from NaN,
    Infinity or 1e400), at any depth, whichever the operation and wherever the call comes from: an outside caller, a
    GGG method, a task, a replayed proposal or a codex's effect. No record keeps one."""
    where = ranges.non_finite(args)
    if where is not None:
        raise Fail(f"argument {where} is a number that is not finite (NaN or an infinity): the realm takes finite "
                   "numbers only")


def filing(name, args, department):
    """The proposal a governed call becomes, as ``proposal_create`` takes it: a title, the department and the action,
    with what the call acts on named (``names``)."""
    names = OPS[name]["names"]
    args = names(args) if names else args
    return {"title": f"{name} {json.dumps(args, sort_keys=True)[:120]}", "department": department.id,
            "action": {"op": name, "args": args}}


def decides(department, user, permission):
    """Whether ``user``'s call that ``department`` governs runs at once, as that department's decision. The department
    decides it alone (``direct``), and ``user`` holds ``permission`` through one of its seats (GGG I-ORG-10, I-ORG-15),
    or a seat of a department above it, the root included, that decides alone as well (I-ORG-14, I-GOV-13), or a seat
    of a department one of those granted the authority to use ``permission`` (I-ORG-1). A permission held through no
    seat, a profile, a direct grant or as a controller, counts too in this release, as ``admin`` does until it ends.
    A holder through any other seat files the call as a proposal of ``department``, as under a vote, and so does
    everyone where the department votes. The root of a realm in setup decides as ``direct`` says, for whoever holds the
    permission."""
    from ggg import Realm

    if not direct(department):
        return False
    if department.is_root and Realm["1"] and Realm["1"].status == "setup":
        return True
    return holds_through({d.id for d in above(department) if direct(d)}, user, permission)


def holds_for(department, user, permission):
    """Whether ``user`` holds ``permission`` for ``department``, whatever its policy: through one of its seats, a seat of
    a department above it, the root included (GGG I-ORG-14), or of a department one of those granted the authority to
    use it (I-ORG-1); or through no seat, a profile, a direct grant or as a controller, in this release. A decision a
    department makes without a vote, such as one on a filing it has, is made so (api.entitlements, api.requests)."""
    return holds_through({d.id for d in above(department)}, user, permission)


def holds_through(departments, user, permission):
    """Whether ``user`` holds ``permission`` through a seat of one of ``departments`` (ids), of a department one of them
    granted the authority to use it, or through no seat at all."""
    from ggg import Authority

    def seated(a):
        d = a.position.department
        return d is not None and (d.id in departments or any(
            g.grantor and g.grantor.id in departments and permission in (g.operations or [])
            for g in each(Authority, "target", f"Department:{d.id}")))

    held = auth.permissions(user, seated=seated)
    return "all" in held or permission in held


def above(department):
    """``department`` and the departments above it, up to the root; one without a parent is under the root."""
    from api.proposals import root

    chain_, seen, d = [], set(), department
    while d is not None and d.id not in seen:
        chain_.append(d)
        seen.add(d.id)
        d = None if d.is_root else (d.parent or root())
    return chain_


def decides_alone(user, department, perm):
    from api import members  # it imports this module

    return members.decides_alone(user, department, perm)


def beyond_department(name, department, held):
    from api import members  # it imports this module

    return members.beyond(name, department, held)


def direct(department):
    """Whether ``department`` decides a call without a vote: its policy is 1 of 1 with no quorum, no veto, and not
    counted over the votes cast (``threshold_of`` cast is a vote, as the policy says, whatever its m of n), or it is
    the root of a realm in setup, which GGG has its founder configure without votes; the root's policy holds from the
    launch. Every other department keeps its own policy in setup."""
    from ggg import Realm

    if department.is_root and Realm["1"] and Realm["1"].status == "setup":
        return True
    return by_one(department.policy)


def by_one(policy):
    """Whether ``policy`` decides without a vote: 1 of 1, with no quorum and no veto, and not counted over the votes cast
    (``threshold_of`` cast is a vote, whatever its m of n)."""
    p = policy or {}
    return (int(p.get("m", 1)) <= 1 and int(p.get("n", 1)) <= 1 and not p.get("quorum") and not p.get("veto")
            and p.get("threshold_of") != "cast")


def redacted(name, value, args=None):
    """The arguments of a call to ``name``, or its reply ``value`` (then ``args`` are the call's arguments), as a log may
    show them, the audit log and a scheduled task's alike: without the secrets of every call, the operation's ``private``
    fields, which hold personal data or key material (I-ALL-5), and its ``secret`` ones; for an operation that runs
    another (``FORWARDING``), the other's as well; and those of the calls it carries, such as a proposal's action."""
    args = value if args is None else args
    names = {name} | ({str(args.get("method"))} if name in FORWARDING else set())
    hidden = set(SECRET)
    for n in names:
        spec = OPS.get(n) or ops().get(n)
        hidden |= set(spec["private"]) | set(spec["secret"]) if spec else set()
    from core import legislation  # it imports this module

    return legislation.carried({k: v for k, v in value.items() if k not in hidden})


def acted(name, user, by, origin, args, out, grant, prepared=None):
    """Record an update, and tell the member if a delegate did it. The approval of a pending action (``prepared``) is the
    member's own act: the log names the delegate that prepared it and the grant, and the member is told nothing.
    Returns the id of the audit event."""
    event = audit(name, user, by, origin, args, out, grant or (prepared.grant if prepared else ""),
                  prepared.delegate if prepared else "")
    if grant:
        poa.notice(grant, name, args, out)
    return event


def audit(name, user, by, origin, args, out, grant="", prepared_by=""):
    from ggg import Event

    kept = redacted(name, args)
    if len(json.dumps(kept)) > AUDIT_ARGS_MAX:
        kept = {"keys": sorted(kept)}
    shown = {k: v for k, v in redacted(name, out, args).items() if isinstance(v, (str, int, bool))}
    newest, kind = Event.max_id() + 1, ring(name, origin, args)
    Event(id=str(newest), op=name, user=user, by=by, origin=origin, args=kept, result=bounded(shown),
          at=chain.now(), grant=grant or None, prepared_by=prepared_by, ring=kind)
    make_room(kind)
    return str(newest)


def ring(name, origin, args):
    """The one of the audit log's RINGS that keeps the event of a call: ``open`` for a call whose permission nobody has to
    give (auth.anyones) or that is RELAYED, ``codex`` for what the codex does, ``given`` for the rest, a vote's action and
    what the staff of a department does with a filing included. Each keeps its own last EVENTS_KEPT events."""
    spec = ops().get(name)
    if origin == "codex":
        return "codex"
    if origin == "replay" or spec is None or name in BY_STAFF:
        return "given"
    needed = auth.permission_needed(spec, args)
    return "open" if needed in RELAYED or auth.anyones(needed) else "given"


def make_room(kind):
    """Drop the oldest event of the ring ``kind`` once it holds more than EVENTS_KEPT."""
    from ggg import Event

    earlier = events_before_rings() if kind == "given" else []
    if Event.count_by("ring", kind) + len(earlier) > EVENTS_KEPT:
        Event.forget(str((earlier or indexed_ids(Event, "ring", kind, 1, 1))[0]))


def events_before_rings():
    """The ids of the events that a release without rings recorded, which count as ``given``: the log's first, one after
    the other."""
    from ggg import Event

    many = Event.count() - sum(Event.count_by("ring", kind) for kind in RINGS)
    first = int(Event.load_some(1, 1)[0]._id) if many > 0 else 0
    return range(first, first + many)


def event_ids():
    """The ids of the events the audit log holds, newest first: with gaps, since each ring drops its own."""
    from ggg import Event

    return sorted([*events_before_rings(), *(i for kind in RINGS for i in indexed_ids(Event, "ring", kind, 1, EVENTS_KEPT))],
                  reverse=True)


def oldest_event():
    """The event since which the audit log holds every one, or None: a ring may hold older ones."""
    from ggg import Event

    return Event[str(max(1, Event.max_id() - EVENTS_KEPT + 1))]


_synchronous = []  # the generators ``run`` is driving now: nothing in them can wait for another canister


class WouldWait(RuntimeError):
    """What ``run`` raises when the generator it drives stops to wait for another canister, which the message cannot:
    what it wrote before then is still written, so a caller that can catch it (an extension's backend) must not get it
    (api.extensions.extension_call traps instead)."""


def run(gen):
    _synchronous.append(gen)
    try:
        next(gen)
    except StopIteration as done:
        return done.value
    finally:
        _synchronous.pop()
    raise WouldWait("a query cannot call other canisters")


def awaitable():
    """Whether the message running now may call other canisters: not while ``run`` drives it, as it does a query, the
    calls of ``shell``'s ``expr`` and an extension's calls."""
    return not _synchronous


def on_behalf(user, by, args):
    """The arguments of a call that ``by`` signs for ``user``. When they differ the call is a delegate's, so it is made
    for ``user`` whatever ``args`` claim, and meets the grant like any call of the delegate's own. The operations that
    run others (tasks, the shell, extension calls) pass the delegate on with this."""
    return {**args, "on_behalf_of": user} if by != user else args


def endpoint_reply():
    """Whether the ``read`` and ``run`` endpoints reply to this caller in GGG's JSON (``dispatch``'s ``outward``): to
    people and their programs. A canister calling them, a quarter, the capital, another realm or a registry, is given
    the numbers, as before 0.8.3: its code reads them, and a release does not reach every canister at once."""
    return not chain.is_canister(chain.caller())


def endpoint(name, arg, query=False):
    """``dispatch`` for the canister's own methods, which take texts only: basilisk hands Python whatever type the caller
    encoded."""
    if not (isinstance(name, str) and isinstance(arg, str)):
        return json.dumps({"ok": False, "error": "the operation's name and its arguments, as JSON, are texts",
                           "kind": Fail.kind})
    return (yield from dispatch(name, arg, query=query, outward=endpoint_reply(), ingress=not query))


def refusal(method, size, argument):
    """Why the realm does not take an ingress message for ``method``, "" when it does (main.inspect_message_): ``size``
    is the bytes of its argument, ``argument()`` the argument, read only for the operation an anonymous caller names.
    Calls of other canisters never come here."""
    if method == "hook_effects":
        return "only the realm applies the effects of its hooks"
    by_name = method in ("read", "run")
    name = METHODS.get(method, method[4:] if method.startswith("ggg_") else None)
    if not by_name and name != "" and name not in OPS:
        return f"Canister has no update method '{method}'"  # as the IC says it, which clients look for
    if chain.caller() != chain.ANONYMOUS:
        long = size > ARGS_MAX and not auth.entrusted(chain.caller())
        return TOO_LONG.format(ARGS_MAX, "a caller who holds no permission") if long else ""
    if size > ANONYMOUS_MAX:
        return TOO_LONG.format(ANONYMOUS_MAX, "an anonymous caller")
    if name == "":
        return ""
    if method == "read":
        return "read is a query: send it as one"
    name = named(argument()) if method == "run" else name
    spec = OPS.get(RENAMED.get(name, name))
    if spec is None:
        return f"unknown operation '{name}'"
    if spec["public"] and spec["read"]:
        return f"{name} only reads: " + ("call it with read, not run" if method == "run" else "send it as a query")
    return "" if spec["public"] else "sign in first"


def named(data):
    """The first text of ``data``, two texts in Candid; "" when it is anything else, or longer than a name."""
    if data[:8] != b"DIDL\x00\x02\x71\x71" or not b"" < data[8:9] < b"\x80":
        return ""
    return data[9:9 + data[8]].decode("utf-8", "replace")


def call(name, args=None, user=None, origin="user", by=None, root=None):
    """Run an operation from Python (REPL, codex effects, replays, the shell) and return its result as a dict. ``by`` is
    the delegate that signs for ``user`` under a power of attorney; ``root`` the origin of the call that led here."""
    signer = by or user
    return json.loads(run(dispatch(name, json.dumps(on_behalf(user, signer, args or {})), origin=origin, signer=signer,
                                   root=root)))
