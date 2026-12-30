from ic_python_db import OneToMany, String

from core.db import Json, Row


class Human(Row):
    __alias__ = "id"
    id = String()
    user = String(default="", indexed=True)  # "" for a person with no account of their own, such as a child
    date_of_birth = String(default="")
    h3_index = String(default="")
    identities = OneToMany("Identity", "human")
    # The ids of the guardian_of attributes that name this person, whatever their status: who acts for them is found
    # from these, since attributes are indexed by their own person and not by the person they name.
    guardian_attributes = Json([])
