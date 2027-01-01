from ic_python_db import Boolean, Integer, String

from core.db import Row


class Token(Row):
    __alias__ = "id"
    id = String()  # symbol
    ledger = String(default="")
    indexer = String(default="")
    decimals = Integer(default=8)
    fee = Integer(default=0)
    # GGG 0.3.1: the decimals legislation counts the token in, at most ``decimals``. None, as every token registered
    # before 0.8.3 has it, is 2, the cent, which legislation rounded to before (api.treasury.rounding_of).
    rounding = Integer(default=None)
    active = Boolean(default=True)  # a token registered before 0.9.0 is active
