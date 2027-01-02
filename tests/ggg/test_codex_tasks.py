"""A codex has the realm run its own functions on a schedule (codex_task_schedule), and pays salaries in batches
(payroll_run's ``limit``)."""

import fake_chain
import pytest
from api import codex, orgs, tasks, treasury
from api.proposals import root
from ggg import Codex, Department, Event, Invoice, Member, Position, Realm, Task, TaskExecution, TaskSchedule, Transfer, Treasury
from kit import denied, fire_schedules, later, ok, rows
from test_codex import build
from test_treasury import balance_reply, funds, ledger_ok, payouts, setup_finance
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


def an_hour_later():
    """What is due after an hour. fire_schedules drops a timer it meets early, so they are set again, as after an upgrade."""
    later(3600)
    tasks.rearm()
    fire_schedules()


def test_a_codex_function_runs_at_once_and_then_every_hour():
    build()
    assert install()["effects"] == [{"op": "codex_task_schedule", "ok": True, "task": NAME}]
    fire_schedules()
    assert len(titles()) == 1 and len(titles()[0]) == len("2026-11-09")
    for _ in range(3):
        later(3600)
        fire_schedules()
    assert len(titles()) == 4
    assert [e.origin for e in rows(Event) if e.op == "notification_send"] == ["codex"] * 4
    assert not [e for e in rows(Event) if e.op == "codex_task_run"]  # it asks for nothing itself


def test_scheduling_again_keeps_the_rhythm_and_leaves_one_task():
    build()
    install()
    fire_schedules()
    install("1.1.0", SOURCE.replace("3600", "7200"))
    assert Task.count() == TaskSchedule.count() == 1 and TaskSchedule[f"{NAME}@1"].repeat_every == 7200
    fire_schedules()  # the first version's timer and the second's, both early
    an_hour_later()
    assert len(titles()) == 1
    an_hour_later()
    assert len(titles()) == 2


def test_functions_that_schedule_themselves_and_each_other_run_once_an_hour():
    build()
    both = "    realm.schedule(tick, 3600)\n    realm.schedule(tock, 3600)\n"
    source = SOURCE.replace("def tick(args):\n", "def tick(args):\n" + both) + """

@hook
def tock(args):
    realm.schedule(tick, 3600)
    return {}
"""
    install(source=source, hooks=["init", "tick", "tock"])
    for runs in (1, 2):
        for _ in range(5):  # no time passes
            tasks.rearm()
            fire_schedules()
        assert len(titles()) == runs
        later(3600)


def test_a_revert_starts_again_what_the_restored_codex_had_scheduled():
    build()
    install()
    fire_schedules()
    install("2.0.0", SOURCE.replace("tick", "tock").replace("3600", "7200"), hooks=["init", "tock"])
    an_hour_later()
    assert TaskSchedule[f"{NAME}@1"].disabled and len(titles()) == 2  # 1.0.0's tick and 2.0.0's tock
    ok("codex_revert", "ctl", codex="clock@1.0.0")
    an_hour_later()
    assert len(titles()) == 3 and TaskSchedule[f"{NAME}@1"].repeat_every == 3600
    an_hour_later()
    assert len(titles()) == 4 and TaskSchedule["proposal codex function tock@1"].disabled


def test_the_task_ends_when_the_codex_no_longer_lists_the_function():
    build()
    install()
    fire_schedules()
    install("2.0.0", "from ggg_sdk import hook\n\n@hook\ndef init(args):\n    return {}\n", hooks=["init"])
    later(3600)
    fire_schedules()
    assert len(titles()) == 1 and TaskSchedule[f"{NAME}@1"].disabled


def test_a_function_that_fails_marks_the_codex_and_runs_again():
    build()
    source = SOURCE.replace("realm.schedule(tick, 3600)", "realm.schedule(broken, 3600)")
    install(source=source, hooks=["init", "tick", "broken"])
    fire_schedules()
    assert "ZeroDivisionError" in Realm["1"].codex_install_state["error"]
    later(3600)
    fire_schedules()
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
    fire_schedules()
    for _ in range(codex.RUNS_KEPT + 5):
        later(3600)
        fire_schedules()
    assert len(ok("task_logs", "ctl", task=NAME, count=-1)["runs"]) == 1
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


def received(user="carla"):
    return [t.amount for t in rows(Transfer) if t.to == user and t.status == "completed"]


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


def test_who_holds_two_seats_is_paid_each_salary_once():
    fund = crew(1)
    world.seat("infrastructure.clerk", "carla", fund.department)
    Position["infrastructure.clerk"].salary = 1_000
    fill(fund, 1_010)  # enough for the second seat only
    assert pay(limit=100) == (1, 1)
    fill(fund, 100_000)
    assert [pay(limit=100) for _ in range(2)] == [(1, 0), (0, 0)] and received() == [1_000, 4_000]


def test_a_salary_raised_later_leaves_a_paid_period_as_it_was():
    fill(crew(1), 100_000)
    pay(limit=1)
    Position["infrastructure.planning_officer"].salary = 5_000
    assert pay(limit=1) == (0, 0) and received() == [4_000]


@pytest.mark.parametrize("failed, later_salary, again", [(4_000, 4_000, 4_000), (1_000, 4_000, 1_000), (1_000, 5_000, 1_000)])
def test_what_an_earlier_release_paid_without_naming_the_seat_is_not_paid_again(failed, later_salary, again):
    fund = crew(1)
    for name, salary in (("clerk", 1_000), ("volunteer", 0)):
        world.seat(f"infrastructure.{name}", "carla", fund.department)
        Position[f"infrastructure.{name}"].salary = salary
    fill(fund, 100_000)
    ok("payroll_run", "bob", **PAY)
    for t in rows(Transfer):
        t.seat, t.salary = "", 0
        t.status = "failed" if t.amount == failed else "completed"
    Position["infrastructure.planning_officer"].salary = later_salary
    assert [pay(limit=5) for _ in range(2)] == [(1, 0), (0, 0)] and rows(Transfer)[-1].amount == again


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


# --- arrears and debts

def date(seconds):
    from core import civil

    return "%04d-%02d-%02d" % civil.civil_from_days(seconds // 86400)


def test_who_held_a_seat_in_the_span_is_paid_though_they_left_and_who_came_later_is_not():
    fund, day = crew(2), 86400
    fill(fund, 100_000)
    since, until = date(fake_chain.now() - day), date(fake_chain.now() + 5 * day)
    later(day)
    seat = Position["infrastructure.planning_officer"]
    orgs.release([a for a in seat.appointments if a.user == "worker-1"])
    later(10 * day)
    world.person("late")
    orgs.fill(seat, "late")
    assert pay(limit=100, since=since, until=until) == (2, 0)
    assert sorted(t.to for t in rows(Transfer)) == ["carla", "worker-1"]
    assert pay(limit=100, since=since, until=until) == (0, 0)
    done = [d for d in Treasury["1"].payrolls_done if d.startswith("payroll 2026-11 Infrastructure ")]
    assert len(done) == 1  # not counted through again: done for that span, which it names
    for wrong in ({"since": since}, {"since": until, "until": since}, {"since": "2026-13-01", "until": until}):
        assert denied("payroll_run", "bob", **PAY, limit=1, **wrong)


WITHHOLD = {"limit": 1, "withhold": 30_000_000, "kinds": ["tax"]}


def owing(amount, user="carla", reason="tax:2026"):
    invoice = ok("invoice_create", "bob", payer=user, amount=amount, items=[{"concept": "tax", "amount": amount}],
                 due_at=fake_chain.now() + 10, reason=reason)["invoice"]
    later(11)
    return invoice


def test_part_of_a_salary_pays_an_overdue_invoice():
    fund = crew(1)
    fill(fund, 100_000)
    owing(5_000)
    balance_reply(0)
    assert pay(**WITHHOLD) == (1, 0)
    assert [(t.to, t.amount, t.status) for t in rows(Transfer)] == [("carla", 2_800, "completed"),
                                                                 ("Invoice:INV-1", 1_200, "completed")]
    assert funds()["ROADS"] == 100_000 - 4_000 - 2 * 10
    assert pay(**WITHHOLD) == (0, 0)  # the seat is paid


def test_a_salary_pays_only_the_kinds_of_debt_the_codex_names():
    fund = crew(1)
    fill(fund, 100_000)
    owing(5_000, reason="penalty:P-1")
    balance_reply(0)
    for kinds in (None, [], "tax"):
        assert "withhold needs kinds" in denied("payroll_run", "bob", **PAY, **{**WITHHOLD, "kinds": kinds})
    assert pay(**WITHHOLD) == (1, 0) and received() == [4_000]


def test_a_batch_books_no_more_transfers_than_fit_in_a_message(monkeypatch):
    monkeypatch.setattr(treasury, "PAYROLL_MOST", 3)
    fill(crew(2), 100_000)
    owing(500)
    owing(500, user="worker-1")
    balance_reply(0)
    assert pay(**{**WITHHOLD, "limit": 2}) == (1, 1)  # a salary and its part, and no room for another two
    assert pay(**{**WITHHOLD, "limit": 2}) == (1, 0)


@pytest.mark.parametrize("answer, status", [("(variant { Err = variant { TemporarilyUnavailable } })", "failed"),
                                            (Exception("no answer"), "unconfirmed")])
def test_a_part_that_does_not_reach_its_invoice_is_paid_to_the_employee(answer, status):
    fund = crew(1)
    fill(fund, 100_000)
    owing(5_000)
    sent = []

    def transfer(arg):  # the ledger takes the salary, and gives ``answer`` to what comes after it while there is one
        sent.append(arg)
        if len(sent) > 1 and isinstance(answer, Exception):
            raise answer
        return "(variant { Ok = 1 : nat })" if len(sent) == 1 or answer is None else answer

    fake_chain.peer("realm-ledger", icrc1_transfer=transfer, icrc1_balance_of="(0 : nat)")
    assert pay(**WITHHOLD)[0] == 1 and rows(Transfer)[1].status == status
    if status == "unconfirmed":  # nobody knows whether it left: it is owed once its revert shows it is not there
        assert pay(**WITHHOLD) == (0, 0)
        later(treasury.IN_FLIGHT)
        ok("transfer_revert", "bob", transfer=rows(Transfer)[1].id, not_there=True)
    assert pay(**WITHHOLD)[0] == 1 and received() == [2_800]  # refused again: still owed
    answer, Position["infrastructure.planning_officer"].salary = None, 0  # what is owed stays owed
    if status == "unconfirmed":
        later(treasury.IN_FLIGHT)
        ok("transfer_revert", "bob", transfer=rows(Transfer)[-1].id, not_there=True)
    assert pay(**WITHHOLD) == (1, 0) and received() == [2_800, 1_200]
    assert pay(**WITHHOLD) == (0, 0) and funds()["ROADS"] == 100_000 - 4_000 - 2 * 10


def test_who_has_paid_is_withheld_nothing_though_nobody_checked():
    fund = crew(1)
    fill(fund, 100_000)
    owing(500)
    balance_reply(500)
    assert pay(**WITHHOLD) == (1, 0)
    assert [(t.to, t.amount) for t in rows(Transfer)] == [("carla", 4_000)] and Invoice["INV-1"].status == "paid"


def test_a_salary_the_ledger_refuses_withholds_nothing():
    fund = crew(1)
    fill(fund, 100_000)
    owing(500)
    balance_reply(0)
    fake_chain.state["replies"][("realm-ledger", "icrc1_transfer")] = "(variant { Err = variant { TemporarilyUnavailable } })"
    assert pay(**WITHHOLD) == (1, 1)  # still unpaid
    assert [t.status for t in rows(Transfer)] == ["failed", "cancelled"] and funds()["ROADS"] == 100_000


def test_an_overdue_invoice_takes_one_surcharge_and_is_found_by_the_filters():
    crew(1)
    first_one = owing(1_000)
    balance_reply(0)
    due = lambda **kw: [i["id"] for i in ok("invoice_due_list", "bob", due_before=fake_chain.now(), **kw)["invoices"]]  # noqa: E731
    assert due(status="pending") == [first_one] and "only an overdue" in denied("invoice_surcharge", "bob",
                                                                          invoice=first_one, amount=50, due_at=0)
    ok("invoice_refresh", "bob", invoice=first_one)
    assert due(status="overdue", surcharged=False) == [first_one] == due(status="overdue", payer_status="active")
    extra = ok("invoice_surcharge", "bob", invoice=first_one, amount=50, due_at=fake_chain.now() + 10)["surcharge"]
    assert (Invoice[extra].amount, Invoice[extra].payer) == (50, "User:carla")
    assert "already" in denied("invoice_surcharge", "bob", invoice=first_one, amount=50, due_at=0)
    assert due(status="overdue", surcharged=False) == [] == due(status="overdue", kinds=["membership"])
    Member["carla"].status = "suspended"
    assert due(status="overdue", payer_status="active") == []


# --- stages, settings and hooks of the realm's own events

HOOKS = SOURCE + '''

@hook
def on_seats_change(args):
    realm.effect("notification_send", recipient="User:alice", title="%s %s %s" % (
        args["department"], args["before"], args["seats"]))


@hook
def check_appointment(args):
    if args["reason"] == "debt":
        return {"refuse": "pay first"}
    if args["reason"] == "bug":
        return 1 // 0


@hook
def on_stage_change(args):
    realm.effect("notification_send", recipient="User:alice", title="stage " + args["stage"])


@hook
def on_invoice_paid(args):
    realm.effect("notification_send", recipient="User:alice", title="paid " + args["invoice"] + " " + args["reason"])
'''
SETTING = {"path": "taxes.rate", "type": "integer", "min": 0, "max": 20, "decided_by": "Finance"}


def test_a_realm_goes_through_its_stages_one_by_one_and_never_back():
    build()
    install(source=HOOKS, hooks=["init", "tick", "on_stage_change"])
    Realm["1"].status = "alpha"
    root().policy = {"m": 2, "n": 3}
    vote = ok("realm_stage_set", "ctl", stage="beta")
    assert vote["requires_vote"]  # with no department named the whole realm decides
    assert "beta comes next" in denied("realm_stage_set", "ctl", stage="production")
    assert "does not handle" in denied("realm_stage_set", "ctl", stage="beta", department="Finance")
    assert "realm.set_stage" in denied("realm_stage_set", "alice", stage="beta")
    from test_codex import vote_through

    vote_through(vote["proposal"])
    assert Realm["1"].status == "beta" and "beta" in Realm["1"].manifest_data["stages"]
    assert "stage beta" in titles()
    assert "production comes next" in denied("realm_stage_set", "ctl", stage="alpha")


def test_a_codex_hears_of_seats_and_may_refuse_an_appointment():
    build()
    install(source=HOOKS, hooks=["init", "tick", "on_seats_change", "check_appointment", "on_invoice_paid"])
    Department["Infrastructure"].policy = {"m": 1, "n": 1}
    ok("position_create", "ctl", department="Infrastructure", position="infrastructure.clerk", headcount=2)
    ok("position_edit", "ctl", position="infrastructure.clerk", title="Clerk")  # the same seats
    ok("position_edit", "ctl", position="infrastructure.clerk", headcount=5)
    heard = [t.split() for t in titles() if t.startswith("Infrastructure")]
    assert sorted(int(b) - int(a) for _, a, b in heard) == [2, 3]
    ok("user_set_status", "ctl", user="alice", status="suspended", reason="debt")
    assert ok("member_standing", "ctl", user="alice")["reason"] == "debt"
    assert ok("member_standing", "ctl", user="nobody") == {"ok": True, "status": "", "reason": ""}
    assert "at most 200" in denied("user_set_status", "ctl", user="alice", status="active", reason="x" * 201)
    ok("user_set_status", "ctl", user="alice", status="active")
    assert ok("member_standing", "ctl", user="alice")["reason"] == ""  # a new status says its own reason
    Member["alice"].status_reason = "debt"
    assert "pay first" in denied("appoint", "ctl", user="alice", position="infrastructure.clerk")
    ok("appoint", "ctl", user="dana" if Member["dana"] else "bob", position="infrastructure.clerk")


def test_only_the_department_the_codex_names_changes_a_setting_within_its_bounds():
    build()
    install(parameters=[SETTING, {**SETTING, "path": "other", "decided_by": ""}], taxes={"rate": 5})
    Department["Finance"].policy, root().policy = {"m": 1, "n": 1}, {"m": 2, "n": 3}  # the realm itself would vote
    for value in (21, -1, True, "5", 2.5):
        assert denied("codex_setting_set", "ctl", path="taxes.rate", value=value)
    assert "not a setting" in denied("codex_setting_set", "ctl", path="other", value=1)
    assert "codex.configure" in denied("codex_setting_set", "alice", path="taxes.rate", value=1)
    ok("codex_setting_set", "ctl", path="taxes.rate", value=7)
    assert ok("codex_status", "ctl")["config"]["taxes"] == {"rate": 7}


def test_a_function_that_never_ended_runs_again_after_six_hours():
    build()
    install()
    fire_schedules()
    Task[NAME].status = "running"  # as a run that trapped leaves it
    for _ in range(6):
        later(3600)
        fire_schedules()
    assert len(titles()) == 1 and Task[NAME].status == "running"  # it may still be waiting for a ledger
    later(3600)
    fire_schedules()
    assert len(titles()) == 2 and Task[NAME].status == "completed"


def test_a_codex_remembers_across_its_versions_and_nobody_else_writes_it():
    build()
    remembers = SOURCE.replace("    realm.schedule(tick, 3600)\n    return {}", """
    seen = [realm.memory, realm.voting]
    realm.remember({"n": realm.memory.get("n", 0) + 1})
    realm.effect("governance_update", voting_quorum=20_000_000)
    return seen""")
    can = ["codex_remember", "governance_update"]
    memory, voting = install(source=remembers, hooks=["init"], capabilities=can)["result"]
    assert memory == {} and "voting_quorum" not in voting and voting["voting_window"] > 0
    memory, voting = install("2.0.0", source=remembers, hooks=["init"], capabilities=can)["result"]
    assert memory == {"n": 1} and voting["voting_quorum"] == 20_000_000
    assert Codex["clock@1.0.0"].voting_rule["quorum"] == 20_000_000  # what decides a vote to go back to it
    assert install("1.0.0", id="other", source=remembers, hooks=["init"], capabilities=can)["result"][0] == {}
    assert "only the active codex" in denied("codex_remember", "ctl", memory={})
    big = remembers.replace('{"n": realm.memory.get("n", 0) + 1}', '{"n": "x" * 17000}')
    (effect, _) = install("3.0.0", source=big, hooks=["init"], capabilities=can)["effects"]
    assert "at most 16000" in effect["error"]


def test_the_memories_of_many_codices_leave_room_in_the_realm():
    build()
    source = SOURCE.replace("realm.schedule(tick, 3600)", 'realm.remember({"n": "x" * 15000})')
    for i in range(6):
        out = install(id=f"codex{i}", source=source, hooks=["init"], capabilities=["codex_remember"])
        assert out["effects"] == [{"op": "codex_remember", "ok": True}]


def test_a_profile_says_what_it_gives():
    build()
    assert ok("profile_get", "ctl", profile="admin")["allowed_to"] == ["all"]
