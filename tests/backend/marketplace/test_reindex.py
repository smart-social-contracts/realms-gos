"""An upgrade's own work does not grow with the number of rows.

post_upgrade only records that a reindex is due; a timer runs it a batch at a time. It recomputes what the verified
views and the reviewer queue read for every listing, and indexes the purchases and likes an older release wrote. An
upgrade that comes while one runs starts it again. While it runs, the views read the listings themselves, as before
this release, and listing_indexes_ready says so.
"""

from ic_python_db import Database

from marketplace_backend.api import extensions as ext_api
from marketplace_backend.api import rankings as rank_api
from marketplace_backend.core import models

from .conftest import mock_ic, run_upgrade
from .test_access_table import main
from .test_cursor_pages import _publish, _walk

SHOWN_INDEXES = ("shown", "shown,installs,likes", "shown,likes,installs", "queued")


def _verified_by_an_older_release(*extension_ids):
    """What a release without ``shown`` and ``queued`` leaves: the review status written, neither field, no index
    entry for them. Every listing is left so, as rows from before this release are."""
    db = Database.get_instance()
    for listing in models.ExtensionListingEntity.instances():
        if listing.extension_id in extension_ids:
            listing.__dict__["_prop_verification_status"] = "verified"
        listing.__dict__["_prop_shown"] = None
        listing.__dict__["_prop_queued"] = None
        listing._save()
        for index in SHOWN_INDEXES:
            db.sorted_index_set("ExtensionListingEntity", index, listing._id, None)


def _verified_page():
    return [r["extension_id"] for r in ext_api.list_extensions_page(0, 20, True)["listings"]]


def _spy(monkeypatch, entity_cls, method):
    calls = []
    real = getattr(entity_cls, method).__func__

    def spy(cls, *args, **kwargs):
        calls.append((args, kwargs))
        return real(cls, *args, **kwargs)

    monkeypatch.setattr(entity_cls, method, classmethod(spy))
    return calls


def test_post_upgrade_reads_no_row_and_leaves_the_reindex_to_a_timer(as_caller, monkeypatch):
    for i in range(5):
        _publish(f"e{i}")
    reads = [_spy(monkeypatch, models.ExtensionListingEntity, name) for name in ("page", "load", "load_some")]
    mock_ic.set_timer.reset_mock()

    main.post_upgrade_canister()

    assert reads == [[], [], []]
    mock_ic.set_timer.assert_called_once_with(0, main._reindex_tick)
    assert main.listing_indexes_ready() is False
    ticks = 0
    while mock_ic.set_timer.called:
        mock_ic.set_timer.reset_mock()
        main._reindex_tick()
        ticks += 1
    assert main.listing_indexes_ready() is True
    assert ticks == len(models.LISTING_TABLES) + len(models.PRINCIPAL_INDEXES)


def test_each_step_reads_at_most_one_batch(as_caller, monkeypatch):
    for i in range(2 * models.REINDEX_BATCH + 50):
        _publish(f"e{i}")
    pages = _spy(monkeypatch, models.ExtensionListingEntity, "page")

    run_upgrade()

    assert [kwargs.get("count", args[1] if len(args) > 1 else None) for args, kwargs in pages] == [
        models.REINDEX_BATCH
    ] * 3
    assert models.listing_indexes_ready()


def test_listings_an_older_release_verified_are_in_the_verified_views_after_the_upgrade(as_caller):
    _publish("a")
    _publish("b")
    _publish("c")
    _verified_by_an_older_release("a", "c")
    assert _verified_page() == []  # the index the verified page reads does not hold them yet

    run_upgrade()

    assert _verified_page() == ["c", "a"]
    assert [r["extension_id"] for r in rank_api.top_extensions_by_downloads(10, verified_only=True)] == ["c", "a"]


def test_an_upgrade_while_the_reindex_runs_starts_it_again(as_caller):
    for i in range(2 * models.REINDEX_BATCH + 50):
        _publish(f"e{i}")
    _verified_by_an_older_release("e249", "e200")
    run_upgrade(steps=1)  # the first batch done, then the canister goes back to an older release
    assert not models.listing_indexes_ready()
    _verified_by_an_older_release("e3")  # which verifies a listing that batch had done

    run_upgrade()

    assert _verified_page() == ["e249", "e200", "e3"]
    assert models.listing_indexes_ready()


def test_while_the_reindex_runs_the_verified_page_reads_the_listings_and_is_never_silently_short(as_caller):
    _publish("old-verified")
    for i in range(models.SCAN_BUDGET + 20):
        _publish(f"newer-{i}")
    _verified_by_an_older_release("old-verified")
    run_upgrade(steps=0)
    assert main.listing_indexes_ready() is False

    first = ext_api.list_extensions_page(0, 20, True)

    assert first["listings"] == [] and first["next_cursor"] != 0  # short, and it says there is more
    assert _walk(lambda c: ext_api.list_extensions_page(c, 20, True)) == ["old-verified"]
    while models.reindex_step():
        pass
    assert main.listing_indexes_ready() is True
    assert ext_api.list_extensions_page(0, 20, True) == {
        "listings": [ext_api._to_dict(models.ExtensionListingEntity["old-verified"])],
        "next_cursor": 0,
    }


def test_an_upgrade_while_the_principal_phase_runs_goes_on_from_its_record(as_caller, monkeypatch):
    _publish("a")
    for i in range(2 * models.REINDEX_BATCH + 10):
        ext_api.buy_extension(f"realm-{i}", "a")
    db = Database.get_instance()
    # Written by an older release: not in the principal index, and no record of one
    for key in list(db._db_storage.keys()):
        if key.startswith("_fi:PurchaseEntity:realm_principal:") or "marketplace_principal_indexed_upto:" in key:
            db._db_storage.remove(key)
    assert models.purchases_of("realm-5") == []

    run_upgrade(steps=len(models.LISTING_TABLES) + 1)  # the listings and the first batch of purchases
    rebuilds = _spy(monkeypatch, models.PurchaseEntity, "rebuild_field_index")
    run_upgrade()

    assert rebuilds[0][1]["from_id"] == models.REINDEX_BATCH + 1  # not from the first purchase again
    assert all(models.purchases_of(f"realm-{i}") for i in range(2 * models.REINDEX_BATCH + 10))


# ---- a reindex that stops does not stay stopped


def _ticks(limit=50):
    """Run the reindex as its timers would: each tick, then the one it sets, until none is set."""
    delays = []
    mock_ic.set_timer.reset_mock()
    main._reindex_tick()
    while mock_ic.set_timer.called and len(delays) < limit:
        delays.append(mock_ic.set_timer.call_args[0][0])
        mock_ic.set_timer.reset_mock()
        main._reindex_tick()
    return delays


def test_a_step_that_fails_is_tried_again_after_a_minute_with_half_the_rows(as_caller, monkeypatch):
    for i in range(5):
        _publish(f"e{i}")
    _verified_by_an_older_release("e1", "e3")
    real = models.refresh_listing_state
    failures = []

    def once(listing):
        if not failures:
            failures.append(listing.extension_id)
            raise RuntimeError("out of luck")
        return real(listing)

    monkeypatch.setattr(models, "refresh_listing_state", once)
    models.start_reindex()

    mock_ic.set_timer.reset_mock()
    main._reindex_tick()

    mock_ic.set_timer.assert_called_once_with(models.REINDEX_RETRY_SECONDS, main._reindex_tick)
    status = models.reindex_status()
    assert (status["batch"], status["last_error"]) == (models.REINDEX_BATCH // 2, "out of luck")
    _ticks()
    assert models.listing_indexes_ready() and _verified_page() == ["e3", "e1"]
    assert models.reindex_status() == {"running": False}


def test_a_row_that_always_fails_is_skipped_and_listed(as_caller, monkeypatch):
    for i in range(5):
        _publish(f"e{i}")
    _verified_by_an_older_release("e1", "e2", "e3")
    bad_id = models.ExtensionListingEntity["e2"]._id
    real = models.refresh_listing_state

    def broken(listing):
        if listing.extension_id == "e2":
            raise ValueError("this row cannot be read")
        return real(listing)

    monkeypatch.setattr(models, "refresh_listing_state", broken)
    models.start_reindex()

    delays = _ticks()

    assert models.REINDEX_RETRY_SECONDS in delays
    assert models.listing_indexes_ready()
    assert _verified_page() == ["e3", "e1"]  # every other row is done
    status = models.reindex_status()
    assert status["running"] is False
    assert status["last"]["skipped"] == [f"ExtensionListingEntity:{bad_id}"]
    assert status["last"]["last_error"] == "this row cannot be read"


def test_only_a_controller_resumes_a_reindex_and_admins_see_where_it_stands(as_caller):
    from marketplace_backend.api import config as config_api
    import json

    _publish("e0")
    models.start_reindex()
    as_caller("someone")
    assert "controller-only" in main.resume_reindex()["Err"]
    assert "reindex" not in json.loads(main.admin_status())

    as_caller("controller", controller=True)
    mock_ic.set_timer.reset_mock()
    assert main.resume_reindex() == {"Ok": "resumed"}
    mock_ic.set_timer.assert_called_once_with(0, main._reindex_tick)
    assert config_api.add_admin("admin-1")["success"]
    as_caller("admin-1")
    reindex = json.loads(main.admin_status())["reindex"]
    assert (reindex["running"], reindex["table"], reindex["from_id"]) == (True, "ExtensionListingEntity", 1)

    while models.reindex_step():
        pass
    as_caller("controller", controller=True)
    assert main.resume_reindex() == {"Ok": "no reindex is running"}
