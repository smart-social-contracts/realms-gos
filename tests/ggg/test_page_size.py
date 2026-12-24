"""A page of a list whose rows hold free text or a Json field ends by size too: it never comes to more than
core.db.PAGE_CHARS characters of JSON, holds at least one row, and ``next`` goes on from the first row it left out, both
ways. And a proposal or a tender is filed with a title and a description of a bounded length."""
import json

import pytest

import fake_chain
import ggg_methods as g
import world
from api.proposals import DESCRIPTION_MAX, TITLE_MAX
from core import db
from ggg import Proposal, Realm, Tender
from kit import call, denied, ok

TEXT = "x" * 60_000
COUNT = 60


@pytest.fixture
def heavy():
    """Sixty proposals, each carrying an action with 60,000 characters of text, all tagged ``trees``: a default page
    of them would come to about six million characters."""
    world.build()
    assert Realm["1"].manifest_data.get("tag_index")  # the tags' own lists are read
    return [ok("proposal_create", "alice", title=f"Trees {i}", tags=["trees"],
               action={"op": "realm_configure", "args": {"manifesto": TEXT}})["proposal"] for i in range(COUNT)]


def followed(**args):
    """Every page of proposal_list with ``args``, following ``next``: the ids in the order read, and each page's size."""
    ids, sizes, nxt = [], [], None
    while True:
        out = ok("proposal_list", "stranger-1", **args, **({"from": nxt} if nxt is not None else {}))
        ids += [p["id"] for p in out["proposals"]]
        sizes.append(len(json.dumps(out["proposals"])))
        nxt = out["next"]
        if nxt is None:
            return ids, sizes


@pytest.mark.parametrize("args", [{}, {"status": "voting"}, {"tags": ["trees"]}, {"newest_first": True},
                                  {"newest_first": True, "tags": ["trees"], "status": "voting"}],
                         ids=["plain", "by status", "by tags", "newest first", "newest first by tags and status"])
def test_a_page_of_heavy_proposals_stays_under_the_limit_and_next_reads_each_once(heavy, args):
    ids, sizes = followed(**args)
    assert sorted(ids, key=lambda i: int(i[2:])) == heavy and len(ids) == len(set(ids)) == COUNT
    assert max(sizes) <= db.PAGE_CHARS and len(sizes) > 1  # 16 rows a page: not the 100 asked for
    if args.get("newest_first"):
        assert ids == list(reversed(heavy))


def test_the_ggg_list_follows_the_same_pages(heavy):
    fake_chain.state["caller"] = "stranger-1"
    ids, cursor = [], None
    while True:
        page = g.ggg_proposal_list({"cursor": cursor, "limit": None, "status": None, "tags": None})["Ok"]
        ids += [p["id"] for p in page["items"]]
        cursor = page["next"]
        if cursor is None:
            break
    assert ids == heavy


def test_a_row_larger_than_a_page_comes_alone_and_the_list_goes_on(heavy, monkeypatch):
    monkeypatch.setattr(db, "PAGE_CHARS", 10_000)  # each proposal weighs about 60,000
    out = ok("proposal_list", "stranger-1", count=5)
    assert [p["id"] for p in out["proposals"]] == heavy[:1] and out["next"] == int(Proposal["id", heavy[1]]._id)
    ids, sizes = followed(count=5)
    assert ids == heavy and len(sizes) == COUNT


def test_the_other_lists_with_free_text_end_by_size_too(monkeypatch):
    world.build()
    now = fake_chain.now()
    made = [ok("tender_create", "carla", title=f"Works {i}", description="y" * 5_000, requester="Infrastructure",
               opens_at=now, closes_at=now + 3600, rubric={"price": 100_000_000})["tender"] for i in range(5)]
    monkeypatch.setattr(db, "PAGE_CHARS", 12_000)  # two tenders a page
    seen, nxt = [], None
    while True:
        out = ok("tender_list", "alice", **({"from": nxt} if nxt is not None else {}))
        assert len(out["tenders"]) <= 2
        seen += [t["id"] for t in out["tenders"]]
        nxt = out["next"]
        if nxt is None:
            break
    assert seen == made


def test_a_title_and_a_description_are_bounded_when_filed_and_nothing_is_stored_otherwise():
    world.build()
    for args, what in (({"title": "t" * (TITLE_MAX + 1)}, "title"),
                       ({"title": "t", "description": "d" * (DESCRIPTION_MAX + 1)}, "description")):
        assert f"a {what} is a text of at most" in denied("proposal_create", "alice", **args)
        now = fake_chain.now()
        assert f"a {what} is a text of at most" in denied(
            "tender_create", "carla", requester="Infrastructure", opens_at=now, closes_at=now + 3600,
            rubric={"price": 100_000_000}, **args)
    assert (Proposal.count(), Tender.count()) == (0, 0)
    ok("proposal_create", "alice", title="t" * TITLE_MAX, description="d" * DESCRIPTION_MAX)
    assert "text" in call("proposal_create", "alice", title=["not", "text"])["error"]
