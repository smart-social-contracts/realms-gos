"""Backend of __EXTENSION_NAME__.

The realm runs it in a subinterpreter, so it can import only CPython's frozen and builtin modules (no ``json``).
The realm calls a function with the page's arguments as keywords and returns its result, which must be plain data
(text, numbers, lists, records): ``ctx.callExtension('greet', {name: 'Ada'})`` runs ``greet(name="Ada")``, and so
does ``realms local call __EXTENSION_ID__ greet '{"name": "Ada"}'``.

manifest.json lists the functions the page may call under ``entry_access.functions``, and the realm operations a
function may call with ``rpc("<operation>", ...)`` under ``operations``. ``"backend": true`` installs this file.
"""


def greet(name: str = "") -> str:
    """A greeting for ``name``: ``greet(name="Ada")`` returns ``"Hello, Ada!"``, and no name ``"Hello, World!"``."""
    return "Hello, %s!" % ((name or "").strip() or "World")
