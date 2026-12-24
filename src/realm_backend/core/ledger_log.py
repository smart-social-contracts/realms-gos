"""Reading an ICRC-3 ledger's log of blocks (``icrc3_get_blocks``): the capital looks up the block a quarter names for
its sweep (api.sweeps.shown), a quarter looks for a sweep whose answer was lost (api.sweeps.sent_before), and the
treasury for a payout whose answer was lost, before it gives the money back (api.treasury.transfer_revert). A reply
counts only when it says plainly what it holds: blocks that run on from where it was asked without a gap, each
readable. Anything else tells nothing, and the caller neither sends again nor gives back on it."""

from core import candid, chain, principal
from core.db import Unavailable

BLOCKS_A_CALL = 100
DRIFT = 300  # seconds a ledger's clock may be behind this canister's: blocks that much older may still be the transfer


def named(value):
    """The fields of a parsed record or variant by their Candid number: a decoder that does not know the names prints a
    number for each."""
    if not isinstance(value, dict):
        return {}
    return {candid.idl_hash(k) if isinstance(k, str) else k: v for k, v in value.items()}


ICRC3 = {candid.idl_hash(k): k for k in ("Map", "Array", "Blob", "Text", "Nat", "Int")}


class NoBlocks(Exception):
    """The ledger keeps no ICRC-3 log of its blocks."""


def ledger_block(ledger, index):
    """Block ``index`` of ``ledger`` by ICRC-3 (``icrc3_get_blocks``), as plain data (``plain``); None when the ledger
    does not show it: not in its log yet, archived, or an answer that says nothing. Raises NoBlocks for a ledger without
    ICRC-3, Unavailable for one that does not answer. A generator."""
    try:
        reply = yield from chain.call(ledger, "icrc3_get_blocks",
                                      f"(vec {{ record {{ start = {int(index)} : nat; length = 1 : nat }} }})")
    except Exception as e:  # noqa: BLE001  a reject
        if no_such_method(str(e)):
            raise NoBlocks()
        raise Unavailable(f"the ledger did not answer ({str(e)[:120]})")
    try:
        (result,) = candid.Reader(reply).args()
        for entry in named(result).get(candid.idl_hash("blocks")) or []:
            entry = named(entry)
            if entry.get(candid.idl_hash("id")) == int(index):
                return plain(entry.get(candid.idl_hash("block")))
    except Exception:  # noqa: BLE001  a hostile or unexpected answer shows nothing
        return None
    return None


def no_such_method(reject):
    """Whether ``reject`` says the canister has no such method ("has no update method", "has no query method"): a
    ledger without icrc3_get_blocks. Without ``re``, whose ``compile`` a canister lacks."""
    at = reject.find("has no ")
    return at >= 0 and "method" in reject[at:at + 30]


def plain(value, depth=0):
    """An ICRC-3 value as Python data: a Map as a dict, an Array as a list, a Blob as bytes, Text, Nat and Int as they
    are."""
    if depth > 32 or not isinstance(value, dict) or len(value) != 1:
        raise ValueError("not an ICRC-3 value")
    ((key, inner),) = value.items()
    kind = ICRC3.get(key if isinstance(key, int) else candid.idl_hash(key))
    if kind == "Map":
        return {str(e[0]): plain(e[1], depth + 1) for e in inner}
    if kind == "Array":
        return [plain(v, depth + 1) for v in inner]
    if kind is None:
        raise ValueError("not an ICRC-3 value")
    return inner


def is_account(value, owner, sub=None):
    """Whether ``value``, an ICRC-3 account (an Array of the owner's bytes and, optionally, the subaccount's), is the
    account ``sub`` (hex, None for the default one) of ``owner``; any of its accounts when ``sub`` is ``...``."""
    if not isinstance(value, list) or not 1 <= len(value) <= 2 or not all(isinstance(b, bytes) for b in value):
        return False
    if len(value[0]) > principal.MAX_BYTES or principal.text_of(value[0]) != owner:
        return False
    given = value[1] if len(value) == 2 else b""
    return sub is ... or given.ljust(32, b"\0") == (bytes.fromhex(sub) if sub else b"").ljust(32, b"\0")


def is_transfer(block, sender, to, amount, memo):
    """Whether ICRC-3 ``block`` is a transfer from one of ``sender``'s accounts of ``amount`` to the account ``to``
    (``{"owner", "subaccount"}``; None for any), with ``memo``."""
    tx = block.get("tx") if isinstance(block, dict) else None
    if not isinstance(tx, dict) or (tx.get("op") or block.get("btype")) not in ("xfer", "1xfer"):
        return False
    return (tx.get("amt") == amount and tx.get("memo") == memo and is_account(tx.get("from"), sender, ...)
            and (to is None or is_account(tx.get("to"), to["owner"], to.get("subaccount"))))


def log_length(ledger):
    """Where the ledger's ICRC-3 log stands: the index its next block takes; -1 for a ledger without ICRC-3, or one
    that does not answer. A generator."""
    try:
        reply = yield from chain.call(ledger, "icrc3_get_blocks", "(vec {})")
        (result,) = candid.Reader(reply).args()
        length = named(result).get(candid.idl_hash("log_length"))
    except Exception:  # noqa: BLE001  a reject, or an answer that says nothing
        return -1
    return length if type(length) is int and length >= 0 else -1


def blocks(ledger, start, length):
    """Blocks ``start`` to ``start + length`` of the ledger's log as ``(log_length, [(index, block)])``, each block as
    plain data; ``(log_length, None)`` when the reply does not hold them all from ``start`` on, without a gap, or holds
    one this reader cannot read. Raises NoBlocks for a ledger without ICRC-3, Unavailable for one that does not answer
    or says nothing. A generator."""
    try:
        reply = yield from chain.call(ledger, "icrc3_get_blocks",
                                      f"(vec {{ record {{ start = {int(start)} : nat; length = {int(length)} : nat }} }})")
    except Exception as e:  # noqa: BLE001  a reject
        if no_such_method(str(e)):
            raise NoBlocks()
        raise Unavailable(f"the ledger did not answer ({str(e)[:120]})")
    try:
        (result,) = candid.Reader(reply).args()
        fields = named(result)
        log = fields.get(candid.idl_hash("log_length"))
        entries = [named(e) for e in fields.get(candid.idl_hash("blocks")) or []]
    except Exception:  # noqa: BLE001  an answer that says nothing
        raise Unavailable("the ledger's answer says nothing")
    if type(log) is not int:
        raise Unavailable("the ledger's answer says nothing of its log")
    ids = [e.get(candid.idl_hash("id")) for e in entries]
    if ids != list(range(start, start + len(ids))) or len(ids) < min(length, max(0, log - start)):
        return log, None  # blocks it did not give from ``start`` on, archived or left out
    try:
        return log, [(index, plain(e.get(candid.idl_hash("block")))) for index, e in zip(ids, entries)]
    except Exception:  # noqa: BLE001  a block it cannot read
        return log, None


def search_back(ledger, since, match, most):
    """Look back through the ledger's log from its end for a block that ``match`` takes, until its blocks are older
    than ``since`` (seconds), less DRIFT. Returns its index; False once blocks older than that are reached, or the log's
    start, without it; None when the log cannot tell: a ledger without ICRC-3, one that does not answer, a part it does
    not give or that cannot be read, a block with no time, or more than ``most`` blocks to read. A generator."""
    end = yield from log_length(ledger)
    if end < 0:
        return None
    oldest, read = (since - DRIFT) * 1_000_000_000, 0
    while end > 0 and read < most:
        start = max(0, end - BLOCKS_A_CALL)
        try:
            _, entries = yield from blocks(ledger, start, end - start)
        except (NoBlocks, Unavailable):
            return None
        if entries is None or len(entries) != end - start:
            return None
        for index, block in reversed(entries):
            if match(block):
                return index
            ts = block.get("ts") if isinstance(block, dict) else None
            if type(ts) is not int:
                return None
            if ts < oldest:
                return False
        read, end = read + len(entries), start
    return False if end == 0 else None
