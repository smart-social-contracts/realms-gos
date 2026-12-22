"""Purchases and likes are read per principal through an index, not a scan."""

from ic_python_db import Database

from marketplace_backend.api import codices as codices_api
from marketplace_backend.api import extensions as ext_api
from marketplace_backend.api import likes as likes_api
from marketplace_backend.api import status as status_api
from marketplace_backend.core import models

from .conftest import grant_license

INDEXED = ((models.PurchaseEntity, "realm_principal"), (models.LikeEntity, "principal"))


def _publish(extension_id="demo"):
    grant_license("dev-1")
    r = ext_api.create_extension(
        developer="dev-1",
        extension_id=extension_id,
        name=extension_id,
        description="d",
        version="1.0.0",
        price_e8s=0,
        icon="x",
        categories="tools",
        screenshots="",
        file_registry_canister_id="fr",
        file_registry_namespace=f"ext/{extension_id}/1.0.0",
        download_url="",
    )
    assert r["success"], r


def _publish_codex(codex_id="syntropia"):
    grant_license("dev-1")
    r = codices_api.create_codex(
        developer="dev-1",
        codex_id=codex_id,
        realm_type="t",
        name=codex_id,
        description="d",
        version="1.0.0",
        price_e8s=0,
        icon="x",
        categories="c",
        file_registry_canister_id="fr",
        file_registry_namespace=f"codex/{codex_id}/1.0.0",
    )
    assert r["success"], r


def _fresh_canister():
    """A canister no backfill has run on yet: no index entries, no record of one.

    Storage outlives the per-test reset of the tables, so each test starts here.
    """
    storage = Database.get_instance()._db_storage
    for key in list(storage.keys()):
        if key.startswith(("_fi:PurchaseEntity:realm_principal:", "_fi:LikeEntity:principal:")):
            storage.remove(key)
        if key.endswith(models._INDEX_BACKFILL_KEY) or "marketplace_principal_indexed_upto:" in key:
            storage.remove(key)


def _high_water():
    return {entity_cls: entity_cls.max_id() for entity_cls, _ in INDEXED}


def _written_by_v0_7_0(since=None):
    """The purchases and likes written after ``since`` (a ``_high_water()``), all
    of them by default, are now as v0.7.0 left them: in no principal index."""
    db = Database.get_instance()
    for entity_cls, field in INDEXED:
        cursor = (since or {}).get(entity_cls, 0) + 1
        while cursor is not None:
            rows, cursor = entity_cls.page(cursor, 200)
            for row in rows:
                db.field_index_remove(entity_cls.__name__, field, str(getattr(row, field)), row._id)


def _found(principal):
    purchases = sorted(p["item_id"] for p in ext_api.get_my_purchases(principal))
    likes = sorted(r["item_id"] for r in likes_api.my_likes(principal))
    return purchases, likes


def test_lookups_only_see_the_principals_rows(as_caller):
    _publish("a")
    _publish("b")
    ext_api.buy_extension("realm-1", "a")
    ext_api.buy_extension("realm-2", "b")
    assert [p.item_id for p in models.purchases_of("realm-1")] == ["a"]
    assert ext_api.has_purchased_extension("realm-2", "b")
    assert not ext_api.has_purchased_extension("realm-2", "a")


def test_backfill_indexes_rows_written_before_the_index(as_caller):
    _fresh_canister()
    _publish("a")
    ext_api.buy_extension("realm-1", "a")
    likes_api.like_item("realm-1", "ext", "a")
    _written_by_v0_7_0()
    assert models.purchases_of("realm-1") == []

    models.backfill_principal_indexes()

    assert ext_api.has_purchased_extension("realm-1", "a")
    assert [r["item_id"] for r in likes_api.my_likes("realm-1")] == ["a"]
    # Buying again finds the old purchase instead of counting a new install
    assert ext_api.buy_extension("realm-1", "a")["action"] == "exists"


def test_rows_written_after_a_downgrade_are_found(as_caller):
    """Staging, release run 1 (21 Dec 2026): v0.8.0-rc3 had backfilled, the
    marketplace went back to v0.7.0 (11 Dec), v0.7.0 took purchases and likes,
    and the upgrade to v0.8.3-rc1 trusted rc3's marker: none of them was found."""
    _fresh_canister()
    _publish("vault")
    _publish("import_export")
    _publish_codex("syntropia")
    ext_api.buy_extension("realm-old", "vault")
    likes_api.like_item("realm-old", "ext", "vault")
    models.backfill_principal_indexes()  # the release that indexed them (rc3 on staging)
    downgraded_at = _high_water()

    # Downgraded: the older release takes purchases and likes without indexing them
    ext_api.buy_extension("seed-buyer", "vault")
    ext_api.buy_extension("seed-buyer", "import_export")
    codices_api.buy_codex("seed-buyer", "syntropia")
    likes_api.like_item("seed-buyer", "ext", "vault")
    likes_api.like_item("seed-buyer", "codex", "syntropia")
    _written_by_v0_7_0(since=downgraded_at)
    assert _found("seed-buyer") == ([], [])
    assert _found("realm-old") == (["vault"], ["vault"])

    models.backfill_principal_indexes()  # the upgrade

    assert _found("seed-buyer") == (["import_export", "syntropia", "vault"], ["syntropia", "vault"])
    assert ext_api.has_purchased_extension("seed-buyer", "import_export")
    assert codices_api.has_purchased_codex("seed-buyer", "syntropia")
    assert _found("realm-old") == (["vault"], ["vault"])


def test_marker_of_an_earlier_release_hides_nothing(as_caller):
    """Staging as it is now: v0.8.0-rc3's marker is set, the rows are not indexed."""
    _fresh_canister()
    _publish("vault")
    ext_api.buy_extension("seed-buyer", "vault")
    likes_api.like_item("seed-buyer", "ext", "vault")
    _written_by_v0_7_0()
    db = Database.get_instance()
    db.save("_system", models._INDEX_BACKFILL_KEY, "1")
    db.save("_system", models._RANKING_BACKFILL_KEY, "1")

    models.backfill_principal_indexes()
    models.backfill_ranking_indexes()

    assert _found("seed-buyer") == (["vault"], ["vault"])
    # Gone, so that an earlier release run again does not trust it either
    assert not db.load("_system", models._INDEX_BACKFILL_KEY)
    assert not db.load("_system", models._RANKING_BACKFILL_KEY)


def test_an_upgrade_reads_only_the_rows_written_since_the_last(as_caller, monkeypatch):
    _fresh_canister()
    _publish("a")
    for i in range(5):
        ext_api.buy_extension(f"realm-{i}", "a")
    models.backfill_principal_indexes()
    ext_api.buy_extension("realm-new", "a")

    read_from = []
    rebuild = models.PurchaseEntity.rebuild_field_index.__func__

    def spy(cls, field, from_id=1, batch=200):
        read_from.append(from_id)
        return rebuild(cls, field, from_id=from_id, batch=batch)

    monkeypatch.setattr(models.PurchaseEntity, "rebuild_field_index", classmethod(spy))
    models.backfill_principal_indexes()
    assert read_from == [models.PurchaseEntity.max_id()]
    # Nothing new: nothing read
    read_from.clear()
    models.backfill_principal_indexes()
    assert read_from == [models.PurchaseEntity.max_id() + 1]
    assert [p.item_id for p in models.purchases_of("realm-new")] == ["a"]


def test_status_counts_without_loading_tables(as_caller):
    _publish("a")
    ext_api.buy_extension("realm-1", "a")
    s = status_api.get_status()
    assert s["extensions_count"] == 1
    assert s["purchases_count"] == 1
