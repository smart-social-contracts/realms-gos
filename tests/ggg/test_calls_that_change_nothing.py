"""A call that changes nothing, writing nothing, calling no other canister and handing out no secret, leaves no audit
event, whoever makes it: repeating it cannot push the events of real acts out of the log, which keeps EVENTS_KEPT of
them. A call that changes something, waits for another canister or hands out a secret is audited as before, and so is
the shell; a task's step that changed something names its own event, not one written after it."""
import fake_chain
import world
from core import op
from ggg import Event, Task
from kit import call, ok

ANONYMOUS = fake_chain.ANONYMOUS


def test_repeating_a_public_call_that_changes_nothing_writes_no_event():
    world.build()
    p = ok("proposal_create", "alice", title="Bike lane")["proposal"]
    events = Event.max_id()
    for who in (ANONYMOUS, "bob", "ctl"):
        for _ in range(20):
            assert call("proposal_run_scheduled", who, proposal=p)["ok"]
    assert Event.max_id() == events


def test_a_call_that_changes_something_is_audited():
    world.build()
    events = Event.max_id()
    p = ok("proposal_create", "alice", title="Bike lane")["proposal"]
    assert Event.max_id() == events + 1
    assert (Event[str(events + 1)].op, Event[str(events + 1)].user) == ("proposal_create", "alice")
    ok("profile_update", "alice", nickname="Ali")
    assert Event[str(Event.max_id())].op == "profile_update"
    assert p


def test_a_call_that_only_calls_another_canister_is_audited(monkeypatch):
    world.build()
    spec = op.OPS["profile_update"]

    def calls_out(c, args):
        yield from fake_chain.call("aaaaa-aa", "raw_rand")
        return {"user": c.user}
    monkeypatch.setitem(spec, "fn", calls_out)
    events = Event.max_id()
    ok("profile_update", "alice", nickname="Ali")
    assert Event.max_id() == events + 1 and Event[str(events + 1)].op == "profile_update"


def task_event(name):
    return next(t for t in ok("task_list", "tina")["tasks"] if t["name"] == name)["event"]


def test_a_tasks_step_names_its_own_event_or_none():
    world.build()
    world.person("tina", "admin")
    p = ok("proposal_create", "alice", title="Bike lane")["proposal"]
    ok("task_create", "tina", name="rename", steps=[{"op": "profile_update", "args": {"nickname": "Tee"}}])
    ok("task_create", "tina", name="look", steps=[{"op": "proposal_run_scheduled", "args": {"proposal": p}}])
    assert ok("task_run", "tina", task="rename")["status"] == "completed"
    own = Event[task_event("rename")]
    assert (own.op, own.origin, own.user) == ("profile_update", "task", "tina")
    assert ok("task_run", "tina", task="look")["status"] == "completed"
    assert task_event("look") is None  # its step changed nothing


def test_the_shell_is_audited_whatever_its_code_changed():
    world.build()
    events = Event.max_id()
    ok("shell", "ctl", expr="1 + 1")
    assert Event.max_id() == events + 1 and Event[str(events + 1)].op == "shell"


def test_a_call_that_only_sets_a_timer_is_audited(monkeypatch):
    from core import chain

    world.build()

    def sets_a_timer(c, args):
        chain.set_timer(60, lambda: None)
        return {"user": c.user}
    monkeypatch.setitem(op.OPS["profile_update"], "fn", sets_a_timer)
    events = Event.max_id()
    ok("profile_update", "alice", nickname="Ali")
    assert Event.max_id() == events + 1 and Event[str(events + 1)].op == "profile_update"


def test_the_counted_storage_reads_through_the_storages_own_methods():
    """Counting writes costs a read nothing: the storage's read methods are its own, bound once, not looked up again at
    every read."""
    from ic_python_db.storage import MemoryStorage

    from core.db import Counted

    store = MemoryStorage()
    counted = Counted(store)
    for name in Counted.READS:
        assert name in vars(counted) and getattr(counted, name) == getattr(store, name), name
    counted.insert("k", "v")
    assert (counted.get("k"), counted.count) == ("v", 1)
