"""The realms of a local mundus: what each one keeps its accounts in."""

import json
from types import SimpleNamespace

import pytest

from realms.cli.commands import mundus_realms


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
    m = mundus(tmp_path, [{"name": "valencia", "codex": "dominion", "currency": "DEMO"}], {"dominion": "DOM"})
    assert mundus_realms.currency(m, "valencia") == "DEMO"


def test_else_the_codex_bills_in_its_own(tmp_path):
    m = mundus(tmp_path, [{"name": "capital", "codex": "dominion"}], {"dominion": "DOM"})
    assert mundus_realms.currency(m, "capital") == "DOM"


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
