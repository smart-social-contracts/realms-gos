from ic_python_db import String

from core.db import Row


class CensusRecord(Row):
    """On a capital: one record of the realm's census that a registration letter was made for (core.letters). The record
    itself, a name or a number, is never kept: only its fingerprint."""
    __alias__ = "id"
    id = String()  # the fingerprint (core.letters.fingerprint)
    invite = String(default="", indexed=True)  # the one letter in force: its Invite
    user = String(indexed=True)  # the member who joined with a letter of it, None until then
    quarter = String(default="")  # the realm canister they joined
