"""A page of listings ends by its size too: at most PAGE_BYTES bytes of JSON in UTF-8, the canister writing non-ASCII
characters as they are, always with at least one listing, and a cursor that goes on at the first listing left out.
A reader who follows the cursors reads every listing once, newest first."""
import pytest

from marketplace_backend.api import admin as admin_api
from marketplace_backend.api import config as config_api
from marketplace_backend.api import extensions as ext_api
from marketplace_backend.api import verification as verification_api
from marketplace_backend.core import models

from .test_extensions import _create as create_extension

HEAVY = "😀" * 2000  # four bytes each in UTF-8, one character each
IDS = [f"wide{i}" for i in range(6)]


@pytest.fixture
def heavy_listings(as_caller):
    as_caller("dev-1")
    for i in IDS:
        assert create_extension(developer="dev-1", extension_id=i, description=HEAVY)["success"]


def walk(fetch, key="listings"):
    seen, pages, cursor = [], [], 0
    while True:
        page = fetch(cursor)
        pages.append(len(page[key]))
        seen.extend(r.get("extension_id") or r.get("item_id") for r in page[key])
        cursor = page["next_cursor"]
        if cursor == 0:
            return seen, pages


def test_json_bytes_counts_the_bytes_of_utf_8():
    assert models.json_bytes("😀") == 6 and models.json_bytes("a") == 3 and models.json_bytes({"é": "ü"}) == 12


@pytest.mark.parametrize("budget", [20_000, 10])
def test_the_listing_pages_end_by_size_and_go_on_at_the_first_listing_left_out(heavy_listings, monkeypatch, budget):
    monkeypatch.setattr(models, "PAGE_BYTES", budget)
    seen, pages = walk(lambda cursor: ext_api.list_extensions_page(cursor, 100, False))
    assert seen == list(reversed(IDS)) and max(pages) <= max(1, budget // 8_000) and min(pages) >= 1
    found, _ = walk(lambda cursor: ext_api.search_extensions_page("wide", cursor, 100, False))
    assert found == list(reversed(IDS))


def test_a_page_of_light_listings_is_one_page(as_caller):
    as_caller("dev-1")
    for i in IDS:
        assert create_extension(developer="dev-1", extension_id=i)["success"]
    page = ext_api.list_extensions_page(0, 100, False)
    assert [r["extension_id"] for r in page["listings"]] == list(reversed(IDS)) and page["next_cursor"] == 0


def test_the_admins_and_the_reviewers_pages_end_by_size(as_caller, monkeypatch):
    as_caller("dev-1")
    for i in IDS:
        assert create_extension(developer="dev-1", extension_id=i, name=HEAVY[:256])["success"]
    as_caller("controller", controller=True)
    assert config_api.add_reviewer("controller")["success"]
    for module, fetch in ((admin_api, lambda cursor: admin_api.list_listings_page(cursor, 100)),
                          (verification_api, lambda cursor: verification_api.list_pending_audits_page(cursor, 100))):
        row = fetch(0)["listings"][0]
        monkeypatch.setattr(module, "PAGE_BYTES", 2 * models.json_bytes(row) + 10)  # two rows to a page
        seen, pages = walk(fetch)
        assert [i for i in seen if i in IDS] == list(reversed(IDS)) and max(pages) == 2, (module.__name__, pages)
