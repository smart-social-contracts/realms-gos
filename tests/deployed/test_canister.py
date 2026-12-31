"""The real wasm on PocketIC: the running example, through public operations only."""

import json
import pathlib

import pytest
from ic.candid import Types, decode, encode
from ic.principal import Principal

CODICES = pathlib.Path(__file__).resolve().parents[2] / "codices" / "codices"


def ok(realm, op, who, query=False, **args):
    out = realm.call(op, args, sender=who, query=query)
    assert out["ok"], (op, out)
    return out


def refused(realm, op, who, query=False, **args):
    out = realm.call(op, args, sender=who, query=query)
    assert not out["ok"], (op, out)
    return out["error"]


def test_story(realm, people):
    ctl, founder, alice, bob, claude = (people[k] for k in ("ctl", "founder", "alice", "bob", "claude-conn"))
    assert ok(realm, "status", None, query=True)["status"] == "setup"
    assert ok(realm, "proposal_list", None, query=True)["proposals"] == []  # proposals are public reads (GGG)

    ok(realm, "setup_step", people["installer"], step="install", network="local", founder=founder)
    ok(realm, "setup_step", founder, step="realm", name="Agora", open_registration=False)
    ok(realm, "setup_step", founder, step="trust_policy", require_marketplace_approval=False)
    ok(realm, "setup_step", founder, step="tokens", accounting_currency="DEMO", accounting_currency_decimals=8)
    ok(realm, "token_register", ctl, symbol="DEMO", ledger="ryjl3-tyaaa-aaaaa-aaaba-cai", decimals=8)
    agora = CODICES / "agora"
    out = ok(realm, "codex_install", founder, manifest=json.loads((agora / "manifest.json").read_text()),
             source=(agora / "backend" / "hooks.py").read_text())
    assert out["codex"].startswith("agora@")
    # A proposal closes as soon as its outcome is certain. Set in setup: from the launch the whole realm votes on it.
    ok(realm, "governance_update", ctl, voting_window=0)
    realm.launch(founder)
    assert ok(realm, "realm_info", None, query=True)["realm"]["status"] == "alpha"

    code = ok(realm, "invite_create", ctl, max_uses=5)["invite"]["code"]
    other = ok(realm, "invite_create", ctl, max_uses=5)["invite"]["code"]
    assert len(code) == len(other) == len("XXXX-XXXX-XXXX-XXXX") and code != other  # drawn by raw_rand (core.randomness)
    assert "invite" in refused(realm, "realm_join", bob)
    ok(realm, "realm_join", alice, code=code)
    ok(realm, "realm_join", bob, code=code)
    notices = ok(realm, "notification_list", alice, query=True)["notifications"]
    assert [n["title"] for n in notices] == ["Welcome to Agora"], notices  # by the codex, which bills nobody yet
    status = ok(realm, "codex_status", ctl, query=True)
    assert status["healthy"], status["problem"]

    p = ok(realm, "proposal_create", alice, title="Bike lane on Main St")["proposal"]
    ok(realm, "delegation_grant", alice, delegate=claude, operations=["proposal.vote"], expires_in=24 * 3600)
    ok(realm, "proposal_vote", claude, proposal=p, choice="yes", on_behalf_of=alice)
    assert "power of attorney" in refused(realm, "proposal_create", claude, title="x", on_behalf_of=alice)
    ok(realm, "proposal_vote", bob, proposal=p, choice="no")
    votes = ok(realm, "proposal_get", alice, query=True, proposal=p)["votes"]
    assert {(v["voter"], v["choice"], v["cast_by"]) for v in votes} == {(alice, "yes", claude), (bob, "no", bob)}

    events = ok(realm, "events", ctl, query=True)["events"]
    assert any(e["op"] == "proposal_vote" and e["user"] == alice and e["by"] == claude for e in events)
    assert len(ok(realm, "ops_list", None, query=True)["operations"]) >= 200
    assert "call it with run" in refused(realm, "proposal_create", alice, query=True, title="x")
    assert ok(realm, "shell", ctl, expr="ops.proposal_list()")["result"]["proposals"][0]["id"] == p

    # Under power of attorney a proposal is a motion, and its filer neither votes on it nor withdraws others'.
    ok(realm, "delegation_revoke", alice,
       delegation=ok(realm, "delegation_list", alice, query=True)["as_grantor"][0]["id"])
    narrow = dict(delegate=claude, expires_in=24 * 3600,
                  operations=["proposal.create", "proposal.vote", "self.update_public_profile"])
    grant = ok(realm, "delegation_grant", alice, **narrow)["delegation"]
    as_alice = dict(on_behalf_of=alice)
    assert "motion" in refused(realm, "proposal_create", claude, title="x", action={"op": "me", "args": {}}, **as_alice)
    motion = ok(realm, "proposal_create", claude, title="Bike lane", **as_alice)["proposal"]
    assert "filed" in refused(realm, "proposal_vote", claude, proposal=motion, choice="yes", **as_alice)
    assert "not filed under" in refused(realm, "proposal_withdraw", claude, proposal=p, **as_alice)
    ok(realm, "proposal_withdraw", claude, proposal=motion, **as_alice)

    # A delegate's governed call is filed as a proposal that carries its grant, and is checked against it when it
    # runs. The only such call is a fund transfer, which needs a funded fund, so Alice files the proposal herself and
    # the controller records on it what a delegate's filing records.
    def filed_under(grant, title):
        action = {"op": "profile_update", "args": {"nickname": "Ali"}}
        q = ok(realm, "proposal_create", alice, title=title, action=action)["proposal"]
        realm.shell(f"from ggg import Proposal\np = Proposal[{q!r}]\n"
                    f"p.on_behalf_of = {alice!r}\np.filed_under = {grant!r}")
        return q

    def carry(proposal):
        ok(realm, "proposal_vote", alice, proposal=proposal, choice="yes")
        return ok(realm, "proposal_vote", bob, proposal=proposal, choice="yes")["status"]

    ended = filed_under(grant, "Rename, grant revoked")
    ok(realm, "delegation_revoke", alice, delegation=grant)
    assert carry(ended) == "failed"
    reason = ok(realm, "proposal_get", alice, query=True, proposal=ended)["proposal"]["result"]["error"]
    assert reason == f"the power of attorney {grant} it was filed under has been revoked or replaced", reason
    assert ok(realm, "me", alice, query=True)["user"]["nickname"] != "Ali"

    active = ok(realm, "delegation_grant", alice, **narrow)["delegation"]
    assert carry(filed_under(active, "Rename, grant active")) == "executed"
    assert ok(realm, "me", alice, query=True)["user"]["nickname"] == "Ali"


def test_what_the_realm_takes_from_outside(realm, people):
    """main.inspect_message_ on the replica: what it refuses is rejected with its reason, and what is no text reaches no
    operation. A member may send as much as the IC carries, also right after an upgrade."""
    def send(who, method, *args):
        realm.pic.set_sender(Principal.from_str(who) if who else Principal.anonymous())
        return decode(bytes(realm.pic.update_call(realm.id, method, encode(list(args)))))[0]["value"]

    def text(value):
        return {"type": Types.Text, "value": value}

    ctl, mallory, long = people["ctl"], people["mallory"], json.dumps({"note": "x" * 1_900_000})
    for who, method, args, why in (
            (None, "run", (text("me"), text("{}")), "sign in first"),
            (None, "run", (text("realm_info"), text("{}")), "call it with read, not run"),
            (None, "read", (text("realm_info"), text("{}")), "read is a query"),
            (None, "run", (text("filing_message"), text(long)), "longer than 10000 bytes"),
            (mallory, "run", (text("me"), text(long)), "longer than 400000 bytes"),
            (mallory, "no_such_method", (text("x"),), "has no update method 'no_such_method'"),
            (ctl, "hook_effects", (text("[]"),), "only the realm applies the effects of its hooks")):
        with pytest.raises(Exception, match=why):
            send(who, method, *args)
    assert not realm.call("filing_message", {"filing": "REQ-404", "body": "x"})["ok"]  # a public change is taken
    record = {"type": Types.Record({"note": Types.Vec(Types.Nat8)}), "value": {"note": [0, 255]}}
    for args in ((text("me"), record), (record, text("{}"))):
        assert "are texts" in json.loads(send(ctl, "run", *args))["error"]
    assert "are texts" in json.loads(send(ctl, "frontend_pin", record))["error"]
    realm.upgrade()
    assert ok(realm, "me", people["alice"], note=long)["user"]["id"] == people["alice"]  # joined in test_story
