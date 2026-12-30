"""What a codex keeps (codex_remember) may hold personal data: the codex's own hooks read it (``realm.memory``), and the
export that holds the whole realm (realm_export, db.export). No other read shows it: no GGG record, no view a chapter or
a codex reads through the realm's operations, no audit event, no run of a codex's function."""
import json

import ggg_api
import ggg_did
import pytest
from core import legislation
from core.db import Fail
from core.op import ops
from ggg import CodexMemory, Department, Event, TaskExecution
from kit import denied, fire_schedules, ok
from test_codex import build
import world

KEPT = "kept-for-the-codex-only"
SOURCE = '''
from ggg_sdk import hook, realm


@hook
def init(args):
    realm.remember({"note": "".join(reversed("%s"))})  # not in its source, which the install's audit event holds
    realm.schedule(tick, 3600)
    return {}


@hook
def tick(args):
    realm.remember({"note": realm.memory["note"], "runs": realm.memory.get("runs", 0) + 1})
    return {}
''' % KEPT[::-1]


def install():
    manifest = {"id": "keeper", "version": "1.0.0", "codex_api_version": 2, "hooks": ["init", "tick"],
                "capabilities": ["codex_remember", "codex_task_schedule"]}
    return ok("codex_install", "ctl", manifest=manifest, source=SOURCE)["init"]


def exported(user, entity):
    rows, start = [], 1
    while start:
        page = ok("realm_export", user, entity=entity, **{"from": start, "count": 500})
        rows, start = rows + page["rows"], page["next"]
    return rows


def test_the_codex_reads_what_it_kept_and_the_whole_export_shows_it_to_who_exports():
    build()
    assert install()["effects"][0] == {"op": "codex_remember", "ok": True}
    fire_schedules()
    assert CodexMemory["id", "keeper"].memory == {"note": KEPT, "runs": 1}  # its function read it, and kept it on
    world.seat("civil-registry.exporter", "carla", Department["Civil Registry"], "db.export")
    assert [r["memory"] for r in exported("carla", "CodexMemory")] == [{"note": KEPT, "runs": 1}]
    assert "db.export" in denied("realm_export", "alice", entity="CodexMemory")


def test_no_audit_event_and_no_run_of_its_function_holds_what_a_codex_kept():
    build()
    install()
    fire_schedules()
    assert CodexMemory["id", "keeper"].memory["runs"] == 1
    assert KEPT not in json.dumps(exported("ctl", "Event")) and Event.count()
    assert KEPT not in json.dumps(exported("ctl", "TaskExecution")) and TaskExecution.count()


def test_no_ggg_record_and_no_view_of_a_chapter_or_a_codex_reads_it():
    assert "CodexMemory" not in legislation.VIEWS
    assert not [t for t in ggg_did.SCHEMA if ggg_api.entity(t) is CodexMemory]
    with pytest.raises(Fail, match="a chapter does not read CodexMemory"):
        legislation._read({"entity": "CodexMemory", "method": "page"})
    assert not [name for name, spec in ops().items() if spec.get("read") and legislation.codex_read(name) == "CodexMemory"]
    assert not [name for name, (entity, _) in legislation.CODEX_OWN_READS.items() if entity == "CodexMemory"]
