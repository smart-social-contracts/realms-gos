"""proposal_list with ``newest_first`` lists from the newest proposal down, in pages whose ``next`` runs downwards: every
proposal once, none missing, with the filters the list from the oldest up has, and at the cost of the page, read from
the end, not of every proposal. Without it the list is as it was."""

import random

import kit
import world
from api import proposals
from ggg import Proposal
from ic_python_db import Database
from kit import call, ok

STATUSES = ("voting", "executed", "rejected")
VOCABULARY = ["parks", "roads", "a", "a|c", "a|n0000000000", "València", "x" * 64]


def file(title, **extra):
    return ok("proposal_create", "alice", title=title, **extra)["proposal"]


def number(proposal):
    return int(proposal.split("-")[1])


def pages(**args):
    """Follow ``next`` from the first page: the ids of each page, and the ``next`` that ended it."""
    out, start = [], args.pop("from", None)
    while True:
        reply = ok("proposal_list", "bob", **args, **({"from": start} if start is not None else {}))
        nxt = reply["next"] and int(reply["next"])
        out.append(([p["id"] for p in reply["proposals"]], nxt))
        if nxt is None:
            return out
        start = nxt


def found(**args):
    return [i for ids, _ in pages(**args) for i in ids]


def test_newest_first_pages_every_proposal_once_from_the_newest_down():
    world.build()
    ids = [file(f"p{i}") for i in range(25)]
    newest = list(reversed(ids))
    got = pages(newest_first=True, count=7)
    assert [i for page, _ in got for i in page] == newest
    assert [len(page) for page, _ in got] == [7, 7, 7, 4]
    assert [after for _, after in got[:-1]] == [number(page[0]) for page, _ in got[1:]]  # next is where a page starts
    # The other way, and the default, are as before
    assert found(count=7) == ids == found(newest_first=False, count=7)
    assert ok("proposal_list", "bob", count=3)["proposals"][0]["id"] == ids[0]


def test_both_orders_with_a_status_and_tags_are_what_the_proposals_say():
    world.build()
    shuffle = random.Random(11)
    for i in range(100):  # ids above 100, where a tag like "a|n0000000000" sorts among the entries of "a"
        file(f"before {i}")
    ids = []
    for i in range(45):
        ids.append(file(f"p{i}", tags=shuffle.sample(VOCABULARY, shuffle.randint(0, 3))))
        Proposal[ids[-1]].status = shuffle.choice(STATUSES)
    rows = [Proposal[str(n)] for n in range(1, number(ids[-1]) + 1)]
    for _ in range(40):
        tags = shuffle.sample(VOCABULARY, shuffle.randint(0, 3))
        status = shuffle.choice((None,) + STATUSES)
        count = shuffle.randint(1, 11)
        expected = [p.id for p in rows if (not tags or set(tags) & set(p.tags or [])) and (not status or p.status == status)]
        args = {"count": count, **({"tags": tags} if tags else {}), **({"status": status} if status else {})}
        up, down = pages(**args), pages(newest_first=True, **args)
        assert [i for page, _ in up for i in page] == expected, args
        assert [i for page, _ in down for i in page] == expected[::-1], args
        assert all(len(page) == count for page, _ in down[:-1]), args
        assert down[-1][1] is None


def test_a_proposal_filed_between_two_pages_leaves_none_out_and_none_twice():
    world.build()
    ids = [file(f"p{i}") for i in range(12)]
    first = ok("proposal_list", "bob", newest_first=True, count=5)
    late = file("filed between two pages")
    rest = found(newest_first=True, count=5, **{"from": int(first["next"])})
    listed = [p["id"] for p in first["proposals"]] + rest
    assert listed == list(reversed(ids))  # every proposal that was there, once; the late one is above the first page
    assert found(newest_first=True, count=5)[0] == late  # a new listing starts with it
    first = ok("proposal_list", "bob", count=5)
    later = file("filed between two pages, the other way")
    rest = found(count=5, **{"from": int(first["next"])})
    assert [p["id"] for p in first["proposals"]] + rest == ids + [late, later]


def test_a_newest_first_page_reads_its_page_and_not_the_realm(monkeypatch):
    world.build()
    for i in range(300):
        file(f"p{i}")
    Proposal["7"].status = "rejected"  # the one rejected proposal, far down
    monkeypatch.setattr(kit, "MIRROR", None)
    rows, keys = [], []
    load_some, field_index_page = Proposal.load_some, Database.field_index_page

    def counted_rows(cls, start, count):
        got = load_some(start, count)
        rows.extend(got)
        return got

    def counted_keys(self, *args):
        got = field_index_page(self, *args)
        keys.append(len(got))
        return got

    monkeypatch.setattr(Proposal, "load_some", classmethod(counted_rows))
    monkeypatch.setattr(Database, "field_index_page", counted_keys)
    page = ok("proposal_list", "bob", newest_first=True, count=10)
    assert [p["id"] for p in page["proposals"]] == [f"P-{n}" for n in range(300, 290, -1)] and page["next"] == 290
    assert len(rows) <= 11  # the page and the one after it, of 300
    page = ok("proposal_list", "bob", newest_first=True, status="rejected", count=10)
    assert [p["id"] for p in page["proposals"]] == ["P-7"] and page["next"] is None
    assert len(keys) <= 12 and sum(keys) <= 10  # a read for each doubling of the window, each of what it finds


def test_a_page_that_spends_its_reads_is_short_and_its_next_goes_on(monkeypatch):
    """Tags and a status that few proposals share, read from the newest down: the ids come from the status's list, each
    checked in both tags, and the one that matches is the oldest. A call spends ``CHECK_LIMIT`` reads at most, then
    returns what it has, short or empty, with ``next`` where it stopped; following ``next`` finds it."""
    world.build()
    Proposal[file("match", tags=["t", "u"])].status = "executed"  # P-1
    for i in range(29):  # P-2 to P-30: voting, on both tags
        Proposal[file(f"carrier {i}", tags=["t", "u"])].status = "voting"
    for i in range(15):  # P-31 to P-45: executed, on none
        Proposal[file(f"other {i}")].status = "executed"
    monkeypatch.setattr(proposals, "CHECK_LIMIT", 10)
    got = pages(newest_first=True, tags=["t", "u"], status="executed", count=5)
    assert [i for ids, _ in got for i in ids] == ["P-1"]
    assert got[0] == ([], 39) and len(got) > 2  # the first call spends its reads on P-40 to P-45
    nexts = [after for _, after in got[:-1]]
    assert nexts == sorted(nexts, reverse=True) and got[-1][1] is None  # next only goes down


def test_newest_first_is_true_or_false():
    world.build()
    file("p")
    for value in ("yes", 1, None, [True]):
        reply = call("proposal_list", "bob", newest_first=value)
        assert reply["ok"] is False and "newest_first is true or false" in reply["error"], value
