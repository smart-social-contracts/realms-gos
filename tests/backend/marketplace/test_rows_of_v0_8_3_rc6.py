"""A marketplace holding the rows the v0.8.3-rc6 marketplace stores comes up on this release with its listings, licences
and reviewers. fixtures/marketplace-rows-v0.8.3-rc6.json is written by that release's own code through its own api
(fixtures/make_rows_v0_8_3_rc6.py says how), so the rows are as it stores them, indexes included."""

import json
from pathlib import Path

import pytest
from ic_python_db import Database

from marketplace_backend.api import admin as admin_api
from marketplace_backend.api import assistants as asst_api
from marketplace_backend.api import codices as codex_api
from marketplace_backend.api import config as cfg_api
from marketplace_backend.api import developers as dev_api
from marketplace_backend.api import extensions as ext_api
from marketplace_backend.api import licenses as lic_api
from marketplace_backend.api import likes as likes_api
from marketplace_backend.api import verification as ver_api
from marketplace_backend.core import models

from .conftest import mock_ic, run_upgrade

ROWS = json.loads((Path(__file__).parent / "fixtures" / "marketplace-rows-v0.8.3-rc6.json").read_text())


@pytest.fixture
def rc6_rows():
    """The database holds rc6's rows and nothing else, and this release's upgrade has run on them; afterwards it
    holds what it held before."""
    db = Database.get_instance()
    storage = db._db_storage
    before = dict(storage.items())

    def replace(rows):
        for key in [k for k, _ in storage.items()]:
            storage.remove(key)
        for key, value in rows.items():
            storage.insert(key, value)
        db.clear_registry()

    replace(ROWS["rows"])
    mock_ic.time.return_value = ROWS["time_ns"] + 3600 * 1_000_000_000
    steps = run_upgrade()
    yield steps
    replace(before)


REGISTRY = "nfs6d-saaaa-aaaae-qkjya-cai"
YEAR = 365 * 24 * 3600

# Each kind of listing: its entity, its id field, and the call that reads one
KINDS = {
    "ExtensionListingEntity": ("extension_id", lambda i: ext_api.get_extension_details(i)["extension"]),
    "CodexListingEntity": ("codex_id", lambda i: codex_api.get_codex_details(i)["codex"]),
    "AssistantListingEntity": ("assistant_id", lambda i: asst_api.get_assistant_details(i)["assistant"]),
}


def stored(entity):
    """rc6's rows of ``entity``, as it stored them."""
    return [json.loads(v) for k, v in ROWS["rows"].items() if k.startswith(entity + "@")]


def ids(page):
    return sorted(row.get("extension_id") or row.get("codex_id") or row.get("assistant_id") for row in page["listings"])


def test_the_reindex_runs_through_and_skips_no_row(rc6_rows):
    assert rc6_rows > 0 and models.listing_indexes_ready()
    status = models.reindex_status()
    assert status["running"] is False and not status.get("skipped") and not status.get("last_skipped"), status


@pytest.mark.parametrize("entity", KINDS)
def test_every_listing_reads_back_as_rc6_stored_it(rc6_rows, entity, as_caller):
    id_field, read = KINDS[entity]
    rows = stored(entity)
    assert rows
    for row in rows:
        if row["is_active"] is False:
            continue  # taken down: test_a_listing_taken_down_in_rc6_stays_down
        listing = read(row[id_field])
        same = {k: listing[k] for k in listing if k in row}
        assert same == {k: row[k] for k in same}, row[id_field]
        assert len(same) >= 15, sorted(same)


def test_a_listing_taken_down_in_rc6_stays_down(rc6_rows, as_caller):
    assert ext_api.get_extension_details("retired")["success"] is False
    as_caller("admin")
    listed = {(r["item_kind"], r["item_id"]): r for r in admin_api.list_listings_page(0, 50)["listings"]}
    assert listed[("ext", "retired")]["is_active"] is False
    assert listed[("ext", "retired")]["version"] == "1.0.0"


def test_the_verified_views_hold_the_verified_listings_that_are_up(rc6_rows):
    assert ids(ext_api.list_extensions_page(0, 50, True)) == ["member_dashboard", "voting"]
    assert ids(ext_api.search_extensions_page("vot", 0, 50, True)) == ["voting"]
    # A suspension leaves the suspended developer's listings up
    assert ids(codex_api.list_codices_page(0, 50, True)) == ["dominion"]
    # Taken down (retired) is in no list; rejected (spammy) and waiting (treasury) are in the full one
    assert ids(ext_api.list_extensions_page(0, 50, False)) == ["member_dashboard", "spammy", "treasury", "voting"]


def test_the_reviewer_queue_holds_what_waits_for_a_review(rc6_rows, as_caller):
    as_caller("reviewer")
    page = ver_api.list_pending_audits_page(0, 50)
    assert [(r["item_kind"], r["item_id"]) for r in page["listings"]] == [("ext", "treasury"), ("codex", "acme/agora")]
    # An assistant rc6 listed keeps its state: unverified, not in the queue
    assert asst_api.get_assistant_details("ashoka")["assistant"]["verification_status"] == "unverified"


def test_licences_reviewers_admins_and_configuration_are_kept(rc6_rows, as_caller):
    assert lic_api.publishing_status() == {
        "reviewers": ["operator", "reviewer"], "admins": ["admin"],
        "licensed": ["alice", "bob", "carol", "operator"], "names": [{"principal": "alice", "name": "Alice Labs"}],
    }
    assert lic_api.has_active_license("dan") is False  # a trial that ran out in rc6
    as_caller("carol")
    licence = lic_api.check_license("carol")["license"]
    assert (licence["payment_method"], licence["last_payment_amount_usd_cents"]) == ("stripe", 4900)
    assert cfg_api.get_file_registry_canister_id() == REGISTRY
    assert cfg_api.get_casals_frontend_canister_id() == "rrkah-fqaaa-aaaaa-aaaaq-cai"
    assert cfg_api.get_billing_service_principal() == "ryjl3-tyaaa-aaaaa-aaaba-cai"
    assert cfg_api.get_license_pricing()["pricing"] == {"license_price_usd_cents": 4900,
                                                        "license_duration_seconds": YEAR}
    assert cfg_api.purchases_enabled() is False
    assert dev_api.developer_name("alice") == "Alice Labs"
    assert dev_api.is_suspended("bob") and dev_api.suspension_reason("bob") == "spam"


def test_likes_and_purchases_are_kept(rc6_rows):
    assert likes_api.has_liked("member-1", "ext", "voting") and likes_api.has_liked("member-2", "ext", "voting")
    assert likes_api.has_liked("member-1", "codex", "dominion")
    assert ext_api.has_purchased_extension("member-1", "voting")
    assert codex_api.has_purchased_codex("realm-1", "dominion")
    assert asst_api.has_purchased_assistant("member-1", "ashoka")
    # rc6 took a like of a listing that does not exist; it stays a row, and counts for no listing
    assert ext_api.get_extension_details("voting")["extension"]["likes"] == 2


def test_after_the_upgrade_the_marketplace_is_used_as_today(rc6_rows, as_caller):
    as_caller("alice")
    assert ext_api.create_extension(
        developer="alice", extension_id="voting", name="Voting", description="The voting extension", version="1.3.0",
        price_e8s=0, icon="", categories="governance", screenshots="shots/one.png", file_registry_canister_id=REGISTRY,
        file_registry_namespace="ext/voting/1.3.0", download_url="https://example.org/voting.tar.gz",
    )["success"]
    voting = ext_api.get_extension_details("voting")["extension"]
    assert (voting["version"], voting["installs"], voting["likes"]) == ("1.3.0", 1, 2)
    as_caller("member-2")
    assert likes_api.like_item("member-2", "codex", "dominion")["success"]
    assert codex_api.get_codex_details("dominion")["codex"]["likes"] == 2
    # The operator keeps the reviewer seat rc6's sheets gave it, and still reviews no listing of its own
    as_caller("operator")
    refused = ver_api.set_verification_status(item_kind="ext", item_id="member_dashboard", status="rejected", notes="")
    assert refused["success"] is False
    as_caller("admin")
    assert admin_api.list_listings_page(0, 50)["listings"]


def test_a_second_upgrade_changes_no_listing(rc6_rows, as_caller):
    as_caller("reviewer")

    def seen():
        return (ext_api.list_extensions_page(0, 50, False), codex_api.list_codices_page(0, 50, False),
                asst_api.list_assistants_page(0, 50, False), ver_api.list_pending_audits_page(0, 50),
                lic_api.publishing_status())

    first = seen()
    assert run_upgrade() > 0
    assert seen() == first
