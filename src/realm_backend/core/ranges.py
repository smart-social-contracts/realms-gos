"""Range enforcement: a number outside the bounds GGG gives it, or not a whole one where GGG gives whole numbers, is
refused with InvalidArgument, before anything is written. The bounds are ggg_ranges.RANGES, generated from ggg.did by scripts/ggg_candid.py.

A GGG Date argument (``"date"`` there) is taken as GGG writes it, ``YYYY-MM-DD``, or as the seconds the operations keep
it in; ``dated`` turns the first into the second before anything else reads the call, and a text that is not a real
date is InvalidArgument (docs/ggg/spec.md, GGG 0.3.1). A GGG Money argument is taken as GGG's JSON writes it, a
string of digits, or as a number: ``in_units`` turns the first into the integer the operations keep."""
from core.db import Fail
from ggg_did import METHODS, MONEY, SCHEMA
from ggg_ranges import RANGES

SECONDS_MAX = (2**63 - 1) // 1_000_000_000  # a GGG Timestamp, in the seconds the operations take
# The bounds of the numbers the realm's own operations take (docs/ggg/spec.md §5), and of what the realm adds to an
# operation of GGG's, as GGG gives its own: a time in seconds, a Money in a token's smallest units, a share in
# hundred-millionths, a count. ``bounds`` reads them beside RANGES. payroll_run's limit and withhold have none here:
# api.treasury.batch_terms takes them within its own bounds, which a wider one here would only repeat less exactly.
OWN = {
    "codex_task_schedule": {"every": (0, SECONDS_MAX)},
    "invoice_due_list": {"due_before": (0, SECONDS_MAX)},
    "invoice_surcharge": {"amount": (0, 2**128 - 1), "due_at": "date"},
    "quarter_configure": {"capacity": (0, 2**63 - 1)},
}
# The dates a row keeps as GGG writes them, YYYY-MM-DD: checked, not turned into seconds.
TEXT_DATES = frozenset(("date_of_birth",))


def bounds(op):
    """The bounds of the arguments of ``op``: GGG's (RANGES), and the realm's own (OWN)."""
    own = OWN.get(op)
    return {**RANGES.get(op, {}), **own} if own else RANGES.get(op, {})


def check(op, args):
    """Refuse a number in the arguments ``args`` of ``op`` that lies outside its range."""
    for name, bound in bounds(op).items():
        if args.get(name) is not None:
            within(name, bound, args[name])


def within(path, bound, value):
    """``value`` against its ``bound``: ``(min, max)`` for a number, a dict of the bounds of a record's fields, or
    ``[element]`` for a list. Where Realms GOS keeps a list of records as a map (ggg_api.KEYED), the map's values are the
    elements; of a list of names with a number each (ggg_api.MAPS), the numbers. A value that is not the shape a bound
    expects is left to the operation, which refuses it."""
    if bound == "date":
        if isinstance(value, str) and value and not value.lstrip("-").isdigit():  # "" is no date, as null is
            day(path, value)
        else:
            within(path, (0, SECONDS_MAX), value)
    elif isinstance(bound, tuple):
        number = numeral(value)
        if number is not None and not bound[0] <= number <= bound[1]:
            raise Fail(f"{path} is {value}: it must be between {bound[0]} and {bound[1]}")
        if isinstance(value, bool) or number is not None and number % 1:
            raise Fail(f"{path} is a whole number, not {value}")
    elif isinstance(bound, dict):
        if isinstance(value, dict):
            for name, inner in bound.items():
                if value.get(name) is not None:
                    within(f"{path}.{name}", inner, value[name])
        elif len(bound) == 1:
            within(path, *bound.values(), value)
    elif isinstance(value, (list, dict)):
        for key, item in (enumerate(value) if isinstance(value, list) else value.items()):
            within(f"{path}[{key}]", bound[0], item)


def day(path, text):
    """Refuse ``text`` unless it is a real date written YYYY-MM-DD."""
    from core import localtime

    try:
        return localtime.day_number(text)
    except ValueError:
        raise Fail(f"{path} is {text!r}: a date is a real day, written YYYY-MM-DD") from None


def dated(op, args):
    """``args`` of ``op`` with each Date written ``YYYY-MM-DD`` as the seconds the operation keeps it in (the start of
    the day, or of the next day for an end or a deadline: core.localtime.date_seconds). Anything else is left as it
    is, for ``check`` and the operation to judge."""
    found = bounds(op)
    if not found or not isinstance(args, dict):
        return args
    record = METHODS.get(op, ("", None))[0] or ""  # the argument record, whose fields the dates are
    return {k: in_seconds(f"{op}.{k}", found[k], v, k, record) if k in found and v is not None else v
            for k, v in args.items()}


def in_seconds(path, bound, value, field="", record=""):
    """``value`` at ``path``, the ``field`` of GGG record ``record`` (empty where it is not known: no record nested in
    an argument has a date kept differently from its name's), with its dates in seconds."""
    if bound == "date":
        if isinstance(value, str) and value and field not in TEXT_DATES and not value.lstrip("-").isdigit():
            from core import localtime

            day(f"{path}", value)
            return localtime.date_seconds(value, field, record)
        return value
    if isinstance(bound, dict) and isinstance(value, dict):
        return {k: in_seconds(f"{path}.{k}", bound[k], v, k) if k in bound and v is not None else v
                for k, v in value.items()}
    if isinstance(bound, list) and isinstance(value, list):
        return [in_seconds(f"{path}[{i}]", bound[0], v, field, record) for i, v in enumerate(value)]
    if isinstance(bound, list) and isinstance(value, dict):  # a list kept as a map (ggg_api.KEYED)
        return {k: in_seconds(f"{path}[{k}]", bound[0], v, field, record) for k, v in value.items()}
    return value


def in_units(op, args):
    """``args`` of ``op`` with each field its ``ggg.did`` argument type gives as Money or SignedMoney, written as a string
    of digits, as the integer the operation keeps. Anything else is left as it is, for ``check`` and the operation."""
    arg_t = METHODS.get(op, (None, None))[0]
    if arg_t is None or not isinstance(args, dict):
        return args
    return money_of(arg_t, args, op)


def money_of(t, value, path, money=False):
    """``value``, of GGG type ``t`` at ``path``, with its Money as integers: refused where a Money is text that is no
    whole number, which the operation would trap on."""
    if t.startswith("opt "):
        t = t[4:]
    if t.startswith("vec "):
        if isinstance(value, list):
            return [money_of(t[4:], v, f"{path}[{i}]", money) for i, v in enumerate(value)]
        if isinstance(value, dict):  # a list Realms GOS keeps as a map (ggg_api.MAPS, KEYED)
            return {k: money_of(t[4:], v, f"{path}[{k}]", money) for k, v in value.items()}
        return value
    if money:
        number = units(value)
        if number is None and isinstance(value, str):
            raise Fail(f"{path} is {value!r}: money is a whole number of the smallest unit, written in digits")
        return value if number is None else number
    record = SCHEMA.get(t)
    if record is None or record[0] != "record" or not isinstance(value, dict):
        return value
    cash, types = MONEY.get(t, ()), record[1]
    return {k: money_of(types[k], v, f"{path}.{k}", k in cash) if types.get(k) and v is not None else v
            for k, v in value.items()}


def units(value):
    """Money as the integer the operations keep it in: an integer, or the string of digits GGG's JSON writes (a minus
    sign first for SignedMoney); None for anything else."""
    if type(value) is int:
        return value
    if isinstance(value, str):
        digits = value[1:] if value.startswith("-") else value
        if digits.isascii() and digits.isdigit():
            return int(value)
    return None


def numeral(value):
    """The number an argument holds: a number, or the text of an integer, which the operations read with ``int``."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return None
    return None


INFINITY = float("inf")


def _not_finite(v):
    return isinstance(v, float) and (v != v or v in (INFINITY, -INFINITY))  # NaN is not equal to itself


def non_finite(value):
    """Where plain data ``value`` holds, at any depth, a number that is not finite (NaN or an infinity): its path, such
    as ``action.args.amount``, or None. JSON reads NaN, Infinity and a number too large for a float, such as 1e400, as
    one, and no record keeps one: what reads a row expects numbers. The data is walked once; the path is worked out only
    for one that is there."""
    stack, found = [value], False
    while stack and not found:
        v = stack.pop()
        if isinstance(v, dict):
            stack.extend(v.values())
        elif isinstance(v, (list, tuple)):
            stack.extend(v)
        else:
            found = _not_finite(v)
    if not found:
        return None
    paths = [("", value)]
    while paths:
        where, v = paths.pop()
        if _not_finite(v):
            return where or "the value"
        if isinstance(v, dict):
            paths.extend((f"{where}.{k}" if where else str(k), x) for k, x in v.items())
        elif isinstance(v, (list, tuple)):
            paths.extend((f"{where}[{i}]", x) for i, x in enumerate(v))
    return "the value"
