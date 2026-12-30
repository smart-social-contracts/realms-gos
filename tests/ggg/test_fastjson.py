"""core.fastjson against CPython's json, which writes the same text as basilisk's stub when asked for compact
separators and raw non-ASCII characters. The canister itself is tested in tests/deployed/test_fastjson.py."""

import json

import pytest

from core import fastjson, layered_codex

COMPACT = {"separators": (",", ":"), "ensure_ascii": False}
CORPUS = [
    None, True, False, 0, -1, 10**30, -(10**30), 1.5, -0.0, 1e22, 1e-7, 123456789.123456789, "", "abc", "é", "日本語",
    "😀", "  ", 'q"uote', "back\\slash", "ctl\x00\x01\x1f\x7f", "tab\t\n\r\b\f", "/", [], {}, [1, [2, [3, []]]],
    {"a": {"b": {"c": []}}}, ["é", {"ü": "ß", "Z": 1, "a": 2, "10": 3, "2": 4}], (1, 2, 3), {"t": (1, "x")},
    {1: "a", 2.5: "b"}, [i / 7 for i in range(20)], {f"k{i}": i * 2**40 for i in range(50)}, "x" * 5000 + '"' + "é" * 100,
    {"layers": ["base/x", "quarter/y"], "layer_paths": {"tax": ["base/x"], "élection": []},
     "chapters": {"tax/rate": "sha256:" + "ab" * 32, "elección/ñ": "sha256:" + "0f" * 32}},
]


@pytest.mark.parametrize("value", CORPUS, ids=lambda v: repr(v)[:30])
@pytest.mark.parametrize("sort_keys", [False, True])
def test_dumps_writes_what_the_stub_wrote(value, sort_keys):
    assert fastjson.dumps(value, sort_keys=sort_keys) == json.dumps(value, sort_keys=sort_keys, **COMPACT)


def test_dumps_ignores_ensure_ascii_and_separators_like_the_stub():
    assert fastjson.dumps({"é": [1, 2]}, ensure_ascii=True, separators=(", ", ": ")) == '{"é":[1,2]}'


def test_dumps_with_indent_is_the_stubs(monkeypatch):
    monkeypatch.setattr(fastjson, "_STUB_DUMPS", lambda *args: "stub")
    assert fastjson.dumps({"a": 1}, indent=2) == "stub"


def test_dumps_calls_default_for_what_json_cannot_write():
    assert fastjson.dumps({"s": {2, 1}}, default=sorted) == '{"s":[1,2]}'
    with pytest.raises(TypeError, match="Object of type set is not JSON serializable"):
        fastjson.dumps({"s": {1}})


@pytest.mark.parametrize("value", [v for v in CORPUS if not isinstance(v, (tuple, dict)) or json.loads(json.dumps(v)) == v])
def test_loads_reads_what_dumps_wrote(value):
    assert fastjson.loads(fastjson.dumps(value)) == json.loads(json.dumps(value))


def test_loads_is_as_lenient_as_the_stub():
    assert fastjson.loads(' \n {"a": [1, 2]} tail') == {"a": [1, 2]}
    assert fastjson.loads(b'{"b": 1}') == {"b": 1}
    assert fastjson.loads('{"c": "line\nbreak"}') == {"c": "line\nbreak"}


def test_loads_gives_each_object_to_the_pairs_hook_as_cpython_does():
    """The stub ignored the hook, so a caller that refuses a repeated key (core.change_list) passed its tests and did
    nothing in the canister."""
    text = '{"a": 1, "a": 2, "b": [{"c": 3, "c": 4}]}'
    assert fastjson.loads(text, object_pairs_hook=list) == json.loads(text, object_pairs_hook=list)
    assert fastjson.loads(text) == {"a": 2, "b": [{"c": 4}]}  # the hook of one call is not left behind for the next

    def refuses(pairs):
        raise ValueError("no")

    with pytest.raises(ValueError, match="^no$"):
        fastjson.loads(text, object_pairs_hook=refuses)


@pytest.mark.parametrize("keyword", ["object_hook", "parse_int", "cls", "object_pairs", "lenient"])
def test_loads_refuses_a_keyword_it_does_not_honour(keyword):
    """Dropping it, as the stub did, would let a caller work in the tests and differ in the canister."""
    with pytest.raises(TypeError, match=keyword):
        fastjson.loads("{}", **{keyword: None})


@pytest.mark.parametrize("keyword", ["allow_nan", "skipkeys", "check_circular", "cls"])
def test_dumps_refuses_a_keyword_it_does_not_honour(keyword):
    with pytest.raises(TypeError, match=keyword):
        fastjson.dumps({}, **{keyword: None})


def test_dumps_takes_the_keywords_the_stub_names():
    assert fastjson.dumps({"b": 1, "a": "é"}, ensure_ascii=True, sort_keys=True, indent=None, separators=(", ", ": "),
                          default=str) == '{"a":"é","b":1}'


@pytest.mark.parametrize("text", ["", "   ", "x", "[1,", "[\n  1,\n  "])
def test_loads_refuses_what_is_not_json_as_cpython_does(text):
    with pytest.raises(json.JSONDecodeError) as stub:
        json.loads(text)
    with pytest.raises(fastjson.JSONDecodeError) as fast:
        fastjson.loads(text)
    assert str(fast.value) == str(stub.value) and fast.value.pos == stub.value.pos
    assert (fast.value.lineno, fast.value.colno) == (stub.value.lineno, stub.value.colno)


STRICT_TEXTS = ['{"a": 1} tail', '{"a": 1}{"b": 2}', '[1] ]', '{"a": "line\nbreak"}', '["tab\tin"]', ' {"a": 1} \n\t',
                '{"a": [1.5, -0.0, 1e300]}', '"\u0001"', '{"a": "\\u0001"}']


@pytest.mark.parametrize("text", STRICT_TEXTS)
def test_strict_reads_as_cpython_reads(text):
    """``strict``: no control character in a string, nothing but white space after the first value."""
    try:
        expected = json.loads(text, strict=True)
    except json.JSONDecodeError as e:
        with pytest.raises(json.JSONDecodeError) as fast:  # the C scanner's; core.fastjson's own in the canister
            fastjson.loads(text, strict=True)
        assert (str(fast.value), fast.value.pos) == (str(e), e.pos)
        return
    assert fastjson.loads(text, strict=True) == expected


@pytest.mark.parametrize("text", ['{"a": NaN}', '[Infinity, -Infinity]', '{"a": 1.5, "b": 2e3, "c": 7}', '[1e400]'])
def test_parse_constant_and_parse_float_read_as_cpythons(text):
    def constant(name):
        return f"<{name}>"

    def decimal(lexeme):
        return f"({lexeme})"

    for keywords in ({"parse_constant": constant}, {"parse_float": decimal}, {"parse_constant": constant,
                                                                              "parse_float": decimal}):
        assert repr(fastjson.loads(text, **keywords)) == repr(json.loads(text, **keywords))  # NaN is no NaN's equal


def test_a_refusal_from_parse_constant_or_parse_float_reaches_the_caller():
    def refuse(value):
        raise LookupError(value)

    for keywords, text in (({"parse_constant": refuse}, "[NaN]"), ({"parse_float": refuse}, "[1.5]")):
        with pytest.raises(LookupError):
            fastjson.loads(text, **keywords)


def test_without_the_keywords_loads_reads_as_the_stub_did():
    """Stored rows were written and read by the stub: its readings stay the default."""
    assert fastjson.loads('{"a": 1} tail') == {"a": 1}
    assert fastjson.loads('{"a": "x\ny"}') == {"a": "x\ny"}
    value = fastjson.loads('[NaN, Infinity, 1e400, 1.5]')
    assert value[0] != value[0] and value[1:] == [float("inf"), float("inf"), 1.5]


def test_every_keyword_the_realm_passes_to_json_is_one_the_canisters_json_takes():
    """The canister's json.loads and json.dumps are core.fastjson's, which refuse a keyword they do not honour: one that
    CPython's json takes works in the tests and fails every call in the canister."""
    import ast
    import inspect
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "src" / "realm_backend"
    takes = {name: inspect.signature(getattr(fastjson, name)) for name in ("loads", "dumps")}
    wrong = []
    for path in sorted(root.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(), str(path))):
            func = node.func if isinstance(node, ast.Call) else None
            if not (isinstance(func, ast.Attribute) and func.attr in takes and isinstance(func.value, ast.Name)
                    and func.value.id == "json"):
                continue
            params = takes[func.attr].parameters
            positional = [p for p in params.values() if p.kind == p.POSITIONAL_OR_KEYWORD]
            if len(node.args) > len(positional):
                wrong.append(f"{path.relative_to(root)}:{node.lineno} json.{func.attr} with {len(node.args)} arguments")
            wrong += [f"{path.relative_to(root)}:{node.lineno} json.{func.attr}({kw.arg}=)" for kw in node.keywords
                      if kw.arg is not None and kw.arg not in params]
    assert wrong == []


def test_loads_wants_a_text():
    with pytest.raises(TypeError, match="must be str, bytes or bytearray, not NoneType"):
        fastjson.loads(None)


def test_install_leaves_cpythons_own_json_alone():
    loads, dumps = json.loads, json.dumps
    fastjson.install()
    assert (json.loads, json.dumps) == (loads, dumps)


def test_a_codex_id_is_the_checksum_of_the_stubs_text():
    """layered_codex.canonical is hashed into a codex id: its text must not change by a byte."""
    chapters = {"tax/rate": {"sha256": "ab" * 32}, "elección/ñ": {"sha256": "0f" * 32}}
    layers, paths = ["base/x", "quarter/ñ"], {"tax": ["base/x"], "élection": ["quarter/ñ", "base/x"]}
    text = '{"chapters":{"elección/ñ":"%s","tax/rate":"%s"},"layer_paths":{"tax":["base/x"],"élection":["quarter/ñ","base/x"]},"layers":["base/x","quarter/ñ"]}' % ("0f" * 32, "ab" * 32)
    assert layered_codex.canonical({"layers": layers, "layer_paths": paths,
                                    "chapters": {c: e["sha256"] for c, e in chapters.items()}}) == text
    assert fastjson.dumps({"layers": layers, "layer_paths": paths,
                           "chapters": {c: e["sha256"] for c, e in chapters.items()}}, sort_keys=True) == text
