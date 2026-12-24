"""Reading an ICRC-3 ledger's log of blocks (``icrc3_get_blocks``): the capital looks up the block a quarter names for
its sweep (api.sweeps.shown), and a quarter looks for a sweep whose answer was lost (api.sweeps.sent_before)."""

from core import candid, chain, principal
from core.db import Unavailable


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
    (``{"owner", "subaccount"}``), with ``memo``."""
    tx = block.get("tx") if isinstance(block, dict) else None
    if not isinstance(tx, dict) or (tx.get("op") or block.get("btype")) not in ("xfer", "1xfer"):
        return False
    return (tx.get("amt") == amount and tx.get("memo") == memo and is_account(tx.get("from"), sender, ...)
            and is_account(tx.get("to"), to["owner"], to.get("subaccount")))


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
