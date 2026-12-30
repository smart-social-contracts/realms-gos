"""Secrets nobody can foresee: drawn from the Internet Computer's own randomness (raw_rand), never from what a realm
knows, such as the time, its canister id or who asked."""

from core import candid, chain
from core.db import Fail
from core.signing import MANAGEMENT

SIZE = 32  # bytes one raw_rand gives
# Crockford's base 32: no I, L, O or U, which are misread on paper. 32 letters, so each byte picks one evenly.
LETTERS = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
CODE_LETTERS = 16  # 80 bits: too many to try, even for someone who holds the code's hash


def draw():
    """``SIZE`` random bytes. A generator whose call ends the message: draw before reading any row."""
    values = candid.Reader((yield from chain.call(MANAGEMENT, "raw_rand"))).args()
    if len(values) != 1 or not isinstance(values[0], bytes) or len(values[0]) != SIZE:
        raise Fail("the Internet Computer gave no randomness for a code: try again")
    return values[0]


def code():
    """A random code to print and type, such as ``7K2M-Q9XT-04HB-WZ5R``. A generator, as ``draw``."""
    drawn = yield from draw()
    letters = "".join(LETTERS[b % len(LETTERS)] for b in drawn[:CODE_LETTERS])
    return "-".join(letters[i:i + 4] for i in range(0, CODE_LETTERS, 4))
