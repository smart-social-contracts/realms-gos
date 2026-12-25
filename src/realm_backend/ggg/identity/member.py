from ic_python_db import Integer, String

from core.db import Row


class Member(Row):
    __alias__ = "id"
    id = String()  # principal
    status = String(default="active", indexed=True)  # active | inactive | suspended | banned
    status_reason = String(default="")  # why the status was set, in the words of who set it ("debt"); "" when unsaid
    joined_at = Integer(default=0)
