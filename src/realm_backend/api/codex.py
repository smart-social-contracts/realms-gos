import json

from core import auth, chain, journal, localtime, ranges
from core import change_list
from core import it_team
from core import layered_codex as store
from core import legislation
from core import sandbox
from core import signing
from core.db import Conflict, Fail, Forbidden, NotFound, find, first, latest, view, window
from core.ratio import ONE, PERCENT
from ggg import Codex, CodexMemory, Department, InstallJob, LayeredCodex, Realm, Task, TaskExecution, TaskSchedule
from core.op import op
from api import extensions, update_rules
from api.extensions import checksum, trust
from api.proposals import (SET_BY_CODE, chosen_by, forget_voting_rules, realm_wide, rule_to_record, set_voting_rules,
                           settings, voting_rules, window as voting_window)
from api.update_rules import deciding

API = 2  # the hook contract codices declare as `codex_api_version`
SHOWN = ("id", "version", "status", "checksum", "capabilities", "installed_at", "previous")
LAYERED_SHOWN = ("id", "status", "layers", "layer_paths", "chapters", "previous", "installed_at", "activates_at",
                 "proposal")
JOB_SHOWN = ("id", "proposal", "step", "status", "error", "started_at", "finished_at")
REALM_FIELDS = ("name", "status", "accounting_currency", "accounting_currency_decimals", "is_capital", "is_quarter",
                "open_registration")


def active_legacy():
    """The active codex when it is a legacy one: the kind with a manifest and hooks."""
    return first(Codex, "status", "active")


def active():
    """The codex the realm runs, of either kind: a legacy ``Codex`` or a ``LayeredCodex``. At most one is active."""
    return active_legacy() or first(LayeredCodex, "status", "active")


def pending():
    """The layered codex installed and waiting for ``codex_activate`` or its time, if any; at most one waits at a time."""
    return first(LayeredCodex, "status", "pending")


def find_codex(codex_id):
    """A codex of either kind by its id: ``name@version`` for a legacy one, ``sha256:…`` for a layered one."""
    return find(Codex if "@" in codex_id else LayeredCodex, codex_id)


def runnable(manifest):
    if manifest.get("codex_api_version") != API:
        raise Fail(f"this realm runs codex API {API}, not {manifest.get('codex_api_version')}")


def merge(base, over):
    return {**base, **{k: merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
                       for k, v in over.items()}}


def config(codex):
    """The codex manifest with this realm's parameter choices applied."""
    return configured(codex.manifest or {})


def configured(manifest):
    """``manifest`` with the realm's setting choices it takes (``overrides_for``)."""
    return merge(manifest, overrides_for(manifest))


def overrides_for(manifest):
    """The realm's setting choices (``codex_setting_set``) that ``manifest`` takes: each at a path its ``parameters``
    name for a department to change, of the type and within the bounds that entry gives now. A choice made under
    another version that this one does not name, or names with other bounds, is kept and not applied: a later version
    that names it within its bounds takes it again. So a setting is what the running codex names it, nothing else."""
    kept = (Realm["1"].manifest_data or {}).get("config_overrides", {})
    entries = manifest.get("parameters") if isinstance(manifest.get("parameters"), list) else []
    taken = {}
    for entry in entries:
        path = entry.get("path") if isinstance(entry, dict) and entry.get("decided_by") else None
        value, found = kept, isinstance(path, str) and bool(path)
        for part in path.split(".") if found else ():
            found = isinstance(value, dict) and part in value
            value = value[part] if found else None
        if found and setting_refusal(entry, value) is None:
            override = value
            for part in reversed(path.split(".")):
                override = {part: override}
            taken = merge(taken, override)
    return taken


def setting_refusal(entry, value):
    """Why ``value`` may not be the setting a ``parameters`` entry describes, or None: a finite number, a whole one if
    the entry says integer, within its min and max."""
    whole = entry.get("type") == "integer"
    if isinstance(value, bool) or not isinstance(value, int if whole else (int, float)):
        return f"{entry.get('path')} is a {'whole ' if whole else ''}number"
    if isinstance(value, float) and value - value != 0:  # infinity, or not a number
        return f"{entry.get('path')} is a finite number"
    if not entry.get("min", value) <= value <= entry.get("max", value):  # false for NaN too
        return f"{entry.get('path')} is from {entry.get('min', 'any')} to {entry.get('max', 'any')}"
    return None


# The voting values a codex manifest declares under ``governance``: governance_update's name, the manifest's, and what
# one unit of the manifest's is in governance_update's (a day in seconds, a share, a percent in hundred-millionths).
DECLARED_VOTING = (("voting_window", "voting_window_days", 86400), ("voting_threshold", "approval_threshold", ONE),
                   ("voting_quorum", "quorum_percent", PERCENT))


def converted(value, unit):
    """A number a codex declares (days, a share, a percentage) in its rule's ``unit``, as governance_update takes it;
    None for one that is not a finite number, or whose rule is no number a realm holds: a manifest's JSON reads 1e400 as
    infinity, and ``round`` of that raises."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:  # NaN is not equal to itself
        return None
    try:
        return round(value * unit)
    except (OverflowError, ValueError):
        return None


def declared_voting_rules(manifest):
    """The voting rules ``manifest`` declares, as governance_update takes them; only those it declares, and a Fail for
    one that is not a finite number."""
    declared = manifest.get("governance")
    rules = {}
    for name, key, unit in DECLARED_VOTING if isinstance(declared, dict) else ():
        value = declared.get(key)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise Fail(f"the codex's governance.{key} is a number, not {str(value)[:40]!r}")
        rule = converted(value, unit)
        if rule is None:
            raise Fail(f"the codex's governance.{key} is {str(value)[:40]}, not a finite number")
        rules[name] = rule
    return rules


def readable(name, rule):
    """Whether ``rule``, a value of voting rule ``name``, lies in governance_update's range: one a notice can write."""
    low, high = ranges.RANGES["governance_update"][name]
    return rule is not None and low <= rule <= high


def setup_voting_rules(manifest):
    """The voting rules that a codex installed while the realm is in setup declares, with the realm's parameter choices
    applied, checked as governance_update checks them. None for a codex installed after the launch: the realm's rule
    then changes only by governance_update."""
    if Realm["1"].status != "setup":
        return None
    rules = declared_voting_rules(configured(manifest))
    ranges.check("governance_update", rules)
    voting_rules(rules)
    return rules


def bring_voting_rules(rules, keep=()):
    """In setup, the codex that becomes active brings the voting ``rules`` it declares: each becomes the realm's unless
    governance chose it, the founder's choice standing until the founder changes it. A rule an earlier codex brought
    that this one does not declare is unset again, unless ``keep`` names it (codex_install unsets those after the
    codex's init). Returns the rules it set."""
    chosen = chosen_by()
    forget_voting_rules([name for name, by in chosen.items() if by == "codex" and name not in rules and name not in keep])
    brought = {name: value for name, value in rules.items() if chosen.get(name) != "governance"}
    if brought:
        set_voting_rules(brought, by="codex")
    return brought


def rule_text(name, value):
    """A voting rule as a notice reads it: a window in days, a threshold or quorum as a percentage."""
    if name == "voting_window":
        return "1 day" if value == 86400 else f"{value / 86400:g} days"
    return f"{value / PERCENT:g} %"


def rules_in_force():
    """The realm's voting rules as they stand, each ``value`` (as governance_update takes it) with who chose it
    (``chosen_by``: codex, governance, or "" for a rule nobody has set: the 50 % threshold the realm uses by default,
    the 7-day window, a quorum not yet decided, which has no value)."""
    realm, chosen = settings(), chosen_by()
    values = {"voting_window": voting_window(), "voting_threshold": realm.get("voting_threshold", ONE // 2),
              "voting_quorum": realm.get("voting_quorum")}
    return {name: {"value": value, "chosen_by": chosen.get(name, "")} for name, value in values.items()}


def kept_note(name, declared, rule):
    """Why the realm keeps a value of rule ``name`` other than the one a codex ``declared``: in setup, what the founder
    (on a quarter, its capital) set stands; after the launch, a rule changes only by governance_update."""
    from api import quarters  # it imports this module

    said = f"the codex declares {rule_text(name, declared)}"
    if rule["value"] is None:
        return f"{said}, and the realm has no quorum decided: governance_update decides it"
    in_setup = Realm["1"].status == "setup"
    by = {"governance": "that governance set", "codex": "an earlier codex brought"}.get(rule["chosen_by"],
                                                                                      "it has by default")
    if in_setup and rule["chosen_by"] == "governance":
        by = "its capital set" if quarters.federated() else "its founder set"
    text = f"{said}, the realm keeps the {rule_text(name, rule['value'])} {by}"
    return text if in_setup else f"{text}: after the launch a voting rule changes by governance_update"


def governance_notice(manifest):
    """What the core does with the ``governance`` block of ``manifest``, its parameter choices applied. ``applied``:
    each key the core reads (``DECLARED_VOTING``), with the ``rule`` it sets, the value the codex ``declares``, the
    rule ``in_force`` as governance_update takes it and who chose it, and a ``note`` when the realm keeps another value.
    ``unused``: the keys the core does not read. A codex's own hooks may read them (``realm.setting``), so they are
    not refused. ``rules``: the realm's voting rules in force (``rules_in_force``). ``notes``: for the codex's author,
    a root quorum it declares that the realm-wide quorum replaces (``root_quorum_notes``)."""
    block = configured(manifest or {}).get("governance")
    block = block if isinstance(block, dict) else {}
    rules, read = rules_in_force(), {key: (name, unit) for name, key, unit in DECLARED_VOTING}
    applied = []
    for key in sorted(set(block) & set(read)):
        name, unit = read[key]
        value, rule = block[key], rules[name]
        entry = {"key": key, "rule": name, "declares": value, "in_force": rule["value"],
                 "chosen_by": rule["chosen_by"]}
        number = isinstance(value, (int, float)) and not isinstance(value, bool)
        declared = converted(value, unit) if number else None
        if number and not readable(name, declared):
            # A codex installed already is read, never refused: the value is left out, and the note says so.
            entry["declares"] = str(value)[:40]
            low, high = ranges.RANGES["governance_update"][name]
            entry["note"] = (f"the codex declares {key} as {str(value)[:40]}, which is no {name} the realm takes "
                             f"(governance_update takes {low} to {high}): the realm keeps its own")
        elif number and declared != rule["value"]:
            entry["note"] = kept_note(name, declared, rule)
        applied.append(entry)
    return {"applied": applied, "unused": sorted(set(block) - set(read)), "rules": rules,
            "notes": root_quorum_notes(manifest, rules)}


def root_quorum_notes(manifest, rules):
    """A note for the codex's author when ``manifest`` declares a quorum for the root department that is not the
    realm-wide quorum: the root's votes are realm-wide and use the realm's own rule (proposals.default_rule), so the
    realm-wide quorum applies. It changes and blocks nothing; a policy that is no policy is left to the install."""
    from api import orgs  # it imports this module through api.members
    from api.proposals import root

    try:
        declared = orgs.declared_policies(configured(manifest or {})).get(root().id) or {}
    except Fail:
        return []
    quorum, applies = declared.get("quorum"), rules["voting_quorum"]["value"]
    if not quorum or quorum == applies:
        return []
    realm_wide = f"{round(applies / PERCENT, 1):g} %" if applies is not None else "the one the realm decides"
    return [f"the codex declares a quorum of {round(quorum / PERCENT, 1):g} % for {root().id}, the root department; "
            f"its votes are realm-wide and use the realm-wide quorum, {realm_wide}"]


def fetch(namespace, package=None):
    """Manifest and hook source of a published codex, from the file registry, each counted and hashed in ``package`` when
    one is given (``extensions.Package``). What the registry sends is checked as what
    a sent package is (``check_manifest``), and every way it can be wrong is a Fail that names the file: a manifest that
    is not JSON, is a list or null, or is empty, code that is not UTF-8. Parsed unchecked, they raised in the install (a
    ``.get`` of a list, a parse error), which is a trap: the vote or the timer that ran the install never concluded."""
    manifest = read_manifest((yield from extensions.fetch(namespace, "manifest.json", package)), namespace)
    return manifest, (yield from extensions.fetch(namespace, "backend/hooks.py", package))


def read_manifest(text, namespace):
    """The manifest in ``text``, the manifest.json of ``namespace``, checked (``check_manifest``), or a Fail naming it."""
    manifest = change_list.read_json(text, f"{namespace}/manifest.json", depth=None)  # check_manifest: the same limit
    try:
        check_manifest(manifest)
    except Fail as e:
        raise Fail(f"{namespace}/manifest.json: {e}")
    return manifest


ERROR_MAX = 1000  # characters of a hook's error the realm keeps, in its record and in the reply it gives


def cut_error(text):
    """``text``, an error a hook failed with, as the realm keeps it: the SDK's reply carries the whole text of what the
    hook raised, and a Json field of 65,536 characters (``Realm.codex_install_state``) raises on more, which trapped
    the install, the vote or timer that ran it and, for ``on_user_register``, every join."""
    return text if len(text) <= ERROR_MAX else f"{text[:ERROR_MAX]}… [cut, {len(text)} characters in all]"


# The hooks that answer the realm a question (where a member could join: quarters.join_targets; whether a member may take
# a seat: orgs.appoint_as; which department gives this realm's word on a vote of a realm it is a member of:
# member_realms.deciding). Asking changes nothing, so their effects are dropped: each is reported as not applied.
ASKING = ("assign_quarter", "check_appointment", "member_realm_vote")


def hook(name, context=None, effects=None):
    """Run hook ``name`` of the active codex with ``context`` and apply its effects, or do with them what ``effects`` says
    (core.sandbox.EFFECTS): by default ``drop`` for a hook that answers a question (``ASKING``) and ``apply`` for any
    other; ``refuse`` for a function the realm asks only for an answer, which fails if it queues an effect.

    A generator (``out = yield from codex.hook(...)``). Returns None when no codex is active or it has no such
    hook, else ``{ok, result, effects}`` or ``{ok: false, error}``. A failing hook never fails the caller; it
    marks the codex unhealthy until a hook succeeds again. It fails however it does: an error inside it, a function
    the code does not define, a signature that does not take what the realm gives it, a spent budget. None of them
    reaches the caller as an exception, and so none traps the message of a vote, a timer or an install it runs in.
    """
    codex = active_legacy()
    if codex is None or name not in (codex.manifest or {}).get("hooks", []):
        return None
    facts = {"codex": codex.id, "config": config(codex), "now": chain.now(), "today": localtime.today(),
             "voting": {**settings(), "voting_window": rule_to_record()["window"]}, "memory": memory(),
             "realm": {**view(Realm["1"], *REALM_FIELDS), "stages": Realm["1"].manifest_data.get("stages", {})}}
    try:
        out = yield from sandbox.call(codex.source, name, context or {}, facts, codex.capabilities or [],
                                      effects or ("drop" if name in ASKING else "apply"))
    except Exception as e:  # noqa: BLE001  the hook's own failure, whatever it is, is the codex's: never the caller's
        out = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    failed = [e for e in out.get("effects", []) if not e.get("ok")]
    error = out.get("error") or "; ".join(f"{e['op']}: {e.get('error')}" for e in failed)
    if error:
        error = cut_error(str(error))
        if out.get("error"):  # the caller's reply (an install's ``init``, then a proposal's result) is cut as well
            out = {**out, "error": error}
    problem = {"codex": codex.id, "hook": name, "error": error, "at": chain.now()} if error else {}
    # Read after the effects: one that called another canister ended the message, and a row read before it would write
    # back what the later effects changed.
    realm = Realm["1"]
    if realm.codex_install_state != problem:
        realm.codex_install_state = problem
    return out


FIRED = ("init", "on_user_register", "on_stage_change", "assign_quarter", "on_seats_change", "on_invoice_paid",
         "check_appointment", "member_realm_vote", "federal_vote_outcome")  # the hooks the realm fires itself
TASK_EVERY = 3600  # seconds: the shortest time between two runs of a codex's function
RUNS_KEPT = 100  # of each function a codex schedules


def chapter_schedules(codex):
    """``{"<subject matter>.<name>": seconds}`` of what the chapters of the realm's own layer in the running layered
    ``codex`` list in ``schedules``. The realm runs each as ``codex_task_run``, whose hooks (``on_codex_task_run``) read which
    one from ``event.args["hook"]``. Legislation from above has no schedule here, as it does nothing by itself."""
    found = {}
    for subject_matter, view in legislation.views().items():
        listed = legislation.setting(view, "schedules") if legislation.own_only(codex, subject_matter) else None
        if isinstance(listed, dict):
            found.update({f"{subject_matter}.{name}": every for name, every in listed.items()
                          if type(every) is int and every >= TASK_EVERY})
    return found


def schedule_chapters(codex_id):
    """Start what the layered codex now in force schedules (chapter_schedules): in the message after the switch, in the
    capital, in each quarter and after a revert alike."""
    row = LayeredCodex["id", codex_id]
    if row is not None and row.status == "active":
        for fn, every in chapter_schedules(row).items():
            start_task(fn, every)


def task_name(fn):
    """The realm's own task that runs the function ``fn`` of the active codex. No member can take the name (tasks.OWN)."""
    from api import tasks

    return f"{tasks.OWN}codex function {fn}"


@op(None, public=True, returns="task")
def codex_task_schedule(c, args):
    """Run ``hook``, a function the active codex's manifest lists in ``hooks``, now and then every ``every`` seconds (an
    hour at least). Only that codex may ask, as the effect of a hook: the realm accepted its code and its manifest when
    it installed it, and the function can do no more than the manifest's ``capabilities``. Asking again, as ``init`` may at
    every install, keeps the rhythm: the next run is ``every`` seconds after the last one. The task is the realm's own: no
    member changes it. It ends when the active codex no longer lists the function. Returns ``task``."""
    if not (c.origin == "codex" and c.legacy):
        raise Forbidden("only the active codex schedules its functions")
    fn, every, codex = args["hook"], args["every"], active_legacy()
    if codex is None:
        raise Fail("a layered codex lists its functions in the schedules of a chapter")
    if fn in FIRED or fn not in (codex.manifest or {}).get("hooks", []):
        raise Fail(f"{fn} is not a function the codex's manifest lists in hooks for the codex to schedule")
    if type(every) is not int or every < TASK_EVERY:
        raise Fail(f"every is a whole number of seconds, {TASK_EVERY} at least")
    codex.schedules = {**codex.schedules, fn: every}
    return {"task": start_task(fn, every)}


def start_task(fn, every):
    """Have the realm run ``fn``, a function of the active codex, every ``every`` seconds: next that long after its last
    run, whoever asks and however often, or at once when that has passed or it never ran. Returns the task's name."""
    from api import tasks

    name = task_name(fn)
    if Task["name", name] is None:
        task = Task(name=name, metadata=json.dumps({"creator": chain.self_id()}), status="pending")
        tasks.define(task, [("codex_task_run", {"hook": fn}, 0)])
        TaskSchedule(name=f"{name}@1", task=task, last_run_at=0, run_at=0, repeat_every=every)
    when = TaskSchedule["name", f"{name}@1"]
    due = when.last_run_at + every if when.last_run_at else 0
    when.run_at, when.repeat_every = max(chain.now(), due), every
    tasks.enable(when, True)
    tasks.arm(when)
    return name


@op(None, public=True)
def codex_task_run(c, args):
    """Run ``hook``, a function the codex scheduled (codex_task_schedule). Only the realm's scheduler calls it. When the
    active codex does not list the function any more, its task ends. The audit log has the operations the function
    asked for, not this call. Returns ``ran`` and, when the function or one of its effects failed, the ``error``."""
    from api import tasks

    if c.origin != "task" or c.user != chain.self_id():
        raise Forbidden("only the realm's scheduler runs a codex's scheduled function")
    c.quiet, task = True, find(Task, task_name(args["hook"]))
    for run in tasks.children(task, "executions")[:-RUNS_KEPT]:
        TaskExecution.load(str(run)).delete()
    if isinstance(active(), LayeredCodex) and args["hook"] in chapter_schedules(active()):  # its hook runs after this operation (core.legislation.run)
        return {"ran": True}
    out = yield from hook(args["hook"])
    if out is None:
        tasks.unschedule(find(Task, task_name(args["hook"])))
        return {"ran": False}
    return {"ran": True, "error": Realm["1"].codex_install_state.get("error", "")}


MEMORY_MAX = 16_000  # characters of JSON a codex may remember


def family(codex):
    """What the versions of a codex share: the id in its manifest."""
    return (codex.manifest or {}).get("id") or codex.id.partition("@")[0]


def memory_key():
    """Whose memory the active codex keeps: its family's, or, for a layered codex, its realm's own layer's."""
    codex = active()
    return family(codex) if isinstance(codex, Codex) else codex.layers[-1]


def memory():
    """What the active codex keeps."""
    kept = CodexMemory["id", memory_key()]
    return kept.memory if kept else {}


@op(None, public=True)
def codex_remember(c, args):
    """Keep ``memory``, a record, for the later runs and versions of the active codex, in place of what it kept before: its
    hooks read it as ``realm.memory``. With ``part``, a name, only that part of it: each chapter of a layered codex keeps
    its own. Only that codex may ask, as the effect of a hook."""
    if not (c.origin == "codex" and c.legacy):
        raise Forbidden("only the active codex keeps its memory")
    kept = args["memory"]
    if args.get("part"):
        kept = {**memory(), str(args["part"]): kept}
    if not isinstance(kept, dict) or len(json.dumps(kept)) > MEMORY_MAX:
        raise Fail(f"a codex's memory is a record of at most {MEMORY_MAX} characters of JSON")
    c.quiet, key = True, memory_key()
    (CodexMemory["id", key] or CodexMemory(id=key)).memory = kept


@op("realm.data_view", read=True)
def codex_facts(c, args):
    """What a chapter's hook needs of the realm besides its entities: the ``voting`` rules in force, as somebody set them,
    with the ``voting_window``, the date the realm first entered each of its ``stages``, and whether it is a ``capital``;
    and to the codex alone (origin ``codex``) the ``memory`` it keeps (codex_remember). A member, a delegate, an
    extension's backend and a controller read the rest, and so does a chapter that could not write the memory itself
    (core.legislation.writes_memory)."""
    realm = Realm["1"]
    facts = {"voting": {**settings(), "voting_window": rule_to_record()["window"]},
             "stages": realm.manifest_data.get("stages", {}), "capital": bool(realm.is_capital)}
    if c.origin == "codex":
        facts["memory"] = memory() if active() else {}
    return facts


def parameter(args):
    """The entry of the active codex's ``parameters`` for the setting ``path``, which must name the department that
    decides it (``decided_by``): the codex says which of its settings a realm may change, and who does."""
    codex = active_legacy()
    entries = (codex.manifest or {}).get("parameters", []) if codex else []
    entry = next((p for p in entries if p.get("path") == args["path"] and p.get("decided_by")), None)
    if entry is None:
        raise Fail(f"{args['path']} is not a setting the active codex lets a department change (decided_by)")
    return entry


def checked_setting(args):
    refused = setting_refusal(parameter(args), args["value"])
    if refused:
        raise Fail(refused)


@op("codex.configure", governed=lambda a: find(Department, parameter(a)["decided_by"]), check=checked_setting)
def codex_setting_set(c, args):
    """Change the setting ``path`` of the active codex to ``value``, a number within the bounds the codex gives it. Only a
    setting whose entry in the manifest's ``parameters`` names a department in ``decided_by``, which decides."""
    checked_setting(args)
    data = Realm["1"].manifest_data or {}
    override = args["value"]
    for part in reversed(args["path"].split(".")):
        override = {part: override}
    Realm["1"].manifest_data = {**data, "config_overrides": merge(data.get("config_overrides", {}), override)}
    return {"path": args["path"]}


def compute(name, context, decimals=None, rounding=2):
    """The active codex's answer to GGG's ``compute_<name>`` for ``context`` (its keyword arguments), None when no
    chapter defines it. ``decimals`` and ``rounding`` are those of the token the answer is in (core.legislation.compute).
    A generator, for the operations that drive it with ``yield from``."""
    return legislation.compute(name, decimals=decimals, rounding=rounding, **context)
    yield  # noqa: unreachable, on purpose


def switch_to(row, replaced):
    """Make ``row`` the active codex in place of ``replaced``, which is kept to revert to, and record the realm's voting
    rule and window with it: what will decide a vote to revert to this codex (§10.1)."""
    record = rule_to_record()
    row.previous, row.status, row.voting_rule = replaced.id if replaced else "", "active", record
    if isinstance(row, LayeredCodex):
        chain.set_timer(0, lambda codex_id=row.id: schedule_chapters(codex_id))
    if replaced:
        replaced.status = "inactive"
        if not replaced.voting_rule:  # it became active before the realm recorded rules: the rule in force until now
            replaced.voting_rule = record


def switch(waiting):
    """The switch of an install (docs/codices/layered-codex.md §9.2 step 6): the pending ``waiting`` becomes the
    active codex in place of the current one, kept to revert to, with its ``installed_at`` and, the first time, the
    realm's own source id (its own layer). A release its install brings is checked first, and then the runtime loads
    it: a codex that is refused or does not load raises before anything changes. The ``on_codex_activate`` hooks run
    in the next message (``hooks``): a hook never fails the switch (§9.3), nor the proposal execution or install step
    that made it."""
    from api import installs  # it imports this module

    installs.check_relayed(waiting)
    legislation.load(waiting)
    installs.keep_relayed(waiting)
    switch_to(waiting, active())
    if Realm["1"].status == "setup":
        bring_voting_rules({})  # a layered codex declares none: what an earlier one brought goes with it
        waiting.voting_rule = rule_to_record()
        from api import orgs  # it imports this module through api.members

        orgs.bring_policies({})  # a layered codex declares none: what an earlier one brought goes with it
    waiting.installed_at = chain.now()
    store.remember_source(waiting.layers[-1])
    store.remember_in_force(waiting.activates_at if 0 < waiting.activates_at <= chain.now() else chain.now())
    journal.codex_installed(waiting)
    chain.set_timer(0, lambda codex_id=waiting.id: hooks(codex_id))
    from api import propagation  # it imports the install task, which imports this module

    chain.set_timer(0, propagation.after_switch)  # a quarter reports to its capital; a capital judges its quarters
    from api import sync_checks  # it imports the install task, which imports this module

    sync_checks.rejudge()


def hooks(codex_id):
    """The ``on_codex_activate`` hooks of the codex just switched to, once per realm, unless it was switched away
    from again before this message ran. A generator: a hook's effects may call other canisters."""
    row = LayeredCodex["id", codex_id]
    if row is not None and row.status == "active":
        yield from legislation.activate(row)


def text_arg(args, key, what):
    """``args[key]`` is text, or a Fail that says what ``key`` is: an argument of another type than the one the install
    reads is refused here, where a call is filed or made, rather than raising inside it (a trap). What the text must
    be, a source id or a version of 1 to 64 characters, the install itself judges."""
    if not isinstance(args.get(key), str):
        raise Fail(f"{key} is {what}")


def texts_of(value, what):
    """``value`` is a list of text, or a Fail that says what ``what`` is."""
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise Fail(f"{what} is a list of text")


def manifest_is_record(manifest):
    """``manifest`` is a record that is not empty, or a Fail: the first thing an install asks of it."""
    if not isinstance(manifest, dict) or not manifest:
        raise Fail("manifest is the codex's manifest.json: a record that is not empty")


MANIFEST_DEPTH = 100  # levels of lists and records a manifest may nest: the codices' have a handful


def nests_deeper_than(value, limit):
    """Whether the JSON ``value`` nests lists and records more than ``limit`` levels deep. Read without recursion: that
    is the point."""
    todo = [(value, 0)]
    while todo:
        item, level = todo.pop()
        if isinstance(item, (dict, list)):
            if level >= limit:
                return True
            todo.extend((child, level + 1) for child in (item.values() if isinstance(item, dict) else item))
    return False


def check_manifest_fields(manifest):
    """The fields of a manifest that is a record: ``id`` and ``version`` text, ``hooks`` and ``capabilities``, when
    there, lists of text, and no more than ``MANIFEST_DEPTH`` levels of nesting. A manifest nested deeper parses and then
    raises a RecursionError wherever it is dumped (the checksum, the row that keeps it), at a depth that depends on the
    stack the dump is made in, so a vote or a timer that runs it traps, in process, at one depth and not another."""
    if nests_deeper_than(manifest, MANIFEST_DEPTH):
        raise Fail(f"the manifest nests lists or records more than {MANIFEST_DEPTH} levels deep")
    for key in ("id", "version"):
        if not isinstance(manifest.get(key), str):
            raise Fail(f"the manifest's {key} is text")
    for key in ("capabilities", "hooks"):
        if key in manifest:
            texts_of(manifest[key], f"the manifest's {key}")


def check_manifest(manifest):
    """``manifest`` is of the types the install reads, or a Fail names the one that is not. The manifest the file registry
    sends is judged by it (``fetch``); a sent package by the same two parts with its code between them
    (``check_install_args``: record, code, fields), as the checks were before the registry's were added."""
    manifest_is_record(manifest)
    check_manifest_fields(manifest)


def compiled(source):
    """``source`` compiled, or a Fail: whatever the compiler raises is a refusal, never an exception out of the install: a
    syntax error, a null byte, and on code nested too deep a RecursionError or a MemoryError (each of which a trap would
    turn into a vote or a timer that never concludes)."""
    try:
        return compile(source, "hooks.py", "exec")
    except Exception as e:  # noqa: BLE001
        try:
            reason = str(e)[:200] or type(e).__name__
        except Exception:  # noqa: BLE001  an exception whose text cannot be made
            reason = type(e).__name__
        raise Fail(f"source does not compile: {reason}")


def digest_of(manifest, source):
    """The checksum of the manifest and the code, or a Fail: the canister's JSON accepts a lone surrogate
    (``"\\ud800"``), which is not UTF-8 text, so the checksum (the hash of the text's bytes) raises a
    UnicodeEncodeError that dispatch would trap on, with a vote or a timer that never concludes; so does a manifest
    that parses and is nested too deep to dump, which a registry's can be (a RecursionError)."""
    try:
        return checksum(manifest, source)
    except UnicodeEncodeError as e:
        raise Fail(f"the manifest and the code are UTF-8 text: {e}")
    except RecursionError:  # a manifest nested so deep that it parses and cannot be dumped (the interpreter's limit)
        raise Fail("the manifest is nested too deep to be hashed")


CO_OPTIMIZED = 0x1  # the flag of a function's code, and of a lambda's or a comprehension's: not of a class body


def defined_hooks(code):
    """The names of the functions the compiled module ``code`` defines at its top (``def`` and ``async def``, decorated
    or not): what a hook of the manifest can be. Read from the code, where each of them is a constant of the module's
    code with the flag of a function: a method, or a function nested in another, is a constant of its container's code,
    a lambda and a comprehension carry names with ``<``, a class body lacks the flag, and a name that is only used,
    assigned or imported is not a constant at all. (The syntax tree would say the same, but ``ast`` is a stub in the
    canister's Python: it has no ``parse``.) No code runs."""
    return {const.co_name for const in code.co_consts
            if hasattr(const, "co_flags") and const.co_flags & CO_OPTIMIZED and not const.co_name.startswith("<")}


def check_hooks(manifest, code):
    """A manifest that lists a hook the compiled ``code`` does not define as a top-level function is refused before
    anything is installed: the codex would switch in, and its hook could never run (``hook`` would find no function and
    mark it unhealthy for good). The caller compiles the code (``compiled``) once the trust policy has accepted it:
    code the realm would refuse is never compiled, which on code nested too deep can crash the canister's compiler past
    any ``except``. A manifest of another type is left to the checks of it."""
    hooks = manifest.get("hooks") if isinstance(manifest, dict) else None
    if not isinstance(hooks, list):
        return
    defined = defined_hooks(code)
    for name in hooks:
        if isinstance(name, str) and name not in defined:
            raise Fail(f"the manifest lists the hook {name}, which the code does not define as a top-level function")


SENT_AND_NAMED = ("an install sends its code (manifest and source) or names a codex of the file registry (codex and "
                  "version), not both: the realm would install the code sent, and a reader shown the name would be told "
                  "another install")


def check_install_args(args):
    """``codex_install``'s ``args`` are of the types the install reads, or a Fail names the one that is not. Without it
    an argument of another type raises inside the install (a manifest that is null, an empty string or a list, sent
    code that is not text or does not compile, hooks that are not a list): the operation then traps, and a trap inside
    a vote's execution or a timer rolls the message back, so a proposal that carries it may never conclude. It is the
    operation's ``check``, which runs for a member's, a controller's or an accepted vote's call, and ``filed_install``
    asks it where the install is filed: a proposal stored with such arguments before then fails, with the reason
    recorded, and ``installs.prepare`` asks it before it stages a release, so that the staging and the switch cannot
    disagree. A release is judged by its ``source`` and ``version`` alone: a change list beside it is never read, so
    its types do not matter (a release with one is refused when it is filed, core.change_list.names_both, and still
    runs, as the release, when stored). Of code the realm takes without asking anyone it also asks that the manifest's
    hooks are functions the code defines (``check_hooks``); code it would refuse as untrusted is not compiled. Code sent
    with a ``codex`` or ``version`` beside it is refused (``SENT_AND_NAMED``): filed, called, or run by a vote stored
    before, since the realm would run the code and a reader shown the name another install."""
    if not isinstance(args, dict):
        raise Fail("an install takes a record of arguments")
    if change_list.names_release(args):
        text_arg(args, "source", "the id of a layer from above: text")
        text_arg(args, "version", "the release's version: text")
    elif change_list.names_change_list(args):
        if not isinstance(args["checksum"], str):
            raise Fail("checksum is sha256:<64 hex digits>")
        if "url" in args and not isinstance(args["url"], str):
            raise Fail("url is the address of the change list, https")
        for key in ("codex", "version"):
            if key in args:
                text_arg(args, key, f"the package's own {key}: text")
    elif "manifest" in args:
        manifest = args["manifest"]
        manifest_is_record(manifest)
        if "codex" in args or "version" in args:  # GGG's CodexSource is a Package or a Registry entry, not both
            raise Fail(SENT_AND_NAMED)
        text_arg(args, "source", "the codex's code: text")
        check_manifest_fields(manifest)
        # Code the realm would refuse as untrusted is refused for that, without compiling it (``trust``): the compiler
        # runs here only on code the realm takes, which is all of it when it requires no approval.
        if extensions.pinned(digest_of(manifest, args["source"])):
            check_hooks(manifest, compiled(args["source"]))
    elif "codex" in args or "version" in args:
        text_arg(args, "codex", "the name of a codex of the file registry: text")
        text_arg(args, "version", "the version of that codex: text")
        extensions.named_checksum(args)  # the package's digest, when named


def filed_install(args, proposal):
    """A "Propose install" (§11.4) that this realm could not build is refused when it is filed
    (api.installs.release_of), rather than when the vote has passed. So is an install that names a release and a
    change list at once (core.change_list.names_both): the realm would install the release, and a reader that tests
    the checksum first would describe the change list. So is one that names a codex of the file registry and a url
    without its checksum (core.change_list.names_package_and_list). So is one whose arguments are not of the types the install
    reads, or whose code (one the realm takes without asking) lacks a hook its manifest lists
    (``check_install_args``)."""
    from api import installs  # it imports this module

    check_install_args(args)
    if change_list.names_package_and_list(args):
        raise Fail(installs.PACKAGE_AND_LIST)
    if change_list.names_release(args):
        if change_list.names_both(args):
            raise Fail(installs.MIXED)
        installs.release_of(args)


@op("codex.install", governed=deciding, by_seat=True, returns="codex", fixes=filed_install, check=check_install_args)
def codex_install(c, args):
    """Install and activate a codex: ``manifest`` and ``source``, or ``codex`` and ``version`` from the file registry.
    The code must pass the trust policy; the replaced codex is kept to revert to. Returns ``codex``, ``init`` and
    ``governance``: what the core did with the manifest's governance block (``governance_notice``).
    The whole realm votes, or the ``department`` named, for the files the codex in force lets it change (its update
    rules, api.update_rules): it is asked again before the switch. Whoever holds ``codex.install`` through no seat in that
    department only proposes there.
    With ``codex`` and ``version``, an optional ``checksum`` (``sha256:<hex>``) is the package digest: the install runs
    only if the package has it and its manifest is that codex and version, and a vote that names it, or the founder's
    own call during setup, approves that digest and nothing else (``extensions.approve_named``).
    A change list's ``url`` and ``checksum`` (GGG's Code action) install a layered codex instead: the install task
    fetches, checks and builds it step by step (api.installs), and the call returns its ``job``. So do those of a
    package's list (core.packages) for a single-file codex, held to the trust policy by that list's checksum; ``codex``
    and ``version`` may be given beside them, for those who read the proposal, and must be the package's. A url without
    its checksum beside a ``codex`` is refused (core.change_list.names_package_and_list). A
    proposal with an ``effective_at`` stages it at acceptance and switches at that time. One install at a time.
    A release's ``source`` and ``version`` (GGG's ``CodexSource.Release``, the "Propose install" of §11.4) install
    that release of a layer from above whole, from the record of the sync source that vouches for it, the realm's own
    layer unchanged; refused in a realm that has no layer of its own yet, and in a federation. Anyone with
    ``proposal.create`` may file it, and no guard or forbid of the codex runs on that ``proposal_create``
    (core.legislation.proposes_release)."""
    from api import installs  # it imports this module

    if not c.proposal and change_list.names_package_and_list(args):  # a stored vote runs as it was filed
        raise Fail(installs.PACKAGE_AND_LIST)
    if change_list.names_change_list(args) or change_list.names_release(args):
        return (yield from installs.begin(c, args))
    if store.live_job() is not None:
        raise Conflict("an install is running")
    if "manifest" in args:
        manifest, source, namespace, package = args["manifest"], args["source"], None, None
    else:
        namespace = f"ext/{args['codex']}/{args['version']}"
        package = extensions.Package(namespace)
        manifest, source = yield from fetch(namespace, package)
    named = extensions.named_checksum(args) if package else None
    if named:
        extensions.the_package_asked_for(namespace, manifest, ("id",), args["codex"], args["version"])
    runnable(manifest)
    digest = digest_of(manifest, source)
    approved = extensions.approve_named(c, named, package.digest(), namespace) if named else None
    if approved is None:
        yield from extensions.trusted_or_founder(c, named, package and package.digest(), namespace, digest)
    return (yield from adopt(manifest, source, digest, c.proposal, args.get("department", ""),
                             package.digest() if package else ""))


def adopt(manifest, source, digest, proposal, department, package_digest="", still=None, switched=None):
    """Make the single-file codex ``manifest`` and ``source``, whose checksum is ``digest``, the active one, once the trust
    policy has accepted it, and run its ``init``. ``package_digest`` is that of the file registry's package it came in
    (``extensions.package_digest``), "" for code that came otherwise. The update rules of the codex in force are asked
    about ``proposal`` or the ``department`` that decided it. For an install task: ``still`` says, after the update rules
    were asked, whether the task is still running, and nothing switches when it is not (the call returns None);
    ``switched(codex)`` is told in the message that switches, before ``init`` runs. A generator; returns ``codex``,
    ``init``, ``governance`` and ``policies``."""
    check_hooks(manifest, compiled(source))  # after the trust policy: it does not compile what it would refuse
    if len(sandbox.readable(manifest.get("capabilities", []))) > sandbox.MAX_ACTIONS:
        raise Fail(f"a codex may declare at most {sandbox.MAX_ACTIONS} read operations")
    key, current = f"{manifest['id']}@{manifest['version']}", active()
    if current and current.id == key:
        raise Conflict(f"{key} is already active")
    update_rules.refuse_unusable(manifest=manifest)
    yield from update_rules.check(current, update_rules.single(manifest, source), proposal, department)
    if still is not None and not still():  # the task ended while the rules were asked: it switches nothing
        return None
    now = active()
    if (now.id if now else None) != (current.id if current else None):
        raise Conflict(f"stale: the active codex became {now.id if now else 'none'} while the update rules of "
                       f"{current.id if current else 'none'} were asked")
    rules = setup_voting_rules(manifest)
    from api import orgs  # it imports this module through api.members

    policies = orgs.declared_policies(configured(manifest))
    row = Codex["id", key] or Codex(id=key)
    row.version, row.checksum, row.manifest, row.source = manifest["version"], digest, manifest, source
    row.digest = package_digest
    row.capabilities, row.installed_at, row.schedules = manifest.get("capabilities", []), chain.now(), {}
    switch_to(row, current)
    if switched is not None:
        switched(key)
    left = []  # the rules an earlier codex brought that this one does not declare: its init still sees them
    if rules is not None:
        left = [name for name, by in chosen_by().items() if by == "codex" and name not in rules]
        bring_voting_rules(rules, keep=left)
        row.voting_rule = rule_to_record()  # the rule in force with it is the one it brought
    kept = orgs.bring_policies(policies)
    if isinstance(current, LayeredCodex):
        legislation.load(None)
    SET_BY_CODE.clear()
    init = yield from hook("init")
    # In setup a codex may set voting rules in ``init`` too, as the rules it declares are brought (governance_update from a
    # codex); one an earlier codex brought that it neither declares nor sets goes then. With them it became active, for
    # a vote to revert to it. After the launch its init changes none of them.
    gone = [name for name in left if name not in SET_BY_CODE and chosen_by().get(name) == "codex"]
    if gone:
        forget_voting_rules(gone)
    Codex["id", key].voting_rule = rule_to_record()
    return {"codex": key, "init": init, "governance": governance_notice(manifest), "policies": kept}


@op("codex.install", governed=realm_wide, returns="codex")
def codex_activate(c, args):
    """Make the pending codex, named by its ``codex`` checksum (``sha256:<hex>``), the active one now; the codex it
    replaces is kept to revert to, and its ``on_codex_activate`` hooks run in the next message. Conflict when no codex
    is pending or it is another one. ``at``, when given, is not in the future: a pending codex is activated at once.
    Returns ``codex``."""
    waiting = pending()
    if waiting is None:
        raise Conflict("no codex is pending")
    if args["codex"] != waiting.id:
        raise Conflict(f"{args['codex']} is not the pending codex")
    if args.get("at") and int(args["at"]) > chain.now():
        raise Fail("this realm activates a pending codex at once: at is not in the future")
    switch(waiting)
    return {"codex": waiting.id}


@op("codex.uninstall", governed=realm_wide)
def codex_uninstall(c, args):
    """Deactivate the active codex; the realm then runs without one."""
    codex = active()
    if codex is None:
        raise Conflict("no codex is installed")
    codex.status = "inactive"
    if isinstance(codex, LayeredCodex):
        legislation.load(None)
    if Realm["1"].status == "setup":
        bring_voting_rules({})  # what it brought goes with it
        from api import orgs  # it imports this module through api.members

        orgs.bring_policies({})  # the policies it brought go with it
    return {"codex": codex.id}


def legacy_with_checksum(digest):
    """The legacy codex whose ``checksum`` is ``digest``. It is not indexed: a realm has few legacy codices."""
    return next((row for row in Codex.load_some(1, max(Codex.max_id(), 1)) if row.checksum == digest), None)


def named(value):
    """The codex of either kind that ``value`` names: a layered codex by its id, which is its checksum; a legacy codex by
    its ``checksum`` (with or without the ``sha256:`` GGG writes) or by the ``name@version`` the history lists it by."""
    if not isinstance(value, str) or not value:
        raise Fail("codex is the checksum of the codex to restore")
    found = Codex["id", value] if "@" in value else LayeredCodex["id", value] or legacy_with_checksum(value.removeprefix("sha256:"))
    if found is None:
        raise NotFound(f"{value} is not in the history of this realm's codices")
    return found


def restoring(args):
    """The earlier codex a revert restores: the one ``args["codex"]`` names, else the one the active codex replaced. The
    active codex is not an earlier one, nor is a pending one: only ``codex_activate`` activates that."""
    current = active()
    if current is None:
        raise Conflict("no codex is active")
    if args.get("codex"):
        target = named(args["codex"])
    elif current.previous:
        target = find_codex(current.previous)
    else:
        raise Conflict("there is no previous codex to revert to")
    if target.id == current.id:
        raise Conflict(f"{target.id} is the active codex already")
    if target.status == "pending":
        raise Conflict(f"{target.id} is pending: codex_activate activates it")
    return target


def only_previous(target):
    previous = active().previous
    if target.id != previous:
        raise Conflict(f"codex_revert_fast restores only the previous codex ({previous or 'none'})")


def restore(target, proposal=""):
    """The revert: ``target``, an earlier codex of either kind, is the active codex again and the one it replaces is
    reverted. No ``on_codex_activate`` hook runs (§10.5), and nothing else about the codex changes: it keeps the voting
    rule and window it was recorded with, and the realm runs again the functions it had scheduled. In setup it brings
    the voting rules it declares, as a codex installed then does (``bring_voting_rules``). The ``proposal`` that carried
    the revert, if any, is named in the journal. A capital's quarters restore it too (api.propagation). Returns
    ``codex``."""
    if isinstance(target, Codex):
        runnable(target.manifest or {})
    current = active()
    current.status, target.status = "reverted", "active"
    if Realm["1"].status == "setup":  # it brings the voting rules and the policies it declares, as at its install
        bring_voting_rules(setup_voting_rules(target.manifest or {}) if isinstance(target, Codex) else {})
        from api import orgs  # it imports this module through api.members

        manifest = configured(target.manifest or {}) if isinstance(target, Codex) else {}
        orgs.bring_policies(orgs.declared_policies(manifest))
    if isinstance(target, Codex):
        for fn, every in target.schedules.items():
            start_task(fn, every)
    else:
        chain.set_timer(0, lambda: schedule_chapters(target.id))
    if isinstance(current, LayeredCodex) or isinstance(target, LayeredCodex):
        legislation.warm(target if isinstance(target, LayeredCodex) else None)
    store.remember_in_force(chain.now())
    journal.codex_reverted(target, current, proposal)
    from api import propagation  # it imports the install task, which imports this module

    propagation.reverted(target)  # a capital tells its quarters; a quarter reports to its capital
    from api import sync_checks  # it imports the install task, which imports this module

    sync_checks.rejudge()
    return {"codex": target.id}


def recorded_rule(action):
    """The rule and window recorded with the codex that ``action`` restores, when it is a revert (``codex_revert``, or
    ``codex_revert_fast``, which keeps its department's rule but runs under the window) and that codex has them: what
    decides its vote (§10.1). None for any other action, and for a codex with no record: its vote follows the rule and
    window in force."""
    if not (isinstance(action, dict) and action.get("op") in ("codex_revert", "codex_revert_fast")
            and (action.get("args") or {}).get("codex")):
        return None
    return named(action["args"]["codex"]).voting_rule or None


def names_the_codex(args):
    """A revert that becomes a proposal names the codex it restores, found when it is filed, so that what the vote
    approves is what runs."""
    return {**args, "codex": restoring(args).id}


def filed_revert(args, proposal):
    """A revert filed as a proposal names a codex that can be restored now."""
    if not args.get("codex"):
        raise Fail("a revert filed as a proposal names the codex it restores")
    restoring(args)


def fast_target(args):
    """The codex a fast revert restores: the previous one, and only while a team is designated, whatever files or
    replays the revert."""
    it_team_governs(args)
    target = restoring(args)
    only_previous(target)
    return target


def filed_fast_revert(args, proposal):
    filed_revert(args, proposal)
    fast_target(args)


def it_team_governs(args):
    """The IT admin team's department governs a fast revert, under its own policy; no team, no fast revert."""
    team = it_team.department()
    if team is None:
        raise Conflict("this realm has designated no IT admin team: codex_revert_fast is refused")
    return team


@op("codex.revert", governed=realm_wide, names=names_the_codex, fixes=filed_revert)
def codex_revert(c, args):
    """Go back to an earlier codex of either kind, if this realm still runs its codex API: the one named by ``codex`` (its
    checksum), else the one the active codex replaced. Filed as a proposal, it names the codex it restores, and the vote
    follows the rule recorded with that codex. No legislation runs for it, and no ``on_codex_activate`` hook. Returns
    ``codex``."""
    return restore(restoring(args), c.proposal)


@op("codex.revert_fast", governed=it_team_governs, names=names_the_codex, fixes=filed_fast_revert)
def codex_revert_fast(c, args):
    """Go back to the codex the active one replaced, on the approval of the IT admin team (``it_team_set``): its
    department's own policy decides, m of n, quorum and veto. Refused when no team is designated. No legislation runs
    for it, and no ``on_codex_activate`` hook. Returns ``codex``."""
    return restore(fast_target(args), c.proposal)


def shown(codex):
    """A codex as ``codex_status`` shows it; a legacy codex of the registry with its package ``digest``, which one
    installed before the realm kept it does not have: an upgrade shows it as it was."""
    if not isinstance(codex, Codex):
        return view(codex, *LAYERED_SHOWN)
    return {**view(codex, *SHOWN), **({"digest": codex.digest} if codex.digest else {})}


def history(args):
    """One page of every codex the realm has had: the legacy ones, then the layered ones, each in install order.
    ``next`` is the ``from`` of the next page, None at the end."""
    start, count = window(args)
    legacy_count = Codex.max_id()
    rows = Codex.load_some(start, count) if start <= legacy_count else []
    if len(rows) < count:
        rows += LayeredCodex.load_some(max(start - legacy_count, 1), count - len(rows))
    return rows, (start + count if start + count <= legacy_count + LayeredCodex.max_id() else None)


@op(None, read=True, public=True)
def codex_views(c, args):
    """The flattened view (§5.9) of every subject matter of the active layered codex, as it applies in this realm: the
    subject matter's layer ``path`` and a row for each public member of its resolved chapter, with its ``name``,
    ``kind`` (hook, guard, compute, helper, setting or forbid), ``mark`` and the ``layers`` that define it, each with
    the ``legislation`` it cites and, for a setting, its ``value``. The chapters are as public as the legislation they
    hold. Returns ``views``, empty when no layered codex is active."""
    return {"views": legislation.views()}


# codex_status's fields for the IT admin team, as a caller without realm.data_view gets them: empty.
OPERATIONS = {"problem": {}, "failures": {}, "job": None, "it_team": "", "journal_failure": None,
              "signing_failures": {}, "sync_sources": []}


@op("realm.data_view", read=True, public=True)
def codex_status(c, args):
    """The active codex, whether it is healthy (a legacy codex: its last hook succeeded; a layered codex: no chapter's
    method is failing, see ``failures``: per chapter and method, the count, the last error and when), its hooks and
    configuration, ``governance``: what the core does with the governance block of a legacy codex's manifest and the
    realm's voting rules in force (``governance_notice``), and one page of the install ``history``: ``count`` installs
    (default 100, at most 500) from row ``from`` (default 1), with
    ``next``, the ``from`` of the next page (null at the end). The history lists the legacy codices, then the layered
    ones. A layered codex shows its layers, layer paths and chapters (source, version, checksum, who vouched for it,
    route, fetch time), its status and ``activates_at``. ``pending`` is the layered codex waiting for its time, and
    ``job`` the install job running or paused, else the latest, with its step, status and error. ``it_team`` is the
    department the admins designated to revert fast ("" for none). ``journal_failure`` is the last entry the official
    journal could not record (the change it was for, when, and why), or None. ``signing_failures`` is, for each kind of
    document the realm signs (the journal's issues, so far), the last batch it could not sign (the subjects, when, and
    why), if there is one. ``sync_sources`` is what the last check
    of each active sync source found (api.sync_checks): its ``source`` (capital or url) and ``name``, the ``layer``
    its record is the own record of (what a codex's ``vouched_by`` names; "" before a check has read it), the realm's
    ``compliance`` against its record, ``checked_at``, the ``error`` that left it ``unknown`` ("" for none), the
    releases ``installable`` from it (``step_back`` marks one older than the release the realm runs: the source went
    back to it) and the ``notes`` on the layers the realm runs and the record does not list (``{source, kind, runs,
    lists}``, ``kind`` ``unlisted`` or ``went_back``, §11.6); ``check`` the
    ``interval`` of the checks, in hours, and when the next is ``due`` (0 before the realm's first sync source).

    The codex is public, as the laws it carries are. What the IT admin team reads (``OPERATIONS``: failures, the install
    job, the journal's and signing's failures, the sync checks) is for callers with ``realm.data_view``; anyone else gets
    those fields empty."""
    from api import sync_checks  # it imports the install task, which imports this module

    codex, problem = active(), Realm["1"].codex_install_state or {}
    problem = problem if codex and problem.get("codex") == codex.id else {}
    legacy_codex = codex if isinstance(codex, Codex) else None
    failures = codex.failures if isinstance(codex, LayeredCodex) else {}
    rows, nxt = history(args)
    waiting, job = pending(), store.live_job() or store.newest_job()
    status = {"codex": shown(codex) if codex else None, "healthy": codex is not None and not problem and not failures,
              "problem": problem, "failures": failures, "hooks": (legacy_codex.manifest or {}).get("hooks", []) if legacy_codex else [],
              "config": config(legacy_codex) if legacy_codex else {},
              "governance": governance_notice(legacy_codex.manifest if legacy_codex else {}),
              "history": [view(x, "id", "version", "status", "installed_at") for x in rows], "next": nxt,
              "pending": shown(waiting) if waiting else None,
              "job": view(job, *JOB_SHOWN) if job else None, "it_team": it_team.department_id(),
              "journal_failure": journal.failure(), "signing_failures": signing.failures(),
              "sync_sources": sync_checks.found(),
              "check": sync_checks.schedule_view()}
    return status if auth.sees_members_view(c.user) else {**status, **OPERATIONS}
