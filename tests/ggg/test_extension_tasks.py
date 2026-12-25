"""A task an extension's backend makes or runs does only what the extension does (I-EXT-1): its steps run later as the
member, so each is an operation the extension declares, or a call of a function of the extension itself. The backend
reaches only the tasks of the member who called it whose every step is such a step."""
import world
from ggg import Extension, Task
from kit import ok

SOURCE = """
def make(name, op, args=None):
    return rpc('task_create', name=name, steps=[{'op': op, 'args': args or {}}])

def make_own(name):
    return rpc('task_create', name=name, steps=[{'op': 'extension_call',
                                                 'args': {'extension': 'helper', 'function': 'noop'}}])

def edit(name, op):
    return rpc('task_edit', task=name, steps=[{'op': op, 'args': {}}])

def run(name):
    return rpc('task_run', task=name)

def schedule(name):
    return rpc('task_add_schedule', task=name, repeat_every=3600)

def noop():
    return 1
"""


def helper():
    world.build()
    world.person("tina", "admin")
    Extension(id="helper", version="1.0.0", source=SOURCE, manifest={},
              operations=["task_create", "task_edit", "task_run", "task_add_schedule", "proposal_list"],
              access={"profiles": ["admin"], "departments": []})


def backend(function, who="tina", **args):
    return ok("extension_call", who, extension="helper", function=function, args=args)["result"]


def test_a_backend_makes_no_task_of_an_operation_it_does_not_declare():
    helper()
    out = backend("make", name="grant", op="delegation_grant", args={"delegate": "mallory", "groups": ["*"]})
    assert not out["ok"] and out["kind"] == "forbidden"
    assert "delegation_grant, which the extension helper does not declare" in out["error"]
    assert Task["name", "grant"] is None


def test_a_backend_makes_a_task_of_what_it_declares_or_of_itself_and_runs_it():
    helper()
    assert backend("make", name="list", op="proposal_list")["ok"]
    assert backend("make_own", name="again")["ok"]
    assert backend("run", name="again")["status"] == "completed"
    assert backend("schedule", name="list")["ok"]


def test_a_backend_does_not_put_an_undeclared_step_in_a_task():
    helper()
    assert backend("make", name="list", op="proposal_list")["ok"]
    out = backend("edit", name="list", op="transfer_create")
    assert not out["ok"] and "does not declare" in out["error"]


def test_a_backend_does_not_run_or_schedule_a_members_task_of_steps_it_does_not_declare():
    helper()
    ok("task_create", "tina", name="mine", steps=[{"op": "me", "args": {}}])
    for function in ("run", "schedule"):
        out = backend(function, name="mine")
        assert not out["ok"] and "task 'mine' runs me, which the extension helper does not declare" in out["error"]
    assert ok("task_run", "tina", task="mine")["status"] == "completed"  # the member runs it


def test_a_backend_reaches_only_the_tasks_of_the_member_who_called_it():
    helper()
    ok("task_create", "ctl", name="theirs", steps=[{"op": "proposal_list", "args": {}}])
    out = backend("run", name="theirs")
    assert not out["ok"] and "task 'theirs' is not yours" in out["error"]
