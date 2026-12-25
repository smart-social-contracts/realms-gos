"""A run of a task that traps undoes its whole message, on the IC as here (``message``), so what keeps a schedule going
is set in an earlier message: a repeated run's next timer, and for a schedule of one run a second timer, which tries it
once more after STUCK and then again until a run commits. A codex's function whose run no longer lives is taken for
dead after STUCK (``stuck``); one that waits between its steps, or took a step within STUCK, lives."""
import json

import fake_chain
import world
from api import tasks
from core import op
from ggg import Task, TaskExecution, TaskSchedule
from ic_python_db import Database
from kit import later, ok, touch

TRAPS = {"on": True}


@op.op(None)
def t_ledger_step(c, args):
    if TRAPS["on"]:
        fake_chain.trap("the ledger's canister is stopped")
    touch()
    return {"done": True}


@op.op(None)
def t_ledger_call(c, args):
    yield from fake_chain.call("ledger-elsewhere", "transfer")
    fake_chain.trap("the ledger's answer could not be booked")


@op.op(None)
def t_ledger_answers(c, args):
    for _ in range(3):
        yield "a call to the ledger"  # its answer comes in a message of its own
    touch()
    return {"paid": True}


RUNS = []


@op.op(None)
def t_batch_that_stops(c, args):
    RUNS.append(fake_chain.now())
    tasks.stop(Task["name", "every"])  # as a batch that finds nothing more to do cancels its own task
    return {"done": True}


def message(callback):
    """Run a timer's ``callback`` as one message: one that traps leaves nothing of itself, its writes nor its timers,
    since its last call to another canister, which on the IC commits what came before it."""
    db = Database.get_instance()
    store = db._db_storage
    snap, ending = {}, fake_chain.end_message

    def commit():
        snap["kept"], snap["timers"] = {k: store.get(k) for k in list(store.keys())}, list(fake_chain.state["timers"])

    def at_the_await():
        commit()
        ending()

    commit()
    fake_chain.end_message = at_the_await
    try:
        out = callback()
        if out is not None:
            op.run(out)
        return True
    except fake_chain.Trap:
        kept = snap["kept"]
        for k in [k for k in list(store.keys()) if k not in kept]:
            store.remove(k)
        for k, v in kept.items():
            store.insert(k, v)
        fake_chain.state["timers"] = snap["timers"]
        db.clear_registry()
        return False
    finally:
        fake_chain.end_message = ending


def due():
    """Run every timer set so far, each as a message of its own; the timers they set wait for the next call."""
    timers, fake_chain.state["timers"] = fake_chain.state["timers"], []
    return [message(cb) for _, cb in timers]


def once(run_at):
    world.build()
    ok("task_create", "ctl", name="once", steps=[{"op": "t_ledger_step", "args": {}}])
    ok("task_add_schedule", "ctl", task="once", run_at=run_at)
    return TaskSchedule["name", "once@1"]


def test_a_run_of_one_that_traps_is_tried_again_until_one_commits():
    TRAPS["on"] = True
    once(fake_chain.now() + 60)
    later(60)
    assert False in due()  # the run trapped: nothing of its message stands
    assert not TaskSchedule["name", "once@1"].disabled and Task["name", "once"].status == "pending"
    later(tasks.STUCK)
    due()  # the second timer: it sets the next try, then the run traps again in a message of its own
    assert not TaskSchedule["name", "once@1"].disabled
    TRAPS["on"] = False
    later(tasks.STUCK)
    due()
    due()
    assert Task["name", "once"].status == "completed" and TaskSchedule["name", "once@1"].disabled
    later(tasks.STUCK)
    due()
    assert len(TaskExecution.instances()) == 1  # nothing ran again once a run committed


def test_a_run_of_one_that_commits_ends_its_schedule_and_its_second_timer_finds_it_done():
    TRAPS["on"] = False
    once(fake_chain.now())
    due()
    assert Task["name", "once"].status == "completed" and TaskSchedule["name", "once@1"].disabled
    later(tasks.STUCK)
    due()
    assert len(TaskExecution.instances()) == 1


def test_a_run_of_one_that_waited_for_another_canister_and_then_trapped_is_not_tried_again():
    """Its message up to the call stands, and ended the schedule: a second try could pay twice."""
    world.build()
    ok("task_create", "ctl", name="once", steps=[{"op": "t_ledger_call", "args": {}}])
    ok("task_add_schedule", "ctl", task="once", run_at=fake_chain.now() + 60)
    later(60)
    assert False in due()  # the run trapped after its call
    sent = [c for c in fake_chain.state["calls"] if c[0] == "ledger-elsewhere"]
    assert len(sent) == 1 and TaskSchedule["name", "once@1"].disabled
    for _ in range(3):
        later(tasks.STUCK)
        due()
    assert [c for c in fake_chain.state["calls"] if c[0] == "ledger-elsewhere"] == sent
    assert len(TaskExecution.instances()) == 1


def codex_function(status, **noted):
    """The realm's own task of a codex's function, as codex_task_schedule makes it, with what its run noted."""
    world.build()
    task = Task(name=f"{tasks.OWN}codex function tick", status=status,
                metadata=json.dumps({"creator": "realm", "grant": "", **noted}))
    TaskExecution(name=f"{task.name}#1", task=task, status="running", started_at=fake_chain.now(), result="")
    return task


def test_a_codex_function_that_waits_between_its_steps_lives_until_its_resume_is_long_past():
    task = codex_function("waiting", alive_at=fake_chain.now(), resume_at=fake_chain.now() + 2 * tasks.STUCK)
    later(2 * tasks.STUCK)
    assert not tasks.stuck(task)  # it waits longer than STUCK, and its resume is due now
    later(tasks.STUCK + 1)
    assert tasks.stuck(task)  # its resume never came: an upgrade dropped the timer, or the resume trapped


def test_a_running_codex_function_lives_while_it_takes_steps():
    task = codex_function("running", alive_at=fake_chain.now())
    later(tasks.STUCK)
    assert not tasks.stuck(task)
    tasks.alive(task)
    later(tasks.STUCK)
    assert not tasks.stuck(task)
    later(1)
    assert tasks.stuck(task)


def test_a_run_kept_before_its_steps_were_noted_counts_from_its_start():
    task = codex_function("running")
    later(tasks.STUCK + 1)
    assert tasks.stuck(task)


def test_a_codex_function_waiting_for_many_answers_in_one_step_lives_while_they_come():
    world.build()
    task = Task(name=f"{tasks.OWN}codex function pay", status="pending",
                metadata=json.dumps({"creator": "ctl"}))  # who runs the step here: the realm's own call needs its op
    tasks.define(task, [("t_ledger_answers", {}, 0)])
    run = tasks.execute(task)
    assert next(run) == "a call to the ledger"
    for _ in range(2):
        later(tasks.STUCK - 60)
        assert not tasks.stuck(Task["name", task.name])  # its last answer came within STUCK
        assert run.send("answered") == "a call to the ledger"
    later(tasks.STUCK - 60)
    assert not tasks.stuck(Task["name", task.name])  # though it started long before
    try:
        run.send("answered")
    except StopIteration:
        pass
    assert Task["name", task.name].status == "completed"
    later(tasks.STUCK + 1)
    assert not tasks.stuck(Task["name", task.name])


def test_a_repeated_run_set_before_its_schedule_stopped_does_not_run():
    world.build()
    RUNS.clear()
    ok("task_create", "ctl", name="every", steps=[{"op": "t_batch_that_stops", "args": {}}])
    ok("task_add_schedule", "ctl", task="every", run_at=fake_chain.now() + 60, repeat_every=60)
    for _ in range(4):
        later(60)
        due()  # the run set by the timer before, and the next timer, which sets another run
    assert len(RUNS) == 1 and TaskSchedule["name", "every@1"].disabled
