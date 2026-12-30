from ic_python_db import String

from core.db import Row


class LegalText(Row):
    __alias__ = "id"
    id = String()  # core.legal_texts names what each row holds
    value = String(default="")
