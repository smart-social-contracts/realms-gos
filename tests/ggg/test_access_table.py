"""tests/ggg/access_table.md: every operation, called by every kind of caller, answers as the table says.

The table says what the docs and GGG promise. Each cell runs on the same scene, restored before the cell: the call of
the operation's row (``access_calls_*.py``), with arguments that work for an allowed caller, made by the column's
caller. "refused" means the reply is a refusal for lack of permission (``forbidden``) and nothing stored changed;
"vote" means the call was filed as a proposal (``requires_vote``); "invalid" any other error. A cell "<answer>
(open)" is what the realm answers in this release where the rule for that caller is not settled yet; a cell "<answer>
(not yet)" is what the rule says where the realm still allows the call in this release: the cell passes as an
expected failure while the realm allows it, and fails on any other answer, the table's included, for the mark to go.

Run with: pytest tests/ggg/test_access_table.py (-n 2 with pytest-xdist)
"""

import copy
import importlib
import inspect
import json
import re
from pathlib import Path

import pytest

import fake_chain
import world
from core import legislation
from core.op import ops
from ggg import Department, Member, Realm, User, UserProfile
from ic_python_db import Database
from kit import call, ok

HERE = Path(__file__).resolve().parent
TABLE = HERE / "access_table.md"
CALL_MODULES = sorted(p.stem for p in HERE.glob("access_calls_*.py"))

COLUMNS = ("anonymous", "stranger", "member", "banned member", "officer", "other officer", "root officer",
           "founder in setup", "delegate, other group", "controller")
VALUES = ("allowed", "vote", "refused", "unavailable", "invalid")
MARKED = re.compile(r"^(allowed|vote|refused|unavailable|invalid) \((open|not yet)\)$")
# Who calls, by column. The officers hold the row's permission through a seat: the officer in the department the call
# belongs to, the other officer in another one, the root officer in the root department. The delegate acts for the
# officer under a grant of a group the operation is not in.
CALLER = {"anonymous": fake_chain.ANONYMOUS, "stranger": "stranger", "member": "alice", "banned member": "banned",
          "officer": "officer", "other officer": "other-officer", "root officer": "root-officer",
          "founder in setup": "frank", "delegate, other group": "claude-conn", "controller": "ctl"}
# Whom each column's call is for: the delegate's is the officer it acts for. A row's ``args`` that takes one argument is
# given this principal, for a call on the caller's own record.
FOR = {**CALLER, "delegate, other group": "officer"}
DELEGATE_GROUPS = ("profile", "see")  # a grant names one of them: the first the operation is not in
# Permissions the realm puts on no profile: the IT admin team's seats give codex.revert_fast (core.it_team), the Email
# senders list gives email.deliver (core.email_senders). An officer's seat cannot carry them.
UNSEATED = {"codex.revert_fast", "email.deliver"}
# The root deciding by a vote of all members, as the setup wizard offers it and our codices declare: a row "<op> [root
# votes]" runs its operation's call with the root at this policy.
ROOT_VOTES = " [root votes]"
ALL_MEMBERS = {"m": 1, "n": 1, "quorum": 0, "veto": [], "threshold_of": "cast"}


# -- the table --------------------------------------------------------------------------------------------------------

def table():
    """``{row: {column: cell}}`` and ``{row: notes}`` from the Markdown table."""
    lines = [line.strip() for line in TABLE.read_text().splitlines() if line.strip().startswith("| ")]
    header = [c.strip() for c in lines[0].strip("|").split("|")]
    assert tuple(header[1:-1]) == COLUMNS, header
    rows, notes = {}, {}
    for line in lines[1:]:
        cells = [c.strip() for c in line.strip("|").split("|")]
        if set(cells[0]) <= set("-"):
            continue
        rows[cells[0]] = dict(zip(COLUMNS, cells[1:-1]))
        notes[cells[0]] = cells[-1]
    return rows, notes


ROWS, NOTES = table()


def operation_of(row):
    return row.split(" [", 1)[0]


def permissions_of(row):
    """The permissions the first part of the row's notes names (none for a public operation): what the officers hold."""
    return re.findall(r"`([a-z_.]+)`", NOTES[row].split(";", 1)[0])


def expected(cell):
    """The answer the cell says, without its mark."""
    if cell in VALUES:
        return cell
    found = MARKED.match(cell)
    assert found, f"unknown cell {cell!r}"
    return found.group(1)


def not_yet(cell):
    return cell.endswith(" (not yet)")


# -- the calls --------------------------------------------------------------------------------------------------------

def calls():
    """``{row: (setup, args, department)}`` of every access_calls_* module, and their scene functions in order."""
    found, scenes = {}, []
    for name in CALL_MODULES:
        module = importlib.import_module(name)
        for row, entry in module.CALLS.items():
            assert row not in found, f"{row} has a call in two modules"
            found[row] = entry
        if hasattr(module, "scene"):
            scenes.append(module.scene)
    return found, scenes


CALLS, SCENES = calls()


def entry(row):
    """The call of ``row``: its own, or for a variant ("<op> [root votes]") its operation's."""
    return CALLS[row] if row in CALLS else CALLS[operation_of(row)]


def seat(principal, department, permissions):
    """``principal`` a member who holds ``permissions`` through a seat in ``department``."""
    world.person(principal)
    world.seat(f"access.{principal}", principal, Department[department],
               *[p for p in permissions if p not in UNSEATED])


# -- the scene, built once and restored before every cell --------------------------------------------------------------

_saved = {}


def build_scene():
    """The running example of world.build, launched, with the root's policy decided (1 of 1, the policy a founder may
    choose) and what each module's scene adds."""
    from api import orgs

    world.build()
    ok("setup_step", "ctl", step="install", network="ic", founder="frank")
    ok("governance_update", "ctl", voting_quorum=world.QUORUM)
    orgs.choose(Department["Administration"], "governance")
    Realm["1"].status = "alpha"
    for scene in SCENES:
        scene()


def saved_scene():
    db = Database.get_instance()
    stores = [s for s in (db._db_storage, db._db_audit) if s is not None]
    if not _saved:
        build_scene()
        _saved["stores"] = [{k: s.get(k) for k in list(s.keys())} for s in stores]
        _saved["chain"] = copy.deepcopy(fake_chain.state)
        return
    for store, kept in zip(stores, _saved["stores"]):
        for k in list(store.keys()):
            store.remove(k)
        for k, v in kept.items():
            store.insert(k, v)
    db.clear_registry()
    fake_chain.state.clear()
    fake_chain.state.update(copy.deepcopy(_saved["chain"]))
    # What a heap keeps besides the rows: a cell that activated a layered codex leaves it loaded.
    legislation.load(None)
    legislation._state.update(codex=legislation.UNKNOWN)


@pytest.fixture(autouse=True, scope="module")
def runtime_as_a_new_heap_has_it():
    """The tests after these start, as conftest's ``fresh`` has them, with no codex a cell activated still loaded."""
    yield
    legislation.load(None)
    legislation._state.update(codex=legislation.UNKNOWN)


def snapshot():
    """Everything the realm keeps, to tell that a refusal changed nothing."""
    db = Database.get_instance()
    return {k: db._db_storage.get(k) for k in list(db._db_storage.keys())}


# -- one cell ---------------------------------------------------------------------------------------------------------

def outcome(reply):
    if reply.get("ok"):
        return "vote" if reply.get("requires_vote") else "allowed"
    if reply.get("denied") or reply.get("kind") == "forbidden":
        return "refused"
    if reply.get("kind") == "unavailable":
        return "unavailable"
    return "invalid"


def place(row, column):
    """Make the column's caller who the column says, for this row; returns the caller and the extra arguments."""
    setup, args, department = entry(row)
    permissions = permissions_of(row)
    department = department or "Finance"
    other = "Health" if department != "Health" else "Finance"
    seat("officer", department, permissions)
    seat("other-officer", other, permissions)
    seat("root-officer", "Administration", permissions)
    world.person("banned")
    extra = {}
    if column == "founder in setup":
        Realm["1"].status = "setup"
        User["frank"].profiles = [UserProfile["member"], UserProfile["founder"]]
    if column == "delegate, other group":
        group = next(g for g in DELEGATE_GROUPS if not in_group(operation_of(row), g))
        # A grant that outlasts the clock a row's scene moves: a tender is closed at its closing time, a month on.
        ok("delegation_grant", "officer", delegate="claude-conn", groups=[group], expires_in=90 * 86400)
        extra = {"on_behalf_of": "officer"}
    if setup:
        setup()
    Member["banned"].status = "banned"  # after the setup, which may make the records they had before the ban
    if row.endswith(ROOT_VOTES):  # after the setup, which makes its state as the realm at 1 of 1 does
        Department["Administration"].policy = dict(ALL_MEMBERS)
    if callable(args):
        args = args(FOR[column]) if inspect.signature(args).parameters else args()
    return CALLER[column], {**args, **extra}


def in_group(op, group):
    from core import poa
    row = poa.row(op)
    return bool(row) and row[1] == group


CELLS = [(row, column) for row in ROWS for column in COLUMNS]


@pytest.mark.parametrize("row,column", CELLS, ids=[f"{r}-{c}" for r, c in CELLS])
def test_the_operation_answers_the_caller_as_the_table_says(row, column):
    saved_scene()
    who, args = place(row, column)
    before = snapshot()
    reply = call(operation_of(row), who, **args)
    got = outcome(reply)
    if not_yet(ROWS[row][column]):
        assert got == "allowed", f"{row} as {column} answers {got}: the cell's mark goes ({json.dumps(reply)[:300]})"
        pytest.xfail("the realm still allows it")
    assert got == expected(ROWS[row][column]), f"{row} as {column}: {json.dumps(reply)[:400]}"
    if got in ("refused", "unavailable"):
        assert snapshot() == before, f"{row} as {column} was refused but changed what is stored"


def test_every_operation_has_a_row_and_a_call_and_every_row_an_operation():
    registered = {name for name in ops() if not name.startswith("t_")}
    named = {operation_of(row) for row in ROWS}
    assert registered - named == set(), "operations without a row"
    assert named - registered == set(), "rows without an operation"
    own = {row for row in ROWS if not row.endswith(ROOT_VOTES)}
    assert set(CALLS) == own, sorted(own ^ set(CALLS))
