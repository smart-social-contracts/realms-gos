"""No number that is not finite (NaN or an infinity) reaches the realm's records. JSON reads one from NaN, Infinity or
a number too large for a float, such as 1e400. An operation's arguments, wherever the call comes from (an outside
caller, a GGG method, a task, a replayed proposal, a codex's effect), are refused where every call passes, at dispatch
(core.op.refuse_non_finite); what crosses the sandbox, a hook's or an extension's result and an effect's arguments and
reply, at sandbox.plain."""

import json

import fake_chain
import pytest
import world
from core import op, ranges, sandbox
from core.db import Fail
from ggg import Proposal
from kit import direct

ACTION = '{"title": "Pay", "action": {"op": "transfer_create", "args": {"fund": "ROOT", "to": "bob", "amount": %s}}}'


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity", "1e400", "-1e400"])
def test_json_arguments_that_hold_a_number_that_is_not_finite_are_refused_and_nothing_is_filed(number):
    world.build()
    fake_chain.state["caller"] = "alice"
    reply = json.loads(op.run(op.dispatch("proposal_create", ACTION % number)))
    assert not reply["ok"] and reply["kind"] != "trap", reply
    assert "argument action.args.amount is a number that is not finite" in reply["error"], reply
    assert Proposal.count() == 0


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")], ids=["NaN", "infinity", "minus infinity"])
def test_arguments_given_as_data_are_refused_too(value):
    """A call from Python, such as a codex's effect or a task, hands its arguments over as data, a list among them."""
    world.build()
    out = direct("proposal_create", "alice", title="Pay", action={"op": "tax_policy_draft", "args": {
        "taxes": [{"code": "ibi", "rate": 1}, {"code": "ibi_rustic", "rate": value}]}})
    assert not out["ok"] and "action.args.taxes[1].rate is a number that is not finite" in out["error"], out
    assert Proposal.count() == 0


def test_finite_numbers_and_text_that_spells_nan_pass():
    assert ranges.non_finite({"a": [1, 2.5, -0.0, 1e308, "NaN", "Infinity", {"b": None, "c": True}]}) is None


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")], ids=["NaN", "infinity", "minus infinity"])
def test_nothing_that_is_not_finite_crosses_the_sandbox(value):
    """A hook's or an extension's result, and an effect's arguments, cross through plain: one that holds such a number
    is refused, naming where, and what the hook or the extension returned is not taken."""
    assert sandbox.plain({"ok": True, "result": {"rows": [1, 2]}}) == {"ok": True, "result": {"rows": [1, 2]}}
    with pytest.raises(Fail, match=r"result\.rows\[1\] is a number that is not finite"):
        sandbox.plain({"ok": True, "result": {"rows": [1, value]}})


def test_a_hook_that_returns_such_a_number_returns_nothing_the_realm_keeps():
    source = "def init(args, context):\n    return {'ok': True, 'result': {'share': float('inf')}, 'effects': []}\n"
    with pytest.raises(Fail, match=r"result\.share is a number that is not finite"):
        sandbox.execute(source, "init", {"args": {}, "context": {}}, lambda action, kw: {})
