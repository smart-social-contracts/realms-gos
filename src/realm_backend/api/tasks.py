import json

from core import auth
from core import chain
from core import legislation
from core.db import PAGE, PAGE_MAX, Conflict, Fail, Forbidden, find, next_id, page, view
from ggg import Delegation, Event, Task, TaskExecution, TaskSchedule, TaskStep
from core.op import FORWARDING, SECRET, dispatch, on_behalf, op, ops, redacted
from core.ratio import upgrade_call

BUSY = ("running", "waiting")
# A task the realm created itself, such as the run of a scheduled proposal, runs as the realm and is locked: its only
# authority is the vote that scheduled it, so nobody changes, runs or removes one by hand. Its creator, the realm, makes
# it the realm's own (``own``); its name starts with OWN, which task_create refuses, so nobody can take the name first.
OWN = "proposal "
# The tasks task_schedule creates are named "TASK-<n>"; task_create refuses such names, so a name chosen first cannot clash.
SCHEDULED = "TASK"
REPEAT_MIN = 5  # seconds between two runs of a schedule
# GGG's status of a task, from the toolkit's: scheduled, then run, failed or cancelled.
STATUS = {"pending": "scheduled", "running": "scheduled", "waiting": "scheduled", "completed": "run", "failed": "failed",
          "cancelled": "cancelled"}
# The toolkit's TaskSchedule declares no indexed field, so the enabled schedules are kept in this field index.
ENABLED = (TaskSchedule.get_full_type_name(), "enabled", "1")


def meta(task):
    """What the realm keeps about a task: its ``creator``, whose authority its steps run with, the ``grant`` they were
    written under (a delegate's power of attorney, "" for the member's own) and the ``event`` of the last operation it
    ran. Whoever edits the steps becomes the creator: they run with the authority of whoever wrote them."""
    return json.loads(task.metadata)


def creator(task):
    return meta(task)["creator"]


def tie(task):
    """The id of the power of attorney the steps of ``task`` run under, "" for a member's own. A task made before grants
    were recorded has none."""
    return meta(task).get("grant", "")


def scheduled(task):
    """Whether ``task`` is one task_schedule made: GGG's Task, which runs once."""
    return task.name.startswith(f"{SCHEDULED}-")


def own(task):
    return creator(task) == chain.self_id()


def owned(c, args, stopping=False):
    """``task``, if you created it or are a controller: its steps run as its creator, and acting as a member takes the
    member's own call or a power of attorney, which ``all`` is not. Any task the realm created is locked, even to an
    admin. An extension's backend reaches only a task of the member who called it whose every step it could make itself
    (``within``)."""
    task = find(Task, args["task"])
    if own(task):
        raise Forbidden(f"task '{task.name}' is the realm's own: only the vote that scheduled it governs it")
    # Stopping a task runs nothing in its creator's name: a holder of all may stop it too (task_cancel)
    stops_it = stopping and "all" in auth.permissions(c.user)
    if c.user != creator(task) and not chain.is_controller(c.user) and not stops_it:
        raise Forbidden(f"task '{task.name}' is not yours")
    if c.delegated and tie(task) != c.grant:  # else it could run what the member wrote, with the member's own authority
        raise Forbidden(f"task '{task.name}' was not made under this power of attorney")
    if c.origin == "extension":
        if c.user != creator(task):
            raise Forbidden(f"task '{task.name}' is not yours")
        within(c, [(call["op"], call.get("args") or {}, 0)
                   for call in (upgrade_call(json.loads(step.action)) for step in ordered(task))], task.name)
    return task


def children(task, relation):
    """Ids of the task's ``relation`` rows, oldest first, read from the relation's index without loading the rows."""
    return sorted(int(i) for i in task.db().reverse_index_get(task._type, task._id, relation))


def enable(schedule, on):
    schedule.disabled = not on
    db = schedule.db()
    (db.field_index_add if on else db.field_index_remove)(*ENABLED, schedule._id)


def ordered(task):
    return sorted(task.steps, key=lambda s: int(s._id))


def checked(steps):
    """Steps as ``(op, args, wait)``: an operation, its arguments and the seconds to wait before the next step."""
    for s in steps:
        if s.get("op") not in ops():
            raise Fail(f"unknown operation '{s.get('op')}'")
    return [(s["op"], s.get("args") or {}, int(s.get("wait", 0))) for s in steps]


def within(c, steps, name=""):
    """Refuse ``steps`` (``checked``) that an extension's backend writes or reaches, unless each is an operation the
    extension declares, or a call of a function of the extension itself: a task's steps run later as the member, and so
    do only what the extension could do when the member called it. A call of anyone else is not refused here."""
    if c.origin != "extension":
        return
    for op_name, op_args, _ in steps:
        itself = op_name == "extension_call" and isinstance(op_args, dict) and op_args.get("extension") == c.extension
        if op_name not in c.declared and not itself:
            where = f"task '{name}' runs" if name else "a task of it would run"
            raise Forbidden(f"{where} {op_name}, which the extension {c.extension} does not declare: a task an "
                            f"extension makes or runs does only what the extension does")


def define(task, steps, reason=None):
    """Give ``task`` its ``steps``; ``reason`` says why they were scheduled."""
    # The toolkit's TaskStep has no field for an operation call; ic_python_db keeps the extra attribute.
    for name, args, wait in steps:
        call = {"op": name, "args": args, **({"reason": reason} if reason else {})}
        TaskStep(task=task, run_next_after=wait, action=json.dumps(call))


def standing(grant_id):
    """The power of attorney ``grant_id``, which the steps of a task run under (None for the member's own). Forbidden once
    it was revoked, replaced or has expired: a proposal may outlast its grant because a vote takes days, but a task
    would keep acting with nobody's consent."""
    if not grant_id:
        return None
    grant = find(Delegation, grant_id)
    if grant.status != "active" or not auth.in_force(grant, chain.now()):
        what = "been revoked or replaced" if grant.status == "revoked" else "expired"
        raise Forbidden(f"the power of attorney {grant.id} the task was made under has {what}")
    return grant


def step_reply(task, call):
    """The reply of one step, as ``dispatch`` gives it: its operation run as the task's creator. A step a delegate wrote
    runs as that delegate for the creator, under the grant it was written under, so it can do what the grant covers
    directly and no more."""
    info = meta(task)
    try:
        grant = standing(info.get("grant"))
    except Forbidden as e:
        unschedule(task)  # the grant is gone for good: nothing fires again
        return json.dumps({"ok": False, "error": str(e), "kind": e.kind})
    user = info["creator"]
    by = grant.delegate if grant else user
    return (yield from dispatch(call["op"], json.dumps(on_behalf(user, by, call["args"])), origin="task", signer=by,
                                bound=grant))


def next_run(task):
    """The number of the task's next run: one more than its last run's, as the first runs of a task may be deleted."""
    runs = children(task, "executions")
    return int(TaskExecution.load(str(runs[-1])).name.rpartition("#")[2]) + 1 if runs else 1


def execute(task, start=0, ex=None):
    """Run the steps from ``start`` through ``dispatch`` as the task's creator, pausing where a step waits."""
    ex = ex or TaskExecution(name=f"{task.name}#{next_run(task)}", task=task, status="running", started_at=chain.now(),
                             result="")
    task.status, steps, out, name = "running", ordered(task), {}, ""
    alive(task)
    for i in range(start, len(steps)):
        call = upgrade_call(json.loads(steps[i].action))  # a step stored by the previous release has its arguments
        before = Event.max_id()
        out, name = json.loads((yield from answered(task.name, step_reply(task, call)))), call["op"]
        steps[i].status = "completed" if out["ok"] else "failed"
        if not out["ok"]:
            return finish(task, ex, "failed", out, name)
        if not ops()[call["op"]]["read"]:
            task.metadata = json.dumps({**meta(task), "event": own_event(before, call["op"])})
        alive(task)
        if steps[i].run_next_after and i + 1 < len(steps):
            task.status, task.step_to_execute = "waiting", i + 1
            alive(task, resume_at=chain.now() + steps[i].run_next_after)
            chain.set_timer(steps[i].run_next_after, lambda name=task.name, n=i + 1, e=ex.name: resume(name, n, e))
            return ex
    return finish(task, ex, "completed", out, name)


def answered(name, step):
    """Run ``step``, a step's call, as ``yield from`` does, and note the task ``name``, a codex's function, alive each
    time another canister answers it (``alive``): one step may wait for many answers, as a payroll batch does for the
    ledger's, longer than STUCK in all. The task is read again after each answer, which comes in a message of its own."""
    noted, reply, error = name.startswith(f"{OWN}codex function "), None, None
    while True:
        try:
            request = step.throw(error) if error is not None else step.send(reply)
        except StopIteration as done:
            return done.value
        reply, error = None, None
        try:
            reply = yield request
        except GeneratorExit:
            step.close()
            raise
        except Exception as e:  # noqa: BLE001  as yield from would, the step's own code meets the failed call
            error = e
        task = Task["name", name] if noted else None
        if task is not None and task.status == "running":
            alive(task)


def alive(task, resume_at=None):
    """Note in ``task`` that its run is alive now (``alive_at``), and when it resumes if it waits (``resume_at``): what
    ``stuck`` reads."""
    task.metadata = json.dumps({**meta(task), "alive_at": chain.now(), "resume_at": resume_at})


def own_event(before, name):
    """The id of the audit event a step's call of ``name`` wrote, the first one after the event ``before`` with origin
    task: the hooks of the call, or other calls while it waited, may have written later ones. None when it wrote none,
    as a call that changed nothing does."""
    db, kind = Event.db(), Event.get_full_type_name()
    for i in range(before + 1, Event.max_id() + 1):
        row = db.load(kind, str(i))  # the stored row: no Event is built for an event that is not the one
        if row is not None and row.get("op") == name and row.get("origin") == "task":
            return str(row.get("id") or i)
    return None


def finish(task, ex, status, out, name):
    """End the run ``ex`` of ``task`` with ``status``, keeping ``out``, the reply of its last step, a call to ``name``,
    without what that operation keeps secret and without what no log shows of any step's call (``unlogged``): whoever
    reads the task's runs is not who the reply was for."""
    task.status, task.step_to_execute = status, 0
    kept = scrubbed(legislation.kept(name, out), unlogged(task))
    ex.status, ex.completed_at, ex.result = status, chain.now(), json.dumps(kept)[:5000]
    return ex


def unlogged(task):
    """The fields of a reply to any of ``task``'s steps that a log never shows, as the audit log keeps them out of a
    call (core.op.redacted): the secrets of every call, and each step's operation's private and secret ones, and those
    of the operation it forwards (call_for, read_for)."""
    hidden = set(SECRET)
    for step in ordered(task):
        call = upgrade_call(json.loads(step.action))
        args = call.get("args") or {}
        for name in {call["op"]} | ({str(args.get("method"))} if call["op"] in FORWARDING else set()):
            spec = ops().get(name)
            if spec:
                hidden |= set(spec["private"]) | set(spec["secret"])
    return hidden


def scrubbed(value, hidden):
    """``value`` with every field named in ``hidden`` blank, at any depth."""
    if isinstance(value, dict):
        return {k: "" if k in hidden else scrubbed(v, hidden) for k, v in value.items()}
    return [scrubbed(v, hidden) for v in value] if isinstance(value, list) else value


def shown_result(text, hidden):
    """A run's kept result as task_logs shows it: scrubbed again of ``hidden``, as a run kept before that was done
    may hold them. One that was cut to its 5,000 characters is no JSON to scrub, and shows as ""."""
    try:
        return json.dumps(scrubbed(json.loads(text), hidden)) if text else text
    except ValueError:
        return ""


def resume(name, start, execution):
    task = Task["name", name]
    if task and task.status == "waiting":
        yield from execute(task, start, TaskExecution["name", execution])


def arm(schedule):
    chain.set_timer(max(schedule.run_at - chain.now(), 0), lambda name=schedule.name: fire(name))
    if not schedule.repeat_every:  # a schedule of one run: once more after STUCK if its run trapped (fire)
        chain.set_timer(max(schedule.run_at + STUCK - chain.now(), 0), lambda name=schedule.name: fire(name, True))


def fire(name, again=False):
    """Run the task of the schedule ``name`` that is due. A trap undoes the message it happens in, so what keeps a
    schedule going is set in an earlier one: a repeated run has a message of its own after the one that set the next
    timer, and a schedule of one run that trapped is still enabled when its second timer (``arm``) fires ``again``,
    which sets the next try first and then runs the task in a message of its own, which ends the schedule."""
    s = TaskSchedule["name", name]
    # A schedule moved to a later time (task_reschedule) leaves its first timer behind: that one is too early.
    if s is None or s.disabled or chain.now() < s.run_at:
        return
    s.last_run_at = chain.now()
    if s.repeat_every:
        s.run_at = s.last_run_at + s.repeat_every
        arm(s)
        # In a message of its own: a run that traps undoes its whole message, which must not include the next timer.
        chain.set_timer(0, lambda task=s.task.name, of=name: run_due(task, of=of))
    elif again:
        chain.set_timer(STUCK, lambda name=name: fire(name, True))
        chain.set_timer(0, lambda task=s.task.name, ends=name: run_due(task, ends))
    else:
        enable(s, False)
        yield from run_due(s.task.name)


def run_due(name, ends=None, of=None):
    """Run the task ``name`` for its schedule, unless it is cancelled, gone or already running; ``ends`` names a
    schedule of one run that this run ends, in its own message, so that a run that traps leaves it for another try;
    ``of`` a repeated schedule whose timer set this run, which does not run once the schedule was stopped since."""
    if of:
        schedule = TaskSchedule["name", of]
        if schedule is None or schedule.disabled:
            return
    task = Task["name", name]
    if ends:
        schedule = TaskSchedule["name", ends]
        if schedule is None or schedule.disabled:  # another try of it ran, or it was cancelled
            return
        enable(schedule, False)
    if task and (task.status not in BUSY + ("cancelled",) or stuck(task)):
        yield from execute(task)


STUCK = 6 * 3600  # seconds after which a codex's function that has not ended is taken for dead


def stuck(task):
    """Whether ``task``, a codex's function, has a run that is no longer alive: a run that trapped after calling another
    canister never ends, and nobody but the realm can start the task again. A run is alive while it took a step or had
    an answer from another canister within STUCK (``alive_at``, ``answered``), or waits for a resume due less than STUCK
    ago (``resume_at``): a run that waits between its steps, or for many answers in one step, for longer than STUCK is
    not taken for dead. A run kept before these were noted counts from its start."""
    if not (task.name.startswith(f"{OWN}codex function ") and task.status in BUSY):
        return False
    info = meta(task)
    if task.status == "waiting" and info.get("resume_at"):
        return chain.now() - info["resume_at"] > STUCK
    if info.get("alive_at"):
        return chain.now() - info["alive_at"] > STUCK
    runs = children(task, "executions")
    return bool(runs) and chain.now() - TaskExecution.load(str(runs[-1])).started_at > STUCK


def rearm(start=1):
    """Timers do not survive an upgrade: set them again for the enabled schedules, a page per message."""
    ids = sorted(i for i in map(int, TaskSchedule.db().field_index_get(*ENABLED)) if i >= start)
    for i in ids[:PAGE]:
        arm(TaskSchedule.load(str(i)))
    if len(ids) > PAGE:
        chain.set_timer(0, lambda n=ids[PAGE]: rearm(n))


def unschedule(task):
    for s in task.schedules:
        enable(s, False)


def stop(task):
    unschedule(task)
    task.status = "cancelled"


@op("task.create")
def task_create(c, args):
    """Create task ``name`` of ``steps``: ``[{op, args, wait}]``, each run as you, ``wait`` seconds before the next. A
    delegate's task runs as the delegate for you, under the grant it was made under, while that grant stands. A step
    that is an extension's function which has to wait for another canister (a payment, or a deciding vote whose action
    calls one) traps its run, so a schedule of the task stops without a record of why: ``task_cancel`` ends it. Returns
    ``task``."""
    steps = checked(args["steps"])
    within(c, steps)
    if args["name"].startswith(OWN):
        raise Forbidden(f"task names starting with '{OWN}' are the realm's own")
    if args["name"].startswith(f"{SCHEDULED}-"):
        raise Forbidden(f"task names starting with '{SCHEDULED}-' are named by task_schedule")
    if Task["name", args["name"]]:
        raise Conflict(f"task '{args['name']}' exists")
    task = Task(name=args["name"], metadata=json.dumps({"creator": c.user, "grant": c.grant}), status="pending")
    define(task, steps)
    return {"task": task.name}


@op("task.edit")
def task_edit(c, args):
    """Replace the steps of your ``task`` (any task if you are a controller) with ``steps`` (``[{op, args, wait}]``),
    unless it is running or waiting. The task is yours from then on: its steps run as you, never as its earlier
    creator."""
    task, steps = owned(c, args), checked(args["steps"])
    within(c, steps)
    if task.status in BUSY:
        raise Conflict(f"task '{task.name}' is {task.status}")
    for s in task.steps:
        s.delete()
    define(task, steps)
    task.metadata = json.dumps({**meta(task), "creator": c.user, "grant": c.grant})  # the steps are now the editor's


@op("task.delete")
def task_delete(c, args):
    """Cancel and delete your ``task`` (any task if you are a controller) with its steps, schedules and run history, at
    most 100 runs per call. Returns ``remaining``, the runs still to delete: call again until it is 0 and the task is
    gone."""
    task = owned(c, args)
    stop(task)
    runs = children(task, "executions")
    for i in runs[:PAGE]:
        TaskExecution.load(str(i)).delete()
    if len(runs) > PAGE:
        return {"remaining": len(runs) - PAGE}
    for row in list(task.steps) + list(task.schedules):
        row.delete()
    task.delete()
    return {"remaining": 0}


@op("task.run")
def task_run(c, args):
    """Run your ``task`` (any task if you are a controller) now, steps as its creator; a cancelled task does not run
    again, nor one task_schedule made that already ran or failed. Returns ``execution`` and ``status`` (completed,
    failed or waiting)."""
    task = owned(c, args)
    if task.status in BUSY + ("cancelled",):
        raise Conflict(f"task '{task.name}' is {task.status}")
    if scheduled(task) and task.status in ("completed", "failed"):  # task_schedule's task runs once
        raise Conflict(f"task '{task.name}' already ended: {STATUS[task.status]}")
    ex = yield from execute(task)
    return {"execution": ex.name, "status": task.status}


@op("task.schedule")
def task_add_schedule(c, args):
    """Run your ``task`` (any task if you are a controller; not a cancelled one) at ``run_at`` (default now), then every
    ``repeat_every`` seconds, REPEAT_MIN or more, if set. Returns ``schedule``."""
    every = int(args.get("repeat_every") or 0)
    if every and every < REPEAT_MIN:
        raise Fail(f"repeat_every is {REPEAT_MIN} seconds or more, or 0 to run once")
    task = owned(c, args)
    if task.status == "cancelled":
        raise Conflict(f"task '{task.name}' is cancelled")
    s = TaskSchedule(name=f"{task.name}@{len(children(task, 'schedules')) + 1}", task=task, last_run_at=0,
                     run_at=int(args.get("run_at") or chain.now()), repeat_every=every)
    enable(s, True)
    arm(s)
    return {"schedule": s.name}


def valid_schedule(args):
    if not isinstance(args.get("args") or {}, dict):
        raise Fail("args are the arguments of the operation, an object")
    checked([{"op": args["op"]}])
    if ops()[args["op"]]["read"]:
        raise Fail(f"{args['op']} only reads: a task runs a change")


@op("task.schedule", check=valid_schedule, returns="task")
def task_schedule(c, args):
    """Schedule the operation ``op`` with ``args`` once, at the time ``at`` (seconds; a time that has passed runs it at
    once), with an optional ``reason``. It runs as you, with the permissions you hold then: every guard and rule runs
    again, so it obeys the legislation in force at that time, and a task that is refused ends failed and changes
    nothing. Its operation's audit event, with origin task, is the task's ``event``. Only a user calling for themselves
    schedules: a codex, an extension or the replay of a proposal is refused, as the task would run as the canister or as
    someone who did not choose it. A delegate's task is tied to its grant: it runs only what the grant covers directly,
    and fails once the grant is revoked, replaced or has expired. Returns ``task``."""
    if c.origin != "user":
        raise Fail(f"a task is scheduled by a user calling for themselves, not by a {c.origin}")
    task = Task(name=next_id(Task, SCHEDULED), metadata=json.dumps({"creator": c.user, "grant": c.grant}),
                status="pending")
    define(task, checked([args]), args.get("reason"))
    when = TaskSchedule(name=f"{task.name}@1", task=task, last_run_at=0, run_at=int(args["at"]), repeat_every=0)
    enable(when, True)
    arm(when)
    return {"task": task.name}


@op("task.schedule", returns="task")
def task_reschedule(c, args):
    """Move the time of your scheduled ``task`` (any task if you are a controller) to ``at`` (seconds). A task that has
    run, failed or been cancelled stays as it is, and so does one without a single schedule to move."""
    task = owned(c, args)
    schedules = list(task.schedules)
    if task.status != "pending" or len(schedules) != 1 or schedules[0].disabled:
        raise Conflict(f"task '{task.name}' does not wait for a single time ({STATUS[task.status]})")
    schedules[0].run_at = int(args["at"])
    arm(schedules[0])
    return {"task": task.name}


@op("task.schedule", returns="task")
def task_cancel(c, args):
    """Cancel your ``task`` (any task if you are a controller or hold all: it runs nothing in its creator's name) for
    good: disable its schedules and stop a waiting run before its next step. A task made by task_schedule that has already run or failed is a conflict: it stays as it
    ended."""
    task = owned(c, args, stopping=True)
    if scheduled(task) and task.status in ("completed", "failed"):
        raise Conflict(f"task '{task.name}' already ended: {STATUS[task.status]}")
    stop(task)
    return {"task": task.name}


def shown(step):
    """A step as the task list shows it: its operation's arguments as a log may show them, not the personal data or
    secrets they hold."""
    call = json.loads(step.action)
    return {**call, "args": redacted(call["op"], call.get("args") or {}), "wait": step.run_next_after, "status": step.status}


def summary(task):
    info = meta(task)
    return {"name": task.name, "status": task.status, "creator": info["creator"], "grant": info.get("grant", ""),
            "event": info.get("event"), "steps": [shown(s) for s in ordered(task)],
            "schedules": [view(s, "name", "run_at", "repeat_every", "last_run_at", "disabled") for s in task.schedules]}


def wanted(args):
    """The tasks task_list keeps: those with a step of the operation ``op`` and the GGG ``status``, if given."""
    def keep(task):
        return (not args.get("op") or any(json.loads(s.action)["op"] == args["op"] for s in task.steps)) \
            and (not args.get("status") or STATUS[task.status] == args["status"])
    return keep


@op("realm.monitor", read=True, returns="tasks")
def task_list(c, args):
    """Tasks with their status, creator, steps and schedules, ``count`` rows at a time (default 100, at most 500) from
    row ``from`` (default 1), optionally only those with a step of the operation ``op`` or with the ``status``
    scheduled, run, failed or cancelled; a filtered page may hold fewer. Returns ``tasks`` and ``next``, the ``from`` of
    the next page (null at the end)."""
    rows, nxt = page(Task, args, wanted(args))
    return {"tasks": [summary(t) for t in rows], "next": nxt}


@op("task.view", read=True)
def task_logs(c, args):
    """The runs of ``task``, newest first: ``count`` (default 10, at most 500) from run ``from`` (default the newest)
    down. Returns ``runs`` and ``next``, the ``from`` of the older page (null at the end). A run's ``result``, the reply
    of its last step, is the task's creator's and a controller's to read, without what no log shows of a step's call;
    to anyone else it is ""."""
    task = find(Task, args["task"])
    top, count = int(args.get("from") or 0), max(1, min(int(args.get("count") or 10), PAGE_MAX))
    ids = [i for i in reversed(children(task, "executions")) if not top or i <= top]
    # A run's result is the reply to the task's creator, who ran its steps: theirs and a controller's to read
    hidden = unlogged(task) if c.user == creator(task) or chain.is_controller(c.user) else None
    runs = [view(TaskExecution.load(str(i)), "name", "status", "started_at", "completed_at", "result")
            for i in ids[:count]]
    return {"runs": [{**run, "result": shown_result(run["result"], hidden) if hidden is not None else ""}
                     for run in runs], "next": ids[count] if len(ids) > count else None}
