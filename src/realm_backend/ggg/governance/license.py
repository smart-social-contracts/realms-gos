from ic_python_db import Integer, ManyToOne, String

from core.db import Json, Row


class License(Row):
    """GGG's Entitlement (a permit, a school place, a benefit), under the name its rows were stored with before GGG 0.3.1
    renamed it: a class of another name would not find them."""

    __alias__ = "id"
    id = String()
    kind = String(default="")  # court | business | professional | health | education | ...
    holder = String(indexed=True)  # "Organization:clinic-b", "User:dr-ana" or "Human:H-3", a dependant
    by = String(default="")  # who applied: "User:<principal>"; "" for one filed before 0.8.3, by its holder
    subject = String(default="")  # what it is about, in clear and with no personal data, for whoever routes it
    issued_by = ManyToOne("Department", "licenses_issued")  # the department it is with, which decides and issues it
    assignee = String(default="")  # the member of that department who took it
    status = String(default="applied")  # applied | offered | active | rejected | suspended | revoked | expired
    applied_at = Integer(default=0)
    decision_due = Integer(default=0)  # from the Procedure of its kind, when one is defined: the end of that day
    issued_at = Integer(default=0)
    accept_by = Integer(default=0)  # the end of the last day to accept an offered one, from the Procedure's acceptance
    expires_at = Integer(default=0)
    evidence_ref = String(default="")
    conditions = Json({})
    land = String(default="")  # the parcel it is for, when it is for one
