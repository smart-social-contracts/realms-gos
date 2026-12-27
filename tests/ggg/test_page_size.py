"""A page of a list whose rows hold free text or a Json field ends by size too: it never comes to more than
core.db.PAGE_BYTES bytes of JSON in UTF-8, holds at least one row, and ``next`` goes on from the first row it left out, both
ways. And a proposal or a tender is filed with a title and a description of a bounded length."""
import json

import pytest

import fake_chain
import ggg_methods as g
import world
from core.texts import LONG as DESCRIPTION_MAX, SHORT as TITLE_MAX
from core import db
from ggg import Proposal, Realm, Tender
from kit import call, denied, ok

TEXT = "x" * 60_000
COUNT = 60
pytestmark = pytest.mark.usefixtures("canister_json_text")  # the bounds as the canister writes JSON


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
        sizes.append(len(json.dumps(out["proposals"]).encode("utf-8")))
        nxt = out["next"]
        if nxt is None:
            return ids, sizes


@pytest.mark.parametrize("args", [{}, {"status": "voting"}, {"tags": ["trees"]}, {"newest_first": True},
                                  {"newest_first": True, "tags": ["trees"], "status": "voting"}],
                         ids=["plain", "by status", "by tags", "newest first", "newest first by tags and status"])
def test_a_page_of_heavy_proposals_stays_under_the_limit_and_next_reads_each_once(heavy, args):
    ids, sizes = followed(**args)
    assert sorted(ids, key=lambda i: int(i[2:])) == heavy and len(ids) == len(set(ids)) == COUNT
    assert max(sizes) <= db.PAGE_BYTES and len(sizes) > 1  # 16 rows a page: not the 100 asked for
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
    monkeypatch.setattr(db, "PAGE_BYTES", 10_000)  # each proposal weighs about 60,000
    out = ok("proposal_list", "stranger-1", count=5)
    assert [p["id"] for p in out["proposals"]] == heavy[:1] and out["next"] == int(Proposal["id", heavy[1]]._id)
    ids, sizes = followed(count=5)
    assert ids == heavy and len(sizes) == COUNT


def test_the_other_lists_with_free_text_end_by_size_too(monkeypatch):
    world.build()
    now = fake_chain.now()
    made = [ok("tender_create", "carla", title=f"Works {i}", description="y" * 5_000, requester="Infrastructure",
               opens_at=now, closes_at=now + 3600, rubric={"price": 100_000_000})["tender"] for i in range(5)]
    monkeypatch.setattr(db, "PAGE_BYTES", 12_000)  # two tenders a page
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


# ---- What a member files is bounded; the lists of it end by size --------------------------------------------------------

from core import op, texts  # noqa: E402
from ic_python_db import Database  # noqa: E402

FIELDS = sorted((name, path, most) for name, fields in texts.LIMITS.items() for path, most in fields.items())


# The bounded fields that GGG types as a Ref: a value of theirs is a reference, which comes back through GGG as the same text.
REFS = {("dispute_file", "subject")}


def text_of(name, path, n):
    """A text of ``n`` characters for ``path`` of operation ``name``: a reference where GGG takes one."""
    return "Contract:" + "c" * (n - 9) if (name, path) in REFS else "x" * n


def text_args(path, value):
    field, _, inner = path.partition("[].")
    return {field: [{"user": "zed", inner: value}]} if inner else {field: value}


def test_every_bounded_text_is_an_argument_of_an_operation():
    assert set(texts.LIMITS) <= set(op.ops())


@pytest.mark.parametrize("name,path,most", FIELDS, ids=[f"{n}-{p}" for n, p, _ in FIELDS])
def test_a_text_one_character_too_long_is_refused_and_nothing_is_stored(name, path, most):
    world.build()
    storage = Database.get_instance()._db_storage
    before = dict(storage.items())
    refused = call(name, "ctl", **text_args(path, text_of(name, path, most + 1)))
    assert not refused["ok"] and f"is a text of at most {most} characters" in refused["error"], refused
    assert dict(storage.items()) == before
    at_most = call(name, "ctl", **text_args(path, text_of(name, path, most)))  # it may lack other arguments, not this
    assert "is a text of at most" not in str(at_most.get("error")), at_most


@pytest.mark.parametrize("name,path,most", FIELDS, ids=[f"{n}-{p}" for n, p, _ in FIELDS])
def test_a_text_too_long_is_refused_as_a_proposals_action_and_nothing_is_filed(name, path, most):
    world.build()
    storage = Database.get_instance()._db_storage
    before = dict(storage.items())
    action = {"op": name, "args": text_args(path, text_of(name, path, most + 1))}
    refused = call("proposal_create", "alice", title="Carry it", action=action)
    assert not refused["ok"] and f"is a text of at most {most} characters" in refused["error"], refused
    assert dict(storage.items()) == before


def test_a_text_too_long_is_refused_when_a_delegate_prepares_it_for_the_member():
    """A call a delegate prepares runs once the member approves it: one the run would refuse is not prepared."""
    from core import pending
    world.build()
    ok("delegation_grant", "alice", delegate="claude-conn", groups=["*"], expires_in=30 * 86400)
    storage = Database.get_instance()._db_storage
    prepared = 0
    for name, path, most in FIELDS:
        args = text_args(path, text_of(name, path, most + 1))
        before = dict(storage.items())
        asked = pending.asked_under("alice", "claude-conn", op.ops()[name], args)
        refused = call(name, "claude-conn", on_behalf_of="alice", **args)
        assert not refused["ok"] and dict(storage.items()) == before, (name, refused)
        # A call that asks the member each time is prepared, unless refused first (a grant that does not cover it):
        # with a text too long it is refused there, before the member is asked.
        prepared += bool(asked) and f"is a text of at most {most} characters" in refused["error"]
    assert prepared >= 5


TEXT_ONLY = [f for f in FIELDS if f[:2] not in texts.JSON]


@pytest.mark.parametrize("name,path,most", TEXT_ONLY, ids=[f"{n}-{p}" for n, p, _ in TEXT_ONLY])
def test_a_record_given_for_a_text_is_refused_not_trapped(name, path, most):
    world.build()
    refused = call(name, "ctl", **text_args(path, {"a": 1}))
    assert (refused["ok"], refused["kind"]) == (False, "invalid_argument") and "is a text of at most" in refused["error"]


def test_a_request_body_is_json_measured_as_written():
    world.build()
    assert ok("request_file", "alice", kind="access_to_information", body={"text": "b" * 1_000})
    too_long = {"text": "b" * texts.LONG}
    assert "is a text of at most" in denied("request_file", "alice", kind="access_to_information", body=too_long)


def follow(name, caller, key, **args):
    """Every row of ``name``'s list ``key``, following ``next``, and how many pages it took."""
    rows, pages, nxt = [], 0, None
    while True:
        out = ok(name, caller, **args, **({"from": nxt} if nxt is not None else {}))
        rows += out[key]
        pages += 1
        nxt = out["next"]
        if nxt is None:
            return rows, pages


def three_of_each():
    """Agora where members filed three disputes, requests with messages, entitlement applications, attributes and home
    cells, each row a few thousand characters at most, as the limits let them."""
    depts = world.build()
    world.seat("health.clerk", "carla", depts["Health"], "request.decide", "attribute.review")
    for i in range(3):
        ok("dispute_file", "alice", respondent="mallory", title=f"{i}" + "t" * 250, subject="Contract:" + "c" * 247)
        r = ok("request_file", "alice", kind="access_to_information", subject="s" * 256, body={"text": "b" * 3_000},
               department="Health")["request"]
        ok("filing_message", "alice", filing=f"Request:{r}", body="m" * 3_000)
        ok("entitlement_apply", "alice", kind=f"permit-{i}", subject="s" * 256)
        ok("attribute_submit", "alice", kind=f"note-{i}", value="v" * 3_000, ref="r" * 256)
        ok("zone_set", world.PEOPLE[i], zone=f"871f1d48{i}ffffff", name="n" * 256, kind="residential")
        ok("zone_define", "ctl", zone=f"district-{i}", name="d" * 256, kind="district")  # land_map lists no one's cell
    return r


LISTS = [("dispute_list_all", "ctl", "disputes", {}), ("dispute_list_mine", "alice", "disputes", {}),
         ("request_list", "carla", "requests", {}),
         ("entitlement_list", "alice", "entitlements", {}), ("attribute_list", "alice", "attributes", {}),
         ("attribute_pending_list", "carla", "attributes", {}), ("user_list", "ctl", "users", {}),
         ("organization_list", "ctl", "organizations", {}), ("land_map", "ctl", "zones", {})]


@pytest.mark.parametrize("name,caller,key,args", LISTS, ids=[n for n, *_ in LISTS])
def test_an_office_list_of_rows_heavier_than_a_page_reads_each_row_once(name, caller, key, args, monkeypatch):
    three_of_each()
    whole, _ = follow(name, caller, key, **args)
    monkeypatch.setattr(db, "PAGE_BYTES", 200)  # lighter than any row: one row a page
    rows, pages = follow(name, caller, key, **args)
    assert rows == whole and pages == len(whole) and len(whole) >= 2


def test_the_messages_of_a_filing_end_by_size_too(monkeypatch):
    r = three_of_each()
    for _ in range(2):
        ok("filing_message", "alice", filing=f"Request:{r}", body="m" * 3_000)
    monkeypatch.setattr(db, "PAGE_BYTES", 5_000)
    rows, pages = follow("filing_messages", "alice", "messages", filing=f"Request:{r}")
    assert len(rows) == pages == 3


EMOJI = "\U0001F600"  # one character, 4 bytes in UTF-8: the canister's JSON keeps it as it is (canister_json)


def test_a_page_of_rows_full_of_emoji_stays_under_its_bound_in_utf8_bytes_and_next_goes_on():
    """Requests whose body fills its field with four-byte characters: each row is about 262 kB of UTF-8, which a bound
    in characters would count as 65 thousand. A page stays under PAGE_BYTES in bytes, and ``next`` reads every row."""
    depts = world.build()
    world.seat("health.clerk", "carla", depts["Health"], "request.decide")
    room = db.JSON_MAX - len(json.dumps({"text": ""}))
    filed = [ok("request_file", "alice", kind="access_to_information", body={"text": EMOJI * room},
                department="Health")["request"] for _ in range(8)]
    seen, cursor, pages = [], 1, 0
    while cursor:
        out = ok("request_list", "carla", **{"from": cursor})
        assert len(json.dumps(out["requests"]).encode("utf-8")) <= db.PAGE_BYTES or len(out["requests"]) == 1
        seen += [r["id"] for r in out["requests"]]
        cursor, pages = out["next"], pages + 1
    assert seen == filed and pages >= 3  # about three rows a page, not the 100 asked for
