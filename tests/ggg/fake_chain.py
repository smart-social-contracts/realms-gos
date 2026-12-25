"""Stand-in for ``chain`` in unit tests: a clock, a caller, controllers and recorded calls.

Calls to other canisters are answered by a scripted peer (``peer``), or, for a canister that is not one, by
``state["replies"]``, a fixed reply per ``(canister, method)``. HTTPS outcalls are answered from ``state["web"]``
(``serve``); a URL nobody serves is a 404.

Each of these ends the realm's message, as it does in a canister (``end_message``).
"""

import hashlib
import json
from collections import namedtuple

from ic_python_db import Database

from core import surrogates
from core.candid import quote

ANONYMOUS = "2vxsx-fae"
SELF = "realm"
state = {}


class Trap(BaseException):
    """A canister trap: no except clause sees it."""


def reset():
    state.clear()
    state.update(caller=ANONYMOUS, controllers={"ctl"}, now=1_790_000_000, timers=[], calls=[], replies={}, peers={},
                 web={}, attached=[], balance=5_000_000_000_000)


def caller():
    return state["caller"]


def is_controller(principal):
    return principal in state["controllers"]


def is_principal(text):
    """Lower-case letters and digits in groups joined by dashes, at most 63 characters: the fixtures' names pass, a phrase
    with a space or a colon does not. Only the canister checks the checksum (tests/deployed)."""
    return (isinstance(text, str) and 0 < len(text) <= 63
            and all(g.isascii() and g.isalnum() and g == g.lower() for g in text.split("-")))


def is_canister(text):
    """Whether ``text`` names a canister: the realm itself, a scripted peer, a quarter it registered or its capital. The
    canister tells by the principal's class (core.principal.is_canister), which the fixtures' names do not have."""
    if text == SELF or text in state["peers"]:
        return True
    from ggg import Quarter, Realm

    realm = Realm["1"]
    return Quarter[text] is not None or bool(realm and text == realm.federation_realm_id)


def self_id():
    return SELF


def now():
    return state["now"] if state.get("pinned") is None else state["pinned"]


def pin(seconds):
    """As core.chain.pin: ``now`` reads ``seconds``, or the clock again with None."""
    state["pinned"] = seconds


def instructions():
    """Stands in for the instruction counter: a million more every time it is read."""
    state["instructions"] = state.get("instructions", 0) + 1_000_000
    return state["instructions"]


def candid_encode(text):
    """Stands in for Candid: the text itself, after the magic bytes."""
    return b"DIDL" + text.encode()


def candid_decode(data):
    """Candid text for ``data``: the text ``candid_encode`` stands in with, or, for a real binary message (what the
    realm encodes with its types, ggg_api.to_binary), the text the IC writes for it: fields by number, no types."""
    body = data[4:]
    try:
        text = body.decode()
    except UnicodeDecodeError:
        text = ""
    return text if text.startswith("(") else Binary(data).text()


class Binary:
    """A binary Candid message, read by the types it declares. Its principals are the test world's names, whose
    bytes are their letters (mirror.FakePrincipal)."""

    OPT, VEC, RECORD, VARIANT, NULL, NAT8 = -18, -19, -20, -21, -1, -5
    FIXED = {-5: 1, -6: 2, -7: 4, -8: 8, -9: 1, -10: 2, -11: 4, -12: 8}

    def __init__(self, data):
        assert data[:4] == b"DIDL", "not a Candid message"
        self.data, self.pos = data, 4
        self.table = [self.entry() for _ in range(self.unsigned())]

    def take(self, n):
        assert self.pos + n <= len(self.data), "the Candid message ends early"
        self.pos += n
        return self.data[self.pos - n:self.pos]

    def unsigned(self):
        n = shift = 0
        while True:
            byte = self.take(1)[0]
            n |= (byte & 0x7F) << shift
            shift += 7
            if not byte & 0x80:
                return n

    def signed(self):
        n = shift = 0
        while True:
            byte = self.take(1)[0]
            n |= (byte & 0x7F) << shift
            shift += 7
            if not byte & 0x80:
                return n - (1 << shift) if byte & 0x40 else n

    def entry(self):
        kind = self.signed()
        if kind in (self.OPT, self.VEC):
            return kind, self.signed()
        return kind, [(self.unsigned(), self.signed()) for _ in range(self.unsigned())]

    def text(self):
        types = [self.signed() for _ in range(self.unsigned())]
        out = "(" + ", ".join(self.value(t) for t in types) + ")"
        assert self.pos == len(self.data), "bytes left after the Candid message's values"
        return out

    def value(self, t):
        if t >= 0:
            kind, inner = self.table[t]
            if kind == self.OPT:
                return "opt " + self.value(inner) if self.take(1) == b"\x01" else "null"
            if kind == self.VEC and inner == self.NAT8:
                return 'blob "' + "".join(f"\\{b:02x}" for b in self.take(self.unsigned())) + '"'
            if kind == self.VEC:
                return "vec { " + "; ".join(self.value(inner) for _ in range(self.unsigned())) + " }"
            if kind == self.RECORD:
                return "record { " + "; ".join(f"{i} = {self.value(ft)}" for i, ft in inner) + " }"
            i, ft = inner[self.unsigned()]
            return f"variant {{ {i} }}" if ft == self.NULL else f"variant {{ {i} = {self.value(ft)} }}"
        if t in (self.NULL, -16):
            return "null"
        if t == -2:
            return "true" if self.take(1) == b"\x01" else "false"
        if t == -15:
            return quote(self.take(self.unsigned()).decode())
        if t == -24:
            self.take(1)
            return "principal " + quote(self.take(self.unsigned()).decode())
        if t in self.FIXED:
            n = int.from_bytes(self.take(self.FIXED[t]), "little", signed=t <= -9)
            return f"({n} : nat64)" if t == -8 else str(n)
        return str(self.unsigned() if t == -3 else self.signed())


def cycles():
    return state["balance"]


def memory():
    return 64 * 65536


def trap(message):
    raise Trap(message)


def set_timer(secs, cb):
    state["timers"].append((secs, cb))
    state["outbound"] = outbound() + 1


Failure = namedtuple("Failure", "kind message")


def rejects(message):
    """A peer's answer that fails the call: the canister rejects it with ``message``."""
    return Failure("reject", message)


def traps(message):
    """A peer's answer that fails the call: the canister traps while handling it, which its caller sees as a reject."""
    return Failure("trap", message)


class Peer:
    """A canister the realm calls, played by a test.

    ``replies`` maps a method name to what the peer answers: text or bytes, sent as they are; a dict or list, sent
    as JSON; a function of the argument returning any of these, to answer by what it was sent or to change over
    time; or ``rejects(...)`` and ``traps(...)``, which fail the call as the replica reports it to the realm. A method
    without a reply is rejected, as a canister that has no such method would. A wrong reply is just a reply the
    realm does not expect.

    ``calls`` holds what the peer was sent, ``(method, argument)`` in order. The argument is the Candid text for
    ``chain.call``, the text for ``chain.call_text`` and the args dict for ``chain.call_op``.
    """

    def __init__(self, cid, replies):
        self.cid, self.replies, self.calls = cid, dict(replies), []

    def answer(self, method, reply):
        self.replies[method] = reply
        return self

    def sent(self, method):
        """The arguments of the calls to ``method``, in order."""
        return [arg for m, arg in self.calls if m == method]

    def receive(self, method, arg):
        self.calls.append((method, arg))
        if method not in self.replies:
            self._fail(method, f"canister has no method '{method}'")
        reply = self.replies[method]
        if callable(reply):
            reply = reply(arg)
        if isinstance(reply, Failure):
            self._fail(method, f"Canister {self.cid} trapped explicitly: {reply.message}"
                       if reply.kind == "trap" else reply.message)
        return reply if isinstance(reply, (str, bytes)) else json.dumps(reply)

    def _fail(self, method, reason):
        raise Exception(f"{method} on {self.cid} failed: {reason}")  # the text chain.call raises on a rejected call


def peer(cid, **replies):
    """Script the canister ``cid``: the realm's calls to it go to the returned ``Peer`` from now on."""
    state["peers"][cid] = Peer(cid, replies)
    return state["peers"][cid]


def end_message():
    """In a canister the code after an inter-canister call or an HTTPS outcall, answered or rejected, runs in a new
    message, and ic-python-db empties its identity map when a new message starts. A row read before the call is then
    no longer the instance a load returns after it, and writing it puts back every field it read. Outside a canister
    nothing empties the map, so each await point here does, or the tests cannot see a handler that writes a stale row."""
    Database.get_instance().clear_registry()


def send(cid, method, recorded, given, default):
    """One call to another canister, which ends the message. ``recorded`` is what ``state["calls"]`` keeps and
    ``given`` what a peer is handed; a canister that is no peer answers with ``state["replies"]``, or ``default``."""
    state["calls"].append((cid, method, recorded))
    state["outbound"] = outbound() + 1
    try:
        if cid in state["peers"]:
            return state["peers"][cid].receive(method, given)
        reply = state["replies"].get((cid, method), default)
        if isinstance(reply, Exception):
            raise reply
        return reply
    finally:
        end_message()


def outbound():
    """As core.chain.outbound: the calls to other canisters, HTTPS outcalls and timers made; it only grows."""
    return state.get("outbound", 0)


def call(cid, method, candid="()", cycles=0):
    state["attached"].append((cid, method, cycles))
    return send(cid, method, candid, candid, raw_rand() if (cid, method) == ("aaaaa-aa", "raw_rand") else "()")
    yield


def call_encoded(cid, method, arg, cycles=0):
    """chain.call_encoded: the call kept, and handed to a peer, as the text the IC writes for ``arg``."""
    state["attached"].append((cid, method, cycles))
    text = candid_decode(arg)
    return send(cid, method, text, text, "()")
    yield


def raw_rand():
    """The management canister's randomness: 32 bytes, different at every call, the same in every run of a test."""
    state["drawn"] = state.get("drawn", 0) + 1
    return blob(hashlib.sha256(f"raw_rand {state['drawn']}".encode()).digest())


def blob(data):
    return '(blob "' + "".join(f"\\{b:02x}" for b in data) + '")'


def call_text(cid, method, arg=None):
    if cid == SELF and method == "hook_effects":
        return (yield from own_hook_effects(arg))
    return replied(send(cid, method, arg, arg, ""), cid, method)
    yield


def replied(reply, cid, method):
    """What ``chain`` makes of a reply in text: one whose JSON holds a lone surrogate fails the call."""
    return surrogates.refuse_reply(reply, cid, method) if isinstance(reply, str) else reply


def own_hook_effects(effects):
    """The realm's own ``hook_effects`` (main.py), called by the realm: a message of its own, between the caller's
    message that calls it and the one that resumes after it. A trap in it, which ends only that message, is the reject
    its caller sees, as ``Peer`` makes of a peer's."""
    from core import legislation

    state["calls"].append((SELF, "hook_effects", effects))
    state["outbound"] = outbound() + 1
    caller, state["caller"] = state["caller"], SELF
    end_message()
    try:
        return (yield from legislation.hook_effects(effects))
    except Trap as t:
        raise Exception(f"hook_effects on {SELF} failed: Canister {SELF} trapped explicitly: {t}")
    finally:
        state["caller"] = caller
        end_message()


def call_op(cid, name, args):
    """Run operation ``name`` on another realm. ``state["calls"]`` records ``(cid, name, json)``, like call_text. A peer
    is handed ``args`` itself; a canister that is no peer answers with ``state["replies"][(cid, name)]``, or with the
    empty text if there is none."""
    return replied(send(cid, name, json.dumps(args), args, ""), cid, name)
    yield


def serve(url, body, status=200):
    """Answer the realm's HTTPS outcalls for ``url`` with ``body`` (bytes); serve it again to change the bytes. A
    ``rejects(...)`` fails the call, as a server that cannot be reached does."""
    state["web"][url] = body if isinstance(body, Failure) else (status, body)


def http_get(url, max_bytes):
    """An HTTPS outcall, answered from ``serve``, which ends the message; recorded in ``state["calls"]`` as
    ``("https", url, max_bytes)``."""
    state["calls"].append(("https", url, max_bytes))
    state["outbound"] = outbound() + 1
    end_message()
    answer = state["web"].get(url, (404, b"not found"))
    if isinstance(answer, Failure):
        raise Exception(f"GET {url} failed: {answer.message}")
    status, body = answer
    if len(body) > max_bytes:  # the replica refuses a reply above max_response_bytes before the canister sees it
        raise Exception(f"GET {url} failed: the reply is above {max_bytes} bytes")
    return status, body
    yield
