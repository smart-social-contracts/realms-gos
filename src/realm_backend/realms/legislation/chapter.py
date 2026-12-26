"""A chapter's class: ``above()``, the metaclass that applies the marks, and the ``self`` API
(layered-codex.md §4, §4.1, §4.5).

A chapter is one class, named after its subject matter, extending ``above("<subject_matter>")``: the class of the
nearest layer above with a chapter in that subject matter, or ``Chapter`` at the top. Its members are hooks
``on_<op>``, guards ``check_<op>`` and ``compute_<op>`` named after GGG operations, helpers, settings
and forbids. The metaclass reads each member's mark and refuses what the layer above does not allow,
in the form the checker prints: ``<source>/<subject_matter>.py:<line>: <reason>``. Once loaded, a chapter's
class never changes: its settings are frozen values, attribute assignment is refused, and the SDK's
own classes are sealed the same way.
"""

from realms.legislation.context import (
    GGG,
    Args,
    MAX_DEPTH,
    Denial,
    SubjectMatters,
    Event,
    Ref,
    plain,
)
from realms.legislation.errors import LegislationError, Refused
from realms.legislation.marks import EXTENSION, FIXED, Forbid, Method, Setting
from realms.legislation.periods import Period
from realms.legislation.sealed import MappingProxyType, Sealed, freeze
from realms.legislation.subset import CLASS_BODY

# Operations no chapter may hook, guard or forbid (layered-codex.md §10.4).
RESERVED = ("codex_revert", "codex_revert_fast", "codex_uninstall", "it_team_set", "sync_source_remove",
            "membership_remove", "codex_check_config", "codex_check_now")
# Operations a chapter may hook but never guard or forbid: a realm must always learn that a link ended, so the source
# of a follower that leaves hooks link_notify (on_link_notify), and nothing can refuse the notice; and that a mail was
# sent, so nothing can refuse the report of an Email sender (email_done).
HOOK_ONLY = ("link_notify", "email_done")
# Of those, the ones made hook-only once realms could already run codices that guard them: such a codex, installed
# before (Codex(installed=True)), still loads, and its guard never runs.
NEWLY_HOOK_ONLY = ("email_done",)
KINDS = (("on_", "hook"), ("check_", "guard"), ("compute_", "compute"))
METHODS = ("hook", "guard", "compute", "helper")
_NOTHING = object()
_LOADING = []  # the chapter being loaded, set by Codex.load while it runs the file


class Load(metaclass=Sealed):
    """One chapter being loaded: what ``above()`` and the metaclass need to know about it."""

    __slots__ = ("codex", "source", "subject_matter", "own", "text", "base")

    def __init__(self, codex, source, subject_matter, own, text):
        self.codex, self.source, self.subject_matter, self.own, self.text = (
            codex,
            source,
            subject_matter,
            own,
            text,
        )
        self.base = None

    @property
    def file(self):
        return f"{self.source}/{self.subject_matter}.py"


def loading():
    if not _LOADING:
        raise LegislationError(
            "a chapter is defined by loading it into a codex: Codex.load(source, subject_matter, text)"
        )
    return _LOADING[-1]


def camel(subject_matter):
    """``tax`` is ``Tax``, ``data_protection`` is ``DataProtection``."""
    return "".join(part.capitalize() for part in subject_matter.split("_"))


def line_of(text, *starts):
    """The first line of ``text`` that starts with one of ``starts``, or None."""
    for number, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith(starts):
            return number
    return None


def is_data(value):
    """A setting's value: str, int, bool, null, lists or dicts of those, a Period, or a GGG Ref. Never
    a float, and never a subclass: an int or str with a ``__str__`` or ``__iter__`` of its own would
    write what it likes into the generated Cedar, so only the exact types are data."""
    kind = type(value)
    if value is None or kind in (bool, int, str, Period, Ref):
        return True
    if kind in (list, tuple):
        return all(is_data(v) for v in value)
    if kind in (dict, MappingProxyType):
        return all(type(k) is str and is_data(v) for k, v in value.items())
    return False


def merge(upper, lower):
    """An extension's values, layer order: lists concatenate without duplicates, sets join, dicts take
    new keys only. Anything else is an error."""
    if isinstance(upper, (list, tuple)) and isinstance(lower, (list, tuple)):
        out = []
        for item in list(upper) + list(lower):
            if item not in out:
                out.append(item)
        return out
    if isinstance(upper, (set, frozenset)) and isinstance(lower, (set, frozenset)):
        return set(upper) | set(lower)
    if isinstance(upper, (dict, MappingProxyType)) and isinstance(
        lower, (dict, MappingProxyType)
    ):
        reused = [k for k in lower if k in upper]
        if reused:
            raise LegislationError(
                f"an extension adds new keys only: {', '.join(map(repr, reused))} already set above"
            )
        return {**upper, **lower}
    raise LegislationError(
        f"extension values merge lists, sets and dicts, not {kind(upper)} and {kind(lower)}"
    )


def kind(value):
    """A value's kind as a chapter wrote it: a frozen tuple was a list."""
    if isinstance(value, (list, tuple)):
        return "list"
    if isinstance(value, (set, frozenset)):
        return "set"
    if isinstance(value, (dict, MappingProxyType)):
        return "dict"
    return type(value).__name__


def above(subject_matter):
    """The class of the nearest layer above with a chapter in ``subject_matter``, in this realm's layer path: the
    base of every chapter class. The top layer gets ``Chapter``. The file never names a version: the codex
    being built decides which class this is."""
    load = loading()
    if subject_matter != load.subject_matter:
        raise Refused(
            f"above({subject_matter!r}) in the {load.subject_matter} chapter: "
            f'a chapter extends above("{load.subject_matter}")',
            line_of(load.text, "class "),
            load.file,
        )
    load.base = load.codex.top(subject_matter)
    return load.base


class Member(metaclass=Sealed):
    """What the metaclass keeps of one member: its kind (hook, guard, compute, helper, setting or
    forbid), mark, citation, ``check=``, the layer it came from and its line."""

    __slots__ = (
        "name",
        "kind",
        "mark",
        "legislation",
        "check",
        "source",
        "subject_matter",
        "line",
        "value",
    )

    def __init__(self, name, kind, value, mark, legislation, check, load, line):
        self.name, self.kind, self.value, self.mark = name, kind, value, mark
        self.legislation, self.check, self.line = legislation, check, line
        self.source, self.subject_matter = load.source, load.subject_matter

    @property
    def file(self):
        return f"{self.source}/{self.subject_matter}.py"

    @property
    def cited(self):
        return f" ({self.legislation})" if self.legislation else ""

    @property
    def category(self):
        return "method" if self.kind in METHODS else self.kind


def kind_of(name):
    """``on_tax_assess`` is a hook on ``tax_assess``; a name with no prefix is a helper."""
    for prefix, kind in KINDS:
        if name.startswith(prefix):
            return kind, name[len(prefix) :]
    return "helper", None


def as_layer(chapter, source, fn, args, kwargs):
    """Run ``fn`` on ``chapter`` as the layer ``source`` that defined it, so ``self.layer`` and ``uses``
    are those of the layer whose code runs, whatever lower class the instance has.

    Every method of every chapter runs through here, so this is where calls between subject matters are
    counted: a method of a subject matter other than the one running is one more nested call, however the
    caller got hold of it, and the one that would pass ``MAX_DEPTH`` is refused."""
    context, subject_matter = chapter.__context__, type(chapter).__subject_matter__
    crossing = bool(context.running) and context.running[-1] != subject_matter
    if crossing:
        if context.depth >= MAX_DEPTH:
            raise LegislationError(f"calls between subject matters stop at depth {MAX_DEPTH}")
        context.depth += 1
    context.running.append(subject_matter)
    layers = chapter.__dict__.setdefault("__layers__", [])
    layers.append(source)
    try:
        return fn(chapter, *args, **kwargs)
    finally:
        layers.pop()
        context.running.pop()
        if crossing:
            context.depth -= 1


def hook_event(name, args, kwargs):
    """The event hook ``name`` is called with: the call's own ``Event``, and nothing else. A hook may store on its event,
    so a chapter that called its own hook with an SDK function would turn that store into state shared by every chapter.
    """
    if len(args) != 1 or kwargs or type(args[0]) is not Event:
        raise LegislationError(
            f"{name}: a hook runs with the operation's event, nothing else"
        )
    return args[0]


def bound(fn, source, hook=False):
    """A method of layer ``source``, as installed on the class. A hook runs with the call's event only."""

    def run(self, *args, **kwargs):
        if hook:
            hook_event(fn.__name__, args, kwargs)
        return as_layer(self, source, fn, args, kwargs)

    run.__name__, run.__doc__, run.__wrapped__ = fn.__name__, fn.__doc__, fn
    return run


def extend(name, kind):
    """The method the runtime installs for an ``extension``: every layer's definition, top to bottom.

    Hooks run each; guards stop at the first denial; helpers merge what they return. A definition
    that calls ``super()`` re-enters this method and is refused."""

    def run(self, *args, **kwargs):
        running = self.__dict__.setdefault("__running__", set())
        if name in running:
            raise LegislationError(
                f"{name} is an extension: it must not call super(); every layer's definition runs by itself"
            )
        running.add(name)
        try:
            chain = [
                (c.__source__, c.__own__[name].value)
                for c in reversed(type(self).__mro__)
                if name in getattr(c, "__own__", {})
            ]
            if kind == "hook":
                event = hook_event(name, args, kwargs)
                for source, fn in chain:
                    as_layer(self, source, fn, args, kwargs)
                    event.seal()
                return None
            if kind == "guard":
                for source, fn in chain:
                    out = as_layer(self, source, fn, args, kwargs)
                    if out is not None:
                        return out
                return None
            result = _NOTHING
            for source, fn in chain:
                out = as_layer(self, source, fn, args, kwargs)
                result = out if result is _NOTHING else merge(result, out)
            return result
        finally:
            running.discard(name)

    run.__name__, run.__extension__ = name, True
    return run


class ChapterMeta(type, metaclass=Sealed):
    """Reads a chapter's members and applies the marks of the layer above (layered-codex.md §4.1).
    A chapter class is built once and never changed afterwards; the metaclass itself never changes either.
    """

    def __new__(meta, name, bases, namespace):
        if not bases:  # Chapter itself
            cls = super().__new__(meta, name, bases, namespace)
            _keep(cls, members={}, own={}, uses=(), source=None, subject_matter=None, file=None)
            return cls
        load = loading()

        def refuse(reason, line=None):
            raise Refused(reason, line, load.file)

        class_line = line_of(load.text, "class ")
        if meta is not ChapterMeta:
            refuse(
                f"{name} must use the SDK's metaclass, not {meta.__name__}", class_line
            )
        if len(bases) != 1 or bases[0] is not load.base:
            refuse(
                f'{name} extends above("{load.subject_matter}") and nothing else', class_line
            )
        if name != camel(load.subject_matter):
            refuse(
                f"the class of {load.file} is named {camel(load.subject_matter)}", class_line
            )
        base = bases[0]
        uses = namespace.get("uses", ())
        if (
            not isinstance(uses, (list, tuple))
            or not all(isinstance(d, str) and d for d in uses)
            or len(set(uses)) != len(uses)
        ):
            refuse(
                "uses lists the subject matters this chapter calls, each once, as strings",
                line_of(load.text, "uses"),
            )
        own, attrs = {}, {}
        for key, value in namespace.items():
            if key in CLASS_BODY or key == "uses":
                continue
            member = _member(key, value, load, refuse)
            upper = base.__members__.get(key)
            if upper is not None:
                _rule(member, upper, refuse)
            own[key] = member
            attrs[key] = _install(member)
        body = {k: v for k, v in namespace.items() if k in CLASS_BODY}
        body["uses"] = tuple(uses)  # a tuple, as a setting's list is: the class holds no mutable value
        cls = super().__new__(meta, name, bases, {**body, **attrs})
        _keep(
            cls,
            members={**base.__members__, **own},
            own=own,
            uses=tuple(uses),
            source=load.source,
            subject_matter=load.subject_matter,
            file=load.file,
        )
        return cls

    def __setattr__(cls, name, value):
        raise LegislationError(
            f"{cls.__name__}.{name}: a chapter's class never changes once loaded"
        )

    def __delattr__(cls, name):
        raise LegislationError(
            f"{cls.__name__}.{name}: a chapter's class never changes once loaded"
        )


def _keep(cls, **facts):
    """The class's own record, set once here: ``ChapterMeta.__setattr__`` refuses every later change."""
    for key, value in facts.items():
        type.__setattr__(cls, f"__{key}__", value)


def _member(key, value, load, refuse):
    """One class attribute as a Member, or a refusal."""
    if key.startswith("__"):
        refuse(f"{key}: a chapter has no dunder members", line_of(load.text, key))
    if key in API:
        refuse(
            f"{key} is reserved by the SDK (self.{key})",
            line_of(load.text, key, f"def {key}"),
        )
    mark = legislation = check = op = None
    line = line_of(load.text, key)
    if isinstance(value, Setting):
        kind, raw = "setting", value.value
        mark, legislation, check = value.mark, value.legislation, value.check
        if not is_data(raw):
            refuse(
                f"{key}: a setting's value is JSON data or a Period, never a float, not {raw!r}",
                line,
            )
    elif isinstance(value, Method):
        kind, op = kind_of(key)
        raw, mark, legislation = value.fn, value.mark, value.legislation
        line = raw.__code__.co_firstlineno
    elif isinstance(value, Forbid):
        kind, raw, op, legislation = "forbid", value, value.op, value.legislation
        action = f"{op}.{value.each}" if value.each else op
        if load.codex.facts is not None and action not in load.codex.facts.actions:
            refuse(
                (
                    f'{key}: each="{value.each}" names no list of {op}: the fact schema has no {action}'
                    if value.each
                    else f"{key}: the fact schema has no facts for {op}"
                ),
                line,
            )
    elif isinstance(value, float):
        refuse(f"{key}: floats are not allowed in a chapter", line)
    elif isinstance(value, type):
        refuse(
            f"{key}: no nested classes in a chapter", line_of(load.text, f"class {key}")
        )
    elif hasattr(value, "__code__"):
        kind, op = kind_of(key)
        raw, line = value, value.__code__.co_firstlineno
    elif is_data(value):
        kind, raw = "setting", value
    else:
        refuse(
            f"{key}: a member is a method, a setting or a forbid, not {type(value).__name__}",
            line,
        )
    if kind in METHODS and raw.__name__ != key:
        # The checkers read a method's code under its own name (a hook's event is the second parameter of an
        # on_<op> function), and the runtime runs it under the member's: they must be one name.
        refuse(
            f"{key}: a method is defined under its own name, not {raw.__name__}", line
        )
    if kind in ("hook", "guard", "compute") and not op:
        refuse(
            f"{key} names no operation: a {kind} is on_<operation>, check_<operation> or compute_<operation>",
            line,
        )
    if op in RESERVED:
        refuse(
            f"{key}: {op} is reserved; no chapter may hook, guard or forbid it", line
        )
    if op in NEWLY_HOOK_ONLY and kind == "guard" and load.codex.installed:
        load.codex.ignored.append(
            {"file": load.file, "method": key, "error": f"{op} can be hooked only: this guard does not run"}
        )
    elif op in HOOK_ONLY and kind != "hook":
        refuse(
            f"{key}: {op} can be hooked only; no chapter may guard or forbid it", line
        )
    if (
        op is not None
        and load.codex.operations is not None
        and op not in load.codex.operations
    ):
        refuse(f"{key} must name a GGG operation: {op!r} is not one", line)
    if kind == "compute" and mark == EXTENSION:
        refuse(
            f"{key}: a compute_ method cannot be an extension; merging what layers compute is not defined",
            line,
        )
    if legislation is not None and type(legislation) is not str:
        refuse(
            f'{key}: legislation="..." is a string, not {type(legislation).__name__}',
            line,
        )
    # A forbid applies whatever its name, so it cites its provision as a public member does.
    if (not key.startswith("_") or kind == "forbid") and not load.own and legislation is None:
        refuse(
            f'{key} needs legislation="...": {load.source} is not the realm\'s own layer',
            line,
        )
    if kind == "setting":
        raw = freeze(raw)
    return Member(key, kind, raw, mark, legislation, check, load, line)


def _rule(member, upper, refuse):
    """What the layer above allows for this name (the table of layered-codex.md §4.1)."""
    name, line = member.name, member.line
    if upper.kind == "forbid":
        refuse(
            f"{name} is a forbid of {upper.file}{upper.cited}: forbids are never overridable",
            line,
        )
    if upper.mark == FIXED:
        refuse(f"{name} is fixed by {upper.file}{upper.cited}", line)
    if name.startswith("_"):
        # A private name is the layer's own: its methods, a fixed one included, call it as that layer wrote it.
        refuse(f"{name} is private to {upper.file}: a lower layer cannot define it", line)
    if member.category != upper.category:
        refuse(
            f"{name} is a {upper.category} in {upper.file}{upper.cited}: a lower layer cannot make it a {member.category}",
            line,
        )
    if upper.mark == EXTENSION:
        if member.mark not in (None, EXTENSION):
            refuse(
                f"{name} is an extension of {upper.file}{upper.cited}: a lower layer adds to it and cannot mark it {member.mark}",
                line,
            )
        member.mark = EXTENSION
        if member.kind == "setting":
            try:
                member.value = freeze(merge(upper.value, member.value))
            except LegislationError as e:
                refuse(f"{name} extends {upper.file}{upper.cited}: {e}", line)
    elif member.mark == EXTENSION:
        # upper is overridable (or unmarked): a lower layer may lock it fixed, never turn it into an extension.
        refuse(
            f"{name} is overridable in {upper.file}{upper.cited}: a lower layer may lock it fixed, not make it an extension",
            line,
        )


def _install(member):
    """What the class attribute becomes: the value, the forbid, the method, or the extension runner."""
    if member.kind in METHODS:
        return (
            extend(member.name, member.kind)
            if member.mark == EXTENSION
            else bound(member.value, member.source, member.kind == "hook")
        )
    return member.value


class Chapter(metaclass=ChapterMeta):
    """The base of the top layer's chapter in every subject matter, and the ``self`` API every chapter has.

    A chapter changes nothing itself: ``self.ggg.<op>(**args)`` queues GGG operation ``<op>`` as an
    effect. ``self.deny(reason)`` is a guard's refusal. ``self.legislation.<d>`` and ``self.layer.<d>``
    reach a declared subject matter (layered-codex.md §4.4). ``self.calendar`` is the realm's calendar, and
    ``self.local_day(at)`` the realm's local day of a timestamp.
    """

    uses = ()

    def __init__(self, context):
        object.__setattr__(self, "__context__", context)

    def __setattr__(self, name, value):
        """A chapter writes nothing on self. One instance runs every layer's code of a subject matter in a call, so a
        value stored by one layer would change what another reads, the code of a layer above that is ``fixed`` included.
        """
        raise LegislationError(
            f"self.{name}: a chapter stores nothing on self, the instance is shared by the layers of a call"
        )

    def __delattr__(self, name):
        raise LegislationError(
            f"self.{name}: a chapter deletes nothing on self, the instance is shared by the layers of a call"
        )

    @property
    def ggg(self):
        return GGG(self.__context__.effects)

    def deny(self, reason):
        return Denial(reason)

    def now(self):
        """The current time, a UTC timestamp, as the realm supplies it."""
        return self.__context__.now

    def local_day(self, at):
        """The realm's local day of UTC timestamp ``at``, as ``YYYY-MM-DD``: the day a working-day count starts
        from (layered-codex.md §4.5, §5.2). The realm computes it from its own time zone.
        """
        if self.__context__.local_day is None:
            raise LegislationError(
                "this context has no local day: the realm supplies it"
            )
        return self.__context__.local_day(at)

    def realm_read(self, op, **args):
        """The reply of read operation ``op``, one that ``acts`` lists: only in a hook of the realm's own layer."""
        if self.__context__.read is None:
            raise LegislationError("this context reads no operation: the realm supplies it")
        return Args(self.__context__.read(op, plain(args)))

    def approved_by(self, department):
        """Whether the current operation carries ``department``'s approval."""
        return department in self.__context__.approvals

    @property
    def calendar(self):
        return self.__context__.codex.calendar

    @property
    def legislation(self):
        return SubjectMatters(self, "legislation")

    @property
    def layer(self):
        return SubjectMatters(self, "layer")

    def running_layer(self):
        """The source whose method is running: its ``uses`` and its view of other subject matters apply."""
        layers = self.__dict__.get("__layers__")
        return layers[-1] if layers else type(self).__source__


# Names a chapter may not define: the self API.
API = tuple(k for k in vars(Chapter) if not k.startswith("__") and k != "uses")
