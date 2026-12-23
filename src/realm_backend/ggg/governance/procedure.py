from ic_python_db import Boolean, String

from core.db import Json, Row


class Procedure(Row):
    """How one kind of filing is handled, an application for an entitlement or a request; its id is that kind."""

    __alias__ = "id"
    id = String()
    initiated_by = String(default="")
    matter = String(default="")
    department = String(default="")  # where its filings go; "" for whoever routes filings to send each one on
    private_filer = Boolean(default=False)  # who filed is read only by the filer and the department
    decision_deadline = Json(None)  # a Period: {"count", "unit"} with unit day, working_day, month or year
    silence = String(default="")  # positive grants, negative refuses; "" when legislation says nothing
    acceptance = Json(None)  # a Period the holder has to accept a grant; None: a grant is active at once
    legislation = String(default="")
    facts = Json({})
