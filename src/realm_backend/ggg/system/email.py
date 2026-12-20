"""The storage of member email (api.email): data only. The realm keeps a member's address only encrypted, and never a
verification code."""

from ic_python_db import Boolean, Integer, String

from core.db import Row


class MemberEmail(Row):
    """A member's email address, on the canister that keeps the member. ``for_senders`` is encrypted for the identity
    ``email-senders:<epoch>``, which only the realm's Email senders can open, and ``own_copy`` for the member's own
    principal, so that Settings can show it. realm_export refuses these rows: ``code_hash`` would give the code away to
    whoever tried every code against it."""

    __alias__ = "id"
    id = String()  # the member's principal
    for_senders = String(default="")  # hex: vetKeys IBE ciphertext
    own_copy = String(default="")  # hex: vetKeys IBE ciphertext
    epoch = Integer(default=0, indexed=True)  # the epoch ``for_senders`` is encrypted for
    verified_at = Integer(default=0)  # seconds, UTC; 0 until the member typed the code mailed to the address
    enabled = Boolean(default=True)  # false: the member turned mail off
    bounced = Boolean(default=False)  # the senders could not deliver to the address; setting it again clears it
    code_item = String(default="")  # the EmailOut asking for the current code
    code_hash = String(default="")  # sha256 of "<code_item>:<code>", as the sender reported it
    code_expires = Integer(default=0)
    tries_left = Integer(default=0)
    asked_day = Integer(default=0)  # the day (UTC, days since 1970) of ``asked``
    asked = Integer(default=0)  # the codes the member asked for that day


class EmailOut(Row):
    """A mail waiting for the Email senders, other than a notice (those are read from the notifications themselves):
    a verification ``code`` or an admin's ``test`` mail to ``member``'s address, or a ``join`` link, whose recipient and
    invite code are in ``ciphertext``, encrypted for ``email-senders:<epoch>``. Deleted once a sender says what became
    of it."""

    __alias__ = "id"
    id = String()
    kind = String(default="")  # code | test | join
    member = String(default="", indexed=True)  # code and test
    ciphertext = String(default="")  # join: hex, {"to", "code"} as JSON
    epoch = Integer(default=0)  # join
    invite = String(default="")  # join: the Invite's id, the sha256 of its code
    at = Integer(default=0)


class EmailState(Row):
    """This canister's side of member email, one row ("1"): how far the senders have read the notifications, and what
    was counted against the daily caps on ``day``. Kept apart from the Realm row, which every write saves whole, the
    branding images with it."""

    __alias__ = "id"
    id = String(default="1")
    notices_after = Integer(default=0)  # the internal id of the last notification the senders have dealt with
    day = Integer(default=0)  # the day (UTC, days since 1970) the counts below are for
    joins = Integer(default=0)
    tests = Integer(default=0)
    keys = Integer(default=0)
