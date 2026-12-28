"""The runtime of a layered codex (docs/codices/layered-codex.md §9.3): the active codex's chapters run in one
resident codex subinterpreter, never in the realm's own interpreter, and the realm asks it around every GGG operation.

- ``build(plan, sources)``: the install's step 5 (§9.2): every chapter of a codex loaded into a fresh sandbox, top
  to bottom, the in-canister checks of §12.2 run, the generated Cedar validated by the realm's Cedar engine, and the
  flattened view, the Cedar and the errors returned.
- ``load(codex)``, then ``activate(codex)``: at the switch (§9.2 step 6): the codex becomes the running one, its
  generated forbids parsed once and put in force (core.auth), which fails before the switch when it does not load, and
  then the ``on_codex_activate`` hooks run, once per realm (not in a quarter). A revert, and the realm's start, call
  ``warm`` instead, which runs no hook and never raises.
- ``run(op, ...)``: around a GGG operation: the guards ``check_<op>`` before it, the hooks ``on_<op>`` after it
  succeeds. ``compute(op, ...)`` answers ``compute_<op>`` when an operation asks during its work.

Loading: after an upgrade (``warm``, from setup.start) or on first use, the active codex's chapters are read from
``ChapterSource`` and loaded through core.legislation_sandbox, the program of the subinterpreter. Failures: a guard
that raises denies ("legislation error in <chapter>"), a hook that raises never fails its caller; both count per
chapter and method on the codex row (``failures``), which ``codex_status`` shows, and an entry clears when that
method next succeeds, and the IT admin team is notified of a method's first failure and again after a day (``_record``);
a failure on a query path (``compute_realm_join`` from ``join_targets``) is not kept, as a query keeps no writes.
Nothing reverts by itself. Reserved operations (§10.4) run no chapter, nor does a proposal or
a federal vote about one. Effects go through the codex caller (origin ``codex``) like a legacy codex's, except that
a governed operation always becomes a proposal the realm files; a chapter's own effects run no legislation again.
What an operation keeps secret (core.op's ``secret=``: key material and credentials) never reaches a chapter; the
personal data the audit log keeps out still reaches the legislation that decides on it (I-PRV-1).
"""

import json

from core import auth, chain
from core import change_list
from core import civil
from core import compliance
from core import it_team
from core import localtime
from core import sandbox
from core import surrogates
from core.db import PAGE, Fail, Forbidden, first, named, next_id, view
from core.federal_legs import leg_of
from core.op import FORWARDING, GENERATOR, Call, awaitable, beyond_department, filing, ops, with_voters
import core.legislation_sandbox  # bundled with the realm for its text (core.sandbox.module_source); the realm runs only its pure ``readable``
import ggg_facts  # GGG's fact schema: the sandbox imports it from text, and the realm builds the Cedar schema from it

# The operations no chapter may hook, guard or forbid, and those it may only hook, as realms.legislation.chapter lists
# them; written here too because the realm compiles the library in its own interpreter only when an install checks a
# change list, and the runtime needs the lists before that (a test keeps them equal).
RESERVED = ("codex_revert", "codex_revert_fast", "codex_uninstall", "it_team_set", "sync_source_remove",
            "membership_remove", "codex_check_config", "codex_check_now")
HOOK_ONLY = ("link_notify", "email_done")
# The federation_message topics that carry a codex across a realm's quarters (api.propagation): like the reserved
# operations, no chapter, hook or forbid runs on a message that carries one, or a codex could refuse its own revert.
PROPAGATION = ("codex.stage", "codex.unstage", "codex.revert")
# The federation_message topics about a federal vote: those that open one carry its action, those that end one name
# the vote, whose action is the one stored. Any other topic is about no vote, whatever its body holds.
VOTE_OPENS = ("federal_vote.propose", "federal_vote.open")
VOTE_ENDS = ("federal_vote.result", "federal_vote.cancel")
CARRIED_DEPTH = 16  # how deep is_reserved follows a call carried to a vote that carries another one
ACTIONS = ("ggg_read", "local_day", "realm_read")  # what a chapter may ask the realm, through the sandbox's rpc
# The operation that switches codices: after it the runtime runs the new codex, so the hooks the dispatcher would
# run for it are the new codex's, which the switch runs once in a message of its own (``activate``), never the old one's.
ACTIVATE = "codex_activate"
SCHEDULED = "codex_task_run"  # its ``hook`` is "<subject matter>.<name>", from the chapter's ``schedules``
# Instructions the realm spends answering one sandbox call's reads, at most: past it the reads are refused and the
# call fails, so a chapter that loops on reads costs the caller this much and never the whole message.
READS = 2_000_000_000
REMINDER = 24 * 3600  # seconds a method keeps failing before the IT admin team is told again
CODEX_PAGE = "/extensions/codex_viewer"  # where an IT admin team notification takes them: the failing chapters, and the revert
# What a chapter may read of GGG's entities, and nothing else: what legislation needs to decide, never a key, a code,
# a person's private data, a sealed bid, who voted what, a grant or a payment account, nor what one member was told.
# A Request leaves out its ``body`` and ``reply`` (personal data) and its ``decision`` (free text until GGG types it as
# an enum), a Dispatch its ``body``, a Procedure its ``facts``. A member's home cell is as private as ``Human.h3_index``:
# a Zone has no ``user``, and ROWS_WHERE lets a chapter see the zones the realm defined only; legislation reads a
# member's district through ``User.home_zone``, the id of such a zone.
VIEWS = {
    "Appointment": ("id", "position", "user", "kind", "agent", "supervisor", "started_at", "ended_at", "status"),
    "Attribute": ("id", "human", "kind", "value", "status", "issuer", "verified_at", "expires_at"),
    "Authority": ("id", "grantor", "target", "operations"),
    "Budget": ("id", "fund", "period", "category", "slot", "kind", "planned", "actual", "status", "proposal"),
    "Calendar": ("id", "epoch", "fiscal_period", "voting_window", "codex_release_cycle", "benefit_cycle",
                 "service_payment_cycle", "license_review_cycle", "custom_cycles"),
    "Case": ("id", "court", "plaintiff", "defendant", "title", "dispute", "status", "filed_at", "closed_at"),
    "Contract": ("id", "title", "parties", "mandate", "value", "symbol", "status", "starts_at", "ends_at"),
    "Court": ("id", "name", "operator", "level", "jurisdiction", "parent", "status"),
    "Department": ("id", "description", "parent", "is_root", "head", "policy", "fund"),
    "Dispatch": ("id", "to", "topic", "title", "document", "codex", "queued_at", "status"),
    "Dispute": ("id", "claimant", "respondent", "subject", "title", "status", "case"),
    "Document": ("id", "department", "title", "kind", "languages", "public", "author", "at"),
    "External": ("id", "name", "kind"),
    "FederalVoteLeg": ("id", "vote", "quarter", "outcome", "status", "codex", "compliance"),
    "FiscalPeriod": ("id", "name", "starts_at", "ends_at", "status"),
    "Fund": ("id", "name", "kind", "department", "balances", "allocation_rule"),
    "Human": ("id", "user"),
    "Identity": ("id", "human", "kind", "issuer", "status", "verified_at"),
    "Invoice": ("id", "payer", "amount", "symbol", "due_at", "status", "reason", "paid_at"),
    "Judge": ("id", "user", "court", "specialization", "status", "appointed_at"),
    "Land": ("id", "x", "y", "width", "height", "cell", "kind", "owner", "status", "token_id", "metadata", "zones",
             "assessed_value", "area"),
    "LayeredCodex": ("id", "layers", "layer_paths", "status", "activates_at", "installed_at"),
    "LedgerEntry": ("id", "kind", "category", "debit", "credit", "symbol", "fund", "period", "at", "description"),
    "License": ("id", "kind", "holder", "issued_by", "status", "applied_at", "issued_at", "expires_at", "conditions"),
    "Loan": ("id", "lender", "amount", "symbol", "term", "rate", "fund", "outstanding", "status"),
    "Mandate": ("id", "title", "scope", "executor", "proposal", "status", "expires_at"),
    "Member": ("id", "status", "status_reason", "joined_at"),
    "Notification": ("id", "recipient", "topic", "sender", "at"),
    "Organization": ("id", "description", "status"),
    "Penalty": ("id", "verdict", "target", "kind", "amount", "symbol", "status", "due_at", "executed_at"),
    "Position": ("id", "department", "organization", "title", "profile", "headcount", "salary", "salary_period", "status"),
    "Procedure": ("id", "initiated_by", "matter", "decision_deadline", "silence", "legislation"),
    "Proposal": ("id", "title", "description", "proposer", "department", "action", "status", "opens_at", "deadline",
                 "effective_at", "threshold", "quorum", "tally", "result", "links"),
    "Quarter": ("id", "name", "index", "status", "population", "codex_id", "compliance"),
    "Realm": ("id", "name", "status", "accounting_currency", "accounting_currency_decimals", "is_quarter", "is_capital",
              "quarter_join_mode", "open_registration", "timezone"),
    "Request": ("id", "kind", "by", "filed_at", "due_at", "extension_limit", "status", "decided_at"),
    "TaxDeclaration": ("id", "declarant", "period", "base", "amount", "status", "invoice"),
    "TaxPolicy": ("id", "status", "document", "taxes", "description", "proposal", "adopted_at"),
    "Tender": ("id", "title", "description", "requester", "status", "opens_at", "closes_at", "winner", "contract"),
    "Transfer": ("id", "sender", "to", "symbol", "amount", "status", "at"),
    "User": ("id", "nickname", "home_quarter", "home_zone", "profiles"),
    "UserProfile": ("id", "description", "allowed_to"),
    "Verdict": ("id", "case", "issued_by", "decision", "status", "issued_at"),
    "Zone": ("id", "name", "kind", "land"),
}
# The field of VIEWS that a chapter reads on some rows only, ``{entity: (field, shown)}``, ``shown(row)`` saying of the
# row as VIEWS gives it whether the field is for the chapter. On any other row it reads as None, and no ``find`` goes by
# it. A private document's title is metadata in clear; a dispatch's title is a public document's only when the dispatch
# carries a document (only api.crypto.document_publish sets one; a notice's topic is the sender's word, and any other
# notice's title is not for legislation).
CONDITIONAL = {"Document": ("title", lambda row: bool(row["public"])),
               "Dispatch": ("title", lambda row: bool(row["document"]))}
# The entities of which a chapter sees the rows whose field is set and no others, ``{entity: field}``: a zone is the
# realm's (``defined``) or a member's home cell, which is no row to legislation: it reads as none, in a ``get`` as in a
# ``page`` or a ``find``.
ROWS_WHERE = {"Zone": "defined"}
# The fields of VIEWS that no column of the row serializes under that name, and how a chapter reads them,
# ``{entity: {field: read(row)}}``. A parcel's ``zones`` are GGG's Land.zones: the zones of the realm it lies in,
# ``lies_in`` (the row's own ``zones`` relation holds the home cells tied to it, which no chapter sees). A department's
# ``fund`` is the Fund whose department it is: the Fund's row holds that relation, as fund_create sets it there.
DERIVED = {"Land": {"zones": lambda row: row.lies_in},
           "Department": {"fund": lambda row: row.fund.id if row.fund is not None else None}}
# The fields of VIEWS that are an amount of money. A chapter reads them as a ``Money``, which rounds as GGG does, in
# the decimals a ``compute_`` is told (a parcel's value is in the accounting currency, and tax_assess computes a tax on
# land through a codex only when it is billed in it); the other calls do not know them.
MONEY = {"Land": ("assessed_value",)}
LIBRARY, PROGRAM, FACTS = "realms.legislation", "core.legislation_sandbox", "ggg_facts"
UNKNOWN = object()  # the running codex before the first look in a new heap
# codex: the id of the codex the runtime runs (None: a legacy codex or none); box: its sandbox, None when it did not
# load; failing: whether its row records failures, so a success need not read the row to clear one; reads: the
# instruction count when the current sandbox call began, and why its reads were stopped, if they were.
# acts: what the subject matter whose hook is running declares in ``acts``, for its reads.
_state = {"acts": (), "codex": UNKNOWN, "box": None, "failing": False, "reads": {"since": 0, "stopped": None}}


def active():
    """The active layered codex, or None."""
    from ggg import LayeredCodex

    return first(LayeredCodex, "status", "active")


def warm(codex=UNKNOWN):
    """Run ``codex`` (the active layered codex by default), recording a codex that does not load instead of
    raising: where the realm cannot stop, at its start (init and post_upgrade, as the loaded sandbox is gone after
    an upgrade and a query could not keep one it loads) and after a revert. Until a codex that does not load is
    reverted, every operation its legislation could guard denies."""
    codex = active() if codex is UNKNOWN else codex
    try:
        load(codex)
    except Exception as e:  # noqa: BLE001  whatever it is, the realm starts and records it
        _drop()
        # Its forbids are unknown now, but not which operations they name: those are refused until it is reverted.
        auth.use_forbids(None, unloaded=codex.forbids if isinstance(codex.forbids, list) else ())
        _state.update(codex=codex.id, failing=bool(codex.failures))
        _record("codex", "load", str(e) if isinstance(e, Fail) else f"{type(e).__name__}: {e}")


def load(codex):
    """Make ``codex`` (a LayeredCodex row, or None for none) the one the runtime runs, its chapters loaded into a
    fresh sandbox, and run no hook. A codex that does not load raises Fail and leaves the running one as it was:
    the install task calls this before the switch, so that a switch to it never happens (§9.2 step 6). Its chapters
    passed an install's checks (``_plan_of``): a guard of an operation that became hook-only since does not stop it,
    and is recorded among its failures, as a guard that does not run."""
    box = _spawn(_plan_of(codex), _texts(codex)) if codex is not None else None
    try:
        generated = _generated(box) if box is not None else None
        auth.use_forbids(generated)
    except BaseException:
        if box is not None:
            box.close()
        raise
    if codex is not None and codex.forbids != sorted(generated["targeted"] if generated else ()):
        codex.forbids = sorted(generated["targeted"] if generated else ())
    _drop()
    _state.update(codex=codex.id if codex is not None else None, box=box, failing=bool(codex.failures) if codex else False)
    if codex is not None:
        _clear(["codex"], "load")
        for guard in _ok(box.call("ignored"))["ignored"]:
            _record(guard["file"], guard["method"], guard["error"])


def build(plan, sources):
    """Install step 5 (§9.2): load every chapter of ``plan`` (realms.legislation's ``Plan``, or a dict with its
    ``realm``, ``layers``, ``chapters`` and ``calendars``) from ``sources`` (checksum to text) into a fresh sandbox,
    top to bottom, and run the in-canister checks (§12.2), among them that the realm's Cedar engine accepts the
    forbids it generates (§9.4). Returns ``{"views", "cedar", "errors"}``: the flattened view per subject matter, the
    generated Cedar, and the errors (the first refusal; nothing else is loaded after it)."""
    box = None
    try:
        box = _spawn(plan if isinstance(plan, dict) else vars(plan), sources)
        generated = _generated(box)
        if generated is not None:
            auth.check_forbids(generated)
        out = {"views": box.call("views"), "cedar": generated["policies"] if generated else "", "errors": []}
    except Fail as e:
        out = {"views": {}, "cedar": None, "errors": [str(e)]}
    except RuntimeError as e:  # the sandbox itself failed on a call: the budget, or a chapter that broke it
        out = {"views": {}, "cedar": None, "errors": [f"the codex failed while building: {e}"]}
    finally:
        if box is not None:
            box.close()
    return out


def activate(codex):
    """At the switch (§9.2 step 6): every ``on_codex_activate`` hook of ``codex`` runs, once per realm: in the
    capital, not in a quarter. ``codex`` is loaded first unless ``load`` already did. A generator."""
    if _state["codex"] != codex.id or _state["box"] is None:
        load(codex)
    from ggg import Realm

    here = Realm["1"]
    if here.is_quarter and not here.is_capital:  # registering a quarter makes the capital a quarter too
        return
    realm = chain.self_id()
    yield from _hooks("codex_activate", {"codex": codex.id}, {"codex": codex.id}, Call(realm, realm, "codex"), None)


def firing(action, facts):
    """The forbids of the running codex that refuse ``facts`` on Cedar ``action``, ``[{"id", "legislation"}]``, asked of
    the sandbox once a request has been refused (core.auth.refuse_forbidden). The reason is a courtesy and the sandbox
    is not trusted with it: whatever goes wrong, or comes back that is not a short list of ids and citations, it is
    empty and the plain reason stands."""
    try:
        found = _call("fired", action=action, facts=facts)
    except Exception:  # noqa: BLE001  the refusal does not depend on it
        return []
    if not isinstance(found, list) or not all(
        isinstance(f, dict) and isinstance(f.get("id"), str) and (f.get("legislation") is None or isinstance(f["legislation"], str))
        for f in found
    ):
        return []
    return [{"id": f["id"][:200], "legislation": (f["legislation"] or "")[:200]} for f in found[:8]]


def run(op, call, args, department, perform, record, read=False):
    """Run GGG operation ``op`` for ``call`` with ``args`` under the legislation: its guards first, then ``perform()``
    (the operation itself, or the filing of the proposal that carries a governed call), then ``record(out)``, the
    audit of the operation, then its hooks, whose effects are audited after it. ``department`` is the one deciding
    a governed call directly, if any. A read runs no legislation. A hook-only operation (``HOOK_ONLY``) runs no guard,
    which fails closed when the codex is not loaded: nothing may refuse the notice that a link ended, or the report of
    an Email sender. A generator, as
    the operation and the effects may call other canisters."""
    legislated = not read and call.origin != "codex" and not is_reserved(op, args) and _ensure()
    if legislated and op not in HOOK_ONLY and not proposes_release(op, args):
        _guard(op, args, call, department)
    out = perform()
    if isinstance(out, GENERATOR):
        out = yield from out
    out = out or {}
    if record is not None:
        record(out)
    if legislated and op != ACTIVATE:  # the switch arms the new codex's on_codex_activate itself (api.codex.switch)
        yield from _hooks(op, args, out, call, department)
    return out


def compute(op, decimals=None, rounding=2, **kwargs):
    """The running codex's answer to ``compute_<op>`` for ``kwargs``, or None when no chapter defines it or no
    layered codex is active. ``decimals`` and ``rounding`` are those of the token the answer is in: the amounts the
    chapter reads are ``Money`` of it, so that its rates round to that token's rounding unit (a cent by default). A ``compute_`` method that fails fails the operation asking,
    and counts, except on a query path (``join_targets``), where nothing written stays."""
    if not _ensure():
        return None
    method = f"compute_{op}"
    try:
        outcome = _call("compute", op=op, kwargs=_public(kwargs, _secret(op)), decimals=decimals, rounding=rounding,
                        now=chain.now(), approvals=[])
    except Fail as e:
        _record("codex", method, str(e))
        raise Fail(f"legislation error: {e}")
    _clear(["codex"], method)
    if not outcome["found"]:
        return None
    if "error" in outcome:
        file = outcome["chapter"] or outcome["files"][-1]
        _record(file, method, outcome["error"])
        raise Fail(f"legislation error in {file}: {outcome['error']}")
    _clear(outcome["files"], method)
    return outcome["result"]


def views():
    """The flattened view of every subject matter of the running layered codex (§5.9),
    ``{subject_matter: {"subject_matter", "path", "members"}}``, as the sandbox keeps it loaded; empty when no layered
    codex is active. It reads no row of GGG."""
    return _call("views") if _ensure() else {}


def _ensure():
    """Whether a layered codex is active, loading it on first use: a new heap, or a query after one."""
    if _state["codex"] is UNKNOWN:
        warm()
    return _state["codex"] is not None


def is_reserved(op, args, depth=0):
    """Whether ``op`` is a reserved operation, or about one (§10.4): a proposal or a federal vote whose action is
    reserved, or files one that is, however deep, their votes, legs, messages and stops, and the messages that carry a
    codex across the quarters. No chapter runs for them."""
    if op in RESERVED or (op == "federation_message" and args.get("topic") in PROPAGATION):
        return True
    action = _action_about(op, args)
    if not isinstance(action, dict) or not isinstance(action.get("op"), str):
        return False
    inner = action.get("args") if isinstance(action.get("args"), dict) else {}
    return action["op"] in RESERVED or (depth < CARRIED_DEPTH and is_reserved(action["op"], inner, depth + 1))


def proposes_release(op, args):
    """Whether ``op`` is the ``proposal_create`` of a "Propose install" (§11.4), whose action installs a release of a
    layer from above (core.change_list.names_release). No guard or forbid of the codex runs on it: the realm votes
    only on when to install that legislation, whose date the source's legislation set (§2, rule 3). Its hooks run,
    and the vote follows the realm's rules like any proposal's."""
    action = args.get("action") if op == "proposal_create" else None
    return isinstance(action, dict) and action.get("op") == "codex_install" and change_list.names_release(
        action.get("args"))


def _action_about(op, args):
    """The action an operation is about, when it is about a proposal or a federal vote: the one proposed, voted,
    stopped, withdrawn, cancelled or carried by a message, or the one of the vote a quarter's or a member realm's leg
    reports. None otherwise."""
    from ggg import Proposal

    if op in ("proposal_create", "federal_vote_propose"):
        return args.get("action")
    if op == "federation_message":
        body = args.get("body") if isinstance(args.get("body"), dict) else {}
        if args.get("topic") in VOTE_OPENS:  # a vote proposed or opened carries its action
            return body.get("action")
        return _vote_action(body.get("vote")) if args.get("topic") in VOTE_ENDS else None
    if op in ("quarter_report", "member_realm_report"):  # a leg of a vote, from a quarter or from a member realm
        leg = args.get("leg") if isinstance(args.get("leg"), dict) else {}
        return _vote_action(leg.get("vote"))
    if op.startswith("federal_vote_"):
        return _vote_action(args.get("vote"))
    if op.startswith("proposal_") and isinstance(args.get("proposal"), str):
        proposal = Proposal["id", args["proposal"]]
        if proposal is None:
            return None
        if proposal.action is not None:
            return proposal.action
        leg = leg_of(proposal.id)  # a federal vote's leg carries no action of its own
        return leg.vote.action if leg is not None and leg.vote is not None else None
    return None


def _vote_action(vote_id):
    from ggg import FederalVote

    vote = FederalVote["id", vote_id] if isinstance(vote_id, str) else None
    return vote.action if vote is not None else None


def own_only(codex, subject_matter):
    """Whether only the realm's own layer writes on ``subject_matter`` in ``codex``."""
    return codex.layer_paths.get(subject_matter) == [codex.layers[-1]]


def setting(view, name):
    """The value of the setting ``name`` in the flattened ``view`` of a subject matter, or None."""
    return next((m["value"] for m in view["members"] if m["name"] == name and m["kind"] == "setting"), None)


def acts_in(view):
    """The operations the chapter of the flattened ``view`` lists in ``acts``."""
    names = setting(view, "acts")
    return tuple(n for n in names if isinstance(n, str)) if isinstance(names, list) else ()


def acts_of(entry):
    """The operations the hooks of a subject matter (``entry``, as the sandbox describes it) run directly, as the realm,
    instead of filing a proposal, and the reads they may make (``self.realm_read``): what its chapter lists in ``acts``, which
    the vote on the codex approved. Only where the realm's own layer alone writes on the subject matter: legislation from
    above, whose text the realm did not vote on, never acts for it."""
    codex = _row_of_running() if entry["acts"] else None
    return tuple(entry["acts"]) if codex is not None and own_only(codex, entry["subject_matter"]) else ()


def own_word(op):
    """Whether the running codex has a ``compute_<op>`` that may answer in the realm's name, as one that decides a vote does:
    only a chapter of the realm's own layer, as with ``acts_of``, and not legislation from above, nor a department's word."""
    codex = _row_of_running()
    having = [name for name, view in views().items() if any(m["name"] == f"compute_{op}" for m in view["members"])]
    return bool(having) and all(own_only(codex, name) and not decided_by(codex, name) for name in having)


def decided_by(codex, subject_matter):
    """The department that alone changed the realm's chapter on ``subject_matter`` last (api.update_rules.attribute), or ""."""
    return codex.chapters.get(f"{codex.layers[-1]}/{subject_matter}", {}).get("decided_by", "")


def writes_memory(by):
    """Whether the hooks of the subject matters ``by`` (each with its ``acts``) could write the codex's memory themselves,
    as an effect ``codex_remember`` is let through (``_effect``): each lists it in its acts, and none is a department's
    word alone (``beyond``). Only then do they read it in ``codex_facts``: whoever may not write it does not read it."""
    return not lacking("codex_remember", by) and not beyond("codex_remember", by)


def lacking(op, by):
    """Which of the subject matters ``by``, those whose methods were running, each with its ``acts``, do not list ``op``: a
    hook does it by itself when none is missing. A chapter that another uses may be another body's word, or from above,
    so neither acts through the other."""
    return [name for name, acts in by.items() if op not in acts_of({"subject_matter": name, "acts": acts})]


def beyond(op, by):
    """Why no hook does ``op`` itself while the methods of the subject matters ``by`` are running, or "": a chapter of the
    realm's own layer that a department changed (``decided_by``, api.update_rules.attribute) is that department's word, and
    does nothing that the department may not (api.members.beyond). In a quarter the department is its capital's, which said
    what it held (``held``, api.propagation.words). The chapters that the whole realm decided do what the realm may."""
    codex = _row_of_running()
    for name in by:
        entry = codex.chapters.get(f"{codex.layers[-1]}/{name}", {}) if codex is not None else {}
        if entry.get("decided_by"):
            why = beyond_department(op, entry["decided_by"], entry.get("held"))
            if why:
                return f"{name} is the word of {entry['decided_by']} alone: {why}"
    return ""


def update_rules(codex):
    """``stated_rules`` of the running ``codex``."""
    return stated_rules(views(), codex.layers[-1])


def stated_rules(views, own):
    """``(subject matter, rules)``: the ``update_rules`` that the one chapter of the realm's layer ``own`` states, of a codex
    with the flattened ``views``, or None. What a layer from above states on the same subject matter is not the realm's
    word, and never takes the realm's away. Two chapters that have them are refused: each would undo the other."""
    found = [(name, layer["value"]) for name, view in sorted(views.items()) for member in view["members"]
             if member["name"] == "update_rules" and member["kind"] == "setting"
             for layer in member["layers"] if layer["source"] == own]
    if len(found) > 1:
        raise Fail(f"update_rules is in {' and '.join(name for name, _ in found)}: one chapter holds the rules")
    return found[0] if found else None


def ask(subject_matter, method, change):
    """What ``method`` of the running codex's ``subject_matter`` says of ``change``: True, False or a reason."""
    out = _call("ask", subject_matter=subject_matter, method=method, change={**change, "now": chain.now()})
    if "error" in out:
        raise Fail(f"legislation error in {out['chapter'] or subject_matter}: {out['error']}")
    return out["answer"]


def _approvals(call, department):
    """The departments whose approval the operation carries: the one deciding it directly, or the one whose
    accepted proposal it replays."""
    if department is not None:
        return [department.id]
    if call.proposal:
        from ggg import Proposal

        proposal = Proposal["id", call.proposal]
        if proposal is not None and proposal.department is not None:
            return [proposal.department.id]
    return []


def _guard(op, args, call, department):
    """The guards ``check_<op>``: a denial refuses the operation with the guard's reason; a guard that raises, or a
    sandbox that fails, refuses it too (fail closed), naming the chapter, and counts."""
    method = f"check_{op}"
    try:
        outcomes = _call("guard", op=op, args=carried(_public(args, _secret(op, args))), now=chain.now(),
                         approvals=_approvals(call, department))
    except Fail as e:
        _record("codex", method, str(e))
        raise Forbidden(f"legislation error: {e}")
    _clear(["codex"], method)
    for outcome in outcomes:
        if "error" in outcome:
            file = outcome["chapter"] or outcome["files"][-1]
            _record(file, method, outcome["error"])
            raise Forbidden(f"legislation error in {file}: {outcome['error']}")
        _clear(outcome["files"], method)
        if "denied" in outcome:
            raise Forbidden(outcome["denied"])


def _hooks(op, args, result, call, department):
    """The hooks ``on_<op>`` after the operation, with GGG's event: one sandbox call per subject matter, so that each
    subject matter has the reads budget to itself and a subject matter that fails never costs another its effects. A
    hook that raises, or an effect that fails, never fails the caller: it counts against the chapter. A generator."""
    method, secret = f"on_{op}", _secret(op, args)
    event = {"user": call.user, "args": carried(_public(args, secret)), "result": carried(_public(result, secret)),
             "at": chain.now()}
    approvals = _approvals(call, department)
    try:
        subject_matters = _call("hook_subject_matters", op=op)
    except Fail as e:
        _record("codex", method, str(e))
        return
    _clear(["codex"], method)
    if op == SCHEDULED:  # a chapter's function runs that chapter alone: another's run would clear its failure
        subject_matters = [e for e in subject_matters if e["subject_matter"] == args["hook"].partition(".")[0]]
    running = _state["codex"]
    for entry in subject_matters:
        files = entry["files"]
        _state["acts"] = acts_of(entry)
        try:
            outcome = _call("hook", op=op, subject_matter=entry["subject_matter"], event=event, now=chain.now(),
                            approvals=approvals)
        except Fail as e:  # the sandbox failed on this subject matter: its budget or its reads spent
            _record(files[-1], method, str(e))
            continue
        finally:
            _state["acts"] = ()
        if "error" in outcome:
            _record(outcome["chapter"] or files[-1], method, outcome["error"])
            continue
        errors = yield from _in_own_message([[name, given, not lacking(name, by), beyond(name, by)]
                                             for (name, given), by in zip(outcome["effects"], outcome["by"])])
        if _state["codex"] != running:
            # Another message switched the codex while these effects waited. The subject matters left, and the
            # failure of this one, belong to the codex it replaced: the sandbox and the record of failures are now the
            # new one's.
            return
        if errors:
            _record(files[-1], method, "; ".join(errors))
        else:
            _clear(files, method)


def _in_own_message(effects):
    """Apply a subject matter's effects (``[name, args, act, beyond]`` each, as ``_effect`` takes them) in a message of their own, by calling the realm's own ``hook_effects``. An
    operation that raises what it does not expect traps, and a trap undoes the whole message and no handler here sees
    it: here it undoes only that message, and comes back as a rejected call, which is the chapter's failure, while the
    operation that ran the hook, and a scheduled codex switch it belongs to, stand (§9.3). A call and not a timer: a
    trap in a timer would erase the record of its own failure. Where nothing can wait for another canister
    (``awaitable``: an operation that another one runs through ``core.op.call``, as ``shell``'s ``expr``,
    ``extension.call`` and the controller's ``__shell__`` do) they run where they are, as before (§9.3). Returns the
    errors. A generator."""
    if not effects:
        return []
    if not awaitable():
        return (yield from _effects(effects))
    try:
        reply = yield from chain.call_text(chain.self_id(), "hook_effects", json.dumps(effects))
    except Exception as e:  # noqa: BLE001  the call was rejected: the message of the effects trapped
        return [f"the effects were rejected: {e}"]
    return json.loads(reply)


def hook_effects(effects):
    """The message in which a hook subject matter's effects run (main.hook_effects): ``effects``
    as JSON, applied by ``_effects``; returns its errors as JSON. Only the realm calls it, from ``_in_own_message``. A
    generator."""
    if chain.caller() != chain.self_id():
        chain.trap("only the realm applies the effects of its hooks")
    return json.dumps((yield from _effects(json.loads(effects))))


def _effects(effects):
    """Apply a hook's queued effects in order, as the codex, stopping at the first that fails: GGG operations, with
    ``$eff`` references to earlier results resolved as a legacy codex's are, from replies without their secrets.
    Returns the errors (one at most). A generator."""
    results = []
    for name, args, act, why in effects:
        reply = yield from _effect(name, sandbox.resolve(args, results), act, why)
        results.append(_public(reply, _secret(name)))
        if not reply.get("ok"):
            return [f"{name}: {reply.get('error')}"]
    return []


def _entity_refs(value):
    """``value`` with each GGG ``Ref`` in it, ``{kind, id}`` as a chapter's ``Ref("external", "AGE")`` crosses, written
    the way the realm's operations take an entity: ``"External:AGE"``."""
    if isinstance(value, dict):
        if set(value) == {"kind", "id"} and all(isinstance(v, str) for v in value.values()):
            return f"{value['kind'][:1].upper() + value['kind'][1:]}:{value['id']}"
        return {k: _entity_refs(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_entity_refs(v) for v in value]
    return value


def _effect(name, args, act=False, why=""):
    """One effect, as a reply ``{ok, ...}``: a governed operation becomes a proposal the realm files, whatever its
    department's policy, never a direct call; a reserved operation, one that is no effect of a codex's
    (``refused_effect``: a read, one about a proposal or a vote on one, the realm's own beyond GGG's) and an effect
    that would set a time zone (§4.5) are refused; whatever else fails is the chapter's failure, never the caller's.
    An ``act``, one that the realm's own layer declares in its ``acts`` (see ``lacking``), runs as the realm's, as a
    legacy codex's capability does: the vote that installed the chapter allowed it. ``why`` is the reason the chapter
    may not do the operation itself (see ``beyond``): it is proposed if a vote decides it, and else refused."""
    args = _entity_refs(args)
    if name in RESERVED or is_reserved(name, args):
        return {"ok": False, "error": f"{name} is about a reserved operation: no chapter may call it"}
    spec = ops().get(name)
    if spec is None:
        return {"ok": False, "error": f"unknown operation '{name}'"}
    refused = refused_effect(name, args)
    if refused:
        return {"ok": False, "error": refused}
    if sets_timezone(name, args):
        return {"ok": False, "error": "a chapter never sets a time zone"}
    try:
        if act and not why:
            return (yield from sandbox.apply(name, args, (name,), legacy=True))
        department = spec["governed"](args) if spec["governed"] else None
        if department is not None:
            name, args = "proposal_create", filing(name, args, with_voters(department))
        elif why:
            return {"ok": False, "error": why}
        return (yield from sandbox.apply(name, args, (name,)))
    except Exception as e:  # noqa: BLE001  a trap is not an Exception and still undoes the message
        return {"ok": False, "error": str(e) if isinstance(e, Fail) else f"{type(e).__name__}: {e}"}


# A codex's effects that are about a proposal or a vote on one: it files a proposal (proposal_create,
# federal_vote_propose), and never votes, withdraws, opens, stops, finalizes or runs one.
ABOUT_VOTES = ("proposal_", "federal_vote_")
FILES_VOTES = ("proposal_create", "federal_vote_propose")
# The steps of the realm's setup and its launch, which its founder and its host take (GGG I-ADM-2): a codex installed
# in setup configures the realm (realm_configure), and takes no step of the setup nor launches it.
SETUP = ("setup_step", "setup_launch", "host_install", "host_infrastructure")
_CODEX = {}  # what codex_reads and effect_ops computed once, from GGG's interface
# GGG's records that are an entity of VIEWS with another one beside it: a UserEntry is a User and its Member, the
# membership that says whether the user is active.
ENTRIES = {"UserEntry": ("User", "Member")}


# The realm's own operations, beyond GGG's, that a codex makes as effects: what a codex needs from a hook to follow up
# its own work (realms-gos#925). Other GGG realms may not have them (docs/ggg/spec.md). Every other operation of the
# realm's own stays refused to a codex; each of these keeps every other limit of an effect: the manifest names it in its
# ``capabilities``, and the ranges, the freeze and stage checks and the audit entry are an effect's.
CODEX_OWN = frozenset(("codex_task_schedule", "codex_remember", "invoice_surcharge", "realm_stage_set"))
# The realm's own reads, beyond GGG's, that a codex makes, and what it sees of each reply: the entity of VIEWS whose
# rows the reply's ``returns`` key holds, with the fields of them shown; or None for a reply of one record, and the
# fields of it shown. A member's standing shows its status and the reason it was set for, no other of their data.
CODEX_OWN_READS = {
    "invoice_due_list": ("Invoice", ("id", "payer", "amount", "symbol", "due_at", "status", "reason")),
    "member_standing": (None, ("status", "reason")),
    "profile_get": (None, ("profile", "description", "allowed_to")),
    "codex_facts": (None, ("memory", "voting", "stages", "capital")),
}


# GGG's reads whose reply no entity of VIEWS gives, that a codex reads in a closed shape: each key of the reply a record,
# or a list of them, with the fields named and no other. department_get: the department as VIEWS shows it, and its
# seats as VIEWS shows a Position with the number of them taken (``filled``), never who holds them: a codex that needs
# that reads Appointment through VIEWS.
CODEX_SHAPED_READS = {
    "department_get": {"department": VIEWS["Department"], "positions": (*VIEWS["Position"], "filled")},
}


def effect_ops():
    """The operations a codex may make as effects: those GGG defines (ggg.did) that change the realm."""
    if "effects" not in _CODEX:
        import ggg_did

        _CODEX["effects"] = {name for name in ggg_did.METHODS if name in ops() and not ops()[name]["read"]
                             and not ops()[name]["only_reads"]}
    return _CODEX["effects"]


def refused_effect(name, args=None):
    """Why no codex makes ``name`` with ``args`` as an effect, or None: a codex's effects are writes from a list
    (``effect_ops``), never a read, which a codex makes through its reads and sees through VIEWS (``shown_reply``,
    ``_read``); never an operation of the realm's own beyond GGG's; never one about a proposal or a vote on one but the
    filing of one. A codex acts as the realm, which is no member of itself and no person: it never joins it, names the
    realm as the user it seats, gives a profile or enrols, nor makes a person's own act (a ``self.*`` permission: a
    grant, a key, a home, a profile), in the call or in any call it carries to a vote. It answers for any ``name`` and
    ``args``, a text or None, and never raises."""
    spec = ops().get(name) if isinstance(name, str) else None
    if spec is None:
        return f"unknown operation '{name}'"
    try:
        calls = carried_calls(name, args)
    except Fail as e:
        return str(e)
    for called, called_args in calls:
        if called == "realm_join" or called_args.get("user") == chain.self_id():
            return f"{called} would make the realm its own member: a codex acts as the realm, and no member of it"
        spec_of = ops().get(called)
        try:
            perms = (spec_of["perm"], auth.permission_needed(spec_of, called_args)) if spec_of else ()
        except Exception:  # noqa: BLE001  a permission read from the arguments, which do not hold it
            return f"the arguments of {called} do not say which permission it takes"
        perm = next((p for p in perms if isinstance(p, str) and p.startswith("self.")), None)
        if perm:  # the operation's own permission, or the one this call needs
            return f"{called} is a person's own act ({perm}): a codex acts as the realm, which is no person"
    return refused_kind(name, spec)


def refused_kind(name, spec):
    """Why no codex makes the operation ``name`` (of ``spec``) as an effect, whatever its arguments, or None: a read, a
    step of the setup, a part in a proposal or a vote but the filing of one, or an operation of the realm's own beyond
    GGG's and CODEX_OWN."""
    if spec["read"] or spec["only_reads"]:
        return f"{name} reads: a codex reads through its reads, never as an effect"
    if name in SETUP:
        return f"{name} is a step of the realm's setup, which its founder and its host make: no codex makes it"
    if name.startswith(ABOUT_VOTES) and name not in FILES_VOTES:
        return f"{name} is about a proposal or a vote: a codex files proposals and takes no other part in them"
    if name not in effect_ops() and name not in CODEX_OWN and realms_own(name):
        return f"{name} is not an operation of GGG's: no codex makes it"
    return None


def refused_act(name):
    """Why a chapter may not list ``name`` in its ``acts``, or None. A read, which the chapter makes through
    ``realm_read``, is one a codex reads (``codex_reads``: VIEWS, CODEX_OWN_READS, CODEX_SHAPED_READS); any other
    operation is an effect it runs as the realm, which must be one a codex makes (``refused_kind``), not reserved, no
    person's own act and no step that takes the realm's vote (core.sandbox.VOTED). What depends on a call's arguments
    (the permission it needs, a time zone, the calls it carries to a vote) is asked again when it runs (``_effect``)."""
    spec = ops().get(name) if isinstance(name, str) else None
    if spec is None:
        return f"{name!r} is no operation of this realm"
    if spec["read"]:
        return None if codex_reads(name) else (f"{name} is no read a codex makes: a chapter reads GGG's entities as the "
                                               "realm's views show them")
    if name in RESERVED or is_reserved(name, {}):
        return f"{name} is a reserved operation: no chapter may call it"
    if name in sandbox.VOTED:
        return f"{name} takes the realm's vote, which no codex holds"
    if name == "realm_join":
        return f"{name} would make the realm its own member: a codex acts as the realm, and no member of it"
    if isinstance(spec["perm"], str) and spec["perm"].startswith("self."):
        return f"{name} is a person's own act ({spec['perm']}): a codex acts as the realm, which is no person"
    return refused_kind(name, spec)


def refuse_acts(views, paths, own):
    """Fail when a chapter of the realm's own layer ``own``, in a codex of the flattened ``views`` whose ``paths`` give
    the layers that write on each subject matter, lists in its ``acts`` an operation no chapter may run
    (``refused_act``), naming the chapter and the operation. Only a subject matter that the realm's own layer alone
    writes on acts (``acts_of``); what a layer from above lists never runs here."""
    for name, view in sorted(views.items()):
        if paths.get(name) != [own]:
            continue
        for act in acts_in(view):
            why = refused_act(act)
            if why:
                raise Fail(f"{own}/{name} lists {act} in its acts: {why}")


def carried_calls(name, args):
    """The call ``name`` with ``args``, and every call it carries to a vote (a proposal's or a federal vote's action),
    in order. A call carried through more than CARRIED_DEPTH votes is no valid argument: Fail, for every caller
    (core.op.dispatch asks it before anything reads the call)."""
    calls = [(name, args if isinstance(args, dict) else {})]
    while calls[-1][0] in it_team.CARRIERS:
        action = calls[-1][1].get("action")
        if not isinstance(action, dict) or not isinstance(action.get("op"), str):
            break  # no call, or one that names no operation: the filing refuses it
        if len(calls) > CARRIED_DEPTH:
            raise Fail(f"{name} carries calls through more than {CARRIED_DEPTH} votes, one inside the other")
        calls.append((action.get("op"), action.get("args") if isinstance(action.get("args"), dict) else {}))
    return calls


def sets_timezone(name, args):
    """Whether the call ``name``, or a call it carries to a vote however deep, sets a time zone: no codex does (§4.5,
    GGG I-ADM-4)."""
    return any("timezone" in called_args for _, called_args in carried_calls(name, args))


def realms_own(name):
    """Whether operation ``name`` is one of the realm's own (its api and core), not one a test or a fixture adds."""
    return ops()[name]["fn"].__module__.split(".")[0] in ("api", "core")


def _ggg_entity(reply_t):
    """The entity of VIEWS whose rows GGG's reply type ``reply_t`` gives: a page's items, or the one record."""
    import ggg_api
    import ggg_did

    kind, detail = ggg_did.SCHEMA.get(reply_t, (None, None))
    if kind == "variant":
        return _ggg_entity(str(detail.get("Ok", "")).removeprefix("opt "))
    if kind != "record":
        return None
    items = str(detail.get("items", ""))
    name = items.removeprefix("vec ") if items.startswith("vec ") else reply_t
    return ggg_api.ENTITIES.get(name, name)


def codex_read(op):
    """The entity whose rows the read ``op`` answers under its ``returns`` key, when VIEWS shows that entity: the
    reads a codex makes through the realm's operations are those GGG defines, each row as VIEWS shows it
    (``shown_reply``). None for any other operation, which no codex reads."""
    if "reads" not in _CODEX:
        import ggg_did

        found = {}
        for name, (_, reply_t) in ggg_did.METHODS.items():
            spec = ops().get(name)
            entity = _ggg_entity(reply_t) if spec and spec["read"] and spec["returns"] else None
            if entity in VIEWS or entity in ENTRIES:
                found[name] = entity
        found.update({name: entity for name, (entity, _) in CODEX_OWN_READS.items() if entity and name in ops()})
        _CODEX["reads"] = found
    return _CODEX["reads"].get(op)


def codex_reads(op):
    """Whether a codex reads ``op``: one of GGG's reads whose rows VIEWS shows (``codex_read``) or that it reads in a closed
    shape (CODEX_SHAPED_READS), or one of the realm's own reads of CODEX_OWN_READS."""
    return codex_read(op) is not None or op in CODEX_OWN_READS or op in CODEX_SHAPED_READS


def shown_reply(op, reply):
    """The reply of the read ``op`` as a codex reads it: each row under its ``returns`` key as VIEWS shows it, as a
    chapter's own read of it shows it (``_shown``), and the page's ``next``. A row a codex does not see drops out."""
    import ggg

    if not reply.get("ok"):
        return reply
    entity, fields = CODEX_OWN_READS.get(op, (None, None))
    if fields is not None and entity is None:  # one record, of which the codex sees these fields
        return {"ok": True, **{k: reply.get(k) for k in fields}}
    if op in CODEX_SHAPED_READS:
        def record(row, keep):
            return {k: row.get(k) for k in keep} if isinstance(row, dict) else None

        shaped = {}
        for key, keep in CODEX_SHAPED_READS[op].items():
            value = reply.get(key)
            shaped[key] = [record(r, keep) for r in value] if isinstance(value, list) else record(value, keep)
        return {"ok": True, **shaped}
    key = ops()[op]["returns"]
    entity, *beside = ENTRIES.get(codex_read(op), (codex_read(op),))

    def shown(name, rid):
        row = named(getattr(ggg, name), str(rid)) if rid not in (None, "") else None
        return _shown(name, row, VIEWS[name]) if _seen(name, row) else None

    def one(item):
        rid = item.get("id") if isinstance(item, dict) else item
        main = shown(entity, rid)
        if main is None:
            return None
        for name in beside:
            main.update({k: v for k, v in (shown(name, rid) or {}).items() if k != "id"})
        return main

    def kept(row):  # a read of the realm's own shows the fields CODEX_OWN_READS names, as the operation replies them
        return {k: v for k, v in row.items() if k in fields} if fields is not None and row is not None else row

    value = reply.get(key)
    out = {"ok": True, key: [kept(r) for r in map(one, value) if r is not None] if isinstance(value, list)
           else (kept(one(value)) if value is not None else None)}
    if "next" in reply:
        out["next"] = reply["next"]
    return out


def _call(fn, **kwargs):
    """Ask the running codex's sandbox. A spent budget (``sandbox.Spent``, whatever the meter's text) reloads the codex
    and, unless the call had already read past its budget, asks once more, so a long-lived sandbox never fails a call
    for the calls before it; a call that spends a fresh sandbox too, a sandbox that fails otherwise, or a codex that
    did not load, raises Fail."""
    if _state["box"] is None:
        raise Fail(f"the codex {_state['codex']} is not loaded")
    try:
        return _ask(fn, kwargs)
    except sandbox.Spent:
        pass
    except RuntimeError as e:
        raise Fail(f"the codex {_state['codex']} failed: {e}")
    stopped = _state["reads"]["stopped"]
    from ggg import LayeredCodex

    warm(LayeredCodex["id", _state["codex"]])
    if stopped:
        raise Fail(stopped)
    if _state["box"] is None:
        raise Fail(f"the codex {_state['codex']} is not loaded")
    try:
        return _ask(fn, kwargs)
    except RuntimeError as e:
        raise Fail(f"the codex {_state['codex']} failed: {e}")


def _ask(fn, kwargs):
    """One call into the sandbox, its reads metered (``_answer``): a call whose reads were stopped fails, whatever
    the chapters made of the refusals."""
    _state["reads"] = {"since": chain.instructions(), "stopped": None}
    out = _state["box"].call(fn, **kwargs)
    if _state["reads"]["stopped"]:
        raise Fail(_state["reads"]["stopped"])
    return out


def _spawn(plan, sources):
    """A sandbox with the chapters of ``plan`` loaded from ``sources`` and checked. Raises Fail with the first
    refusal, in the form the checker prints (§5.5)."""
    program, _ = sandbox.module_source(PROGRAM)
    if sandbox.NATIVE:  # the subinterpreter imports the library and GGG's fact schema from text; a laptop imports them
        program += f"\nLIBRARY = {({**sandbox.module_sources(LIBRARY), FACTS: sandbox.module_source(FACTS)})!r}\n"
    try:
        box = sandbox.Resident(program, _answer, ACTIONS)
    except RuntimeError as e:
        raise Fail(f"the codex sandbox did not start: {e}")
    try:
        _ok(box.call("setup", operations=sorted(ops()), layers=list(plan["layers"]), realm=plan["realm"],
                     calendars=[[c["source"], _calendar(sources, c)] for c in plan["calendars"]],
                     entities=sorted(VIEWS), money=MONEY, installed=bool(plan.get("installed"))))
        for c in plan["chapters"]:
            _ok(box.call("load", source=c["source"], subject_matter=c["subject_matter"], text=_text(sources, c)))
        _ok(box.call("finish"))
    except RuntimeError as e:  # a chapter that spent the budget or the memory while loading, among other things
        box.close()
        raise Fail(f"the codex does not load: {e}")
    except BaseException:
        box.close()
        raise
    return box


def _generated(box):
    """The forbids of the codex loaded in ``box`` as the realm's Cedar engine takes them: ``{"schema", "policies",
    "targeted", "types"}`` (core.auth.use_forbids), or None when its legislation forbids nothing, so that it costs the
    engine nothing. Only the policy text comes from the sandbox, and it is read, not trusted (core.forbids.targets):
    the schema and the fact types the realm validates it against and builds its requests from are the realm's own,
    from GGG's fact schema and the context of core.auth. Fail when a generated policy names a reserved operation or a
    hook-only one, which the library refuses too (§10.4)."""
    try:
        out = _ok(box.call("cedar", secret=_secrets()))
    except RuntimeError as e:  # the sandbox itself failed on the call
        raise Fail(f"the codex does not load: {e}")
    if not out["cedar"]:
        return None
    from core.forbids import targets  # compiled when a codex forbids something, not at every start

    known = core.legislation_sandbox.readable(ggg_facts.FACTS, _secrets())
    targeted = targets(out["cedar"], known, ops(), RESERVED + HOOK_ONLY)
    schema, types = _schema_of({a: known[a] for actions in targeted.values() for a in actions})
    return {"schema": schema, "policies": out["cedar"], "targeted": targeted, "types": types}


def _schema_of(facts):
    """The Cedar schema for the actions in ``facts`` (GGG's fact schema of just those), and the type of each of their
    facts, ``{action: {fact: [type, optional]}}``, written by the library as the sandbox once wrote them. Fail when the
    actions are not a closed set (a forbid on one runs on its ``also`` too), which the generator never writes."""
    from realms.legislation import cedar as generator
    from realms.legislation.errors import LegislationError

    try:
        schema = generator.FactSchema(facts)
        text = generator.schema(schema, (), auth.CONTEXT, sorted(facts))
    except LegislationError as e:
        raise Fail(f"a generated forbid does not fit GGG's fact schema: {e}")
    return text, {a: {n: [f.type, f.optional] for n, f in schema.actions[a].facts.items()} for a in facts}


def _ok(reply):
    if not reply["ok"]:
        raise Fail(reply["error"])
    return reply


def _plan_of(codex):
    """What the sandbox loads for a stored codex: its layers, its own source (the last layer), the chapters of each
    layer path top to bottom, and the calendars (``<source>/calendar`` entries). ``installed``: its chapters passed
    an install's checks (realms.legislation's ``Codex``)."""
    chapters = codex.chapters
    return {
        "realm": codex.layers[-1], "layers": codex.layers, "installed": True,
        "chapters": [{"source": source, "subject_matter": subject_matter,
                      "sha256": chapters[f"{source}/{subject_matter}"]["sha256"]}
                     for subject_matter in sorted(codex.layer_paths) for source in codex.layer_paths[subject_matter]],
        "calendars": [{"source": source, "sha256": chapters[f"{source}/calendar"]["sha256"]}
                      for source in codex.layers if f"{source}/calendar" in chapters],
    }


def _texts(codex):
    """The stored text of every chapter and calendar of ``codex``, by checksum."""
    from ggg import ChapterSource

    found = {}
    for entry in codex.chapters.values():
        row = ChapterSource["sha256", entry["sha256"]]
        if row is None:
            raise Fail(f"the text of {entry['sha256']} is not stored")
        found[entry["sha256"]] = row.source
    return found


def _text(sources, entry):
    if entry["sha256"] not in sources:
        raise Fail(f"{entry['source']}/{entry.get('subject_matter', 'calendar')}: the bytes of {entry['sha256']} are "
                   f"missing")
    return sources[entry["sha256"]]


def _calendar(sources, entry):
    """The layer's calendar, parsed. It is the one chapter that is JSON, so it is the one that can hold a lone
    surrogate once parsed (``"\\ud800"``, which no row or reply can keep: core.surrogates); every other chapter is code,
    where that is an escape of Python's. It is read here, after every route that brought the text (HTTPS, a capital, the
    quarter's announced one) has verified its checksum, so that a refusal by name is for the calendar the change list
    names, and the install job records it as the build's."""
    text = _text(sources, entry)
    try:
        calendar = json.loads(text)
    except ValueError as e:
        raise Fail(f"{entry['source']}/calendar.json is not JSON: {e}")
    if surrogates.starts_an_escape(text) and surrogates.holds(calendar):
        raise Fail(f"{entry['source']}/calendar.json holds a lone surrogate (U+D800 to U+DFFF), which is not text")
    return calendar


def _public(value, secret):
    """``value`` without the keys ``secret`` names (an operation's ``secret=``, core.op: key material and
    credentials), at any depth: what crosses into a chapter as that operation's arguments or result."""
    if not secret:
        return value
    if isinstance(value, dict):
        return {k: _public(v, secret) for k, v in value.items() if k not in secret}
    if isinstance(value, list):
        return [_public(v, secret) for v in value]
    return value


def _secret(op, args=None):
    """The fields operation ``op`` keeps secret (``secret=``). With its ``args``, an operation that runs another
    (core.op.FORWARDING) keeps that one's secret as well: its reply is the other's."""
    names = {op} | ({str(args.get("method"))} if op in FORWARDING and args else set())
    return tuple(dict.fromkeys(f for n in names for f in (ops().get(n) or {"secret": ()})["secret"]))


def carried(value):
    """``value``, the arguments or the result of an operation, without the secret fields of the calls it carries, at any
    depth. A dict that names an operation (``op`` or ``method``, or both) beside its ``args`` is a call: a proposal's
    action, a step of a task, what ``call_for`` forwards, the card of a pending action. Its arguments lose the secret
    fields of the operations it names, and so do the ``result`` of a card and the lines of its ``summary`` that show them
    (a line is labelled with the argument it shows)."""
    if isinstance(value, list):
        return [carried(v) for v in value]
    if not isinstance(value, dict):
        return value
    out = {k: carried(v) for k, v in value.items()}
    names = [n for n in (value.get("op"), value.get("method")) if isinstance(n, str) and n in ops()]
    if names and isinstance(value.get("args"), dict):
        secret = tuple(dict.fromkeys(f for n in names for f in _secret(n)))
        out["args"] = _public(out["args"], secret)
        if isinstance(out.get("result"), dict):
            out["result"] = _public(out["result"], secret)
        if isinstance(out.get("summary"), list):
            out["summary"] = [line for line in out["summary"] if not (isinstance(line, dict) and line.get("label") in secret)]
    return out


def _secrets():
    """What each operation keeps from the legislation (``secret=``), by operation, for those that keep something."""
    return {name: list(spec["secret"]) for name, spec in ops().items() if spec["secret"]}


def _answer(action, kw):
    """What the sandbox asks the realm: a read of GGG's entities, or the realm's local day of a timestamp. The reads
    of one sandbox call stop once they have cost READS instructions, and the call then fails."""
    reads = _state["reads"]
    if reads["stopped"] is None and chain.instructions() - reads["since"] > READS:
        reads["stopped"] = f"the chapters read for more than {READS:,} instructions in one call: the call stops"
    if reads["stopped"]:
        raise Fail(reads["stopped"])
    if action == "local_day":
        day, _ = localtime.local_day(int(kw["at"]) * localtime.NS)
        year, month, dom = civil.civil_from_days(day)
        return f"{year:04d}-{month:02d}-{dom:02d}"
    if action == "ggg_read":
        return _read(kw)
    if action == "realm_read":
        missing = lacking(kw["op"], kw["by"])
        if missing or not _state["acts"]:
            raise Fail(f"{kw['op']} is not in the acts of {' and '.join(missing) or 'a hook that runs now'}")
        why = beyond(kw["op"], kw["by"])
        if why:
            raise Fail(why)
        reply = sandbox.read(kw["op"], kw["args"], (kw["op"],))
        if not reply.get("ok"):
            raise Fail(f"{kw['op']}: {reply.get('error')}")
        shown = _public(reply, _secret(kw["op"]))
        if kw["op"] == "codex_facts" and not writes_memory(kw["by"]):
            shown = {key: value for key, value in shown.items() if key != "memory"}
        return shown
    raise Fail(f"a chapter cannot ask the realm for {action!r}")


def _read(kw):
    """One row by id, or one page of rows (all, or those whose indexed ``field`` is ``value``), of an entity in
    VIEWS, as plain data with the fields VIEWS allows and no other, and without the rows ROWS_WHERE keeps back."""
    import ggg

    entity = kw["entity"]
    fields = VIEWS.get(entity)
    if fields is None:
        raise Fail(f"a chapter does not read {entity}")
    cls = getattr(ggg, entity)
    if kw["method"] == "get":
        row = named(cls, kw["id"])
        return _shown(entity, row, fields) if _seen(entity, row) else None
    start = int(kw.get("start") or 1)
    if kw["method"] == "page":
        rows, after = cls.load_some(start, PAGE), start + PAGE
        after = after if after <= cls.max_id() else None
    elif kw["method"] == "find":
        if kw["field"] not in fields or kw["field"] == CONDITIONAL.get(entity, (None,))[0]:
            raise Fail(f"a chapter does not read {entity}.{kw['field']}")
        rows, after = cls.find_by(kw["field"], kw["value"], from_id=start, count=PAGE)
    else:
        raise Fail(f"a chapter cannot {kw['method']!r} an entity")
    return {"rows": [_shown(entity, r, fields) for r in rows if _seen(entity, r)], "next": after}


def _seen(entity, row):
    """Whether a chapter sees ``row`` at all (ROWS_WHERE)."""
    return row is not None and (entity not in ROWS_WHERE or bool(getattr(row, ROWS_WHERE[entity])))


def _shown(entity, row, fields):
    """One row as a chapter sees it: the fields VIEWS allows, those of DERIVED read as it says, less what the row itself
    keeps back. A row shows the field of CONDITIONAL only when it is for the chapter, and a proposal's carried call and
    the result of running it show none of the arguments and reply fields its operation keeps secret (``secret=``), as
    when the call itself crosses (``_public``)."""
    data = view(row, *fields)
    for field, read in DERIVED.get(entity, {}).items():
        if field in fields:
            data[field] = read(row)
    if "compliance" in data:  # a flag is kept as JSON text; a chapter reads its value (core.compliance)
        data["compliance"] = compliance.of(data["compliance"])
    if entity in CONDITIONAL and not CONDITIONAL[entity][1](data):
        data[CONDITIONAL[entity][0]] = None
    return proposal_shown(data) if entity == "Proposal" else data


def proposal_shown(data):
    """A proposal's row ``data`` (``view``) as anyone who reads it sees it, a chapter among them: its carried call and
    the result of running it without the arguments and reply fields its operation keeps secret (``secret=``). A
    proposal stored by an earlier release still holds them in its result."""
    if not isinstance(data.get("action"), dict):
        return data
    return {**data, "action": carried(data["action"]), "result": kept(data["action"].get("op"), data["result"])}


def kept(op, reply):
    """``reply``, of a call to operation ``op``, as a record keeps it: without what ``op`` keeps secret (``secret=``)
    and the secrets of the calls it carries, at any depth. The caller had them in their own reply alone."""
    return carried(_public(reply, _secret(op)))


def _record(file, method, error):
    """One more failure of ``method`` of chapter ``file``, with its error, on the running codex's row. The IT admin team
    is told of the first failure of a method, and again when it fails once more at least a day after the last time
    (``notified``)."""
    codex = _row_of_running()
    if codex is None:
        return
    failures = codex.failures
    entry = failures.get(file, {}).get(method, {})
    told = entry.get("notified", 0)
    if not told or chain.now() - told >= REMINDER:
        told = chain.now() if _tell_it_team(file, method, error) else told
    failures.setdefault(file, {})[method] = {"count": entry.get("count", 0) + 1, "error": error[:500], "at": chain.now(),
                                             **({"notified": told} if told else {})}
    codex.failures, _state["failing"] = failures, True


def _tell_it_team(file, method, error):
    """Leave the IT admin team a notification that ``method`` of chapter ``file`` fails (§9.3). False when the realm has
    designated no team. It names the failing method and its error, and never runs legislation."""
    from ggg import Notification

    team = it_team.department()
    if team is None:
        return False
    Notification(id=next_id(Notification, "N"), recipient=f"Department:{team.id}", topic="codex.failing",
                 title=f"The codex fails: {method} of {file}", body=error[:500], href=CODEX_PAGE, sender=chain.self_id(),
                 at=chain.now())
    return True


def _clear(files, method):
    """``method`` succeeded: the failures recorded for it on any of ``files`` are over."""
    if not _state["failing"]:
        return
    codex = _row_of_running()
    if codex is None:
        return
    failures = codex.failures
    for file in files:
        if method in failures.get(file, {}):
            del failures[file][method]
            if not failures[file]:
                del failures[file]
    codex.failures, _state["failing"] = failures, bool(failures)


def _row_of_running():
    from ggg import LayeredCodex

    return LayeredCodex["id", _state["codex"]] if isinstance(_state["codex"], str) else None


def _drop():
    if _state["box"] is not None:
        _state["box"].close()
    _state.update(box=None, failing=False)
