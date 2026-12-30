"""How an invite is named: by its handle, which its operations (api.members) show and revoke it by, or by its id, which
the realm's own checks find it by too (core.it_team)."""

from core.db import NotFound

HANDLE = "IN-"


def handle(invite):
    """What an invite is shown and revoked by: the number of its row, which says nothing of its code. Its id, the
    code's digest, is the key a code is looked up by, and no reply gives it: a code a person chose could be tried
    against it."""
    return f"{HANDLE}{invite._id}"


def invite_named(key):
    """The invite ``key`` names: its handle, or its id (the code's digest), which a caller kept from before handles.
    Raises NotFound for none."""
    from ggg import Invite

    key = str(key or "")
    number = key[len(HANDLE):] if key.startswith(HANDLE) else ""
    invite = Invite.load(number) if number.isdigit() else Invite["id", key]
    if invite is None:
        raise NotFound(f"unknown Invite '{key[:80]}'")
    return invite
