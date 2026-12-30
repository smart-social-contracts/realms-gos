"""The legal texts of realmsgos.org: a controller sets them, and the site reads them with ``get_legal_text``, so none is in
the code."""

import hashlib
import json
import re

import pytest

from .conftest import MockStorage, mock_ic
from .test_access_table import MARKETPLACE, act_as, main

from marketplace_backend.core.legal_texts import DOCS, MAX_BYTES, blocks

FIRST = "# Terms of Use\n\n## 1. Who we are\nWe are us."
SECOND = '# Terms of Use\n\n## 1. Who we are\nWe are "us", in València.'
DEVELOPER = "# Developer Terms\n**This is a test.** Be kind.\n☐ I accept the [Terms](https://example.org/terms)."
JOIN = DEVELOPER.replace("Developer Terms", "Before you join") + "\nButton: Go on"
SETTERS = {"terms": main.set_terms, "privacy": main.set_privacy, "developer": main.set_developer_terms, "join": main.set_join_screen}


@pytest.fixture(autouse=True)
def controller():
    main.init_legal_texts(MockStorage())
    act_as("controller")


def put(doc, text, second=1_798_000_000):
    mock_ic.time.return_value = second * 1_000_000_000 + 7
    return json.loads(SETTERS[doc](text))


def read(doc="terms"):
    reply = json.loads(main.get_legal_text(json.dumps({"doc": doc})))
    assert reply.pop("blocks") == blocks(reply["text"])
    return reply


def change(text, second=1_798_000_000):
    return {"set_at": second, "sha256": hashlib.sha256(text.encode()).hexdigest()}


def test_the_texts_have_a_stable_memory_of_their_own():
    source = (MARKETPLACE / "main.py").read_text()
    assert re.findall(r"^(\w+) = StableBTreeMap\[.*?\]\(memory_id=(\d+)", source, re.M) == [("storage", "1"), ("legal_texts", "2")]
    assert "\ninit_legal_texts(legal_texts)\n" in source


def test_there_is_no_text_until_a_controller_sets_one():
    for doc in DOCS:
        assert read(doc) == {"success": True, "doc": doc, "text": "", "changes": []}


def test_only_the_text_in_use_is_kept_with_the_date_and_checksum_of_every_change():
    kept = MockStorage()
    main.init_legal_texts(kept)
    assert put("terms", FIRST) == {"success": True, "doc": "terms", **change(FIRST)}
    assert put("terms", "\r\n" + FIRST.replace("\n", "\r\n") + "\n\n", 1_798_000_001) == {"success": True, "doc": "terms", **change(FIRST)}
    assert put("terms", SECOND, 1_798_000_002)["sha256"] == change(SECOND)["sha256"]
    assert put("privacy", "# Privacy Policy\nWe keep little.")["doc"] == "privacy"
    assert put("developer", DEVELOPER)["doc"] == "developer"
    assert put("join", JOIN)["doc"] == "join"
    assert read() == {"success": True, "doc": "terms", "text": SECOND, "changes": [change(FIRST), change(SECOND, 1_798_000_002)]}
    assert read("privacy")["text"] == "# Privacy Policy\nWe keep little."
    assert read("join")["text"] == JOIN
    assert read("developer")["text"] == DEVELOPER and len(read("developer")["changes"]) == 1
    keys = ("terms", "terms:0", "terms:1", "terms:2", "terms:3")
    assert [kept.get(key) for key in keys] == [
        SECOND, "2", f"1798000000 {change(FIRST)['sha256']}", f"1798000002 {change(SECOND)['sha256']}", None]


@pytest.mark.parametrize("doc, text, why", [
    ("terms", "", "the first line"), ("terms", "Terms of Use\nBe kind.", "the first line"), ("terms", "#\nBe kind.", "no words"),
    ("terms", "# Terms of Use\n# 1. Who we are\nUs.", "the first line"), ("terms", "# Terms of Use\n## 1. Us", "no text"),
    ("terms", "# T\n" + "é" * (MAX_BYTES // 2), "at most 60,000 bytes"), ("terms", DEVELOPER, "no box to tick"),
    ("terms", FIRST + " [x](javascript:alert(1))", "must start with https://"), ("developer", FIRST, "the box to tick"),
    ("developer", DEVELOPER + "\n☐ And this.", "the box to tick"), ("developer", FIRST + "\n☐ ****", "the box has no words"),
    ("join", FIRST, "the box to tick")])
def test_a_text_with_a_mistake_is_refused_and_the_old_one_stays(doc, text, why):
    before = {"terms": FIRST, "developer": DEVELOPER, "join": JOIN}[doc]
    put(doc, before)
    reply = put(doc, text)
    assert reply["success"] is False and why in reply["error"]
    assert (read(doc)["text"], len(read(doc)["changes"])) == (before, 1)


def test_the_longest_text_is_stored_whole():
    text = "# T\n" + "x" * (MAX_BYTES - 4)
    assert put("privacy", text)["success"] is True
    assert read("privacy")["text"] == text


@pytest.mark.parametrize("args", ["", "[]", "{}", '{"doc": "signin"}', '{"doc": "terms", "version": 1}'])
def test_a_text_that_is_not_there_is_an_error(args):
    put("terms", FIRST)
    reply = json.loads(main.get_legal_text(args))
    assert reply["success"] is False and reply["error"]


def test_a_text_copied_from_google_docs_as_markdown_is_read_as_it_looks_there():
    text = """# **Before you publish**

**This is a test.** Don't use *real* money \\[yet\\] at 5 \\* 2 ** 3 [a] (b), see [A (b)](https://example.org/A_(b)), [c](https://d.e/(f

## **What we collect**

☐ I accept the [**Terms** of Use](https://example.org/terms), which **can [change](mailto:c@example.org)**."""
    assert blocks(text) == [
        {"kind": "title", "text": "Before you publish"},
        {"kind": "text", "runs": [{"text": "This is a test.", "bold": True},
                                  {"text": " Don't use *real* money [yet] at 5 * 2 ** 3 [a] (b), see "},
                                  {"text": "A (b)", "href": "https://example.org/A_(b)"}, {"text": ", [c](https://d.e/(f"}]},
        {"kind": "heading", "text": "What we collect"},
        {"kind": "box", "runs": [{"text": "I accept the "}, {"text": "Terms of Use", "href": "https://example.org/terms"},
                                 {"text": ", which "}, {"text": "can ", "bold": True},
                                 {"text": "change", "bold": True, "href": "mailto:c@example.org"}, {"text": "."}]}]
