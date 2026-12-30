"""The realm's Email senders (realms-gos#893): the principals its settings name to send members' mail, usually one
sending program. They are not members, and they alone hold ``PERMISSION``.

``all`` does not cover ``PERMISSION``, and no profile, seat, permission row or power of attorney gives it: the list in
``Realm.email_senders`` is the only way to hold it (core.auth.permissions). A controller and the installing canister,
which hold ``all``, never do. The capital keeps the list in sync for its quarters (api.quarters.SYNCED)."""

# Read the mail queue, say what became of each mail, and fetch the senders' vetKey, which opens every member's address.
PERMISSION = "email.deliver"


def listed(principal):
    """Whether ``principal`` is one of the realm's Email senders."""
    from ggg import Realm

    realm = Realm["1"]
    return bool(realm) and any(s.get("principal") == principal for s in realm.email_senders or [])


def identity(epoch):
    """The vetKD identity the senders' key of ``epoch`` is derived for, as bytes. A member's key is derived for their
    principal (api.crypto), whose text never holds a colon, so no member can ever be handed this one."""
    return f"email-senders:{epoch}".encode()
