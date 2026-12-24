"""The verified views are complete whatever else is listed, and read only the verified listings.

The newest-first page, the search page and the rankings with verified_only read indexes that hold the active,
verified listings and no other ("shown"). However many other listings there are, and however many installs and likes
those have, a verified listing is on the first page it belongs on.
"""

import pytest

from marketplace_backend.api import admin as admin_api
from marketplace_backend.api import codices as codex_api
from marketplace_backend.api import config as config_api
from marketplace_backend.api import extensions as ext_api
from marketplace_backend.api import rankings as rank_api
from marketplace_backend.api import verification as ver_api
from marketplace_backend.core import models

from .conftest import grant_license
from .test_cursor_pages import _publish, _walk

REVIEWER = "reviewer-1"


def _verify(as_caller, extension_id):
    as_caller("controller", controller=True)
    assert config_api.add_reviewer(REVIEWER)["success"]
    as_caller(REVIEWER)
    assert ver_api.set_verification_status(
        item_kind="ext", item_id=extension_id, status="verified", notes=""
    )["success"]
    as_caller("dev-1")


def _crowd(n, prefix="other", **overrides):
    """``n`` listings that are not verified, published after the verified ones."""
    for i in range(n):
        _publish(f"{prefix}-{i}", **overrides)


def _loads(monkeypatch):
    counted = []
    real = models.ExtensionListingEntity.load.__func__

    def spy(cls, entity_id, *args, **kwargs):
        counted.append(entity_id)
        return real(cls, entity_id, *args, **kwargs)

    monkeypatch.setattr(models.ExtensionListingEntity, "load", classmethod(spy))
    return counted


def test_the_verified_page_is_complete_whatever_else_is_listed(as_caller, monkeypatch):
    as_caller("dev-1")
    _publish("real-one")
    _verify(as_caller, "real-one")
    _crowd(models.SCAN_BUDGET + 50)
    for i in range(0, 40):  # taken down by their owner: still rows
        ext_api.delist_extension("dev-1", f"other-{i}")

    loads = _loads(monkeypatch)
    page = ext_api.list_extensions_page(0, 20, True)

    assert [r["extension_id"] for r in page["listings"]] == ["real-one"]
    assert page["next_cursor"] == 0
    assert len(loads) == 1  # the verified listing, and no other


def test_the_verified_search_page_is_complete_whatever_else_matches(as_caller):
    as_caller("dev-1")
    _publish("voting-real", name="Voting")
    _verify(as_caller, "voting-real")
    _crowd(models.SCAN_BUDGET + 50, prefix="voting-copy", name="Voting")

    page = ext_api.search_extensions_page("voting", 0, 24, True)

    assert [r["extension_id"] for r in page["listings"]] == ["voting-real"]
    assert page["next_cursor"] == 0


@pytest.mark.parametrize("ranking", ["top_extensions_by_downloads", "top_extensions_by_likes"])
def test_a_verified_listing_is_ranked_however_many_others_outrank_it(as_caller, ranking):
    as_caller("dev-1")
    _publish("real-one")
    _verify(as_caller, "real-one")
    _crowd(600)
    for listing in models.ExtensionListingEntity.instances():
        if listing.extension_id != "real-one":
            listing.installs, listing.likes = 1000, 1000

    top = getattr(rank_api, ranking)(20, verified_only=True)

    assert [r["extension_id"] for r in top] == ["real-one"]


def test_verified_pages_walk_every_verified_listing_newest_first(as_caller):
    as_caller("dev-1")
    verified = []
    for i in range(30):
        _publish(f"v{i}")
        _verify(as_caller, f"v{i}")
        verified.append(f"v{i}")
        _crowd(9, prefix=f"after-v{i}")

    walked = _walk(lambda c: ext_api.list_extensions_page(c, 7, True))

    assert walked == list(reversed(verified))


def test_the_plain_page_is_what_it_was(as_caller):
    """Today's use: without verified_only every active listing is listed, newest first."""
    as_caller("dev-1")
    _publish("a")
    _publish("b")
    _verify(as_caller, "a")
    ext_api.delist_extension("dev-1", "b")
    _publish("c")
    assert _walk(lambda c: ext_api.list_extensions_page(c, 10, False)) == ["c", "a"]
    assert [r["extension_id"] for r in ext_api.list_extensions_page(0, 10, True)["listings"]] == ["a"]


# ---- what a verified view shows follows every write that changes it


def _shown():
    return sorted(
        listing.extension_id for listing in models.ExtensionListingEntity.instances() if listing.shown == 1
    )


def _queued():
    return sorted(
        listing.extension_id for listing in models.ExtensionListingEntity.instances() if listing.queued == 1
    )


def test_every_write_that_changes_a_listing_moves_it_in_or_out_of_the_views(as_caller):
    as_caller("dev-1")
    _publish("x")
    assert (_shown(), _queued()) == ([], ["x"])  # published: waiting for a review
    _verify(as_caller, "x")
    assert (_shown(), _queued()) == (["x"], [])
    ext_api.delist_extension("dev-1", "x")
    assert (_shown(), _queued()) == ([], [])
    _publish("x", version="1.1.0")  # the owner's update: listed again, reviewed again
    assert (_shown(), _queued()) == ([], ["x"])
    _verify(as_caller, "x")
    as_caller("controller", controller=True)
    config_api.add_admin("admin-1")
    as_caller("admin-1")
    assert admin_api.set_listing_active("ext", "x", False)["success"]
    assert _shown() == []
    assert admin_api.set_listing_active("ext", "x", True)["success"]
    assert _shown() == ["x"]
    as_caller("dev-1")
    grant_license("dev-1")
    assert ver_api.request_audit(caller="dev-1", item_kind="ext", item_id="x")["success"]
    assert (_shown(), _queued()) == ([], ["x"])
    as_caller("admin-1")
    assert admin_api.delete_listing("ext", "x")["success"]
    assert ext_api.list_extensions_page(0, 20, True)["listings"] == []
    assert ver_api.list_pending_audits_page(0, 20)["listings"] == []


def test_a_codex_follows_the_same_rules(as_caller):
    grant_license("dev-1")
    as_caller("dev-1")
    assert codex_api.create_codex(
        developer="dev-1", codex_id="realm/c", realm_type="generic", name="c", description="d", version="1.0.0",
        price_e8s=0, icon="x", categories="", file_registry_canister_id="rrkah-fqaaa-aaaaa-aaaaq-cai",
        file_registry_namespace="codex/realm/c/1.0.0",
    )["success"]
    for i in range(models.SCAN_BUDGET + 10):
        assert codex_api.create_codex(
            developer="dev-1", codex_id=f"realm/o{i}", realm_type="generic", name="o", description="d",
            version="1.0.0", price_e8s=0, icon="x", categories="", file_registry_canister_id="rrkah-fqaaa-aaaaa-aaaaq-cai",
            file_registry_namespace=f"codex/realm/o{i}/1.0.0",
        )["success"]
    as_caller("controller", controller=True)
    assert ver_api.set_verification_status(
        item_kind="codex", item_id="realm/c", status="verified", notes=""
    )["success"]
    page = codex_api.list_codices_page(0, 20, True)
    assert [r["codex_id"] for r in page["listings"]] == ["realm/c"]
    assert page["next_cursor"] == 0
