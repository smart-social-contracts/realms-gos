"""Registration letters: an invite whose code also verifies who the person is.

An office that keeps a census posts each person a letter with a code (identity_invite_create). Whoever joins with it
gets a verified identity of kind ``registry``, issued by the realm: the office vouched for them when it made the letter,
which is why making one is an act of office, and using one is not.

What the identity proves is that its holder had the letter sent to a person of the census, no more: whoever opens the
letter can use it.

One record of the census makes one member. The realm's capital makes every letter and counts its use (``CensusRecord``),
for its quarters too: a record has one letter in force, which another one cancels only when asked to replace it, and
once a member joined with it there are no more. The realm never keeps the record, only its fingerprint, which is also the identity's ``subject``.

An interim ahead of GGG's own rule, as core.verifiers is (smart-social-contracts/ggg#78).
"""

import hashlib

from core import chain, randomness
from core.db import Conflict, Fail, Forbidden, each, next_id
from ggg import CensusRecord, Human, Identity, Invite, Realm, RealmSecret

KIND = "registry"
LASTS = 15 * 86400  # how long a letter's code can be used, unless its office says otherwise
KEY = "census"  # the RealmSecret the fingerprints are made with


def normal(record):
    """``record``, the census's own id of a person, as it is fingerprinted: however it is spaced or capitalised."""
    text = "".join(str(record or "").split()).upper()
    if not text:
        raise Fail("record is the census's own id of the person the letter is for")
    return text


def fingerprint(record):
    """What the realm keeps of ``record``. Census ids are few enough to try them all, so a plain hash would give them
    away: the realm mixes in a key it drew for itself."""
    return hashlib.sha256(f"{RealmSecret[KEY].value}:{normal(record)}".encode()).hexdigest()


def draw_key():
    """Make the key if the realm has none. A generator whose call ends the message."""
    if not has_key():
        drawn = yield from randomness.draw()
        RealmSecret[KEY] or RealmSecret(id=KEY, value=drawn.hex())  # another letter may have made it meanwhile


def has_key():
    """Whether the realm ever made a letter."""
    return RealmSecret[KEY] is not None


def status(kept):
    """What became of the letter of ``kept``, a CensusRecord."""
    if kept.user:
        return "joined"
    invite = Invite["id", kept.invite]
    if invite.revoked:
        return "cancelled"
    return "lapsed" if chain.now() >= invite.expires_at else "waiting"


def issue(record, invite):
    """Put ``invite`` in force as the letter of ``record``, cancelling the one before."""
    kept = CensusRecord["id", record] or CensusRecord(id=record)
    if kept.invite:
        Invite["id", kept.invite].revoked = True
    kept.invite = invite


def refuse_second(record, replace):
    """Refuse another letter for ``record`` once a member joined with one, and, unless it is to ``replace`` it, while
    one that may be in the post still works."""
    kept = CensusRecord["id", record]
    if kept and kept.user:
        raise Conflict("a member already joined with the letter of this census record")
    if kept and status(kept) == "waiting" and not replace:
        raise Conflict("this census record has a letter that still works: replace it to cancel its code")


def of(invite):
    """The census record ``invite`` is the letter of, None for an ordinary invite."""
    return next(each(CensusRecord, "invite", invite.id), None)


def check(invite, principal):
    """Refuse ``principal`` the letter ``invite`` when they made it, or joined with another record's letter."""
    if of(invite) is None:
        return
    if invite.created_by == principal:
        raise Forbidden("you made this letter: another official makes yours")
    if next(each(CensusRecord, "user", principal), None):
        raise Conflict("you already joined with the letter of another census record")


def take(invite, principal, quarter):
    """``principal`` joins ``quarter`` with ``invite``: the fingerprint of the record it verifies, "" for an ordinary
    invite."""
    kept = of(invite)
    if kept is None:
        return ""
    kept.user, kept.quarter = principal, quarter
    return kept.id


def verify(user, record, verified_at=None):
    """Give ``user`` the verified identity of ``record``, once."""
    human = next(each(Human, "user", user), None) or Human(id=next_id(Human, "H"), user=user)
    if any(i.kind == KIND and i.subject == record for i in human.identities):
        return
    Identity(id=next_id(Identity, "ID"), human=human, kind=KIND, issuer=issuer(), status="verified",
             verified_at=verified_at or chain.now(), subject=record)


def issuer():
    """The realm that vouches: its capital, for a quarter."""
    realm = Realm["1"]
    return realm.federation_realm_id if realm.is_quarter and not realm.is_capital else chain.self_id()


def carried(user):
    """What a member's move to another quarter takes of their verified census record, {} when they have none."""
    human = next(each(Human, "user", user), None)
    held = next((i for i in (human.identities if human else []) if i.kind == KIND and i.subject
                 and i.status == "verified"), None)
    return {"record": held.subject, "verified_at": held.verified_at} if held else {}
