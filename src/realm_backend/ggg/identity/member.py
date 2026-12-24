from ic_python_db import Integer, String

from core.db import Row


class Member(Row):
    __alias__ = "id"
    id = String()  # principal
    status = String(default="active", indexed=True)  # active | inactive | suspended | banned
    joined_at = Integer(default=0)
    # The second the member last became active again, after being inactive or suspended; 0 if never. A vote that opened
    # before then does not count them (api.proposals.in_electorate).
    active_since = Integer(default=0)
