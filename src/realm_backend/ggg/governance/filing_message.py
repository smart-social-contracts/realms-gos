from ic_python_db import Integer, String

from core.db import Row


class FilingMessage(Row):
    """A message on a filing (a Request, or an application for an entitlement), between its filer and the department it
    is with. ``body`` refers to an encrypted document whenever it carries personal data."""

    __alias__ = "id"
    id = String()
    filing = String(indexed=True)  # "Request:REQ-1" or "License:LIC-2"
    sender = String(default="")  # GGG's ``from``: the filer's Ref, or "Department:<id>"
    author = String(default="")
    body = String(default="")
    reply_by = Integer(default=0)  # the end of the day the filer is asked to answer by; 0 for none
    at = Integer(default=0)
