"""`realms local setup` launches the realm, which seats its founder in the root department (tests/ggg/test_setup.py)."""

import json
from contextlib import ExitStack
from unittest.mock import patch

import pytest

from realms.cli.commands import local


class Realm:
    """A local realm in setup, as far as `realms local setup` calls it. Every call comes from ``controller``, the local
    identity."""

    def __init__(self, founder, controller="ctl-principal"):
        self.founder, self.controller, self.calls = founder, controller, []

    def op(self, state, name, args=None, *, read=False, check=True, timeout=300):
        self.calls.append((name, args))
        if name == "setup_state":
            return {"status": "setup", "founder": self.founder, "realm": {"name": "Agora"}}
        if name == "setup_launch":
            return {"ok": True, "status": "alpha"}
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


@pytest.mark.parametrize("founder", ["founder-principal", "ctl-principal"])
def test_the_realm_launches_and_gives_its_founder_their_seat_itself(founder):
    assert run(Realm(founder=founder)) == [("setup_launch", None)]


def test_start_codex_with_the_local_identity_as_founder_invites_and_launches(tmp_path, capsys):
    """`realms local start --codex X` without --founder, from the published codex to the invitation: no role_assign,
    the invitation made in setup, then the launch."""
    codex = tmp_path / "agora"
    codex.mkdir()
    (codex / "manifest.json").write_text(json.dumps({"kind": "codex", "id": "agora"}))
    realm = Realm(founder="ctl-principal")
    state = realm_state(realm)
    with patched(realm, state):
        local.launch_codex(state, [codex])
    assert [name for name, _ in realm.calls if name in ("role_assign", "invite_create", "setup_launch")] == [
        "invite_create", "setup_launch"]
    assert realm.calls[-1] == ("setup_launch", None)
    assert "AAAA-BBBB" in capsys.readouterr().out
