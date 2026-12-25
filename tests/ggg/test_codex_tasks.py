"""A codex has the realm run its own functions on a schedule (codex_task_schedule), and pays salaries in batches
(payroll_run's ``limit``)."""

import fake_chain
import pytest
from api import codex, orgs
from ggg import Event, Position, Realm, Task, TaskExecution, TaskSchedule, Transfer
from kit import denied, fire_timers, later, ok, rows
from test_codex import build
from test_treasury import funds, ledger_ok, payouts, setup_finance
import world

NAME = "proposal codex function tick"
SOURCE = '''
from ggg_sdk import hook, realm


@hook
def init(args):
    realm.schedule(tick, 3600)
    return {}


@hook
def tick(args):
    realm.effect("notification_send", recipient="User:alice", title=realm.today)
    return {}


@hook
def broken(args):
    return 1 // 0
'''


def manifest(version="1.0.0", **more):
    return {"id": "clock", "version": version, "codex_api_version": 2, "hooks": ["init", "tick"],
            "capabilities": ["notification_send", "codex_task_schedule"], **more}


def install(version="1.0.0", source=SOURCE, **more):
    return ok("codex_install", "ctl", manifest=manifest(version, **more), source=source)["init"]


def titles():
    return [n["title"] for n in ok("notification_list", "alice")["notifications"]]


def test_a_codex_function_runs_at_once_and_then_every_hour():
    build()
    assert install()["effects"] == [{"op": "codex_task_schedule", "ok": True, "task": NAME}]
    fire_timers()
    assert len(titles()) == 1 and len(titles()[0]) == len("2026-11-09")
    for _ in range(3):
        later(3600)
        fire_timers()
    assert len(titles()) == 4
    assert [e.origin for e in rows(Event) if e.op == "notification_send"] == ["codex"] * 4
    assert not [e for e in rows(Event) if e.op == "codex_task_run"]  # it asks for nothing itself


def test_scheduling_again_sets_the_time_again_and_leaves_one_task():
    build()
    install()
    fire_timers()
    install("1.1.0", SOURCE.replace("3600", "7200"))
    assert Task.count() == TaskSchedule.count() == 1 and TaskSchedule[f"{NAME}@1"].repeat_every == 7200
    fire_timers()  # the new time, and the old timer, which is early now
    assert len(titles()) == 2
    later(3600)
    fire_timers()
    assert len(titles()) == 2


def test_the_task_ends_when_the_codex_no_longer_lists_the_function():
    build()
    install()
    fire_timers()
    install("2.0.0", "from ggg_sdk import hook\n\n@hook\ndef init(args):\n    return {}\n", hooks=["init"])
    later(3600)
    fire_timers()
    assert len(titles()) == 1 and TaskSchedule[f"{NAME}@1"].disabled


def test_a_function_that_fails_marks_the_codex_and_runs_again():
    build()
    source = SOURCE.replace("realm.schedule(tick, 3600)", "realm.schedule(broken, 3600)")
    install(source=source, hooks=["init", "tick", "broken"])
    fire_timers()
    assert "ZeroDivisionError" in Realm["1"].codex_install_state["error"]
    later(3600)
    fire_timers()
    assert len(ok("task_logs", "ctl", task="proposal codex function broken")["runs"]) == 2


@pytest.mark.parametrize("line, why", [
    ("realm.schedule(tick, 60)", "3600 at least"),
    ("realm.schedule(init, 3600)", "not a function"),
    ("realm.schedule(broken, 3600)", "not a function"),  # defined, and not in the manifest
])
def test_what_a_codex_may_not_schedule(line, why):
    build()
    (effect,) = install(source=SOURCE.replace("realm.schedule(tick, 3600)", line))["effects"]
    assert not effect["ok"] and why in effect["error"] and Task.count() == 0


def test_only_the_codex_schedules_and_only_the_realm_runs():
    build()
    install()
    for who in ("ctl", "alice", fake_chain.ANONYMOUS):
        assert "only the active codex" in denied("codex_task_schedule", who, hook="tick", every=3600)
        assert "only the realm's scheduler" in denied("codex_task_run", who, hook="tick")
    ok("task_create", "ctl", name="mine", steps=[{"op": "codex_task_run", "args": {"hook": "tick"}}])
    assert ok("task_run", "ctl", task="mine")["status"] == "failed"
    assert "the realm's own" in denied("task_cancel", "ctl", task=NAME)
    capable = [c for c in manifest()["capabilities"] if c != "codex_task_schedule"]
    (effect,) = install("1.2.0", capabilities=capable)["effects"]
    assert "not declared" in effect["error"]


def test_the_realm_keeps_the_last_runs_of_a_function():
    build()
    install()
    fire_timers()
    for _ in range(codex.RUNS_KEPT + 5):
        later(3600)
        fire_timers()
    names = [r["name"] for r in ok("task_logs", "ctl", task=NAME, count=2)["runs"]]
    assert names == [f"{NAME}#{codex.RUNS_KEPT + 6}", f"{NAME}#{codex.RUNS_KEPT + 5}"]
    assert TaskExecution.count() == codex.RUNS_KEPT


# --- payroll in batches

PAY = {"department": "Infrastructure", "period": "2026-11"}


def crew(count, salary=4_000):
    """Infrastructure's planning office with ``count`` officers, each paid ``salary``; returns the department's fund."""
    fund = setup_finance()["Infrastructure"].fund
    seat = Position["infrastructure.planning_officer"]
    seat.salary, seat.headcount = salary, count
    for i in range(1, count):  # carla holds the first seat
        world.person(f"worker-{i}")
        orgs.fill(seat, f"worker-{i}")
    ledger_ok()
    return fund


def fill(fund, amount):
    fund.balances = {**fund.balances, "REALM": amount}


def pay(**args):
    out = ok("payroll_run", "bob", **PAY, **args)
    return out["seats"], out["unpaid"]


def test_a_limit_pays_in_batches_those_not_yet_paid():
    fill(crew(5), 1_000_000)
    assert [pay(limit=2) for _ in range(4)] == [(2, 3), (2, 1), (1, 0), (0, 0)]
    assert sorted(t.to for t in rows(Transfer)) == ["carla", "worker-1", "worker-2", "worker-3", "worker-4"]
    assert funds()["ROADS"] == 1_000_000 - 5 * 4_010 and len(payouts()) == 5
    assert sum(e.op == "payroll_run" for e in rows(Event)) == 3  # the pass that paid nobody leaves no trace
    assert "already ran" in denied("payroll_run", "bob", **PAY)


def test_a_limit_pays_whom_the_fund_can_and_the_others_when_it_has_more():
    fund = crew(3)
    assert pay(limit=100) == (0, 3) and Transfer.count() == 0
    fill(fund, 2 * 4_010 + 4_009)  # one short of the third
    assert pay(limit=100) == (2, 1)
    fill(fund, 4_010)
    assert pay(limit=100) == (1, 0) and fund.balances["REALM"] == 0


def test_a_salary_the_fund_cannot_cover_does_not_hold_up_the_smaller_ones():
    fund = crew(2, salary=9_000)
    world.seat("infrastructure.clerk", "dana", fund.department)
    Position["infrastructure.clerk"].salary = 1_000
    fill(fund, 1_010)
    assert pay(limit=100) == (1, 2) and [t.to for t in rows(Transfer)] == ["dana"]


def test_a_payment_that_failed_is_made_again_and_one_in_doubt_is_not():
    fund = crew(2)
    fill(fund, 100_000)
    pay(limit=100)
    first, second = rows(Transfer)
    first.status, second.status = "failed", "unconfirmed"
    assert pay(limit=100) == (1, 0) and rows(Transfer)[-1].to == first.to


def test_who_holds_two_seats_is_paid_for_both():
    fund = crew(1)
    world.seat("infrastructure.clerk", "carla", fund.department)
    Position["infrastructure.clerk"].salary = 1_000
    fill(fund, 100_000)
    assert [pay(limit=1) for _ in range(3)] == [(1, 1), (1, 0), (0, 0)]


@pytest.mark.parametrize("limit", [0, -1, 501, "5", True, 1.5])
def test_a_limit_is_a_whole_number_in_range(limit):
    fill(crew(1), 100_000)
    assert "limit is a whole number" in denied("payroll_run", "bob", **PAY, limit=limit)


def test_without_a_limit_it_is_everyone_or_nobody_as_before():
    fund = crew(2)
    fill(fund, 4_010)
    assert "payroll needs" in denied("payroll_run", "bob", **PAY) and Transfer.count() == 0
    fill(fund, 8_020)
    out = ok("payroll_run", "bob", **PAY)
    assert (out["seats"], out["total"]) == (2, 8_000) and "unpaid" not in out
