"""A row is named by its key alone: an organization, a member or a department whose name is made of digits is that one,
never the row of that number.

ic-python-db's ``Type[key]`` reads ``key`` as a row number first and as the type's alias field second. The backend
reads ``Type["id", key]`` (``core.db.named`` for a type it is given, and ``find``), which reads the alias alone.
"""
import ast
from pathlib import Path

import world
from core.db import find, named
from ggg import Department, Member, Organization, Task, User
from ic_python_db import Entity
from kit import call, ok

SRC = Path(__file__).resolve().parents[2] / "src" / "realm_backend"
# Rows read by their number on purpose: the audit log's events, a page at a time.
ROW_READS = {("api/notifications.py", "Event"), ("core/op.py", "Event")}
# The quarters' own work changes its lookups the same way.
LATER = {"api/quarters.py"}


def test_a_name_made_of_digits_is_that_name_not_the_row_of_that_number():
    world.build()
    first = Organization.load_some(1, 1)[0]
    digits = str(first._id)
    Organization(id=digits, description="An organization named with digits", admins=["alice"])
    assert first.id != digits
    assert find(Organization, digits).id == digits and named(Organization, int(digits)).id == digits
    assert ok("organization_get", "alice", organization=digits)["organization"]["id"] == digits
    assert named(Organization, first.id) is first


def test_a_member_named_by_the_number_of_their_row_is_not_found():
    world.build()
    world.seat("registry.status", "dana", Department["Civil Registry"], "user.update_status")
    row = str(Member["id", "dana"]._id)
    assert "party" in call("user_set_status", "dana", user="dana", status="suspended")["error"]
    assert call("user_set_status", "dana", user=row, status="suspended")["kind"] == "not_found"
    assert call("role_assign", "ctl", user=str(User["id", "alice"]._id), profile="member")["kind"] == "not_found"
    assert Member["id", "dana"].status == "active"


def test_a_task_named_with_digits_is_its_own_not_the_task_of_that_row():
    world.build()
    check = [{"op": "notification_send", "args": {"recipient": "Department:Finance", "title": "Check invoices"}}]
    ok("task_create", "ctl", name="payroll", steps=check)
    digits = str(Task["name", "payroll"]._id)
    ok("task_create", "ctl", name=digits, steps=check)  # not "exists": no task has that name
    ok("task_cancel", "ctl", task=digits)
    assert (Task["name", digits].status, Task["name", "payroll"].status) == ("cancelled", "pending")


def aliased():
    def below(cls):
        for sub in cls.__subclasses__():
            yield sub
            yield from below(sub)
    return {cls.__name__ for cls in below(Entity) if getattr(cls, "__alias__", None)}


def test_the_backend_reads_an_aliased_row_by_its_alias_field_alone():
    """A single-key ``Type[key]`` on a type with an alias, unless ``key`` is a constant (a singleton's "1", the profile
    "member"), and ``cls[key]`` on a type the code is given, outside ``core.db.named``."""
    types, found = aliased(), []
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        if rel.startswith("ggg/") or rel in LATER:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if not (isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name)) or isinstance(node.slice, ast.Tuple):
                continue
            kind, key = node.value.id, node.slice
            constant = isinstance(key, ast.Constant) or (isinstance(key, ast.Name) and key.id.isupper())
            if (kind in types and not constant and (rel, kind) not in ROW_READS) or (kind == "cls" and rel != "core/db.py"):
                found.append(f"{rel}:{node.lineno} {ast.unparse(node)}")
    assert found == []
