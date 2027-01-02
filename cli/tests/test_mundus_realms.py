"""The realms of a local mundus: what each one keeps its accounts in."""

import json
import subprocess
from types import SimpleNamespace

import pytest

from realms.cli.commands import mundus_local, mundus_realms


def mundus(tmp_path, realms, codices=None):
    """A mundus with ``realms`` in its file, each already minted with the ``codex`` it names."""
    for name, codex in (codices or {}).items():
        folder = tmp_path / "codices" / "codices" / name
        folder.mkdir(parents=True)
        (folder / "manifest.json").write_text(json.dumps({"currency": {"symbol": codex}}))
    m = SimpleNamespace(spec={"realms": realms}, realms_dir=tmp_path, state=tmp_path / "state")
    for r in realms:
        mundus_realms.save(m, {"name": r["name"], "codex": r.get("codex", "")})
    return m


def test_the_mundus_file_names_the_currency(tmp_path):
    m = mundus(tmp_path, [{"name": "valencia", "codex": "guild", "currency": "DEMO"}], {"guild": "GLD"})
    assert mundus_realms.currency(m, "valencia") == "DEMO"


def test_else_the_codex_bills_in_its_own(tmp_path):
    m = mundus(tmp_path, [{"name": "capital", "codex": "guild"}], {"guild": "GLD"})
    assert mundus_realms.currency(m, "capital") == "GLD"


def test_else_gst(tmp_path):
    m = mundus(tmp_path, [{"name": "eu"}])
    assert mundus_realms.currency(m, "eu") == mundus_realms.DEFAULT_CURRENCY


# ---- the bank's ledgers after the network was made again (1 Dec 2026)


def _bank(tmp_path, ids):
    bank = tmp_path / "bank"
    (bank / ".icp" / "data" / "mappings").mkdir(parents=True)
    (bank / "ledgers.json").write_text(json.dumps(ids))
    (bank / ".icp" / "data" / "mappings" / "local.ids.json").write_text(json.dumps({"ledger_valencia": "old"}))
    return bank


def test_the_bank_keeps_its_ledgers_while_the_network_has_them(tmp_path, monkeypatch):
    from realms.cli.commands import mundus_realms as mr

    bank = _bank(tmp_path, {"valencia": "3ydzg", "emshi": "3ehdx"})
    monkeypatch.setattr(mr, "currency", lambda m, name: "DEMO")
    asked = []
    monkeypatch.setattr(mr, "ledger_here", lambda m, canister, symbol: asked.append((canister, symbol)) or True)
    assert mr.known_ledgers(object(), bank) == {"valencia": "3ydzg", "emshi": "3ehdx"}
    assert sorted(asked) == [("3ehdx", "DEMO"), ("3ydzg", "DEMO")]
    assert (bank / "ledgers.json").exists()


def test_a_network_made_again_gets_new_ledgers_and_the_old_bank_is_put_aside(tmp_path, monkeypatch):
    from realms.cli.commands import mundus_realms as mr

    bank = _bank(tmp_path, {"valencia": "3ydzg", "emshi": "3ehdx"})
    monkeypatch.setattr(mr, "currency", lambda m, name: "DEMO")
    monkeypatch.setattr(mr, "ledger_here", lambda m, canister, symbol: canister == "3ehdx")
    assert mr.known_ledgers(object(), bank) == {}
    assert not bank.exists()
    (aside,) = tmp_path.glob("bank-gone-*")
    assert json.loads((aside / "ledgers.json").read_text()) == {"valencia": "3ydzg", "emshi": "3ehdx"}
    assert (aside / ".icp" / "data" / "mappings" / "local.ids.json").exists()


def test_a_bank_with_no_ledgers_yet_asks_nothing(tmp_path, monkeypatch):
    from realms.cli.commands import mundus_realms as mr

    monkeypatch.setattr(mr, "ledger_here", lambda *a: pytest.fail("asked"))
    assert mr.known_ledgers(object(), tmp_path / "bank") == {}


def test_a_ledger_answers_its_symbol_through_geisters_query(monkeypatch):
    """ic-py's query_raw refused every reply of the network's client (a frozendict), a real ledger's too; the check
    reads the answer through geister's query, so a ledger of the symbol is one, and a canister of another is not."""
    pytest.importorskip("ic")  # ic-py and geister are the mundus' (its venv); CI's cli tests run without them
    pytest.importorskip("geister")
    from ic.candid import Types, encode
    from geister import transport
    from realms.cli.commands import mundus_realms as mr

    monkeypatch.setattr(mr, "network_url", lambda m: "http://127.0.0.1:1")
    monkeypatch.setattr(transport.AgentTransport, "_query",
                        lambda self, agent, canister, method, arg: encode([{"type": Types.Text, "value": "DEMO"}]))
    assert mr.ledger_here(object(), "3ydzg-ft777-77775-aaatq-cai", "DEMO")
    assert not mr.ledger_here(object(), "3ydzg-ft777-77775-aaatq-cai", "GST")

    def rejected(self, agent, canister, method, arg):
        raise RuntimeError("query rejected: Canister 3ydzg-ft777-77775-aaatq-cai not found")

    monkeypatch.setattr(transport.AgentTransport, "_query", rejected)
    assert not mr.ledger_here(object(), "3ydzg-ft777-77775-aaatq-cai", "DEMO")


# ── installs name the digest of what the checkout publishes ──────────────


def checkout(tmp_path, ext="voting", version="1.2.0"):
    """A checkout with ``core-extensions.json`` naming ``ext``, published from extensions/extensions/<ext>."""
    (tmp_path / "core-extensions.json").write_text(json.dumps({"core_extensions": [ext]}))
    folder = tmp_path / "extensions" / "extensions" / ext
    (folder / "backend").mkdir(parents=True)
    (folder / "manifest.json").write_text(json.dumps({"name": ext, "version": version, "backend": True}))
    (folder / "backend" / "entry.py").write_text("x = 1\n")
    return SimpleNamespace(spec={"realms": []}, realms_dir=tmp_path, state=tmp_path / "state"), folder


def founder(replies):
    calls = []

    def call(op, args=None, read=False):
        calls.append((op, args))
        reply = replies.get(op, {"ok": True})
        return reply(args) if callable(reply) else reply

    return call, calls


def test_in_setup_the_founder_installs_the_checkouts_package_naming_its_digest(tmp_path, monkeypatch):
    from realms.cli.package_digest import package_digest

    m, folder = checkout(tmp_path)
    monkeypatch.setattr(mundus_realms, "published", lambda m: {"voting": ["1.2.0", "1.1.0"]})
    call, calls = founder({"status": {"ok": True, "status": "setup", "installs_by_checksum": True},
                           "extension_list": {"ok": True, "extensions": []}})
    [result] = mundus_realms.install_extensions(m, call, "", [])
    digest = package_digest({"manifest.json": (folder / "manifest.json").read_bytes(),
                             "backend/entry.py": (folder / "backend" / "entry.py").read_bytes()})
    assert result == {"extension": "voting", "version": "1.2.0", "ok": True, "error": None}
    assert ("extension_install", {"extension": "voting", "version": "1.2.0", "checksum": digest}) in calls
    assert not any(op == "setup_step" for op, _ in calls)  # nothing turns approval off


def test_after_the_launch_an_install_is_a_proposal_naming_the_digest_that_the_founder_votes_for(tmp_path, monkeypatch):
    m, _ = checkout(tmp_path)
    monkeypatch.setattr(mundus_realms, "published", lambda m: {"voting": ["1.2.0"]})
    call, calls = founder({"status": {"ok": True, "status": "alpha", "installs_by_checksum": True},
                           "extension_list": {"ok": True, "extensions": [{"id": "voting", "version": "1.1.0"}]},
                           "proposal_create": {"ok": True, "proposal": "P-9"},
                           "proposal_get": {"ok": True, "proposal": {"status": "executed"}}})
    [result] = mundus_realms.install_extensions(m, call, "", [])
    assert result["ok"] and "extension_install" not in [op for op, _ in calls]
    filed = dict(calls)["proposal_create"]
    assert filed["action"]["op"] == "extension_install" and filed["action"]["args"]["checksum"].startswith("sha256:")
    assert ("proposal_vote", {"proposal": "P-9", "choice": "yes"}) in calls


def launched_by_its_founder(tmp_path, monkeypatch, **fields):
    """What the founder of a realm with ``fields`` in the mundus file calls to launch it."""
    m = mundus(tmp_path, [{"name": "cyrene", **fields}])
    m.spec["test_sign_in"] = False
    mundus_realms.save(m, {**mundus_realms.load(m, "cyrene"), "founder": "frank"})
    call, calls = founder({"invite_create": lambda args: {"ok": True, "invite": {"code": args["code"]}},
                           "status": {"ok": True, "status": "alpha"}})
    monkeypatch.setattr(mundus_realms, "as_founder", lambda m, record: call)
    monkeypatch.setattr(mundus_realms, "token_ledger", lambda m, name: "ledger")
    monkeypatch.setattr(mundus_realms, "install_extensions", lambda *args: [])
    assert mundus_realms.launch(m, "cyrene")
    assert mundus_realms.load(m, "cyrene")["browser_invites"] == {"member": "cyrene-member", "admin": "cyrene-admin"}
    return [(op, args) for op, args in calls if op in ("invite_create", "appoint", "setup_launch")]


def test_the_founder_invites_before_the_launch_after_which_a_codex_may_not_let_them(tmp_path, monkeypatch):
    calls = launched_by_its_founder(tmp_path, monkeypatch)
    assert [op for op, _ in calls] == ["invite_create", "invite_create", "setup_launch"]


def test_the_founder_takes_the_office_of_the_mundus_file_before_the_launch(tmp_path, monkeypatch):
    calls = launched_by_its_founder(tmp_path, monkeypatch, office="registry.registrar")
    assert calls[-2:] == [("appoint", {"position": "registry.registrar", "user": "frank"}), ("setup_launch", {})]


def test_what_the_codex_lets_the_founder_do_no_longer_is_proposed():
    refused = {"ok": False, "error": "realm_configure needs realm.configure", "kind": "forbidden"}
    call, calls = founder({"realm_configure": refused, "proposal_create": {"ok": True, "proposal": "P-3"}})
    assert mundus_realms.ask(call, "realm_configure", {"test_mode": True}) == {
        "ok": True, "proposal": "P-3", "requires_vote": True}
    assert calls[-1][1]["action"] == {"op": "realm_configure", "args": {"test_mode": True}}
    call, _ = founder({"realm_configure": {"ok": True}})
    assert mundus_realms.ask(call, "realm_configure", {}) == {"ok": True}


def test_a_version_the_checkout_holds_but_the_registry_does_not_is_reported_not_installed(tmp_path, monkeypatch):
    m, _ = checkout(tmp_path, version="2.0.0")
    monkeypatch.setattr(mundus_realms, "published", lambda m: {"voting": ["1.2.0"]})
    call, calls = founder({"status": {"ok": True, "status": "setup", "installs_by_checksum": True},
                           "extension_list": {"ok": True, "extensions": []}})
    [result] = mundus_realms.install_extensions(m, call, "", [])
    assert not result["ok"] and "not published" in result["error"]
    assert "extension_install" not in [op for op, _ in calls]


def test_a_realm_whose_release_ignores_checksums_is_reported_and_nothing_installed(tmp_path, monkeypatch):
    from realms.cli.package_digest import UNCHECKED

    m, _ = checkout(tmp_path)
    monkeypatch.setattr(mundus_realms, "published", lambda m: {"voting": ["1.2.0"]})
    call, calls = founder({"status": {"ok": True, "status": "setup"}, "extension_list": {"ok": True, "extensions": []}})
    [result] = mundus_realms.install_extensions(m, call, "", [])
    assert result == {"extension": "voting", "ok": False, "error": UNCHECKED}
    assert "extension_install" not in [op for op, _ in calls]


@pytest.mark.parametrize("cloned", [False, True])
def test_a_source_that_is_not_public_stops_up_before_the_others(monkeypatch, tmp_path, capsys, cloned):
    ran = []
    if cloned:
        (tmp_path / "geister" / ".git").mkdir(parents=True)

    def git(command, **options):
        ran.append((command, options))
        return subprocess.CompletedProcess(command, 128)

    monkeypatch.setattr(subprocess, "run", git)
    m = mundus_local.Mundus(name="proof", spec={}, state=tmp_path, realms_dir=tmp_path,
                            sources={repo: tmp_path / repo for repo in mundus_local.REPOS})
    with pytest.raises(SystemExit):
        mundus_local.fetch_sources(m)
    (command, options), = ran
    assert ("fetch" if cloned else "clone") in command and str(tmp_path / "geister") in command
    assert options["env"]["GIT_TERMINAL_PROMPT"] == "0"
    said = capsys.readouterr().out
    assert "geister: git could not read" in said and '"sources" in proof\'s file' in said
