"""scripts/staging_test_identities.py writes into the public /canister_ids.js only public data: the roster's
principals, never a private key offered through STAGING_TEST_IDENTITY_PEM_<n> or a pem/ file, and each canister id
as a JSON value."""

import importlib.util
import json
import pathlib

import pytest

REPO = pathlib.Path(__file__).resolve().parents[2]
PEM = "-----BEGIN PRIVATE KEY-----\nMC4CAQAwBQYDK2VwBCIEIExampleOnlyNotARealKeyAtAll000000000\n-----END PRIVATE KEY-----"


@pytest.fixture
def script(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("staging_test_identities_under_test",
                                                  REPO / "scripts" / "staging_test_identities.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    pem_dir = tmp_path / "pem"
    pem_dir.mkdir()
    (pem_dir / "identity-2.pem").write_text(PEM)
    monkeypatch.setattr(module, "PEM_DIR", pem_dir)
    monkeypatch.setattr(module, "_verify_pem_principal", lambda *a: None, raising=False)
    monkeypatch.setenv("STAGING_TEST_IDENTITY_PEM_1", PEM)
    return module


ROSTER = {"identities": [{"number": 1, "principal": "aaaaa-aa"}, {"number": 2, "principal": "2vxsx-fae"}]}


def test_no_private_key_offered_is_written_into_the_public_script(script, capsys):
    js = script.build_test_identity_js(ROSTER)
    assert "BEGIN" not in js and "PRIVATE" not in js and "PEms" not in js
    assert 'globalThis.__TEST_IDENTITY_PRINCIPALS=["aaaaa-aa", "2vxsx-fae"];' == js
    assert "not published" in capsys.readouterr().err


def test_the_canister_ids_are_json_values(script):
    js = script.build_canister_ids_js(backend_id='be"};globalThis.x=1;//', test_identity_config=ROSTER,
                                      network="staging")
    head = js.split(";globalThis.__TEST_IDENTITY_PRINCIPALS", 1)[0]
    assert head.startswith("globalThis.__CANISTER_IDS=")
    ids = json.loads(head[len("globalThis.__CANISTER_IDS="):])
    assert ids["realm_backend"] == 'be"};globalThis.x=1;//' and ids["test_mode_ii_bypass"] is True
