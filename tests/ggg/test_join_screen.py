"""The join screen: what people accept before they join. The realm's host sets it, each quarter takes its capital's, and of
every change the realm keeps the second and the checksum (api.join_screen, core.legal_texts)."""

import hashlib
import json
import pathlib

import pytest

import fake_chain
import world
from api import join_screen, quarters
from core import legal_texts
from fake_chain import peer, rejects
from ggg import Event, LegalText, Realm
from kit import call, denied, fire_timers, later, ok, rows
from test_quarter_settings import SETTINGS, push, sent
from test_quarters import CAPITAL, capital, quarter

FIRST = "# Before you join\n**This is a test.** Be kind.\n☐ I accept the [Terms of Use](https://example.org/terms).\nButton: Go on"
SECOND = FIRST.replace("Be kind.", 'Be "kind", a València.')
SRC = pathlib.Path(__file__).resolve().parents[2] / "src"


def sha256(text):
    return hashlib.sha256(text.encode()).hexdigest()


def shown():
    return ok("join_screen", fake_chain.ANONYMOUS)


def test_a_realm_without_a_join_screen_names_the_marketplace_that_has_the_standard_one():
    world.build()
    none = {"ok": True, "doc": "join", "text": "", "blocks": [], "changes": []}
    assert shown() == {**none, "marketplace": ""}
    Realm["1"].marketplace_canister_id = "market"
    assert shown() == {**none, "marketplace": "market"}
    ok("host_join_screen", "ctl", text=FIRST)
    assert "marketplace" not in shown()


def test_the_realm_keeps_the_text_in_use_and_the_second_and_checksum_of_every_change():
    world.build()
    first = ok("host_join_screen", "ctl", text=FIRST)
    assert first["sha256"] == sha256(FIRST)
    later(60)
    assert ok("host_join_screen", "ctl", text="\r\n" + FIRST.replace("\n", "\r\n") + "\n\n") == first, "the same text"
    second = ok("host_join_screen", "ctl", text=SECOND)
    now = shown()
    assert now["text"] == SECOND and [b["kind"] for b in now["blocks"]] == ["title", "text", "box", "button"]
    assert now["blocks"][2] == {"kind": "box", "runs": [
        {"text": "I accept the "}, {"text": "Terms of Use", "href": "https://example.org/terms"}, {"text": "."}]}
    assert now["changes"] == [{"set_at": first["set_at"], "sha256": sha256(FIRST)},
                              {"set_at": first["set_at"] + 60, "sha256": sha256(SECOND)}]
    assert second["set_at"] == first["set_at"] + 60
    assert "Be kind." not in str([row.value for row in rows(LegalText)] + [(e.args, e.result) for e in rows(Event)]), "nor in the log"
    assert [e.op for e in rows(Event)].count("host_join_screen") == 2, "the audit log has each change"


@pytest.mark.parametrize("text, why", [
    ("", "the first line"), ("Before you join\nBe kind.", "the first line"), ("# A\n# B\nBe kind.\n☐ Yes.", "the first line"),
    ("# Before you join\n☐ Yes.", "no text"), ("# Before you join\nBe kind.", "the box to tick"),
    (FIRST + "\n☐ And this.", "the box to tick"), (FIRST + "\nButton: ", "no words"),
    (FIRST.replace("https:", "javascript:"), "must start with https://"),
    ("# T\n☐ Yes.\n" + "é" * 10_000, "at most 20,000 bytes"), (7, "text is a text")])
def test_a_text_with_a_mistake_is_refused_and_the_old_one_stays(text, why):
    world.build()
    ok("host_join_screen", "ctl", text=FIRST)
    assert why in call("host_join_screen", "ctl", text=text)["error"]
    assert shown()["text"] == FIRST and len(shown()["changes"]) == 1


def test_only_the_host_sets_it_the_installer_until_the_launch():
    world.build()
    Realm["1"].installer_canister_id = "installer"
    ok("host_join_screen", "installer", text=FIRST)
    Realm["1"].status = "beta"
    denied("host_join_screen", "installer", text=SECOND)
    world.person("ada", "admin")  # holds all, and is no host
    assert "only the realm's host does this" in denied("host_join_screen", "ada", text=SECOND)
    denied("host_join_screen", "alice", text=SECOND)
    assert shown()["text"] == FIRST


def test_the_capital_tells_its_quarters_the_checksum_when_the_text_changes():
    capital("south")
    ok("host_join_screen", "ctl", text=FIRST)
    fire_timers()
    (body,) = sent("south", quarters.SETTINGS_TOPIC)
    assert body["join_screen"] == sha256(FIRST) and FIRST not in json.dumps(body)
    fake_chain.state["calls"].clear()
    ok("host_join_screen", "ctl", text=FIRST)
    fire_timers()
    assert sent("south", quarters.SETTINGS_TOPIC) == []
    assert ok("quarter_sync", "south", population=1)["settings"]["join_screen"] == sha256(FIRST)


def test_a_quarter_keeps_its_own_copy_of_its_capitals_text_with_its_own_history(monkeypatch):
    quarter(monkeypatch, "south")
    assert "the capital: set it on" in call("host_join_screen", "ctl", text=FIRST)["error"]
    given = peer(CAPITAL, join_screen={"ok": True, "text": FIRST})
    assert "join_screen" in push({**SETTINGS, "join_screen": sha256(FIRST)})["configured"]
    push({**SETTINGS, "join_screen": sha256(FIRST)})
    assert len(given.sent("join_screen")) == 1, "the same checksum: nothing to read"
    given.answer("join_screen", {"ok": True, "text": SECOND})
    push({**SETTINGS, "join_screen": sha256(SECOND)})
    push({**SETTINGS, "join_screen": ""})  # a capital without one
    push(SETTINGS)  # a capital on the previous release
    assert shown()["text"] == SECOND and [c["sha256"] for c in shown()["changes"]] == [sha256(FIRST), sha256(SECOND)]
    assert len(given.sent("join_screen")) == 2


@pytest.mark.parametrize("answer", [rejects("the capital is busy"), {"ok": False, "error": "the capital is busy"}])
def test_a_text_that_cannot_be_read_holds_up_nothing_and_is_asked_for_again(monkeypatch, answer):
    quarter(monkeypatch, "south")
    settings = {**SETTINGS, "name": "Later", "join_screen": sha256(FIRST)}
    given = peer(CAPITAL, join_screen=answer, quarter_sync={
        "ok": True, "rev": 5, "codex": {"id": "", "version": ""}, "index": 1, "zones": [], "settings": settings,
        "directory": [{"id": CAPITAL, "name": "Capital", "index": 0, "status": "active"}]})
    ok("quarter_sync", "ctl")
    state = Realm["1"].sync_state
    assert Realm["1"].name == "Later" and "rev" not in state and shown()["text"] == ""
    assert "the capital is busy" in push(settings)["join_screen_error"]
    given.answer("join_screen", {"ok": True, "text": FIRST})
    ok("quarter_sync", "ctl")
    assert Realm["1"].sync_state["rev"] == 5 and join_screen.checksum() == sha256(FIRST)


def test_the_marketplace_reads_a_text_with_the_same_code():
    ours, theirs = ((SRC / where / "core" / "legal_texts.py").read_text() for where in ("realm_backend", "marketplace_backend"))
    parts = [source[source.index("\nLINKS = "):].split("def init_legal_texts") for source in (ours, theirs)]
    assert parts[0][0] == parts[1][0]
    assert parts[0][1].split("global _texts")[1] == parts[1][1].split("global _texts")[1]


def test_the_history_of_a_document_is_its_own(monkeypatch):
    kept = {}
    monkeypatch.setattr(legal_texts, "_texts", type("Kept", (), {"get": kept.get, "insert": kept.__setitem__})())
    assert legal_texts.last_change("join") == {}
    with pytest.raises(ValueError, match="doc is one of join"):
        legal_texts.get_legal_text("terms")
