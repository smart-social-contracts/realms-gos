"""tests/ggg/canister_methods.md: every method of the realm canister has a row, and the methods that decide for
themselves answer as it says. The methods that run an operation are the access table's (test_access_table.py).

The canister's ``main.py`` opens its stable memory when it loads, so the tests read it as source: its methods, the
features it asks basilisk for, and ``http_transform``, which they run on its own."""

import ast
import json
import re
from pathlib import Path

import pytest

import fake_chain
import ggg
import ggg_methods
import world
from core import chain, legislation, texts
from core.op import ANONYMOUS_MAX, ARGS_MAX, dispatch, endpoint, endpoint_reply, ops, refusal, run

HERE = Path(__file__).resolve().parent
TABLE = HERE / "canister_methods.md"
MAIN = HERE.parents[1] / "src" / "realm_backend" / "main.py"
DID = MAIN.with_name("realm_backend.did")  # the interface basilisk built from main.py
# What basilisk adds to every canister, and the method each feature main.py asks for adds.
BASILISK = {"__get_candid_interface_tmp_hack"}
FEATURES = {"shell": "__shell__", "browse": "__browse__"}
LIFECYCLE = {"init", "post_upgrade", "inspect_message"}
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


@pytest.mark.parametrize("caller", [fake_chain.ANONYMOUS, "alice", "ctl"])
def test_run_answers_a_public_read_to_another_canister_only(caller):
    """A public read run as an update would be the realm's to pay for, at any caller's will: it is a query's."""
    world.build()
    fake_chain.state["caller"] = caller
    for name in ("realm_numbers", "realm_info", "status"):
        refused = json.loads(run(endpoint(name, "{}")))
        assert (refused["ok"], refused["kind"]) == (False, "invalid_argument") and "read, not run" in refused["error"]
        assert json.loads(run(dispatch(name, "{}", query=True, outward=endpoint_reply())))["ok"]


def test_run_answers_a_public_read_to_another_realm_and_runs_the_rest():
    world.build()
    fake_chain.state["caller"] = fake_chain.SELF  # a canister: as a quarter calling its capital (chain.call_op)
    assert json.loads(run(endpoint("realm_info", "{}")))["ok"]
    fake_chain.state["caller"] = "alice"
    assert json.loads(run(endpoint("me", "{}")))["ok"]  # a member's read
    made = json.loads(run(endpoint("proposal_create", json.dumps({"title": "Solar panels"}))))
    assert made["ok"]


def test_the_canisters_own_methods_go_through_endpoint():
    """The way in that marks its calls as ingress and takes texts only."""
    called = {f.name: {getattr(c.func, "id", "") for c in ast.walk(f) if isinstance(c, ast.Call)}
              for f in main().body if isinstance(f, ast.FunctionDef)}
    assert all("endpoint" in called[name] for name in ("read", "run", "set_join_screen", "frontend_pin"))
    assert not any("dispatch" in names for names in called.values())


@pytest.mark.parametrize("query", [False, True])
@pytest.mark.parametrize("name, args", [
    ("me", {}), ("me", {"note": b"\x00"}), ("me", b"{}"), ("me", None), ("me", 7), ({"me": None}, "{}"), (b"me", "{}")])
def test_a_name_or_arguments_that_are_no_text_are_refused(name, args, query):
    world.build()
    fake_chain.state["caller"] = "alice"
    refused = json.loads(run(endpoint(name, args, query=query)))
    assert (refused["ok"], refused["kind"]) == (False, "invalid_argument") and "are texts" in refused["error"]
    assert json.loads(run(endpoint("me", "{}", query=query)))["ok"]


def candid(*given):
    """``given`` in Candid, as every client encodes texts."""
    def length(n):
        return bytes([n]) if n < 128 else bytes([n & 127 | 128]) + length(n >> 7)
    return (b"DIDL\x00" + length(len(given)) + b"\x71" * len(given)
            + b"".join(length(len(t.encode())) + t.encode() for t in given))


def ask(caller, method, *given, size=None):
    fake_chain.state["caller"] = caller
    data = candid(*given)
    return refusal(method, len(data) if size is None else size, lambda: data)


def test_an_anonymous_message_is_taken_for_a_public_change_only():
    world.build()
    public = {name for name, spec in ops().items() if spec["public"]}
    reads = {name for name, spec in ops().items() if spec["read"]}
    taken = {name for name in ops() if not ask(fake_chain.ANONYMOUS, "run", name, "{}")}
    assert taken == public - reads and {"filing_message", "journal_sign", "proposal_run_scheduled"} <= taken
    assert ask(fake_chain.ANONYMOUS, "run", "me", "{}") == "sign in first"
    assert "read, not run" in ask(fake_chain.ANONYMOUS, "run", "realm_info", "{}")
    assert "send it as a query" in ask(fake_chain.ANONYMOUS, "ggg_realm_info")
    assert ask(fake_chain.ANONYMOUS, "read", "realm_info", "{}") == "read is a query: send it as one"
    assert ask(fake_chain.ANONYMOUS, "run", "license_apply", "{}") == "sign in first"  # a name of before GGG 0.3.1
    for method in ("__shell__", "set_join_screen", "frontend_pin", "ggg_proposal_vote"):
        assert ask(fake_chain.ANONYMOUS, method, "{}") == "sign in first"
    for method in ("icrc10_supported_standards", "http_transform", "ggg_filing_message"):
        assert ask(fake_chain.ANONYMOUS, method) == ""


@pytest.mark.parametrize("data", [
    b"", b"DIDL\x00\x02\x71\x71", b"DIDL\x00\x02\x71\x7c\x02me\x00", candid("me"), candid("n" * 200, "{}"),
    candid("no_such", "{}")])
def test_an_anonymous_message_that_names_no_operation_is_not_taken(data):
    world.build()
    fake_chain.state["caller"] = fake_chain.ANONYMOUS
    assert refusal("run", len(data), lambda: data).startswith("unknown operation")
    fake_chain.state["caller"] = "alice"
    assert refusal("run", len(data), lambda: data) == ""  # the operation's own answer says what is wrong


def test_a_long_message_is_taken_from_whoever_was_given_a_permission():
    world.build()
    ggg.Delegation(id="D-9", grantor="alice", delegate="agent", status="active")
    ggg.Delegation(id="D-10", grantor="alice", delegate="former", status="revoked")
    long = json.dumps({"note": "x" * ARGS_MAX})
    for caller, taken in (("ctl", True), ("alice", True), ("agent", True), ("former", False), ("stranger", False)):
        assert (ask(caller, "run", "filing_message", "{}", size=ARGS_MAX + 1) == "") is taken, caller
        assert ask(caller, "run", "filing_message", "{}", size=ARGS_MAX) == ""
        reply = json.loads(run(dispatch("filing_message", long)))  # as the ggg_ methods call it too
        assert not reply["ok"] and (f"{ARGS_MAX} bytes" in reply["error"]) is not taken
    assert ask(fake_chain.ANONYMOUS, "run", "filing_message", "{}", size=ANONYMOUS_MAX) == ""
    assert f"{ANONYMOUS_MAX} bytes" in ask(fake_chain.ANONYMOUS, "run", "filing_message", "{}", size=ANONYMOUS_MAX + 1)


def test_a_text_of_the_longest_size_fits_in_what_anyone_signed_in_sends():
    assert len(json.dumps({"filing": "REQ-1", "body": "\u00e9" * texts.LONG})) < ARGS_MAX


def test_a_method_the_canister_has_not_is_refused_and_every_other_is_taken():
    world.build()
    offered = re.findall(r'^  "?(\w+)"? : \(', DID.read_text(), re.M)
    assert len(offered) > 100 and {"read", "run", "__shell__", "http_transform"} <= set(offered)
    assert [m for m in offered if ask("ctl", m, "me", "{}")] == ["hook_effects"]
    for method in ("icrc21_canister_call_consent_message", "me", "ggg_me_too", "json"):
        assert ask("ctl", method) == ask(fake_chain.ANONYMOUS, method) == f"Canister has no update method '{method}'"


def test_only_the_realm_sends_hook_effects():
    world.build()
    assert ask("ctl", "hook_effects", "[]") == "only the realm applies the effects of its hooks"


def test_the_canister_asks_refusal_before_it_takes_a_message():
    node = next(n for n in main().body if isinstance(n, ast.FunctionDef) and n.name == "inspect_message_")
    node.decorator_list = []
    said = []

    class Ic:
        method_name = staticmethod(lambda: "run")
        arg_data_raw = staticmethod(lambda: candid("me", "{}"))
        arg_data_raw_size = staticmethod(lambda: 15)
        accept_message = staticmethod(lambda: said.append("taken"))
        trap = staticmethod(fake_chain.trap)

    space = {"ic": Ic, "refusal": refusal, "void": None}
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(MAIN), "exec"), space)
    world.build()
    fake_chain.state["caller"] = fake_chain.ANONYMOUS
    with pytest.raises(fake_chain.Trap, match="sign in first"):
        space["inspect_message_"]()
    assert said == []
    fake_chain.state["caller"] = "alice"
    space["inspect_message_"]()
    assert said == ["taken"]


@pytest.mark.parametrize("caller", [fake_chain.ANONYMOUS, "alice", "ctl", "rrkah-fqaaa-aaaaa-aaaaq-cai"])
def test_only_the_realm_applies_the_effects_of_its_hooks(caller):
    world.build()
    fake_chain.state["caller"] = caller
    with pytest.raises(fake_chain.Trap, match="only the realm applies the effects of its hooks"):
        run(legislation.hook_effects("[]"))
    fake_chain.state["caller"] = chain.self_id()
    assert run(legislation.hook_effects("[]")) == "[]"


def test_the_canister_offers_no_browsing_of_its_storage():
    """basilisk's ``browse`` feature adds __browse__, a query any caller may make over the stable structures main.py
    names. The realm asks basilisk for no feature: its ``__shell__`` is its own (api.setup.terminal)."""
    assert features(main()) == set()
    assert "__browse__" not in DID.read_text()


def test_http_transform_returns_the_reply_without_its_headers():
    node = next(n for n in main().body if isinstance(n, ast.FunctionDef) and n.name == "http_transform")
    node.decorator_list = []
    space = {"HttpTransformArgs": dict, "HttpResponse": dict}
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(MAIN), "exec"), space)
    reply = {"status": 200, "headers": [{"name": "date", "value": "Thu, 24 Dec 2026"}], "body": b'{"ok": true}'}
    expected = {"status": 200, "headers": [], "body": b'{"ok": true}'}
    assert space["http_transform"]({"response": reply, "context": b""}) == expected
