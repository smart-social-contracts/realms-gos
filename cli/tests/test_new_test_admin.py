"""`realms new` makes the public test identity (Identity 1) an admin only on a local replica or the test environment,
only of a realm that reports test mode, with the principal shipped in the CLI, and says so before asking."""

import json
from pathlib import Path
from unittest.mock import patch

import pytest
import typer

from realms.cli.commands import new
from realms.cli.commands.new import GaasConfig, new_command

REPO = Path(__file__).resolve().parents[2]
BYPASS = {"ii_bypass": True}


def _gaas(env="local", can_test_mode=True, flags=BYPASS):
    return GaasConfig(env_name=env, domain=f"{env}.example.org", registry_id="r", installer_id="i", canisters={},
                      path=Path("gaas.json"), can_test_mode=can_test_mode, test_flags=dict(flags))


def test_the_principal_shipped_is_identity_1_of_the_public_roster():
    roster = json.loads((REPO / "tests/fixtures/test-identities/deterministic-test-identity-principals.json").read_text())
    first = next(e for e in roster["identities"] if e["index"] == 0)
    assert new.TEST_IDENTITY_1 == first["principal"]


@pytest.mark.parametrize("gaas,network,planned", [
    (_gaas("local"), "local", True),
    (_gaas("test"), "ic", True),
    (_gaas("staging"), "ic", False),
    (_gaas("production"), "ic", False),
    (_gaas("demo"), "ic", False),
    (_gaas("local", can_test_mode=False), "local", False),
    (_gaas("local", flags={}), "local", False),
    (None, "local", False),
], ids=["local", "test env", "staging", "production", "demo", "no can_test_mode", "no bypass", "no gaas"])
def test_only_a_local_replica_or_the_test_environment_plans_the_test_admin(gaas, network, planned):
    assert new.planned_test_mode_admin(gaas, network) == (new.TEST_IDENTITY_1 if planned else "")


@pytest.fixture
def realm(monkeypatch):
    state = {"info": {"realm": {"test_mode": False, "test_flags": {"test_mode_ii_bypass": True}}}, "admins": [],
             "reads": 0}

    def call_op(backend, op, **kw):
        assert op == "realm_info"
        state["reads"] += 1
        if isinstance(state["info"], Exception):
            raise state["info"]
        return state["info"]

    monkeypatch.setattr(new, "call_op", call_op)
    monkeypatch.setattr(new, "register_admin_principal", lambda p, *a: state["admins"].append(p))
    return state


def test_a_realm_that_reports_test_mode_gets_identity_1_as_admin(realm):
    new.register_test_mode_admin(_gaas("local"), "b-id", "local", "alice")
    assert realm["admins"] == [new.TEST_IDENTITY_1]


@pytest.mark.parametrize("info", [{"realm": {"test_mode": False, "test_flags": {}}}, {}, OSError("no reply")],
                         ids=["not in test mode", "no realm", "unreadable"])
def test_a_realm_that_does_not_report_test_mode_gets_no_test_admin(realm, info):
    realm["info"] = info
    new.register_test_mode_admin(_gaas("local"), "b-id", "local", "alice")
    assert realm["admins"] == []


def test_off_local_and_test_nothing_is_asked_or_granted(realm):
    realm["info"] = {"realm": {"test_mode": True}}
    new.register_test_mode_admin(_gaas("staging"), "b-id", "ic", "alice")
    assert realm["admins"] == [] and realm["reads"] == 0


@patch("realms.cli.commands.new.request_deployment")
@patch("realms.cli.commands.new.query_credit_balance", return_value=10)
@patch("realms.cli.commands.new.resolve_identity_principal", return_value="aaaaa-aaaaa-aaaaa-aaaaa-aaa")
@patch("realms.cli.commands.new.assert_identity_is_ii_linked")
def test_the_confirmation_names_the_test_admin(_linked, _principal, _credits, mock_request, tmp_path, monkeypatch,
                                               capsys):
    config = tmp_path / "test-gaas.json"
    config.write_text(json.dumps({"name": "test", "domain": "test.example.org",
                                  "canisters": {"realm_registry_backend": "mq5y2-riaaa-aaaai-ax5pq-cai",
                                                "realm_installer": "jmgc7-2aaaa-aaaai-ax5qa-cai"},
                                  "flags": {"can_test_mode": True}, "test_flags": BYPASS}))
    monkeypatch.setattr(typer, "confirm", lambda *a, **k: False)
    with pytest.raises(typer.Exit):
        new_command(spec_file=None, identity="alice", network="test", name="Acme Realm", slug="acme",
                    codex="agora", gaas_config=str(config))
    out = " ".join(capsys.readouterr().out.split())
    assert f"test admin: {new.TEST_IDENTITY_1} (Identity 1, a public test key" in out
    mock_request.assert_not_called()
