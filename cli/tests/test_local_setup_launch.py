"""`realms local setup` launches as a GaaS install does: the host makes the founder the realm's administrator while it
is in setup, so that somebody can act for a root that decides by one officer. A founder that is the local identity,
which controls the canisters and makes the calls, is not given it (the realm refuses anybody a role_assign on
themselves) and acts for nobody: the realm then launches with an empty root, and the CLI says so."""

import json
from contextlib import ExitStack
from unittest.mock import patch

from realms.cli.commands import local


class Realm:
    """A local realm in setup, as far as `realms local setup` calls it: who holds the admin profile decides who could
    act for the root. Every call comes from ``controller``, the local identity, and like the realm (role.assign's
    parties, tests/ggg/test_setup.py) it refuses a role_assign on the caller."""

    def __init__(self, founder, controller="ctl-principal"):
        self.founder, self.controller, self.admins, self.calls = founder, controller, set(), []

    def officer(self):
        return next((p for p in sorted(self.admins) if p != self.controller), "")

    def op(self, state, name, args=None, *, read=False, check=True, timeout=300):
        self.calls.append((name, args))
        if name == "setup_state":
            return {"status": "setup", "founder": self.founder, "realm": {"name": "Agora"},
                    "root_policy": {"department": "Administration", "decided": True, "by_one": True,
                                    "officer": self.officer()}}
        if name == "role_assign":
            if args["user"] == self.controller:
                return {"ok": False, "kind": "forbidden", "error": "role_assign: you are a party to this matter"}
            if args["user"] in self.admins:
                return {"ok": False, "error": f"{args['user']} already has admin"}
            self.admins.add(args["user"])
            return {"ok": True}
        if name == "setup_launch":
            if not self.officer() and not (args or {}).get("empty_root"):
                return {"ok": False, "error": "after the launch nobody could act for Administration"}
            return {"ok": True, "status": "alpha", **({"empty_root": True} if not self.officer() else {})}
        if name == "invite_create":
            return {"ok": True, "invite": {"id": "IN-1", "code": "AAAA-BBBB"}}
        return {"ok": True}


def realm_state(realm):
    """The local state `realms local start` wrote: ``principal`` is the local identity's."""
    return {"canisters": {"realm_backend": "rb", "realm_frontend": "abc-cai"}, "port": 8000,
            "principal": realm.controller, "published": {}, "core_extensions": []}


def patched(realm, state):
    """`setup_command` against ``realm``, with nothing written and nothing published."""
    stack = ExitStack()
    for name, value in (("require_state", lambda: state), ("op", realm.op), ("install", lambda *a, **k: {}),
                        ("install_codex_dependencies", lambda *a: None), ("_version", lambda *a: "1.1.0"),
                        ("save_state", lambda s: None), ("print_status", lambda s: None),
                        ("publish_command", lambda paths: None)):
        stack.enter_context(patch.object(local, name, value))
    return stack


def run(realm):
    with patched(realm, realm_state(realm)):
        local.setup_command("agora", None, "token-cai")
    return [(name, args) for name, args in realm.calls if name in ("role_assign", "setup_launch")]


def test_the_founder_is_made_administrator_and_the_realm_launches_with_an_officer():
    realm = Realm(founder="founder-principal")
    assert run(realm) == [("role_assign", {"user": "founder-principal", "profile": "admin"}), ("setup_launch", None)]


def test_a_founder_who_already_is_administrator_is_not_made_one_twice():
    realm = Realm(founder="founder-principal")
    realm.admins.add("founder-principal")
    assert run(realm)[-1] == ("setup_launch", None)


def test_a_founder_that_controls_the_canisters_is_not_made_administrator_and_launches_with_an_empty_root():
    """The default of `realms local start`: the founder is the local identity, which makes the calls."""
    realm = Realm(founder="ctl-principal")
    with patch.object(local.console, "print") as said:
        calls = run(realm)
    assert calls == [("setup_launch", {"empty_root": True})]
    assert any("empty root" in str(c.args[0]) for c in said.call_args_list)


def test_the_stand_in_refuses_the_caller_a_role_assign_on_itself_as_the_realm_does():
    realm = Realm(founder="ctl-principal")
    refused = realm.op({}, "role_assign", {"user": "ctl-principal", "profile": "admin"})
    assert refused["ok"] is False and "you are a party to this matter" in refused["error"]


def test_start_codex_with_the_local_identity_as_founder_invites_and_launches(tmp_path, capsys):
    """`realms local start --codex X` without --founder, from the published codex to the invitation: no role_assign,
    the invitation made in setup, the launch with an empty root."""
    codex = tmp_path / "agora"
    codex.mkdir()
    (codex / "manifest.json").write_text(json.dumps({"kind": "codex", "id": "agora"}))
    realm = Realm(founder="ctl-principal")
    state = realm_state(realm)
    with patched(realm, state):
        local.launch_codex(state, [codex])
    assert [name for name, _ in realm.calls if name in ("role_assign", "invite_create", "setup_launch")] == [
        "invite_create", "setup_launch"]
    assert realm.calls[-1] == ("setup_launch", {"empty_root": True})
    assert "AAAA-BBBB" in capsys.readouterr().out
