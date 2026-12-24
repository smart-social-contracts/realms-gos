"""tests/ggg/canister_methods.md: every method of the realm canister has a row, and the methods that decide for
themselves answer as it says. The methods that run an operation are the access table's (test_access_table.py).

The canister's ``main.py`` opens its stable memory when it loads, so the tests read it as source: its methods, the
features it asks basilisk for, and ``http_transform``, which they run on its own."""

import ast
import json
from pathlib import Path

import pytest

import fake_chain
import ggg_methods
import world
from core import chain, legislation
from core.op import dispatch, endpoint_reply, ops, run

HERE = Path(__file__).resolve().parent
TABLE = HERE / "canister_methods.md"
MAIN = HERE.parents[1] / "src" / "realm_backend" / "main.py"
# What basilisk adds to every canister, and the method each feature main.py asks for adds.
BASILISK = {"__get_candid_interface_tmp_hack"}
FEATURES = {"shell": "__shell__", "browse": "__browse__"}
STABLE = {"StableBTreeMap", "StableBTreeSet", "StableVec"}
LIFECYCLE = {"init", "post_upgrade"}
GGG = "ggg_<operation>"  # the row of every ggg_ method


def rows():
    return [line.split("`")[1] for line in TABLE.read_text().splitlines() if line.startswith("| `")]


def main():
    return ast.parse(MAIN.read_text())


def methods(tree):
    """The functions of main.py basilisk exposes, by the decorator it reads: a method's name, or a lifecycle hook's."""
    out = set()
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            for d in node.decorator_list:
                if isinstance(d, ast.Name) and d.id in ("query", "update"):
                    out.add(node.name)
                elif isinstance(d, ast.Name) and d.id in LIFECYCLE:
                    out.add(d.id)
    return out


def features(tree):
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "__basilisk_features__" for t in node.targets):
            return set(ast.literal_eval(node.value))
    return set()


def stable(call):
    func = call.func.value if isinstance(call.func, ast.Subscript) else call.func
    return isinstance(func, ast.Name) and func.id in STABLE


def test_every_method_of_the_canister_has_a_row():
    tree = main()
    own = {name for name in ggg_methods.__all__ if not name.startswith("ggg_")}
    expected = methods(tree) | own | {FEATURES[f] for f in features(tree)} | BASILISK | {GGG}
    assert sorted(rows()) == sorted(expected)


def test_every_ggg_method_runs_an_operation_of_the_access_table():
    names = {name.removeprefix("ggg_") for name in ggg_methods.__all__ if name.startswith("ggg_")}
    assert names and names - set(ops()) == set()


def test_read_runs_only_an_operation_that_reads():
    world.build()
    fake_chain.state["caller"] = "alice"
    change = json.loads(run(dispatch("proposal_create", json.dumps({"title": "Solar panels"}), query=True,
                                     outward=endpoint_reply())))
    assert (change["ok"], change["kind"]) == (False, "invalid_argument") and "run, not read" in change["error"]
    assert json.loads(run(dispatch("realm_info", "{}", query=True, outward=endpoint_reply())))["ok"]


@pytest.mark.parametrize("caller", [fake_chain.ANONYMOUS, "alice", "ctl", "rrkah-fqaaa-aaaaa-aaaaq-cai"])
def test_only_the_realm_applies_the_effects_of_its_hooks(caller):
    world.build()
    fake_chain.state["caller"] = caller
    with pytest.raises(fake_chain.Trap, match="only the realm applies the effects of its hooks"):
        run(legislation.hook_effects("[]"))
    fake_chain.state["caller"] = chain.self_id()
    assert run(legislation.hook_effects("[]")) == "[]"


def test_browse_reaches_no_stored_row():
    """basilisk's __browse__ reads the stable structures main.py binds to a name at its top level. The realm's one
    map is handed to the database unnamed, so __browse__ answers the entity schema alone."""
    tree = main()
    assert "browse" in features(tree)
    named = [n for n in tree.body if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call) and stable(n.value)]
    assert named == []
    unnamed = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and stable(n)]
    assert len(unnamed) == 1


def test_http_transform_returns_the_reply_without_its_headers():
    node = next(n for n in main().body if isinstance(n, ast.FunctionDef) and n.name == "http_transform")
    node.decorator_list = []
    space = {"HttpTransformArgs": dict, "HttpResponse": dict}
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(MAIN), "exec"), space)
    reply = {"status": 200, "headers": [{"name": "date", "value": "Thu, 24 Dec 2026"}], "body": b'{"ok": true}'}
    assert space["http_transform"]({"response": reply, "context": b""}) == {"status": 200, "headers": [],
                                                                           "body": b'{"ok": true}'}
