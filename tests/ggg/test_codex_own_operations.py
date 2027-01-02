"""The realm's own operations, beyond GGG's, that a codex makes or reads: the closed list of core.legislation
(CODEX_OWN, CODEX_OWN_READS). Each only when the codex's manifest names it in ``capabilities``; every other
operation of the realm's own stays refused to a codex, whatever the manifest names."""

import fake_chain
import pytest
from api import codex
from core import legislation
from ggg import CodexMemory, Extension, Invoice, Realm, Task
from kit import call, fire_timers, ok
from test_codex import build
from test_codex_tasks import owing, titles
from test_treasury import balance_reply, ledger_ok, setup_finance

INIT = '''
from ggg_sdk import hook, realm


@hook
def init(args):
    realm.effect({op!r}, **{args!r})
    return {{}}


@hook
def tick(args):
    return {{}}
'''


def install(source, capabilities, hooks=("init", "tick")):
    return ok("codex_install", "ctl", manifest={"id": "own", "version": "1.0.0", "codex_api_version": 2,
                                                "hooks": list(hooks), "capabilities": list(capabilities)},
              source=source)["init"]


def overdue_invoice():
    setup_finance()
    ledger_ok()
    invoice = owing(500)
    balance_reply(0)  # nothing was paid on it
    ok("invoice_refresh", "bob", invoice=invoice)
    assert Invoice[invoice].status == "overdue"
    return invoice


# Each effect of CODEX_OWN, its arguments and what makes it possible, and what it did
EFFECTS = {
    "codex_task_schedule": (lambda: {"hook": "tick", "every": 3600}, None,
                            lambda: Task["name", codex.task_name("tick")] is not None),
    "codex_remember": (lambda: {"memory": {"kept": 1}}, None, lambda: CodexMemory["id", "own"].memory == {"kept": 1}),
    "invoice_surcharge": (lambda: {"invoice": overdue_invoice(), "amount": 50, "due_at": fake_chain.now() + 10}, None,
                          lambda: any(i.reason.startswith("surcharge:") for i in Invoice.instances())),
    "realm_stage_set": (lambda: {"stage": "beta"}, lambda: setattr(Realm["1"], "status", "alpha"),
                        lambda: Realm["1"].status == "beta"),
    "extension_set_access": (lambda: {"extension": "vault", "profiles": ["member", "admin"]}, lambda: vault(),
                             lambda: Extension["vault"].access == {"profiles": ["member", "admin"], "departments": []}),
}


def vault():
    Extension(id="vault", version="1.0.0", status="installed", access={"profiles": ["admin"], "departments": []})


def test_the_list_is_closed():
    assert legislation.CODEX_OWN == {"codex_task_schedule", "codex_remember", "invoice_surcharge", "realm_stage_set",
                                     "extension_set_access"}
    assert set(legislation.CODEX_SHAPED_READS) == {"department_get", "extension_list"}
    assert set(legislation.CODEX_OWN_READS) == {"codex_facts", "invoice_due_list", "member_standing", "profile_get"}


@pytest.mark.parametrize("name", sorted(EFFECTS))
def test_a_codex_makes_an_operation_of_the_realms_own_on_the_list_when_its_manifest_names_it(name):
    build()
    args, before, done = EFFECTS[name]
    if before:
        before()
    effects = install(INIT.format(op=name, args=args()), [name])["effects"]
    assert [(e["op"], e["ok"]) for e in effects] == [(name, True)], effects
    assert done()


@pytest.mark.parametrize("name", sorted(EFFECTS))
def test_a_codex_whose_manifest_does_not_name_it_is_refused(name):
    build()
    args, before, done = EFFECTS[name]
    if before:
        before()
    source = INIT.format(op=name, args=args())
    stage, invoices, memories = Realm["1"].status, Invoice.count(), CodexMemory.count()
    effects = install(source, ["notification_send"])["effects"]
    assert [(e["op"], e["ok"]) for e in effects] == [(name, False)], effects
    assert (Realm["1"].status, CodexMemory.count()) == (stage, memories)
    assert Invoice.count() == invoices


@pytest.mark.parametrize("name, args", [("codex_setting_set", {"path": "fees.registration", "value": 1}),
                                        ("codex_task_run", {"hook": "tick"})])
def test_an_operation_of_the_realms_own_off_the_list_stays_refused_though_the_manifest_names_it(name, args):
    build()
    effects = install(INIT.format(op=name, args=args), [name])["effects"]
    assert effects == [{"op": name, "ok": False, "error": f"{name} is not an operation of GGG's: no codex makes it"}]


def test_all_in_a_manifest_names_no_operation():
    build()
    Realm["1"].status = "alpha"
    effects = install(INIT.format(op="realm_stage_set", args={"stage": "beta"}), ["all", "*"])["effects"]
    assert [(e["op"], e["ok"]) for e in effects] == [("realm_stage_set", False)]
    assert Realm["1"].status == "alpha"


READS = '''
from ggg_sdk import hook, realm


@hook
def init(args):
    return {"due": realm.call("invoice_due_list", status="overdue", due_before=realm.now + 1),
            "standing": realm.call("member_standing", user="carla"),
            "profile": realm.call("profile_get", profile="member")}
'''


def test_a_codex_reads_the_reads_on_the_list_with_the_fields_they_show():
    build()
    invoice = overdue_invoice()
    ok("user_set_status", "ctl", user="carla", status="suspended", reason="debt")
    out = install(READS, ["invoice_due_list", "member_standing", "profile_get"], hooks=["init"])
    assert out["ok"], out
    due, standing, profile = out["result"]["due"], out["result"]["standing"], out["result"]["profile"]
    assert [sorted(row) for row in due["invoices"]] == [["amount", "due_at", "id", "payer", "reason", "status", "symbol"]]
    assert due["invoices"][0]["id"] == invoice and "next" in due
    assert standing == {"ok": True, "status": "suspended", "reason": "debt"}
    assert sorted(profile) == ["allowed_to", "description", "ok", "profile"] and profile["profile"] == "member"


def test_a_codex_sees_which_extensions_there_are_and_who_gets_them_and_no_more():
    build()
    vault()
    source = READS[:READS.index("    return {")] + '    return realm.call("extension_list")\n'
    out = install(source, ["extension_list"], hooks=["init"])
    assert out["ok"] and [e for e in out["result"]["extensions"] if e["id"] == "vault"] == [
        {"id": "vault", "access": {"profiles": ["admin"], "departments": []}}], out


def test_a_read_of_the_realms_own_off_the_list_is_refused():
    build()
    source = READS.replace('realm.call("invoice_due_list", status="overdue", due_before=realm.now + 1)',
                           'realm.call("scale_status")')
    out = install(source, ["scale_status", "member_standing", "profile_get"], hooks=["init"])
    assert not out["ok"] and "a codex does not read scale_status" in out["error"]


STAGES = '''
from ggg_sdk import hook, realm


@hook
def init(args):
    realm.effect("realm_stage_set", stage="beta")
    return {}


@hook
def on_stage_change(args):
    realm.effect("notification_send", recipient="User:alice", title="stage " + args["stage"])
    if args["stage"] == "beta":
        realm.effect("realm_stage_set", stage="production")
    return {}
'''


def test_a_stage_the_codex_sets_fires_its_hook_in_a_message_of_its_own():
    build()
    Realm["1"].status = "alpha"
    effects = install(STAGES, ["realm_stage_set", "notification_send"], hooks=["init", "on_stage_change"])["effects"]
    assert [(e["op"], e["ok"]) for e in effects] == [("realm_stage_set", True)]
    assert Realm["1"].status == "beta" and titles() == []  # no hook ran inside the one that set it
    fire_timers()  # the hook of beta, which sets production
    assert Realm["1"].status == "production" and titles() == ["stage beta"]
    fire_timers()  # the hook of production, in a message of its own again
    assert titles() == ["stage beta", "stage production"]
    fire_timers()
    assert titles() == ["stage beta", "stage production"]  # production has no next stage: it ends there


# --- what the realm's own operations take

def kind(reply):
    assert not reply["ok"], reply
    return reply["kind"]


@pytest.mark.parametrize("args", [{"due_before": "soon"}, {"due_before": 10**30}, {"due_before": 1, "kinds": "tax"},
                                  {"due_before": 1, "kinds": [f"k{i}" for i in range(33)]},
                                  {"due_before": 1, "kinds": [1]}])
def test_a_due_list_takes_a_time_and_a_short_list_of_kinds(args):
    build()
    assert kind(call("invoice_due_list", "ctl", status="overdue", **args)) == "invalid_argument"


@pytest.mark.parametrize("args", [{"amount": "x"}, {"amount": 2**128}, {"amount": 50, "due_at": "2026-13-01"}])
def test_a_surcharge_takes_a_whole_amount_and_a_real_date(args):
    build()
    invoice = overdue_invoice()
    before = Invoice.count()
    assert kind(call("invoice_surcharge", "bob", invoice=invoice, **{"due_at": 0, **args})) == "invalid_argument"
    assert Invoice.count() == before


def test_a_surcharge_due_on_a_day_is_due_at_its_end():
    build()
    invoice = overdue_invoice()
    extra = ok("invoice_surcharge", "bob", invoice=invoice, amount=50, due_at="2030-01-31")["surcharge"]
    assert Invoice[extra].due_at > 1_896_000_000  # the day, in seconds, not a text


@pytest.mark.parametrize("args", [{"limit": 2**40}, {"limit": 5, "withhold": 2 * 10**8, "kinds": ["tax"]},
                                  {"limit": 5, "withhold": 10, "kinds": "tax"},
                                  {"limit": 5, "withhold": 10, "kinds": [f"k{i}" for i in range(33)]}])
def test_a_payroll_in_batches_takes_bounded_numbers_and_a_list_of_kinds(args):
    build()
    assert kind(call("payroll_run", "ctl", department="Infrastructure", period="2026-11", **args)) == "invalid_argument"


def test_a_codex_schedules_a_function_no_further_off_than_a_time_can_be():
    build()
    effects = install(INIT.format(op="codex_task_schedule", args={"hook": "tick", "every": 10**30}),
                      ["codex_task_schedule"])["effects"]
    assert [(e["op"], e["ok"]) for e in effects] == [("codex_task_schedule", False)]
    assert Task["name", codex.task_name("tick")] is None


def test_a_payroll_batch_is_bounded_by_the_operation_alone():
    from core import ranges

    assert "payroll_run" not in ranges.OWN  # batch_terms takes limit and withhold within its own bounds
    build()
    assert "limit is a whole number from 1 to 500" in call("payroll_run", "ctl", department="Infrastructure",
                                                            period="2026-11", limit=2**40)["error"]


def test_a_stage_hook_an_upgrade_cleared_the_timer_of_runs_after_it_once():
    from api import setup

    build()
    Realm["1"].status = "alpha"
    install(STAGES, ["realm_stage_set", "notification_send"], hooks=["init", "on_stage_change"])
    assert Realm["1"].status == "beta" and titles() == []
    fake_chain.state["timers"] = []  # an upgrade loses the timers
    setup.start()
    setup.start()  # twice, as two upgrades before it ran: the hook still runs once
    for _ in range(3):
        fire_timers()
    assert titles() == ["stage beta", "stage production"] and Realm["1"].status == "production"  # each once, in order
    assert setup.stages_due() == []


TWO_STAGES = '''
from ggg_sdk import hook, realm


@hook
def init(args):
    realm.effect("realm_stage_set", stage="beta")
    realm.effect("realm_stage_set", stage="production")
    return {}


@hook
def on_stage_change(args):
    realm.effect("notification_send", recipient="User:alice", title="stage " + args["stage"])
    return {}
'''


@pytest.mark.parametrize("upgrade", [False, True], ids=["no upgrade", "an upgrade before they run"])
def test_two_stages_a_codex_sets_in_one_reply_each_fire_their_hook_once_in_order(upgrade):
    from api import setup

    build()
    Realm["1"].status = "alpha"
    effects = install(TWO_STAGES, ["realm_stage_set", "notification_send"], hooks=["init", "on_stage_change"])["effects"]
    assert [(e["op"], e["ok"]) for e in effects] == [("realm_stage_set", True)] * 2
    assert Realm["1"].status == "production" and setup.stages_due() == ["beta", "production"] and titles() == []
    if upgrade:
        fake_chain.state["timers"] = []
        setup.start()
        setup.start()
    for _ in range(3):
        fire_timers()
    assert titles() == ["stage beta", "stage production"] and setup.stages_due() == []


DEPARTMENT_READ = '''
from ggg_sdk import hook, realm


@hook
def init(args):
    return {"got": realm.call("department_get", department="Infrastructure")}
'''


def test_a_codex_reads_a_department_and_its_seats_and_never_who_holds_them():
    import json
    from ggg import Position

    build()
    holders = {a.user for p in Position.instances() if p.department and p.department.id == "Infrastructure"
               for a in p.appointments}
    assert holders  # the world seats people in Infrastructure
    out = install(DEPARTMENT_READ, ["department_get"], hooks=["init"])
    assert out["ok"], out
    got = out["result"]["got"]
    assert set(got) == {"ok", "department", "positions"}
    assert set(got["department"]) == set(legislation.VIEWS["Department"])  # no kind, no policy_decided
    assert got["positions"] and {frozenset(p) for p in got["positions"]} == {
        frozenset((*legislation.VIEWS["Position"], "filled"))}
    assert any(p["filled"] for p in got["positions"])  # how many sit there, and not who
    assert not any(h in json.dumps(got["positions"]) for h in holders)


def test_a_codex_whose_manifest_does_not_name_department_get_does_not_read_it():
    build()
    out = install(DEPARTMENT_READ, ["profile_get"], hooks=["init"])
    assert not out["ok"]
