"""The legal texts of realmsgos.org: a controller sets them, and the site reads them with ``get_legal_text``, so none is in
the code."""

import json
import re

import pytest

from .conftest import MockStorage, mock_ic
from .test_access_table import MARKETPLACE, act_as, main

from marketplace_backend.core.legal_texts import DOCS, MAX_BYTES, blocks

FIRST = "# Terms of Use\n\n## 1. Who we are\nWe are us."
SECOND = '# Terms of Use\n\n## 1. Who we are\nWe are "us", in València.'
DEVELOPER = "# Developer Terms\n**This is a test.** Be kind.\n☐ I accept the [Terms](https://example.org/terms)."
SETTERS = {"terms": main.set_terms, "privacy": main.set_privacy, "developer": main.set_developer_terms}


@pytest.fixture(autouse=True)
def controller():
    main.init_legal_texts(MockStorage())
    act_as("controller")


def put(doc, text, second=1_798_000_000):
    mock_ic.time.return_value = second * 1_000_000_000 + 7
    return json.loads(SETTERS[doc](text))


def read(doc="terms", **version):
    reply = json.loads(main.get_legal_text(json.dumps({"doc": doc, **version})))
    assert reply.pop("blocks") == blocks(reply["text"])
    return reply


def test_the_texts_have_a_stable_memory_of_their_own():
    source = (MARKETPLACE / "main.py").read_text()
    assert re.findall(r"^(\w+) = StableBTreeMap\[.*?\]\(memory_id=(\d+)", source, re.M) == [("storage", "1"), ("legal_texts", "2")]
    assert "\ninit_legal_texts(legal_texts)\n" in source


def test_there_is_no_text_until_a_controller_sets_one():
    for doc in DOCS:
        assert read(doc) == {"success": True, "doc": doc, "version": 0, "text": "", "versions": []}


def test_each_text_keeps_all_its_versions_with_their_dates():
    assert put("terms", FIRST) == {"success": True, "doc": "terms", "version": 1, "set_at": 1_798_000_000}
    assert put("terms", "\r\n" + FIRST.replace("\n", "\r\n") + "\n\n", 1_798_000_001)["version"] == 1, "no new version"
    assert put("terms", SECOND, 1_798_000_002)["version"] == 2
    assert put("privacy", "# Privacy Policy\nWe keep little.")["doc"] == "privacy"
    assert put("developer", DEVELOPER)["doc"] == "developer"
    assert read() == {"success": True, "doc": "terms", "version": 2, "text": SECOND, "versions": [1_798_000_000, 1_798_000_002]}
    assert (read(version=1)["text"], read(version=0)["text"]) == (FIRST, "")
    assert read("privacy")["text"] == "# Privacy Policy\nWe keep little."
    assert read("developer")["text"] == DEVELOPER


@pytest.mark.parametrize("doc, text, why", [
    ("terms", "", "the first line"), ("terms", "Terms of Use\nBe kind.", "the first line"), ("terms", "#\nBe kind.", "no words"),
    ("terms", "# Terms of Use\n# 1. Who we are\nUs.", "the first line"), ("terms", "# Terms of Use\n## 1. Us", "no text"),
    ("terms", "# T\n" + "é" * (MAX_BYTES // 2), "at most 60,000 bytes"), ("terms", DEVELOPER, "no box to tick"),
    ("terms", FIRST + " [x](javascript:alert(1))", "must start with https://"), ("developer", FIRST, "the box to tick"),
    ("developer", DEVELOPER + "\n☐ And this.", "the box to tick"), ("developer", FIRST + "\n☐ ****", "the box has no words")])
def test_a_text_with_a_mistake_is_refused_and_the_old_one_stays(doc, text, why):
    before = FIRST if doc == "terms" else DEVELOPER
    put(doc, before)
    reply = put(doc, text)
    assert reply["success"] is False and why in reply["error"]
    assert (read(doc)["text"], len(read(doc)["versions"])) == (before, 1)


def test_the_longest_text_is_stored_whole():
    text = "# T\n" + "x" * (MAX_BYTES - 4)
    assert put("privacy", text)["success"] is True
    assert read("privacy")["text"] == text


@pytest.mark.parametrize("args", ["", "[]", "{}", '{"doc": "join"}', '{"doc": "terms", "version": 2}',
                                  '{"doc": "terms", "version": -1}', '{"doc": "terms", "version": "1"}'])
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
