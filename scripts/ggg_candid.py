#!/usr/bin/env python3
"""Generate src/realm_backend/ggg_did.py, the basilisk types of ggg.did (the ggg submodule), and
src/realm_backend/ggg_methods.py, its methods, each a one-line call into ggg_api, and
src/realm_backend/ggg_ranges.py, the bounds the fact schema gives the numbers an operation takes, and
src/realm_backend/ggg_delegation.py, the groups a power of attorney names and each operation's tier, from delegation.json, and
src/realm_backend/ggg_facts.py, the facts a forbid of the layered codex can read, per Cedar action.

The fact schema is what a codex's rules see of each operation: its arguments, with the kind, range and allowed values
of each. GGG published it as generated/facts.json until 0.3.0 made the standard its README and ggg.did; ``fact_schema``
derives it from ggg.did the same way, with the ranges of GGG 0.3.1 (docs/ggg/spec.md §1).

Each named type becomes a ``Record`` or ``Variant`` class, one line each to stay inside the line budget.
Inline records and variants get a name from where they appear, and one class serves every copy of the same shape.
A reply ``variant { Ok : T; Err : GggError }`` is ``TReply`` (``GovernedReply``); any other is named after
its method or field (``Icrc10SupportedStandardsResult``, ``GggErrorForbidden``). Tuples stay inline.

basilisk reads the classes when it builds the canister; at run time they carry no types, so ggg_did also holds
``SCHEMA``: each type's fields as type expressions (``"opt vec Ref"``, ``"(text, Value)"``), which ggg_api reads.

    python scripts/ggg_candid.py           # rewrite the files
    python scripts/ggg_candid.py --check   # fail if they are out of date
"""

import json
import keyword
import pathlib
import textwrap
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DID = ROOT / "ggg" / "ggg.did"
OUT = ROOT / "src" / "realm_backend" / "ggg_did.py"
METHODS = ROOT / "src" / "realm_backend" / "ggg_methods.py"
VERSION_FILE = ROOT / "ggg" / "version.txt"
RANGES = ROOT / "src" / "realm_backend" / "ggg_ranges.py"
DELEGATION = ROOT / "ggg" / "delegation.json"
DELEGATION_OUT = ROOT / "src" / "realm_backend" / "ggg_delegation.py"
CEDAR_FACTS = ROOT / "src" / "realm_backend" / "ggg_facts.py"
NS = 1_000_000_000  # GGG has times in nanoseconds, where Realms GOS' operations take seconds
# GGG 0.3.1: Money is at most 2^128 - 1 smallest units in any token, SignedMoney the same either way.
MONEY_MAX = 2**128 - 1
# Cedar compares a Long as a 64-bit integer, so a forbid reads Money only up to this (92 billion in an 8-decimal token),
# and every other number of the fact schema is bounded by it.
LONG_MAX = 2**63 - 1
ONE = 100_000_000  # a Ratio of 100 %
# Where Realms GOS shapes an operation's JSON arguments otherwise than ggg.did does (ggg_api.ARGS, UNFIX):
FLAT = {"department_set_policy": "policy"}  # a record whose fields are arguments of their own,
WRAPPED = {"treasury_configure": "config"}  # arguments kept under one key,
FLAT_CASES = {"setup_step": "step"}  # and a variant whose cases' fields are arguments of their own, the case named by `step`
# The aliases of ggg.did that keep their name in a SCHEMA type expression, for ggg_api to convert, with their Candid type.
ALIASES = {"Timestamp": "nat64", "Duration": "nat64", "Date": "text"}
PRIMITIVES = {"nat": "nat", "nat8": "nat8", "nat16": "nat16", "nat32": "nat32", "nat64": "nat64", "int": "int",
              "bool": "bool", "text": "text", "blob": "blob", "principal": "Principal", "null": "null"}
TOKEN = re.compile(r'"[^"]*"|\w+|->|[{}();:=,]')


def ggg_version():
    """The version GGG will be released as: version.txt, not the comment in ggg.did, which ggg does not keep in step."""
    return VERSION_FILE.read_text().strip()


def tokens(source):
    return TOKEN.findall(re.sub(r"//[^\n]*", "", source))


class Parser:
    def __init__(self, toks):
        self.toks, self.i = toks, 0

    def peek(self, k=0):
        return self.toks[self.i + k] if self.i + k < len(self.toks) else None

    def take(self, want=None):
        tok = self.toks[self.i]
        if want is not None and tok != want:
            raise SyntaxError(f"expected {want!r}, got {tok!r} at token {self.i}")
        self.i += 1
        return tok

    def type(self):
        tok = self.take()
        if tok in ("opt", "vec"):
            return (tok, self.type())
        if tok in ("record", "variant"):
            return (tok, self.fields(tok))
        return ("name", tok)

    def fields(self, kind):
        self.take("{")
        out = []
        while self.peek() != "}":
            if self.peek(1) == ":" or (kind == "variant" and self.peek(1) in (";", "}")):
                name = self.take().strip('"')
                bare = self.peek() != ":"
                if not bare:
                    self.take(":")
                out.append((name, ("name", "null") if bare else self.type()))
            else:
                out.append((None, self.type()))
            if self.peek() == ";":
                self.take()
        self.take("}")
        return out

    def args(self):
        self.take("(")
        out = []
        while self.peek() != ")":
            out.append(self.type())
            if self.peek() == ",":
                self.take()
        self.take(")")
        return out

    def did(self):
        types, methods = {}, []
        while self.peek() == "type":
            self.take()
            name = self.take()
            self.take("=")
            types[name] = self.type()
            self.take(";")
        self.take("service")
        self.take(":")
        if self.peek() == "(":  # init arguments
            self.args()
            self.take("->")
        self.take("{")
        while self.peek() != "}":
            name = self.take().strip('"')
            self.take(":")
            params = self.args()
            self.take("->")
            returns = self.args()
            query = self.peek() == "query" and self.take()
            self.take(";")
            methods.append((name, params, returns, bool(query)))
        return types, methods


def camel(name):
    return "".join(part[:1].upper() + part[1:] for part in name.split("_"))


class Emitter:
    def __init__(self, types):
        self.types, self.classes, self.inline, self.schema, self.money = types, {}, {}, {}, {}

    def field(self, name):
        return name + "_" if keyword.iskeyword(name) else name

    def ref(self, t, hint):
        """The annotation for ``t``, hoisting an inline record or variant into a class named ``hint``."""
        kind, body = t
        if kind == "opt":
            return f"Opt[{self.ref(body, hint)}]"
        if kind == "vec":
            return f"Vec[{self.ref(body, hint)}]"
        if kind == "name":
            if body in PRIMITIVES:
                return PRIMITIVES[body]
            if body in ALIASES:
                return body
            if body not in self.types:
                raise SyntaxError(f"unknown type {body}")
            target = self.types[body]
            return f'"{body}"' if target[0] in ("record", "variant") else self.ref(target, body)
        if all(name is None for name, _ in body):
            return "Tuple[" + ", ".join(self.ref(ft, f"{hint}{i}") for i, (_, ft) in enumerate(body)) + "]"
        if repr(t) in self.inline:
            return f'"{self.inline[repr(t)]}"'
        cases = dict(body)
        if kind == "variant" and set(cases) == {"Ok", "Err"} and cases["Err"] == ("name", "GggError"):
            hint = re.sub(r"\W", "", self.ref(cases["Ok"], hint + "Ok").replace("Opt[", "Opt").replace("Vec[", "Vec")
                          .replace("null", "Null")) + "Reply"
            hint = hint[0].upper() + hint[1:]
        self.inline[repr(t)] = hint
        self.define(hint, t)
        return f'"{hint}"'

    def expr(self, t):
        """``t`` as a SCHEMA type expression, once ``ref`` has named its inline types."""
        kind, body = t
        if kind in ("opt", "vec"):
            return f"{kind} {self.expr(body)}"
        if kind == "name":
            if body in PRIMITIVES or body in ALIASES or self.types[body][0] in ("record", "variant"):
                return body
            return self.expr(self.types[body])
        if all(name is None for name, _ in body):
            return "(" + ", ".join(self.expr(ft) for _, ft in body) + ")"
        return self.inline[repr(t)]

    def define(self, name, t):
        kind, body = t
        if name in self.classes:
            raise SyntaxError(f"two types would be named {name}")
        self.classes[name] = None
        fields = "; ".join(f"{self.field(f)}: {self.ref(ft, name + camel(f))}" for f, ft in body)
        base = "Record" if kind == "record" else "Variant, total=False"
        self.classes[name] = f"class {name}({base}): {fields}" if fields else f"class {name}({base}): pass"
        self.schema[name] = f'SCHEMA["{name}"] = ("{kind}", {{{", ".join(f"{f!r}: {self.expr(ft)!r}" for f, ft in body)}}})'.replace("'", '"')
        money = [f for f, ft in body if ft is not None and is_money(ft)]
        if money:
            self.money[name] = money


def is_money(t):
    """Whether ``t`` is Money or SignedMoney, or an opt or vec of them: what GGG's JSON writes as a string of digits."""
    while t[0] in ("opt", "vec"):
        t = t[1]
    return t in (("name", "Money"), ("name", "SignedMoney"))


def method(name, params, returns, query, em):
    """One method, as a line: the decorator, then a def calling ggg_api with the types it converts."""
    stem, op = camel(name.removeprefix("ggg_")), name.removeprefix("ggg_")
    arg = em.ref(params[0], f"{stem}Args").replace('"', "") if params else None
    reply = em.ref(returns[0], f"{stem}Result").replace('"', "")
    # A caller may send no argument at all to a method whose argument is optional: Candid reads it as null.
    sig, a = (f"a: {arg}{' = None' if arg.startswith('Opt[') else ''}", "a") if arg else ("", "None")
    types = f"\"{em.expr(params[0])}\"" if params else "None"
    call = f'"{op}", {types}, {a}, "{em.expr(returns[0])}"'
    if query:
        return f"@query\ndef {name}({sig}) -> {reply}: return read({call})"
    return f"@update\ndef {name}({sig}) -> Async[{reply}]: return (yield from run({call}))"


# ---- The fact schema


# The kinds the fact schema adds to Candid's types, by the alias of ggg.did that declares each: its kind and range. A
# Rate has no cap since GGG 0.3.0, so it is bounded as a plain number is. A Date is text, with no range.
KINDS = {"Ratio": ("ratio", 0, ONE), "Rate": ("ratio", 0, LONG_MAX), "Money": ("money", 0, MONEY_MAX),
         "SignedMoney": ("money", -MONEY_MAX, MONEY_MAX), "Area": ("area", 0, LONG_MAX),
         "Timestamp": ("timestamp", 0, LONG_MAX), "Duration": ("duration", 0, LONG_MAX), "Date": ("date", None, None)}
# Realms GOS's own bound on a Period's count, which GGG kept until 0.3.0.
PERIOD_COUNT_MAX = 1_000_000
PRIMITIVE_RANGES = {"nat": (0, LONG_MAX), "nat8": (0, 255), "nat32": (0, 2**32 - 1), "nat64": (0, LONG_MAX)}
# Facts that are no arguments: the realm computes each from its own records when the operation is called, and
# legislation reads it like an argument (docs/ggg/spec.md §1). Each is a type of ggg.did and what it is.
DERIVED = {
    "tender_award": {"published_in": (("vec", ("name", "text")), "the journals of the tender's notices")},
    "entitlement_decide": {"zones": (("vec", ("name", "text")),
                                     "the zones of the parcel the entitlement is for; none when it names no parcel")},
    "budget_propose": {
        "revenue": (("name", "Money"), "the sum of planned over the Revenue lines it proposes: the fund's, or every fund's"),
        "expense": (("name", "Money"), "the sum of planned over the Expense lines it proposes: the fund's, or every fund's")},
    "transfer_create": {"follower_compliance": (("name", "Compliance"), "the compliance last reported by the follower that "
                                                "`to` names over an active link; Unknown for any other recipient")},
    "quarter_report": {"follower_compliance": (("name", "Compliance"), "the reporting quarter's compliance")},
}
# Values a text fact never takes: the realm keeps them for what it books itself, and refuses a call naming one.
RESERVED = {"transfer_create": {"category": ["ledger_fee"]}, "budget_draft": {"category": ["ledger_fee"]}}
# Lists an operation's rules range over although its argument is only an id: those of the saved record the id names.
# Every list of records among the arguments gets a per-list action as well, without being named here.
SAVED_LISTS = {"tax_policy_propose": {"taxes": "TaxEntry"}}
# The name of the one fact of an operation whose argument is a single value, where it is not ``id``.
SCALAR_NAMES = {"user_get": "user", "private_data_update": "data", "crypto_derive_key": "transport_key",
                "crypto_envelope": "scope", "codex_install": "source", "setup_step": "step"}


class Facts:
    """The facts of ggg.did's types: each type's Candid form and the kind, range and allowed values the schema adds."""

    def __init__(self, types):
        self.types = types

    def describe(self, t):
        kind, body = t
        if kind == "opt":
            return {**self.describe(body), "optional": True}
        if kind == "vec":
            return {"type": "vec", "element": self.describe(body)}
        if kind == "record":
            return {"type": "record", "fields": self.fields(body)}
        if kind == "variant":
            return self.variant(body)
        if body == "Value":
            return {"type": "Value"}
        if body in KINDS:
            name, low, high = KINDS[body]
            return {"type": self.types[body][1], "kind": name, **({"min": low, "max": high} if high is not None else {})}
        if body == "Period":
            fields = self.fields(self.types[body][1])
            fields["count"]["max"] = PERIOD_COUNT_MAX
            return {"type": body, "kind": "period", "fields": fields}
        if body in PRIMITIVE_RANGES:
            low, high = PRIMITIVE_RANGES[body]
            return {"type": body, "min": low, "max": high}
        defined = self.types.get(body)
        if defined is None:
            return {"type": body}
        if defined[0] == "record":
            return {"type": body, "fields": self.fields(defined[1])}
        return {**self.describe(defined), "type": body}

    def fields(self, body):
        return {name if name is not None else f"_{i}": self.describe(t) for i, (name, t) in enumerate(body)}

    def variant(self, body):
        out = {"type": "variant", "values": [name for name, _ in body]}
        cases = {name: self.describe(t) for name, t in body if t != ("name", "null")}
        return {**out, "cases": cases} if cases else out

    def record_lists(self, body):
        """The lists of named records among an operation's arguments: each is a Cedar action of its own."""
        lists = {}
        for name, t in body:
            inner = t[1] if t[0] == "opt" else t
            element = self.types.get(inner[1][1]) if inner[0] == "vec" and inner[1][0] == "name" else None
            if element and element[0] == "record" and all(f is not None for f, _ in element[1]):
                lists[name] = inner[1][1]
        return lists


def fact_schema(types, methods):
    """For each operation, and each list of records it takes (``<operation>.<list>``), its facts by name."""
    facts, actions = Facts(types), {}
    for name, params, _, _ in methods:
        if not name.startswith("ggg_"):
            continue
        op, args, body = name.removeprefix("ggg_"), {}, []
        if params:
            arg = params[0][1] if params[0][0] == "opt" else params[0]
            defined = types.get(arg[1]) if arg[0] == "name" else None
            if defined and defined[0] == "record":
                body, args = defined[1], facts.describe(arg)["fields"]
                if params[0][0] == "opt":  # an optional argument record: each of its facts is optional
                    args = {k: {**v, "optional": True} for k, v in args.items()}
            else:
                args = {SCALAR_NAMES.get(op, "id"): facts.describe(params[0])}
        for fact, (t, derived) in DERIVED.get(op, {}).items():
            args[fact] = {**facts.describe(t), "derived": derived}
        for fact, reserved in RESERVED.get(op, {}).items():
            args[fact] = {**args[fact], "reserved": reserved}
        actions[op] = {"facts": args}
        for field, record in {**facts.record_lists(body), **SAVED_LISTS.get(op, {})}.items():
            actions[f"{op}.{field}"] = {"facts": facts.describe(("name", record))["fields"]}
    return actions


def bounds(fact):
    """What an operation checks of an argument that ``fact`` (a fact of the fact schema) describes: ``(min, max)`` for
    a number, a dict of its fields for a record, ``[element]`` for a list, or None where there is no number to bound.
    A time or a duration is bounded in seconds. A Date is ``"date"``: a day, ``YYYY-MM-DD``, or the seconds the
    operations take (core.ranges.dated). Not checked: a derived fact, which is no argument, and a number inside a
    variant (but FLAT_CASES), which Realms GOS writes in its own shape (ggg_api.UNFIX)."""
    if fact.get("kind") == "date" and "derived" not in fact:
        return "date"
    if "min" in fact and "derived" not in fact:
        scale = NS if fact.get("kind") in ("timestamp", "duration") else 1
        return int(fact["min"]) // scale, int(fact["max"]) // scale
    if "fields" in fact:
        inner = {name: b for name, f in fact["fields"].items() if (b := bounds(f)) is not None}
        return inner or None
    if "element" in fact:
        inner = bounds(fact["element"])
        return [inner] if inner is not None else None
    return None


def ranges_module(actions):
    """ggg_ranges.py: for each operation, the bounds of its numeric arguments, from the fact schema."""
    table = {op: {name: b for name, f in action["facts"].items() if (b := bounds(f)) is not None}
             for op, action in actions.items() if "." not in op}  # "op.list" is the same facts, once per element
    for op, record in FLAT.items():
        table[op] = {**{k: v for k, v in table[op].items() if k != record}, **table[op].get(record, {})}
    for op, key in WRAPPED.items():
        table[op] = {key: table[op]}
    for op, variant in FLAT_CASES.items():
        for fact in actions[op]["facts"][variant]["cases"].values():
            table[op].update(bounds(fact) or {})
    version = ggg_version()
    lines = [
        f'"""The bounds the fact schema gives the numbers each operation takes (GGG {version}).',
        "Generated by scripts/ggg_candid.py: do not edit. A number is ``(min, max)``, a record a dict of its fields and",
        'a list ``[element]``. Times are in seconds; a Date is ``"date"`` (core.ranges.dated)."""',
        "# fmt: off",
        "# flake8: noqa",
        "",
        "RANGES = {",
        *(f'    "{op}": {args!r},'.replace("'", '"') for op, args in table.items() if args),
        "}",
        "",
    ]
    return "\n".join(lines)


# The numbers Cedar compares as a Long, and the facts it reads as text (a principal, a variant's tag). A record other
# than a Period is a fact a forbid can only test for. A Value, a blob and a list of records are not facts a forbid can
# read: a rule on one is a guard.
LONGS = ("nat", "nat8", "nat16", "nat32", "nat64", "int")
# Actions whose forbids also run on another action: a draft is checked as the policy proposed from it will be
# (layered-codex.md §6), so the same forbids run when it is saved.
ALSO = {"tax_policy_propose.taxes": ["tax_policy_draft.taxes"]}


def cedar_fact(fact):
    """A fact of the fact schema as the Cedar generator reads it (realms.legislation.cedar.FactType): its type name, or
    ``{type, optional, min, max, values}``; None where a forbid cannot read it."""
    kind = fact["type"]
    if "values" in fact:
        entry = {"type": "String", "values": list(fact["values"])}
    elif kind in ("text", "principal"):
        entry = {"type": "String"}
    elif kind == "bool":
        entry = {"type": "Bool"}
    elif kind == "Period":
        entry = {"type": "Period"}
    elif "fields" in fact:
        entry = {"type": "Record"}
    elif kind in LONGS:
        entry = {"type": "Long", "min": int(fact["min"]), "max": int(fact["max"])}
        if fact.get("kind") == "money":  # GGG 0.3.1's Money, as far as a Cedar Long reaches
            entry.update(min=-LONG_MAX if entry["min"] < 0 else 0, max=LONG_MAX)
    elif kind == "vec" and fact["element"]["type"] in ("text", "principal"):
        entry = {"type": "Set<String>"}
    else:
        return None
    if fact.get("optional"):
        entry["optional"] = True
    return entry["type"] if list(entry) == ["type"] else entry


def facts_module(actions):
    """ggg_facts.py: for each Cedar action (an operation, or ``<operation>.<list>``), the facts a forbid can read."""
    table = {}
    for name, action in actions.items():
        facts = {n: e for n, f in action["facts"].items() if (e := cedar_fact(f)) is not None}
        table[name] = {"facts": facts, **({"also": ALSO[name]} if name in ALSO else {})}
    version = ggg_version()
    lines = [
        f'"""The facts of each Cedar action that a forbid of the layered codex can read (GGG {version}).',
        "Generated by scripts/ggg_candid.py from ggg.did's fact schema: do not edit.",
        "",
        "``FACTS`` is what ``realms.legislation.cedar.FactSchema`` reads, and its shape is stable (the realm's sandbox",
        "imports it, and so will ``realms legislation check`` when it binds forbids, §12.1)::",
        "",
        '    {action: {"facts": {name: type | {"type", "optional", "min", "max", "values"}}, "also": [action, ...]}}',
        "",
        "- ``action`` is a GGG operation (``tax_policy_propose``) or one list of its arguments, ``<operation>.<list>``",
        "  (``tax_policy_propose.taxes``), whose facts are the fields of one element; both are Cedar actions.",
        "- ``type`` is ``String`` (text, a principal, a variant's tag), ``Long``, ``Bool``, ``Period``, ``Set<String>``",
        "  or ``Record`` (a record, which a forbid can only test for: ``F.basis.is_none()``). A ``Long`` has ``min`` and",
        "  ``max``, GGG's range for it; ``optional`` is only written when true. A ``String`` that is an enumeration of GGG",
        "  (a variant's tags, an enum) has ``values``, the words it can have: the realm's generator ignores them, and the",
        "  analysis of ``realms legislation diff`` assumes them (§12.3).",
        "- ``also`` (only where present) names the other actions that the forbids on this action also apply to:",
        "  those on ``tax_policy_propose.taxes`` run on ``tax_policy_draft.taxes`` too, so a draft is checked as the",
        "  policy proposed from it will be.",
        "- A fact Cedar cannot compare or test (a Value, a blob, a list of records) is left out. What an operation",
        "  keeps from the legislation (``secret=``) is taken out by the realm when it loads this (core.legislation_sandbox).",
        "- Numbers are GGG's: a time is in nanoseconds, a ratio in hundred-millionths.",
        '"""',
        "# fmt: off",
        "# flake8: noqa",
        "",
        "FACTS = {",
        *(f"    {name!r}: {action!r}," for name, action in table.items()),
        "}",
        "",
    ]
    return "\n".join(lines)


def literal(x):
    """``x`` (None, text, a number or a tuple of them) as Python source with double quotes."""
    if x is None:
        return "None"
    if isinstance(x, tuple):
        return "(" + ", ".join(literal(i) for i in x) + ")"
    return json.dumps(x, ensure_ascii=False)


def delegation_module():
    """ggg_delegation.py: the groups a grant names and the tier of every operation, from delegation.json."""
    file = json.loads(DELEGATION.read_text())
    groups = {g["id"]: (g["label"], g["summary"], g["risk"], g["longest"]) for g in file["groups"]}
    parameters = {g["id"]: g["parameter"] for g in file["groups"] if "parameter" in g}
    everything = {"longest": file["everything"]["longest"], "never": tuple(file["everything"]["never"])}
    operations = {name: (o["tier"], o.get("group"), o.get("after_launch"), o.get("confirm_if"))
                  for name, o in file["operations"].items()}
    version = ggg_version()
    lines = [
        f'"""The groups a power of attorney names and the tier of every operation (GGG {version}, delegation.json).',
        'Generated by scripts/ggg_candid.py: do not edit. GROUPS maps a group to its label, summary, risk and longest',
        'duration in seconds; PARAMETERS maps a group granted for one department or organization (office:<id>) to the',
        'kind of place it names; OPERATIONS maps an operation to its tier, group, the group it belongs to once the realm',
        'has launched, and the condition under which it asks each time."""',
        "# fmt: off",
        "# flake8: noqa",
        "",
        "GROUPS = {",
        *(f"    {literal(group)}: {literal(row)}," for group, row in groups.items()),
        "}",
        f"PARAMETERS = {literal(parameters)}",
        f'EVERYTHING = {{"longest": {everything["longest"]}, "never": {literal(everything["never"])}}}',
        "OPERATIONS = {",
        *(f"    {literal(name)}: {literal(row)}," for name, row in operations.items()),
        "}",
        "",
    ]
    return "\n".join(lines)


def generate():
    types, methods = Parser(tokens(DID.read_text())).did()
    em = Emitter(types)
    for name, t in types.items():
        if t[0] in ("record", "variant"):
            em.define(name, t)
    defs = [method(*m, em) for m in methods]
    signatures = [f'"{n.removeprefix("ggg_")}": ({em.expr(ps[0])!r}, {em.expr(rs[0])!r})'.replace("'", '"')
                  if ps else f'"{n.removeprefix("ggg_")}": (None, "{em.expr(rs[0])}")' for n, ps, rs, _ in methods]
    # basilisk merges same-named Record classes found anywhere under src/, so a clash would change both.
    for path in (ROOT / "src").rglob("*.py"):
        if path not in (OUT, METHODS) and "node_modules" not in path.parts:
            for name in re.findall(r"^class (\w+)\((?:Record|Variant)", path.read_text(), re.M):
                if name in em.classes:
                    raise SyntaxError(f"{path.relative_to(ROOT)} already defines {name}")
    version = ggg_version()
    lines = [
        f'"""The types of ggg.did (GGG {version}), for basilisk. Generated by scripts/ggg_candid.py: do not edit."""',
        "# fmt: off",
        "# flake8: noqa",
        "from basilisk import Alias, Opt, Principal, Record, Tuple, Variant, Vec, blob, nat, nat8, nat16, nat32, nat64, null, text  # noqa: F401",
        "",
        f'VERSION = "{version}"',
        *(f"{alias} = Alias[{base}]" for alias, base in ALIASES.items()),
        "",
        *em.classes.values(),
        "",
        "# The same types, for ggg_api: a record's or variant's fields, each a type expression.",
        "SCHEMA = {}",
        *em.schema.values(),
        "",
        "# The fields (a variant's cases) of each type that hold Money or SignedMoney, which SCHEMA writes as nat or int:",
        "# read and run reply them as GGG's JSON does, as a string of digits (ggg_api.json_reply).",
        "MONEY = {",
        *textwrap.wrap(", ".join(f'"{n}": {tuple(fs)!r}'.replace("'", '"') for n, fs in sorted(em.money.items())), 116,
                       initial_indent="    ", subsequent_indent="    ", break_on_hyphens=False),
        "}",
        "",
        "# Each method, by its operation's name: its argument type (None for none) and its reply type.",
        "METHODS = {",
        *textwrap.wrap(", ".join(signatures), 116, initial_indent="    ", subsequent_indent="    ",
                       break_on_hyphens=False),
        "}",
        "",
    ]
    names = [m[0] for m in methods]
    methods_lines = [
        '"""The methods of ggg.did. Generated by scripts/ggg_candid.py: do not edit; ggg_api does the work."""',
        "# fmt: off",
        "# flake8: noqa",
        "from basilisk import Async, Opt, Principal, Vec, blob, query, text, update  # noqa: F401",
        "from ggg_api import read, run",
        "from ggg_did import *  # noqa: F401, F403",
        "",
        f"__all__ = {names!r}",
        "",
        *defs,
        "",
    ]
    actions = fact_schema(types, methods)
    return {OUT: "\n".join(lines), METHODS: "\n".join(methods_lines), RANGES: ranges_module(actions),
            DELEGATION_OUT: delegation_module(), CEDAR_FACTS: facts_module(actions)}


def main():
    for path, text in generate().items():
        if "--check" in sys.argv:
            if not path.exists() or path.read_text() != text:
                sys.exit(f"{path.relative_to(ROOT)} is out of date: run scripts/ggg_candid.py")
            continue
        path.write_text(text)
        print(f"wrote {path.relative_to(ROOT)}: {len(text.splitlines())} lines")


if __name__ == "__main__":
    main()
