"""The forbids of the running codex as the realm asks them (docs/codices/layered-codex.md §9.4).

A forbid names an action, an operation or ``<operation>.<list>``, and reads the facts of its request: for the
operation's own action, its arguments in GGG's form (``ggg_api.ggg_args``) and the facts it derives (``derived=`` on
``@op``); for a list's action, the fields of one element, one request per element. ``targets`` reads which actions the
forbids name, ``requests`` makes the requests one call needs, and ``firing`` says which forbids refuse one.

The facts are those a forbid can compare or test (ggg_facts.py): text, whole numbers, booleans, periods, sets of
text, and records, which a forbid can only test for. A Value, a blob or a list of records is not a fact, so a rule on
one is a guard.
"""

from core import ranges
from core.db import Fail

LONG = 2**63  # a fact's integers are 64-bit: -LONG <= n < LONG
# The most elements of a list that the forbids judge in one call, a request each. The call that would pass it is
# refused (invalid_argument) where the list is given, at draft or at propose, so that no replay can be asked for more.
MAX_ELEMENTS = 500


def targets(forbids, operations, reserved):
    """The actions the bound ``forbids`` name, by operation: ``{"tax_policy_propose": ["tax_policy_propose.taxes"]}``.
    ``operations`` are the realm's own, which no one else's word replaces, and ``reserved`` the operations no chapter
    may forbid (§10.4). Fail for an action that is no operation of this realm, or one of a reserved operation."""
    named = {}
    for forbid in forbids:
        for action in forbid.actions:
            operation, _, field = action.partition(".")
            if operation not in operations or "." in field or action.endswith("."):
                raise Fail(f"a forbid names {action}, which is no operation of this realm")
            if operation in reserved:
                raise Fail(f"a forbid names {action}: no chapter may forbid {operation}")
            named.setdefault(operation, set()).add(action)
    return {operation: sorted(actions) for operation, actions in sorted(named.items())}


def firing(forbids, action, facts):
    """The ``forbids`` on ``action`` that refuse ``facts``. One that cannot judge them refuses too: the checks of an
    install make that impossible, and a forbid never lets through what it could not judge."""
    out = []
    for forbid in forbids:
        if action not in forbid.actions:
            continue
        try:
            fires = forbid.evaluate(facts)
        except Exception:  # noqa: BLE001  fail closed
            fires = True
        if fires:
            out.append(forbid)
    return out


def requests(name, spec, args, proposal, targeted, types):
    """The requests the forbids on operation ``name`` need for a call with ``args``, as ``(action, label,
    facts)``: one for the operation's own action if a forbid names it, and one for each element of each list a forbid
    ranges over. ``targeted`` is ``targets``' answer and ``types`` the facts of each action in it, ``{fact: [type,
    optional]}``. ``proposal`` is the proposal whose replay the call is, for the facts the operation derives from it.
    A call that a forbid cannot judge, because its arguments do not fit GGG's types, is refused with Fail."""
    actions = targeted.get(name, ())
    if not actions:
        return
    ranges.check(name, args)  # the forbids assume the ranges GGG gives, which dispatch enforces after this
    given = facts_given(name, spec, args, proposal, types)
    for action in actions:
        if action == name:
            yield action, "its arguments", facts_of(types[action], given, name)
            continue
        field = action[len(name) + 1 :]
        found = elements(field, spec, args, given)
        if len(found) > MAX_ELEMENTS:
            raise Fail(f"{name}: {field} has {len(found)} elements; the legislation's forbids judge at most "
                       f"{MAX_ELEMENTS} in a call")
        for i, element in enumerate(found):
            yield action, f"{field}[{i}]", facts_of(types[action], element, f"{name}: {field}[{i}]")


def facts_given(name, spec, args, proposal, types):
    """The facts of the operation's own action: its arguments in GGG's form and the facts it derives."""
    from ggg_api import ggg_args  # the realm's api modules import core.auth, so not before it is used

    try:
        given = ggg_args(name, args)
    except (ValueError, TypeError) as e:
        raise Fail(f"{name}: the arguments do not fit GGG's types: {e}")
    if not isinstance(given, dict):  # an operation of one bare argument has one fact, whatever its name
        given = dict(zip(types.get(name, ()), [given]))
    return {**given, **(spec["derived"](args, proposal) if spec["derived"] else {})}


def elements(field, spec, args, given):
    """The elements of the list ``field``: those the operation names, when they are not in its arguments (the saved
    policy's entries of ``tax_policy_propose``), and otherwise the argument's own."""
    source = spec["lists"].get(field)
    return source(args) if source else given.get(field) or []


def facts_of(types, record, where):
    """The facts of one request, from ``record`` (GGG's form): each fact of ``types`` as a forbid compares it. An
    optional fact the record lacks is left out; a required one it lacks is Fail."""
    if not isinstance(record, dict):
        raise Fail(f"{where} is not a record")
    facts = {}
    for fact, (kind, optional) in types.items():
        value = record.get(fact)
        if value is None:
            if not optional:
                raise Fail(f"{where}: {fact} is missing")
            continue
        facts[fact] = fact_value(kind, value, f"{where}: {fact}")
    return facts


def fact_value(kind, value, where):
    """``value`` as a fact of type ``kind`` (a type of the fact schema), or Fail."""
    if kind == "String":
        return text_of(value, where)
    if kind == "Long":
        if isinstance(value, bool) or not isinstance(value, int):
            raise Fail(f"{where} is not a whole number")
        if not -LONG <= value < LONG:
            raise Fail(f"{where} does not fit a 64-bit integer")
        return value
    if kind == "Bool":
        if not isinstance(value, bool):
            raise Fail(f"{where} is not true or false")
        return value
    if kind == "Period":
        if not isinstance(value, dict):
            raise Fail(f"{where} is not a period")
        return {"count": fact_value("Long", value.get("count"), where), "unit": text_of(value.get("unit"), where)}
    if kind == "Record":  # a forbid can only test that it is there
        if not isinstance(value, dict):
            raise Fail(f"{where} is not a record")
        return {}
    if kind == "Set<String>":
        if not isinstance(value, (list, tuple)):
            raise Fail(f"{where} is not a list")
        return sorted({text_of(v, where) for v in value})
    raise Fail(f"{where}: no fact of type {kind}")


def text_of(value, where):
    """Text: a string, a principal, or the tag of a variant."""
    if isinstance(value, str):
        return str(value)
    if hasattr(value, "to_str"):
        return value.to_str()
    if isinstance(value, dict) and len(value) == 1:
        return next(iter(value))
    raise Fail(f"{where} is not text")
