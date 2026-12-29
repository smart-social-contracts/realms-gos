"""The join screen: what people read and accept before they join, as the realm's host sets it (core.legal_texts).

The realm keeps its own copy, and so does each of its quarters: the settings a capital sends carry the text's checksum
(api.quarters), and a quarter that holds another text reads the capital's once, with ``join_screen``. A realm without one names its
marketplace, which has the standard join screen (marketplace_backend, core.legal_texts); the join page reads it there."""
from api import quarters, setup
from core import chain, legal_texts
from core.db import Fail, put
from core.op import op
from ggg import LegalText, Realm


class Rows:
    """The realm's database as the map core.legal_texts keeps its texts in."""

    def get(self, key):
        row = LegalText["id", key]
        return row.value if row else None

    def insert(self, key, value):
        put(LegalText["id", key] or LegalText(id=key), value=value)


legal_texts.init_legal_texts(Rows())


def checksum():
    """The SHA-256 of the text in use, "" for none."""
    return legal_texts.last_change("join").get("sha256", "")


def keep(text):
    """Make ``text`` the realm's join screen, and tell its quarters if it is another one. Returns the change."""
    before = checksum()
    try:
        stored = legal_texts.set_legal_text("join", text, chain.now())
    except ValueError as e:
        raise Fail(str(e))
    if stored["sha256"] != before:
        quarters.push_settings()
    return stored


@op(None, read=True, public=True)
def join_screen(c, args):
    """What people read and accept before they join: its ``text``, the same as ``blocks`` to draw, and its ``changes``, the
    oldest first, each with the second it was made (``set_at``) and the ``sha256`` of the text from then on. A realm without a
    text gives its ``marketplace``, whose ``get_legal_text`` has the standard one; without either there is nothing to accept."""
    own = legal_texts.get_legal_text("join")
    return own if own["text"] else {**own, "marketplace": Realm["1"].marketplace_canister_id or ""}


@op("realm.host", private=("text",))
def host_join_screen(c, args):
    """The host's ``text`` for the join screen, at any time, as Google Docs gives it with "Copy as Markdown": a title (``# ``),
    one line to tick (``☐ ``) and optionally the button's words (``Button: ``). The quarters take it from their capital, so
    it is set there. Returns ``set_at`` and ``sha256``. Casals sets it with ``set_join_screen`` (main.py)."""
    setup.hosted(c)
    if quarters.federated():
        raise Fail(f"a quarter takes its join screen from the capital: set it on {quarters.capital()}")
    if not isinstance(args["text"], str):
        raise Fail("text is a text")
    return keep(args["text"])


def take(digest):
    """On a quarter, the capital's join screen when its checksum, ``digest``, is not that of the text held here; a capital
    without one changes nothing. Returns the error, "" when the text is the capital's. A generator."""
    if digest in ("", checksum()):
        return ""
    try:
        reply = yield from quarters.ask(quarters.capital(), "join_screen", {})
        if not reply.get("ok"):
            raise Fail(reply.get("error"))
        legal_texts.set_legal_text("join", reply["text"], chain.now())
    except Exception as e:  # noqa: BLE001  chain.call raises for a capital that cannot be reached
        return f"the capital {quarters.capital()} did not give its join screen: {e}"
    return ""
