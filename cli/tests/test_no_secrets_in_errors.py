"""A command that fails never prints the local variables of the code that failed (a token, a header), and
`realms domains apply` reports a network failure by its kind and URL only."""

import os
import re
import subprocess
import sys
import types
from pathlib import Path

import pytest
import requests
import typer

import realms
from realms.cli.commands import domains as d

CLI = Path(realms.__file__).resolve().parent
SECRET = "tok-3f9a1c-not-for-your-terminal"


def test_every_typer_app_of_the_cli_prints_no_locals_in_a_traceback():
    calls = []
    for path in CLI.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for m in re.finditer(r"typer\.Typer\(([^)]*)\)", text):
            calls.append((path.relative_to(CLI), "pretty_exceptions_show_locals=False" in m.group(1)))
    assert len(calls) >= 18
    assert [str(p) for p, ok in calls if not ok] == []


def test_a_crash_in_a_command_does_not_print_a_secret_held_in_a_local():
    program = f"""
import sys
from realms.cli.main import app

@app.command("boom-for-test")
def boom():
    token = {SECRET!r}
    headers = {{"Authorization": "Bearer " + token}}
    raise KeyError("zone")

sys.argv = ["realms", "boom-for-test"]
app()
"""
    env = {k: v for k, v in os.environ.items() if k != "_TYPER_STANDARD_TRACEBACK"}
    env.update(PYTHONPATH=str(CLI.parent), PYTHONDONTWRITEBYTECODE="1", COLUMNS="200", TERM="dumb")
    proc = subprocess.run([sys.executable, "-c", program], capture_output=True, text=True, env=env, timeout=60)
    assert proc.returncode != 0
    assert "KeyError" in proc.stderr + proc.stdout
    assert SECRET not in proc.stderr + proc.stdout


def test_domains_apply_reports_a_network_failure_by_its_kind_and_url_only(monkeypatch, capsys):
    target = types.SimpleNamespace(host="realm.example.org", canister_name="frontend", canister_id="aaaaa-aa")
    monkeypatch.setattr(d, "_common", lambda *a: ({}, {"dns": {}}, [target]))
    monkeypatch.setattr(d, "_check_dns_credentials", lambda *a: None)
    monkeypatch.setattr(d, "_dns_settings", lambda env_cfg: ("cloudflare", "zone-id", "CLOUDFLARE_API_TOKEN", 300))

    def apply_target(*a, **k):
        request = requests.Request("POST", "https://api.cloudflare.com/client/v4/zones/zone-id/dns_records?name=x",
                                   headers={"Authorization": f"Bearer {SECRET}"}).prepare()
        raise requests.ConnectionError(f"connection refused with {request.headers}", request=request)

    monkeypatch.setattr(d, "apply_target", apply_target)
    with pytest.raises(typer.Exit) as exit_:
        d.domains_apply(sheet_path=Path("casals.json"), env="test", export=None, conductor="", canister=[],
                        identity="", skip_registration=False, registration_timeout=1.0, yes=True, dry_run=False)
    out = " ".join(capsys.readouterr().out.split())  # the console wraps long lines
    assert exit_.value.exit_code == 2
    assert "ConnectionError reaching https://api.cloudflare.com/client/v4/zones/zone-id/dns_records" in out
    assert SECRET not in out and "name=x" not in out
