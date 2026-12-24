"""`realms local setup` launches as a GaaS install does: the host makes the founder the realm's administrator while it
is in setup, so that somebody can act for a root that decides by one officer. A founder that is the local identity,
which controls the canisters, acts for nobody: the realm then launches with an empty root, and the CLI says so."""

from unittest.mock import patch

from realms.cli.commands import local


class Realm:
    """A local realm in setup, as far as `realms local setup` calls it: who holds the admin profile decides who could
    act for the root."""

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
            if args["user"] in self.admins:
                return {"ok": False, "error": f"{args['user']} already has admin"}
            self.admins.add(args["user"])
            return {"ok": True}
        if name == "setup_launch":
            if not self.officer() and not (args or {}).get("empty_root"):
                return {"ok": False, "error": "after the launch nobody could act for Administration"}
            return {"ok": True, "status": "alpha", **({"empty_root": True} if not self.officer() else {})}
        return {"ok": True}


def run(realm):
    state = {"canisters": {"realm_backend": "rb"}, "published": {}, "core_extensions": []}
    with patch.object(local, "require_state", lambda: state), patch.object(local, "op", realm.op), \
            patch.object(local, "install", lambda *a, **k: {}), patch.object(local, "install_codex_dependencies",
                                                                          lambda *a: None), \
            patch.object(local, "_version", lambda *a: "1.1.0"), patch.object(local, "save_state", lambda s: None), \
            patch.object(local, "print_status", lambda s: None):
        local.setup_command("agora", None, "token-cai")
    return [(name, args) for name, args in realm.calls if name in ("role_assign", "setup_launch")]


def test_the_founder_is_made_administrator_and_the_realm_launches_with_an_officer():
    realm = Realm(founder="founder-principal")
    assert run(realm) == [("role_assign", {"user": "founder-principal", "profile": "admin"}), ("setup_launch", None)]


def test_a_founder_who_already_is_administrator_is_not_made_one_twice():
    realm = Realm(founder="founder-principal")
    realm.admins.add("founder-principal")
    assert run(realm)[-1] == ("setup_launch", None)


def test_a_founder_that_controls_the_canisters_launches_with_an_empty_root_and_is_told():
    realm = Realm(founder="ctl-principal")
    with patch.object(local.console, "print") as said:
        calls = run(realm)
    assert calls[-1] == ("setup_launch", {"empty_root": True})
    assert any("empty root" in str(c.args[0]) for c in said.call_args_list)
