import builtins
import json
import sys

from core import chain
from core import ranges
from core import sdk
from core.db import Fail
from core.op import dispatch, ops, run

try:
    import _basilisk_sandbox
except ImportError:  # unit tests: no subinterpreters, hooks run in a fresh namespace instead
    _basilisk_sandbox = None

NATIVE = _basilisk_sandbox is not None  # whether subinterpreters exist here (the canister), or the fallbacks run
BUDGET = 10_000_000  # bytecode instructions per call, metered by the sandbox (deterministic)
MAX_ACTIONS = 32  # _basilisk_sandbox traps on a longer allow-list
LOADER = ("import sys\n_sdk = type(sys)('ggg_sdk')\nexec(compile(%r, 'ggg_sdk.py', 'exec'), _sdk.__dict__)\n"
          "sys.modules['ggg_sdk'] = _sdk\n" % sdk.SOURCE)


class Spent(RuntimeError):
    """A call into a ``Resident`` failed because its budget is spent: every later call fails too, until it is
    replaced."""


def is_spent(error):
    """Whether ``error``, the text of a failed sandbox call, is the meter ending it. basilisk's meter ends a call in
    one of two ways, and only their text crosses the boundary: ``BudgetExceeded: instruction budget (N) exhausted``,
    or, when the budget runs out while an ``except`` body runs, 100,000 instructions later, ``RuntimeError:
    instruction budget (N) exhausted; sandbox terminated after grace period``, which names no BudgetExceeded
    (realms-gos#670). Either leaves the meter past the budget for good. A chapter that raises the same text only costs
    its own call a reload."""
    return "instruction budget (" in error and ") exhausted" in error


def module_source(name):
    """The source text of the bundled module ``name``, and whether it is a package. Neither runs the module.

    The canister keeps every bundled module's source on its lazy module object (never read an attribute of one: that
    would compile and run it); on a laptop the source is read from the file."""
    module = sys.modules.get(name)
    if module is None:  # a laptop, before the module was imported
        __import__(name)
        module = sys.modules[name]
    source = vars(module).get("_bsrc")
    if source is None:
        with open(module.__file__) as f:
            source = f.read()
    return source, "__path__" in vars(module)


def module_sources(package):
    """``{name: (source, is_package)}`` of ``package``, its parents and everything bundled under it: what a
    subinterpreter needs to import the package from text, as it has no path to import from."""
    names = {n for n in sys.modules if n == package or n.startswith(package + ".")}
    if len(names) <= 1:  # a laptop, before the submodules were imported: they are files
        import pkgutil

        __import__(package)
        names = {package} | {m.name for m in pkgutil.walk_packages(sys.modules[package].__path__, package + ".")}
    parents = {n.rpartition(".")[0] for n in names} - {""}
    return {name: module_source(name) for name in sorted(names | parents)}


class Resident:
    """A subinterpreter kept open across calls: ``program`` runs once at spawn, then ``call(fn, **kwargs)`` runs
    its top-level functions with plain data in and out, until ``close``. Inside, ``rpc(action, **kw)`` reaches
    ``rpc(action, kw)`` here for the actions in ``allowed``. The budget is per spawn, cumulative over the calls:
    a call that exhausts it raises ``Spent``, and so does every later call.

    Without ``_basilisk_sandbox`` (unit tests), the same program runs in a fresh namespace, unmetered."""

    def __init__(self, program, rpc, allowed=(), budget=BUDGET):
        self.handle = self.space = None

        def handler(_, action, kw):
            return plain(rpc(action, plain(kw)))

        if _basilisk_sandbox is None:

            def ask(action, **kw):  # as the native boundary does: the host's error crosses as text, in a RuntimeError
                try:
                    return handler(None, action, kw)
                except Exception as e:
                    raise RuntimeError(f"rpc failed: {e}")

            self.space = {"__name__": "__sandbox__", "__builtins__": dict(vars(builtins), rpc=ask)}
            exec(compile(program, "sandbox.py", "exec"), self.space)
            return
        digest = _basilisk_sandbox.sha256(program)
        _basilisk_sandbox.approve_hash(digest)
        try:
            self.handle = _basilisk_sandbox.spawn_subinterpreter(program, digest, "", tuple(allowed), handler, budget)
        finally:
            _basilisk_sandbox.revoke_hash(digest)

    def call(self, fn, **kwargs):
        """``fn(**kwargs)`` inside; raises RuntimeError with the error's text when the call itself fails, ``Spent``
        when it failed on the spent budget."""
        try:
            return self._call(fn, kwargs)
        except RuntimeError as e:
            if is_spent(str(e)):
                raise Spent(str(e)) from None
            raise

    def _call(self, fn, kwargs):
        if self.space is not None:
            try:
                return plain(self.space[fn](**plain(kwargs)))
            except Exception as e:
                raise RuntimeError(f"sandboxed call raised: {type(e).__name__}: {e}")
        return plain(_basilisk_sandbox.call_in_subinterpreter(self.handle, fn, plain(kwargs)))

    def close(self):
        if self.handle is not None:
            _basilisk_sandbox.close_subinterpreter(self.handle)
        self.handle = self.space = None


def sha256(text):
    if _basilisk_sandbox is not None:
        return _basilisk_sandbox.sha256(text)
    import hashlib  # not in the canister's stdlib

    return hashlib.sha256(text.encode()).hexdigest()


def sha256_of_bytes(data):
    """The hex SHA-256 of ``data``, bytes, hashed natively in the canister (its argument is read as bytes)."""
    if _basilisk_sandbox is not None:
        return _basilisk_sandbox.sha256(data)
    import hashlib  # not in the canister's stdlib

    return hashlib.sha256(data).hexdigest()


def plain(value):
    """``value`` as plain data, as everything crosses the sandbox either way: a hook's or an extension's arguments and
    result, and an effect's arguments and the reply it gets. A number that is not finite (NaN or an infinity) does
    not cross: no record keeps one (core.ranges.non_finite)."""
    out = json.loads(json.dumps(value))
    where = ranges.non_finite(out)
    if where is not None:
        raise Fail(f"{where} is a number that is not finite (NaN or an infinity): what crosses the sandbox is finite")
    return out


# What an effect that acts as the realm, a legacy codex's or one of a chapter's ``acts``, never does: link the realm to
# another, join or leave a federation, or publish its record (api.links), and install, activate, restore or remove a
# codex, its own rules included. Only a vote may, and a codex can file the proposal.
VOTED = ("codex_install", "codex_activate", "codex_revert", "codex_revert_fast", "codex_uninstall",
         "sync_source_add", "sync_source_remove", "follower_accept", "follower_remove", "legislation_release_publish",
         "membership_add", "membership_remove", "member_realm_accept", "member_realm_remove",
         "quarter_join_federation", "quarter_secede", "quarter_register", "quarter_deregister")


def execute(source, fn, kwargs, rpc, allowed=()):
    """Call ``fn(**kwargs)`` of ``source`` in a fresh subinterpreter and return its plain-data result.

    Inside, ``rpc(action, **kw)`` calls ``rpc(action, kw)`` here, for the actions in ``allowed``.
    """
    if _basilisk_sandbox is None:
        return plain(local(source, fn, plain(kwargs), rpc))
    text = LOADER + source
    digest = _basilisk_sandbox.sha256(text)
    _basilisk_sandbox.approve_hash(digest)

    def handler(_, action, kw):
        return plain(rpc(action, plain(kw)))

    handle = None
    try:
        handle = _basilisk_sandbox.spawn_subinterpreter(text, digest, "", tuple(allowed), handler, BUDGET)
        out = _basilisk_sandbox.call_in_subinterpreter(handle, fn, plain(kwargs))
    finally:  # a call that fails is often caught (a hook's failure is recorded, it does not trap): the table of 8
        try:  # subinterpreter handles is the canister's, so one left open for each is a denial of service for the rest
            if handle is not None:
                _basilisk_sandbox.close_subinterpreter(handle)
        finally:
            _basilisk_sandbox.revoke_hash(digest)
    return plain(out)


def local(source, fn, kwargs, rpc):
    """The same call in a fresh namespace, with ``ggg_sdk`` and ``rpc`` provided the same way."""
    module = type(sys)("ggg_sdk")
    env = dict(vars(builtins), rpc=lambda action, **kw: plain(rpc(action, plain(kw))))
    env["__import__"] = lambda name, *a, **k: module if name == "ggg_sdk" else builtins.__import__(name, *a, **k)
    module.__dict__["__builtins__"] = env
    exec(compile(sdk.SOURCE, "ggg_sdk.py", "exec"), module.__dict__)
    space = {"__name__": "codex", "__builtins__": env}
    exec(compile(source, "hooks.py", "exec"), space)
    return space[fn](**kwargs)


# What becomes of the effects a hook returns (``call``): applied, as the realm with codex authority; dropped, for a hook
# that answers the realm a question, each reported as not applied while its answer stands; or refused, for a function
# that only answers, which fails if it queues one.
EFFECTS = ("apply", "drop", "refuse")


def call(source, fn, args, context, declared, effects="apply"):
    """Run a codex hook, then do with the effects it returned what ``effects`` says (``EFFECTS``): ``apply`` them, as the
    realm with codex authority; ``drop`` them, each reported as not applied; or ``refuse`` them: a function that queues
    one fails, and none is applied.

    A generator: an effect may call other canisters. Returns ``{ok, result, effects}`` with one
    ``{op, ok, ...}`` per effect, or ``{ok: false, error}`` when the hook itself failed.
    """
    reads = readable(declared)
    envelope = execute(source, fn, {"args": args, "context": context},
                       lambda action, kw: read(action, kw, declared), reads)
    if not envelope["ok"]:
        return envelope
    from core import legislation

    if effects not in EFFECTS:
        raise ValueError(f"effects is one of {', '.join(EFFECTS)}")
    if effects == "refuse" and envelope["effects"]:
        return {"ok": False, "error": f"{fn} asks for {envelope['effects'][0][0]}: it only answers"}
    results = []
    for name, kwargs in envelope["effects"]:
        if effects == "drop":
            results.append({"ok": False, "error": f"{fn} answers a question, and changes nothing: its effects are not "
                                                  "applied"})
            continue
        # Each reply as a record keeps it, without its operation's secrets, in what the hook returns, in the
        # effects it reports and in a later effect's arguments alike.
        results.append(legislation.kept(name, (yield from apply(name, resolve(kwargs, results), declared, legacy=True))))
    return {"ok": True, "result": resolve(envelope["result"], results),
            "effects": [{"op": e[0], **r} for e, r in zip(envelope["effects"], results)]}


def readable(declared):
    """The declared operations a hook may call for data; the rest it returns as effects."""
    return [a for a in declared if ops().get(a, {}).get("read")]


def read(action, args, declared):
    """What a hook reads through ``action``, a read it declared: the operation's reply as VIEWS shows its rows
    (legislation.shown_reply), as a layered chapter's reads show them. A read whose rows VIEWS does not show is
    refused."""
    from core import legislation

    if not ops().get(action, {}).get("read"):
        raise Fail(f"{action} is not a read operation: return it as an effect")
    viewed = legislation.codex_reads(action)
    if not viewed and legislation.realms_own(action):
        raise Fail(f"a codex does not read {action}: it reads GGG's entities as the realm's views show them")
    reply = json.loads(run(dispatch(action, json.dumps(args), origin="codex", signer=chain.self_id(),
                                    declared=declared)))
    return legislation.shown_reply(action, reply) if viewed else reply


def apply(name, args, declared, legacy=False):
    """Run ``name`` as the codex (origin ``codex``, the realm as signer); ``legacy`` marks a legacy codex's effect,
    which acts for the realm where a layered codex's holds nothing (core.op.Call), except in what takes the realm's
    vote (``VOTED``) and its time zone, which no codex sets (GGG I-ADM-4; the layered runtime refuses it too)."""
    from core import legislation

    refused = legislation.refused_effect(name, args)
    if refused:
        return {"ok": False, "error": refused}
    if legacy and name in VOTED:
        return {"ok": False, "error": f"{name} takes the realm's vote, which no codex holds"}
    if legacy and legislation.sets_timezone(name, args):
        return {"ok": False, "error": "a codex never sets a time zone"}
    reply = yield from dispatch(name, json.dumps(args), origin="codex", signer=chain.self_id(), declared=declared,
                                legacy=legacy)
    return json.loads(reply)


def resolve(value, results):
    """Replace ``$eff:<n>:<key>`` references with ``results[n][key]``, when that is a plain value (text, a number, a
    flag): the id an earlier effect made, its status. A list or a record stays out of later effects."""
    if isinstance(value, dict):
        return {k: resolve(v, results) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve(v, results) for v in value]
    if isinstance(value, str) and "$eff:" in value:
        out, at = [], 0
        while True:
            start = value.find("$eff:", at)
            if start < 0:
                return "".join(out) + value[at:]
            ref, end = reference(value, start + 5)
            v = results[ref[0]].get(ref[1]) if ref and ref[0] < len(results) and isinstance(results[ref[0]], dict) \
                else None
            out.append(value[at:start] + (str(v) if isinstance(v, (str, int, float, bool)) else value[start:end]))
            at = end
    return value


REF_DIGITS = 4  # an effect's number in a reference: at most this many ASCII digits (a hook queues far fewer effects)


def reference(text, at):
    """The ``(n, key)`` of the reference ``$eff:<n>:<key>`` whose ``<n>`` starts at ``at`` in ``text``, and where it
    ends: ``n`` of at most REF_DIGITS ASCII digits, ``key`` whole, ASCII letters, digits and ``_``. None and the end
    of ``$eff:`` for anything else, which stays as it is written."""
    end = at
    while end < len(text) and "0" <= text[end] <= "9":
        end += 1
    if end == at or end - at > REF_DIGITS or end >= len(text) or text[end] != ":":
        return None, at
    key_at = end = end + 1
    while end < len(text) and (text[end].isascii() and text[end].isalnum() or text[end] == "_"):
        end += 1
    return ((int(text[at:key_at - 1]), text[key_at:end]), end) if end > key_at else (None, at)
