"""``json.dumps`` as the canister writes JSON (core.fastjson): compact, with non-ASCII characters as they are, whatever
``ensure_ascii`` and ``separators`` say; with ``indent``, as asked. The fixture ``canister_json_text`` (conftest) puts
it in place for a test of a bound: under CPython's own a text's length counts its escapes (an emoji takes 12
characters), and a bound in characters or bytes would hold in the tests and not in the canister. The whole suite does
not run on it: many tests write what CPython's json writes, lone surrogates and repeated keys among them.
``CPYTHON`` is CPython's own."""

import json

CPYTHON = json.dumps


def dumps(obj, *args, indent=None, **kwargs):
    if indent is not None or args:
        return CPYTHON(obj, *args, indent=indent, **kwargs)
    kwargs.pop("ensure_ascii", None)
    kwargs.pop("separators", None)
    return CPYTHON(obj, ensure_ascii=False, separators=(",", ":"), **kwargs)

