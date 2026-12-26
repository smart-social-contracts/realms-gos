"""The calls of access_table.md for what a codex needs to follow up salaries, debts, seats and stages
(realms-gos#925): ``{row: (setup, args, department)}``, as in access_calls_identity.

The scheduled functions and the memory of a codex are the codex's own (codex_task_schedule, codex_remember) or the
realm's scheduler's (codex_task_run): no caller of the table makes them. A setting is the active codex's, which names
the department that decides it; a surcharge is billed on an overdue invoice."""

from ggg import Invoice, Realm
from kit import ok

made = {}  # the ids the setups create, for the arguments that name them
SETTINGS = {"id": "settings", "version": "1.0.0", "codex_api_version": 2, "hooks": [], "capabilities": [],
            "fees": {"surcharge": 5},
            "parameters": [{"path": "fees.surcharge", "decided_by": "Infrastructure", "type": "integer", "min": 0,
                            "max": 10}]}
SOURCE = "from ggg_sdk import hook, realm\n"


def settings_codex():
    """A codex whose surcharge Infrastructure decides, from 0 to 10, installed with no marketplace approval asked."""
    Realm["1"].require_marketplace_approval = False
    ok("codex_install", "ctl", manifest=SETTINGS, source=SOURCE)


def overdue():
    """An invoice of alice's past its due time."""
    items = [{"concept": "tax", "amount": 1_000}]
    made["overdue"] = ok("invoice_create", "ctl", payer="alice", amount=1_000, items=items, reason="tax:2026")["invoice"]
    Invoice[made["overdue"]].status = "overdue"


CALLS = {
    "codex_task_schedule": (None, {"hook": "tick", "every": 3600}, None),
    "codex_task_run": (None, {"hook": "tick"}, None),
    "codex_remember": (None, {"memory": {"kept": 1}}, None),
    "codex_setting_set": (settings_codex, {"path": "fees.surcharge", "value": 3}, "Infrastructure"),
    "realm_stage_set": (None, {"stage": "beta", "department": "Infrastructure"}, "Infrastructure"),
    "profile_get": (None, {"profile": "member"}, None),
    "member_standing": (None, {"user": "alice"}, None),
    "invoice_due_list": (overdue, {"status": "overdue", "due_before": 2_000_000_000}, None),
    "invoice_surcharge": (overdue, lambda: {"invoice": made["overdue"], "amount": 50, "due_at": 2_000_000_000}, None),
    "codex_update_rules": (None, {}, None),
    "codex_facts": (None, {}, None),
}
