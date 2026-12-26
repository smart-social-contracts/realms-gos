"""A task's steps run as its creator, so only its creator, or a controller, runs, schedules, edits or deletes it
(docs/ggg/spec.md): holding ``all`` does not let anyone act as another member, though it lets them stop a task
(task_cancel). A task task_schedule made runs once."""
import pytest

import fake_chain
import world
from ggg import Task
from kit import call, fire_timers, ok

STEPS = [{"op": "profile_update", "args": {"nickname": "Ana"}}]
HOUR = 3600


def two_admins():
    world.build()
    world.person("ana", "admin")
    world.person("tina", "admin")
    ok("task_create", "ana", name="mine", steps=STEPS)


@pytest.mark.parametrize("name,args", [
    ("task_run", {}), ("task_add_schedule", {"run_at": 1}), ("task_edit", {"steps": STEPS}), ("task_delete", {}),
])
def test_an_admin_does_not_act_on_another_members_task(name, args):
    two_admins()
    out = call(name, "tina", task="mine", **args)
    assert not out["ok"] and out["kind"] == "forbidden" and "is not yours" in out["error"]
    assert Task["name", "mine"].status == "pending"


def test_an_admin_does_not_move_another_members_scheduled_task():
    two_admins()
    task = ok("task_schedule", "ana", op="profile_update", args={"nickname": "Later"}, at=fake_chain.now() + HOUR)["task"]
    out = call("task_reschedule", "tina", task=task, at=fake_chain.now() + 2 * HOUR)
    assert not out["ok"] and "is not yours" in out["error"]


def test_its_creator_and_a_controller_act_on_a_task():
    two_admins()
    assert ok("task_run", "ana", task="mine")["status"] == "completed"
    assert ok("task_run", "ctl", task="mine")["status"] == "completed"
    assert ok("task_cancel", "ctl", task="mine")


def test_a_scheduled_task_that_ran_is_not_run_again():
    two_admins()
    task = ok("task_schedule", "ana", op="profile_update", args={"nickname": "Once"}, at=fake_chain.now())["task"]
    fire_timers()
    assert Task["name", task].status == "completed"
    out = call("task_run", "ana", task=task)
    assert not out["ok"] and out["kind"] == "conflict" and "already ended" in out["error"]


def test_a_holder_of_all_stops_another_members_task():
    """Stopping runs nothing in the creator's name: the realm's administrators may stop any task."""
    two_admins()
    assert ok("task_cancel", "tina", task="mine")
    assert Task["name", "mine"].status == "cancelled"
    assert not call("task_cancel", "bob", task="mine")["ok"]  # who holds neither all nor the task
