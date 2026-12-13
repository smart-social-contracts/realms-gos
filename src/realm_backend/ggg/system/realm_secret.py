from ic_python_db import String

from core.db import Row


class RealmSecret(Row):
    """A key the realm drew for itself and gives to nobody: realm_export refuses it."""
    __alias__ = "id"
    id = String()
    value = String(default="")  # hex
