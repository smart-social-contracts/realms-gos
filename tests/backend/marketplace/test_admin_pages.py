"""The admin and reviewer lists come in pages, each read bounded however many rows there are.

admin_list_listings_page, admin_list_users_page and list_pending_audits_page walk every row a page at a time; the
unpaged names answer with their first page.
"""

from marketplace_backend.api import admin as admin_api
from marketplace_backend.api import config as config_api
from marketplace_backend.api import developers as dev_api
from marketplace_backend.api import extensions as ext_api
from marketplace_backend.api import verification as ver_api
from marketplace_backend.core import models

from .conftest import grant_license
from .test_assistants import _create as create_assistant
from .test_codices import _create as create_codex
from .test_cursor_pages import _publish

ADMIN = "admin-1"


def _admin(as_caller):
    as_caller("controller", controller=True)
    assert config_api.add_admin(ADMIN)["success"]
    as_caller(ADMIN)


def _walk(fetch, field):
    rows, cursor, calls = [], 0, 0
    while True:
        page = fetch(cursor)
        rows.extend(page[field])
        calls += 1
        cursor = page["next_cursor"]
        if cursor == 0:
            return rows, calls


def _loads(monkeypatch, entity_cls):
    counted = []
    real = entity_cls.load.__func__

    def spy(cls, entity_id, *args, **kwargs):
        counted.append(entity_id)
        return real(cls, entity_id, *args, **kwargs)

    monkeypatch.setattr(entity_cls, "load", classmethod(spy))
    return counted


# ---- every listing


def test_the_listings_page_walks_every_listing_of_every_kind(as_caller, monkeypatch):
    for i in range(models.SCAN_BUDGET + 30):
        _publish(f"e{i}")
    for i in range(0, 120):
        ext_api.delist_extension("dev-1", f"e{i}")
    create_codex()
    create_assistant()
    _admin(as_caller)
    for i in range(120, 150):
        assert admin_api.delete_listing("ext", f"e{i}")["success"]
    loads = _loads(monkeypatch, models.ExtensionListingEntity)

    first = admin_api.list_listings_page(0, 100)
    read_by_the_first = len(loads)
    rows, calls = _walk(lambda c: admin_api.list_listings_page(c, 100), "listings")

    assert read_by_the_first <= models.SCAN_BUDGET  # not every row
    assert len(first["listings"]) == 100 and first["next_cursor"] != 0
    expected = [("ext", f"e{i}") for i in reversed(range(models.SCAN_BUDGET + 30)) if not 120 <= i < 150]
    assert [(r["item_kind"], r["item_id"]) for r in rows] == expected + [
        ("codex", "syntropia/membership"), ("assistant", "smart-social-contracts/ashoka"),
    ]
    assert calls > 1


def test_the_unpaged_listings_answer_with_the_first_page_of_each_kind(as_caller):
    for i in range(admin_api.PAGE_MAX + 20):
        _publish(f"e{i}")
    create_codex()
    _admin(as_caller)
    rows = admin_api.list_all_listings()
    assert len([r for r in rows if r["item_kind"] == "ext"]) == admin_api.PAGE_MAX
    assert ("codex", "syntropia/membership") in [(r["item_kind"], r["item_id"]) for r in rows]


def test_only_admins_see_the_listings_page(as_caller):
    _publish("e0")
    as_caller("someone")
    assert admin_api.list_listings_page(0, 10) == {"listings": [], "next_cursor": 0}


# ---- every user


def test_the_users_page_lists_each_principal_once(as_caller):
    for i in range(models.SCAN_BUDGET + 5):
        grant_license(f"dev-{i}")
    _admin(as_caller)
    assert dev_api.set_developer_name("dev-3", "Three")["success"]  # a licence and a name
    assert dev_api.set_developer_name("named-only", "Named")["success"]
    assert dev_api.set_user_suspended("dev-4", True, "spam")["success"]
    as_caller("controller", controller=True)
    assert config_api.add_reviewer("dev-5")["success"]  # a licence and a role
    assert config_api.add_reviewer("reviewer-only")["success"]
    as_caller(ADMIN)

    users, calls = _walk(lambda c: admin_api.list_users_page(c, 50), "users")

    principals = [u["principal"] for u in users]
    assert sorted(principals) == sorted(
        [f"dev-{i}" for i in range(models.SCAN_BUDGET + 5)] + ["named-only", "reviewer-only", ADMIN]
    )
    assert calls > 1
    by_principal = {u["principal"]: u for u in users}
    assert by_principal["dev-3"]["display_name"] == "Three"
    assert by_principal["dev-4"]["is_suspended"] is True
    assert by_principal["dev-5"]["is_reviewer"] is True and by_principal["dev-5"]["has_license"] is True
    assert by_principal[ADMIN]["is_admin"] is True


def test_the_unpaged_users_still_count_what_each_owns(as_caller):
    """Today's use of admin_list_users: a user with their roles and their listings counted."""
    _publish("e0")
    _publish("e1")
    create_codex()
    _admin(as_caller)
    users = {u["principal"]: u for u in admin_api.list_users()}
    assert (users["dev-1"]["extensions_count"], users["dev-1"]["codices_count"]) == (2, 1)
    assert users[ADMIN]["is_admin"] is True


def test_only_admins_see_the_users_page(as_caller):
    grant_license("dev-1")
    as_caller("someone")
    assert admin_api.list_users_page(0, 10) == {"users": [], "next_cursor": 0}


# ---- the reviewer queue


def test_the_queue_page_reads_the_queued_listings_and_no_other(as_caller, monkeypatch):
    _publish("waiting-old")
    for i in range(models.SCAN_BUDGET + 30):
        _publish(f"decided-{i}")
    as_caller("controller", controller=True)
    for i in range(models.SCAN_BUDGET + 30):
        assert ver_api.set_verification_status(
            item_kind="ext", item_id=f"decided-{i}", status="rejected", notes=""
        )["success"]
    _publish("waiting-new")
    create_codex()
    as_caller("controller", controller=True)
    loads = _loads(monkeypatch, models.ExtensionListingEntity)

    page = ver_api.list_pending_audits_page(0, 20)

    assert [(r["item_kind"], r["item_id"]) for r in page["listings"]] == [
        ("ext", "waiting-new"), ("ext", "waiting-old"), ("codex", "syntropia/membership"),
    ]
    assert page["next_cursor"] == 0
    assert len(loads) == 2


def test_the_queue_comes_in_pages(as_caller):
    for i in range(25):
        _publish(f"w{i}")
    as_caller("controller", controller=True)
    rows, calls = _walk(lambda c: ver_api.list_pending_audits_page(c, 10), "listings")
    assert [r["item_id"] for r in rows] == [f"w{i}" for i in reversed(range(25))]
    assert calls == 3
    assert len(ver_api.list_pending_audits()) == 25  # the unpaged name: the first page of each kind


def test_only_reviewers_see_the_queue_page(as_caller):
    _publish("w0")
    as_caller("someone")
    assert ver_api.list_pending_audits_page(0, 10) == {"listings": [], "next_cursor": 0}
