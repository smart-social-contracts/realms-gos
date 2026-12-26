"""/canister_ids.js holds the values it is given and nothing else: a value from a registry reply cannot add script to
the realm's origin, and the realm's portal is taken only on the environment's own derivation origin."""

import json
import shutil
import subprocess

import pytest

from realms.cli.commands import mundus

HOSTILE = 'https://portal.example.org/r/x"};globalThis.pwned=1;//'


def _stored_js(monkeypatch, **kw) -> str:
    """The script _store_canister_ids sends to the frontend, as the asset canister would store it."""
    sent = []
    monkeypatch.setattr(mundus, "_icp_call_file", lambda canister, method, arg, network: sent.append(arg))
    monkeypatch.setattr(mundus, "_staging_test_identity_js", lambda network, infra=None: "")
    mundus._store_canister_ids("fe-id", "be-id", "staging", **kw)
    arg = sent[0]
    blob = arg.split('content = blob "', 1)[1].rsplit('"; sha256 = null', 1)[0]
    return blob.replace('\\"', '"').replace("\\\\", "\\")


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node to run the script")
def test_a_hostile_portal_url_stays_a_string_when_the_script_runs(monkeypatch):
    js = _stored_js(monkeypatch, file_registry_id="fr-id", derivation_origin="https://portal.example.org",
                    portal_url=HOSTILE)
    out = subprocess.run(["node", "-e", js + "\nconsole.log(JSON.stringify({ids: globalThis.__CANISTER_IDS, "
                                             "pwned: globalThis.pwned === undefined ? null : globalThis.pwned}))"],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    seen = json.loads(out.stdout)
    assert seen["pwned"] is None
    assert seen["ids"]["portal_url"] == HOSTILE and seen["ids"]["realm_backend"] == "be-id"


@pytest.mark.parametrize("reply,expected", [
    ("https://portal.example.org/r/acme", "https://portal.example.org/r/acme"),
    ("https://evil.example.net/r/acme", "https://portal.example.org/r/acme"),
    ("https://portal.example.org.evil.net/r/acme", "https://portal.example.org/r/acme"),
], ids=["on the origin", "another host", "a host that starts like it"])
def test_the_registrys_portal_is_taken_only_on_the_derivation_origin(monkeypatch, reply, expected):
    monkeypatch.setattr(mundus, "_icp_call", lambda *a, **k: {"Ok": json.dumps({"success": True, "portal_url": reply})})
    got = mundus._resolve_portal_url({"name": "acme"}, "staging", "https://portal.example.org", "registry-id")
    assert got == expected
