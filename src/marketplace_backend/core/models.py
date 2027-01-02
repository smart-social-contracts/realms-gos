"""ic_python_db Entity models for the marketplace backend.

Five families:

  * ExtensionListingEntity / CodexListingEntity — what's for sale.
  * PurchaseEntity                              — record of a buy_*.
  * LikeEntity                                  — one row per (user, item).
  * DeveloperLicenseEntity                      — paid annual license.
  * DeveloperProfileEntity                      — display name per developer principal.
  * MarketplaceConfigEntity                     — singleton config (file_registry id, billing service principal, license pricing).

All record fields are stored on-chain in the canister's StableBTreeMap
via ic_python_db. New fields can be added in future upgrades; existing
data without those fields reads back as ``None`` and our APIs always
guard with ``or 0`` / ``or ""``.
"""

import json
from typing import Callable, List, Optional, Tuple

from ic_python_db import (
    Boolean,
    Database,
    Entity,
    Float,
    Integer,
    String,
    TimestampedMixin,
)


# ---------------------------------------------------------------------------
# Lookups by id
# ---------------------------------------------------------------------------

def by_alias(entity_cls, key):
    """The row of ``entity_cls`` whose alias field (``__alias__``) holds ``key``, or None. ``Entity[key]`` tries the
    row number first and the alias second, so a key made of digits, an extension id "5" or a principal "5", would
    name whatever row has that number; every lookup by id here goes through this instead."""
    if key is None:
        return None
    return entity_cls[entity_cls.__alias__, str(key)]


def refuse_unfit(row, **values):
    """Raise unless each of ``values`` is what its field of ``row`` takes, as writing it would."""
    for name, value in values.items():
        field = getattr(type(row), name)
        if value is not None and not (isinstance(value, field.type) and (not field.validator or field.validator(value))):
            raise ValueError(f"Invalid value for {name}: {value}")


def set_all(row, **values):
    """Write ``values`` to ``row``, all of them or none."""
    refuse_unfit(row, **values)
    for name, value in values.items():
        setattr(row, name, value)


# ---------------------------------------------------------------------------
# Listings
# ---------------------------------------------------------------------------

LISTING_SORTED_INDEXES = [
    ("installs", "likes"), ("likes", "installs"),
    ("shown", "installs", "likes"), ("shown", "likes", "installs"),
]

# The review states a reviewer still has to decide
QUEUED_STATUSES = ("pending_review", "pending_audit")


def _derived_state(active, status) -> Tuple[Optional[int], Optional[int]]:
    """(shown, queued) of a listing that is ``active`` (None counts as active) with review ``status``."""
    active = active if active is not None else True
    status = str(status or "")
    return (1 if active and status == "verified" else None), (1 if status in QUEUED_STATUSES else None)


def _keep_state_in_step(entity, field_name, old_value, new_value, action):
    """The listing tables' on_event (ic_python_db's hook, called before a field is written): a write of ``is_active``
    or ``verification_status``, wherever it comes from, sets ``shown`` and ``queued`` to match."""
    if field_name in ("is_active", "verification_status"):
        active = new_value if field_name == "is_active" else entity.is_active
        status = new_value if field_name == "verification_status" else entity.verification_status
        shown, queued = _derived_state(active, status)
        if entity.shown != shown:
            entity.shown = shown
        if entity.queued != queued:
            entity.queued = queued
    return True, new_value


class ExtensionListingEntity(Entity, TimestampedMixin):
    """One row per (extension_id) — latest version wins.

    The actual files live in a file_registry canister at the namespace
    ``ext/{extension_id}/{version}``; we only store the pointer + metadata.
    """
    __alias__ = "extension_id"
    # Rankings read these in order (Entity.top_by), so a "top 20" stays one
    # range read however many listings exist; each breaks ties by the other.
    # The ones led by "shown" hold the listings the verified views show, and no
    # other (see _keep_state_in_step).
    __sorted_indexes__ = LISTING_SORTED_INDEXES
    on_event = staticmethod(_keep_state_in_step)
    __version__ = 2

    @classmethod
    def migrate(cls, obj, from_version, to_version):
        if from_version < 2:
            obj.setdefault("screenshots", "")
        return obj

    extension_id              = String(max_length=128)
    developer                 = String(max_length=128, indexed=True)   # principal text
    name                      = String(max_length=256)
    description               = String(max_length=2048)
    version                   = String(max_length=32)
    price_e8s                 = Integer()                 # display only — no on-chain transfer
    icon                      = String(max_length=64)     # short emoji / lucide name
    categories                = String(max_length=256)    # comma-separated
    screenshots               = String(max_length=1024)   # comma-separated registry-relative paths; first is the card thumbnail
    file_registry_canister_id = String(max_length=64)
    file_registry_namespace   = String(max_length=256)
    download_url              = String(max_length=512)    # legacy / fallback
    installs                  = Integer()
    likes                     = Integer()
    verification_status       = String(max_length=32)     # unverified | pending_audit | verified | rejected
    verification_notes        = String(max_length=1024)
    is_active                 = Boolean()
    admin_delisted            = Boolean()   # an admin's takedown: only an admin lists it again
    created_at                = Float()
    updated_at                = Float()
    # Kept in step with is_active and verification_status (_keep_state_in_step): never set them directly
    shown                     = Integer(sorted=True)    # 1 while active and verified, else None
    queued                    = Integer(sorted=True)    # 1 while waiting for a review, else None


class AssistantListingEntity(Entity, TimestampedMixin):
    """AI-assistant listing — a realm-hireable governance agent.

    Marketplace v2.1 third item kind. Stores **what the assistant is**
    (id, runtime, endpoint, model, requested role + permissions,
    training disclosure, eval report) and the standard listing plumbing
    (price, likes, installs, verification, file_registry pointer).

    The realm-side runtime that actually loads a hired assistant runs
    elsewhere (separate ``assistant_runner`` extension + ``hire_assistant``
    codex; out of scope for this canister). This entity is the catalog
    record, not the runtime.

    ``assistant_id`` may contain a single ``/`` to namespace by author
    (e.g. ``"smart-social-contracts/ashoka"``); the entity's alias key
    is the slash-safe form (``"smart-social-contracts__ashoka"``),
    same trick used by ``CodexListingEntity``.
    """
    __alias__ = "assistant_alias"
    # Rankings read these in order (Entity.top_by), so a "top 20" stays one
    # range read however many listings exist; each breaks ties by the other.
    # The ones led by "shown" hold the listings the verified views show, and no
    # other (see _keep_state_in_step).
    __sorted_indexes__ = LISTING_SORTED_INDEXES
    on_event = staticmethod(_keep_state_in_step)

    @classmethod
    def migrate(cls, obj, from_version, to_version):
        return obj

    assistant_alias               = String(max_length=128)
    assistant_id                  = String(max_length=128)
    developer                     = String(max_length=128, indexed=True)
    name                          = String(max_length=256)
    description                   = String(max_length=2048)
    version                       = String(max_length=32)
    price_e8s                     = Integer()
    pricing_summary               = String(max_length=512)   # free-text e.g. "$200/year per realm"
    icon                          = String(max_length=64)
    categories                    = String(max_length=256)

    # AI-specific fields
    runtime                       = String(max_length=32)    # runpod | openai | anthropic | on_chain_llm | self_hosted
    endpoint_url                  = String(max_length=512)
    base_model                    = String(max_length=128)
    requested_role                = String(max_length=64)    # User role the assistant asks for
    requested_permissions         = String(max_length=2048)  # comma-separated realm operations
    domains                       = String(max_length=256)   # governance,tax,justice,…
    languages                     = String(max_length=128)   # en,es,zh,…
    training_data_summary         = String(max_length=2048)
    eval_report_url               = String(max_length=512)

    # Standard listing plumbing (mirrors ExtensionListingEntity / CodexListingEntity)
    file_registry_canister_id     = String(max_length=64)
    file_registry_namespace       = String(max_length=256)   # e.g. "assistant/smart-social-contracts/ashoka/0.4.2"
    installs                      = Integer()
    likes                         = Integer()
    verification_status           = String(max_length=32)
    verification_notes            = String(max_length=1024)
    is_active                     = Boolean()
    admin_delisted                = Boolean()   # an admin's takedown: only an admin lists it again
    created_at                    = Float()
    updated_at                    = Float()
    # Kept in step with is_active and verification_status (_keep_state_in_step): never set them directly
    shown                         = Integer(sorted=True)    # 1 while active and verified, else None
    queued                        = Integer(sorted=True)    # 1 while waiting for a review, else None


class CodexListingEntity(Entity, TimestampedMixin):
    """One row per codex package.

    ``codex_id`` may contain ``/`` (e.g. ``"syntropia/membership"``);
    the entity alias is ``codex_alias`` which is the slash-safe form
    (``"syntropia__membership"``). Helpers are in ``api.codices``.
    """
    __alias__ = "codex_alias"
    # Rankings read these in order (Entity.top_by), so a "top 20" stays one
    # range read however many listings exist; each breaks ties by the other.
    # The ones led by "shown" hold the listings the verified views show, and no
    # other (see _keep_state_in_step).
    __sorted_indexes__ = LISTING_SORTED_INDEXES
    on_event = staticmethod(_keep_state_in_step)

    @classmethod
    def migrate(cls, obj, from_version, to_version):
        return obj

    codex_alias               = String(max_length=128)
    codex_id                  = String(max_length=128)
    realm_type                = String(max_length=64)
    developer                 = String(max_length=128, indexed=True)
    name                      = String(max_length=256)
    description               = String(max_length=2048)
    version                   = String(max_length=32)
    price_e8s                 = Integer()
    icon                      = String(max_length=64)
    categories                = String(max_length=256)
    file_registry_canister_id = String(max_length=64)
    file_registry_namespace   = String(max_length=256)
    installs                  = Integer()
    likes                     = Integer()
    verification_status       = String(max_length=32)
    verification_notes        = String(max_length=1024)
    is_active                 = Boolean()
    admin_delisted            = Boolean()   # an admin's takedown: only an admin lists it again
    created_at                = Float()
    updated_at                = Float()
    # Kept in step with is_active and verification_status (_keep_state_in_step): never set them directly
    shown                     = Integer(sorted=True)    # 1 while active and verified, else None
    queued                    = Integer(sorted=True)    # 1 while waiting for a review, else None


# ---------------------------------------------------------------------------
# Listings an admin deleted
# ---------------------------------------------------------------------------

def is_retired(kind: str, key: str) -> bool:
    """Whether an admin deleted the listing of ``kind`` whose alias is ``key`` (RetiredListingEntity)."""
    return by_alias(RetiredListingEntity, f"{kind}:{key}") is not None


class RetiredListingEntity(Entity):
    """The id of a listing an admin deleted, ``"<kind>:<alias>"``: never given to another listing. The likes and
    purchases recorded for the deleted one stay, as what members and realms did, and so never count for another item."""
    __alias__ = "retired_id"

    retired_id = String(max_length=160)
    retired_by = String(max_length=128)
    retired_at = Float()


# ---------------------------------------------------------------------------
# Listings offered to another developer
# ---------------------------------------------------------------------------

class TransferOfferEntity(Entity):
    """A listing its owner offered to another principal, until that principal accepts it (api.developers): one offer
    per listing, ``offer_id`` "<kind>:<alias>". An offer holds while the listing still belongs to whoever made it,
    and until ``expires_at``."""
    __alias__ = "offer_id"

    offer_id   = String(max_length=160)
    item_kind  = String(max_length=16)
    item_id    = String(max_length=128)
    offered_by = String(max_length=128, indexed=True)
    offered_to = String(max_length=128, indexed=True)
    offered_at = Float()
    expires_at = Float()
    # The listings that change hands with it, as the offer named them: JSON, a list of "<kind>:<id>". An offer made
    # before the offer named them has none (api.transfers.offered_along)
    along      = String(max_length=16384)


# ---------------------------------------------------------------------------
# Purchases
# ---------------------------------------------------------------------------

class PurchaseEntity(Entity):
    """One row per buy_* call.

    Used by both extension and codex purchases (``item_kind`` discriminates).
    """
    __alias__ = "purchase_id"

    purchase_id     = String(max_length=128)
    realm_principal = String(max_length=128, indexed=True)
    item_kind       = String(max_length=16)              # "ext" | "codex"
    item_id         = String(max_length=128)
    developer       = String(max_length=128)
    price_paid_e8s  = Integer()
    purchased_at    = Float()


# ---------------------------------------------------------------------------
# Likes
# ---------------------------------------------------------------------------

class LikeEntity(Entity):
    """One row per (principal, item_kind, item_id).

    ``like_id`` is the composite key ``"{principal}|{item_kind}|{item_id}"``.
    Listing entities carry a denormalised ``likes`` counter that this
    table is the source of truth for.
    """
    __alias__ = "like_id"

    like_id    = String(max_length=384)
    principal  = String(max_length=128, indexed=True)
    item_kind  = String(max_length=16)
    item_id    = String(max_length=128)
    created_at = Float()


# ---------------------------------------------------------------------------
# Developer licenses
# ---------------------------------------------------------------------------

class DeveloperLicenseEntity(Entity):
    """Paid annual license — gates publishing (create_*, uploads) and ``request_audit``.

    Every kind of listing is published under one check
    (api.licenses.publishing_refusal): an active licence, or a controller.
    ``last_payment_amount_usd_cents`` mirrors what the user actually
    paid for the most recent extension/renewal, kept on the row purely
    as an audit trail.
    """
    __alias__ = "principal"

    principal                     = String(max_length=128)
    created_at                    = Float()
    expires_at                    = Float()
    last_payment_id               = String(max_length=128)  # Stripe checkout session id
    last_payment_amount_usd_cents = Integer()
    applied_payment_ids           = String(default="")  # every session id applied to it, one a line
    payment_method                = String(max_length=32)   # stripe | manual | voucher
    note                          = String(max_length=512)
    is_active                     = Boolean()


class DeveloperProfileEntity(Entity):
    """Per-principal account state kept by the marketplace.

    ``display_name`` is a public name (e.g. "Realms GOS team"); listings still
    name their owner by principal, this only changes how the owner is shown.
    ``suspended`` blocks the principal from publishing and requesting audits.
    Both are set by an admin.
    """
    __alias__ = "principal"
    __version__ = 2

    @classmethod
    def migrate(cls, obj, from_version, to_version):
        if from_version < 2:
            obj.setdefault("suspended", False)
            obj.setdefault("suspended_reason", "")
        return obj

    principal        = String(max_length=128)
    display_name     = String(max_length=64)
    suspended        = Boolean()
    suspended_reason = String(max_length=512)
    updated_at       = Float()


# ---------------------------------------------------------------------------
# Singleton configuration
# ---------------------------------------------------------------------------

class MarketplaceConfigEntity(Entity):
    """Singleton — ``alias = "config"``.

    Holds:
      * ``file_registry_canister_id`` — where listings store their files.
      * ``casals_frontend_canister_id`` — Realms GOS Casals frontend
        (footer conductor link; not baked into marketplace WASM).
      * ``billing_service_principal`` — principal allowed to call
        ``record_license_payment`` (the off-chain Stripe relay).
      * ``license_price_usd_cents`` and ``license_duration_seconds`` —
        displayed on the developer page; the billing service uses the
        same pricing when creating a checkout session.
      * ``purchases_enabled`` — off until paid listings may be bought.
    """
    __alias__ = "id"
    __version__ = 5

    @classmethod
    def migrate(cls, obj, from_version, to_version):
        if from_version < 2:
            # Config written before reviewers existed: no one is appointed, so
            # only controllers can review until someone is.
            obj.setdefault("reviewers", "")
        if from_version < 3:
            obj.setdefault("casals_frontend_canister_id", "")
        if from_version < 4:
            obj.setdefault("admins", "")
        if from_version < 5:
            obj.setdefault("purchases_enabled", False)
        return obj

    id                          = String(max_length=16)  # always "config"
    file_registry_canister_id   = String(max_length=64)
    casals_frontend_canister_id = String(max_length=64)
    billing_service_principal   = String(max_length=128)
    license_price_usd_cents     = Integer()
    license_duration_seconds    = Integer()
    # Comma-separated principals allowed to review submissions (issue #267).
    # Distinct from the controller list: reviewing content is a day-to-day job,
    # holding the upgrade key is not.
    reviewers                   = String(max_length=2048)
    # Comma-separated principals who run the marketplace day to day: every
    # listing, every user, every license. Only controllers change this list.
    admins                      = String(max_length=2048)
    # Paid listings can be bought only while this is on; free ones always can.
    purchases_enabled           = Boolean()


# ---------------------------------------------------------------------------
# Per-principal lookups
# ---------------------------------------------------------------------------
#
# Purchases and likes are read per principal through a field index, not by
# loading the whole table: a table scan costs about 1M instructions per row,
# so it would trap once the table reaches a few thousand rows.

def purchases_of(realm_principal: str) -> List[PurchaseEntity]:
    """Every purchase made by ``realm_principal``."""
    return _all_by(PurchaseEntity, "realm_principal", realm_principal)


def likes_of(principal: str) -> List[LikeEntity]:
    """Every like given by ``principal``."""
    return _all_by(LikeEntity, "principal", principal)


def listings_of(entity_cls, developer: str) -> list:
    """Every listing of ``entity_cls`` whose developer is ``developer``: from its developer index, a page at a time,
    once the reindex an upgrade starts has indexed the table (``PRINCIPAL_INDEXES``); until then every listing is
    read, as before the index."""
    state = _reindex_state()
    phase = len(LISTING_TABLES) + PRINCIPAL_INDEXES.index((entity_cls, "developer"))
    if state is not None and state["phase"] <= phase:
        return [row for row in entity_cls.instances() if str(row.developer or "") == developer]
    return _all_by(entity_cls, "developer", developer)


def _all_by(entity_cls, field: str, value: str) -> list:
    out, cursor = [], 1
    while cursor is not None:
        page, cursor = entity_cls.find_by(field, value, from_id=cursor, count=100)
        out.extend(page)
    return out


# Listings read per call by the paged list and search endpoints, whatever
# matches: about 1M instructions each, far below a query's 5B budget.
SCAN_BUDGET = 200


# A cursor of a list that walks several tables or sources: which one, and the position in it
_PART_SHIFT = 48


def join_cursor(part: int, position: int) -> int:
    """The cursor for ``position`` in the ``part``-th table of a list; 0 is the start of the first."""
    return (int(part) << _PART_SHIFT) | int(position)


def split_cursor(cursor: int) -> Tuple[int, int]:
    """(part, position) of a cursor from join_cursor."""
    cursor = int(cursor or 0)
    return cursor >> _PART_SHIFT, cursor & ((1 << _PART_SHIFT) - 1)

# The most a page of rows comes to, in UTF-8 bytes of JSON: a reply to another canister carries 2 MiB, and the same rows
# in Candid take about as much again
PAGE_BYTES = 1_000_000


def json_bytes(value) -> int:
    """The UTF-8 bytes of ``value``'s JSON text with its non-ASCII characters as they are, as the canister writes it:
    what a reply carries."""
    return len(json.dumps(value, default=str, ensure_ascii=False).encode("utf-8", "surrogatepass"))


def sized_page(rows, show: Callable, next_cursor: int, most: int = 0) -> Tuple[list, int]:
    """``rows`` as ``show`` shows each, as many as come to at most ``most`` bytes (default PAGE_BYTES), and the
    page's cursor: the id of the first row left out when the page ends by size, else ``next_cursor``. Always at least
    one row, so that a reader goes on, whatever one row weighs."""
    most = most or PAGE_BYTES
    shown, used = [], 0
    for row in rows:
        item = show(row)
        weight = json_bytes(item)
        if shown and used + weight > most:
            return shown, int(row._id)
        shown.append(item)
        used += weight
    return shown, next_cursor


def newest_first(entity_cls, cursor: int, count: int, keep: Callable) -> Tuple[list, int]:
    """Up to ``count`` entities ``keep`` accepts, newest (highest id) first.

    ``cursor`` is the id to continue from, 0 to start at the newest. Returns
    the entities and the next cursor, 0 once every id has been read. At most
    SCAN_BUDGET ids are read per call, so when few listings match, a page can
    come back short, even empty, with a non-zero cursor: call again.
    """
    count = max(1, min(int(count or 20), 100))
    entity_id = int(cursor) if cursor else entity_cls.max_id()
    found = []
    for _ in range(SCAN_BUDGET):
        if entity_id < 1 or len(found) >= count:
            break
        entity = entity_cls.load(str(entity_id))
        entity_id -= 1
        if entity is not None and keep(entity):
            found.append(entity)
    return found, max(entity_id, 0)


# ---------------------------------------------------------------------------
# What the verified views show, and the reviewer queue
# ---------------------------------------------------------------------------

LISTING_TABLES = (ExtensionListingEntity, CodexListingEntity, AssistantListingEntity)

# Index keys read per range read by index_newest_first
_INDEX_READ = 100


def refresh_listing_state(listing) -> None:
    """Bring ``shown`` and ``queued`` in step with the listing's other fields: the reindex each upgrade runs does this
    for every listing, for those an older release changed meanwhile.

    ``shown`` is 1 while the listing is active and verified: the verified views read the indexes led by it, which hold
    those listings and no other. ``queued`` is 1 while a reviewer has to decide on it. Between upgrades the hook
    _keep_state_in_step keeps both in step on every write. Counters still None are set to 0, which is how the rankings
    always counted them: a listing with a None counter would be left out of the ranking indexes.
    """
    if listing.installs is None:
        listing.installs = 0
    if listing.likes is None:
        listing.likes = 0
    shown, queued = _derived_state(listing.is_active, listing.verification_status)
    if listing.shown != shown:
        listing.shown = shown
    if listing.queued != queued:
        listing.queued = queued


def index_newest_first(entity_cls, index: str, cursor: int, count: int, keep: Callable) -> Tuple[list, int]:
    """``newest_first`` over the listings in the sorted index ``index`` ("shown" or "queued") and no other.

    The same cursor (the id to continue from, 0 to start at the newest) and the same answer: up to ``count`` entities
    ``keep`` accepts, and the next cursor, 0 once the whole index has been read. At most SCAN_BUDGET entities are
    loaded per call. Entries above the cursor are passed over as index keys, without loading their entities.
    """
    count = max(1, min(int(count or 20), 100))
    cursor = int(cursor or 0)
    db = entity_cls.db()
    type_name = entity_cls.get_full_type_name()
    found: list = []
    loaded = 0
    start = None
    while True:
        rows = db.sorted_index_scan(type_name, index, 1, True, start, _INDEX_READ)
        # A scan from a key read before starts with that key: it was handled then
        for _key, entity_id in (rows if start is None else rows[1:]):
            number = int(entity_id)
            if cursor and number > cursor:
                continue
            if len(found) >= count or loaded >= SCAN_BUDGET:
                return found, number
            entity = entity_cls.load(str(entity_id))
            loaded += 1
            if entity is not None and keep(entity):
                found.append(entity)
        if len(rows) < _INDEX_READ:
            return found, 0
        start = rows[-1][0]



def listings_newest_first(entity_cls, cursor: int, count: int, verified_only: bool, keep: Callable) -> Tuple[list, int]:
    """The listing pages' read: ``newest_first``, but a verified page reads the "shown" index alone once
    ``listing_indexes_ready()``, so it is complete whatever else is listed. Until then it reads the listings themselves,
    as before this release: a page can then come back short with a non-zero cursor, and the next call goes on."""
    if verified_only and listing_indexes_ready():
        return index_newest_first(entity_cls, "shown", cursor, count, keep)
    return newest_first(entity_cls, cursor, count, keep)

# ---------------------------------------------------------------------------
# The reindex each upgrade runs, in steps
# ---------------------------------------------------------------------------
#
# Releases up to v0.7.0 keep no principal index and no sorted index, and one
# of them can run again after a newer release has filled the indexes: a
# downgrade, as on staging on 11 Dec 2026 (v0.8.0-rc3 back to v0.7.0). What
# it writes then is missing from the indexes. No release before this one keeps
# ``shown`` and ``queued``. So no step trusts a marker that says "done once":
# each upgrade checks what may have been written since.
#
# post_upgrade only records that a reindex is due (start_reindex); a timer runs
# it a batch at a time (reindex_step), so an upgrade's own work does not grow
# with the number of rows. While the listing phases run,
# listing_indexes_ready() is False and the views that read the indexes read
# the listings themselves, as before this release.

# Markers of the releases from v0.8.0-rc3 to v0.8.3-rc1, which backfilled once
# and then trusted them. Removed, so that one of those releases, run again,
# backfills again too, instead of trusting a marker this code no longer keeps.
_RANKING_BACKFILL_KEY = "marketplace_ranking_index_v1"
_INDEX_BACKFILL_KEY = "marketplace_principal_index_v1"

# Per table, the id up to which every row is in its principal index.
_PRINCIPAL_INDEXED_UPTO = "marketplace_principal_indexed_upto:{}"

# While a reindex runs, its state as JSON: the phase, the id it goes on from, the rows a step takes, the last error and
# the rows it skipped
_REINDEX_KEY = "marketplace_reindex"

# The last reindex that ended with rows skipped: when it ended, its last error and those rows
_REINDEX_LAST_KEY = "marketplace_reindex_last"

# The phases after the listing tables: the principal indexes
PRINCIPAL_INDEXES = ((PurchaseEntity, "realm_principal"), (LikeEntity, "principal"),
                     (ExtensionListingEntity, "developer"), (CodexListingEntity, "developer"),
                     (AssistantListingEntity, "developer"))

# Listings one developer holds of each kind, at most: reading a developer's listings from their index, with each
# listing's card (about 2M instructions), stays well inside the 5 billion a query may run
LISTINGS_MAX = 1000

# Rows per step: each costs about 1M instructions to load, far below a timer's budget
REINDEX_BATCH = 100

# Seconds before a step that failed is tried again, with half its rows
REINDEX_RETRY_SECONDS = 60

# Rows a reindex lists as skipped, the latest ones
_SKIPPED_KEPT = 20


def _drop_marker(key: str) -> None:
    db = Database.get_instance()
    if db.load("_system", key) is not None:  # some storages refuse to remove a missing key
        db.delete("_system", key)


def _reindex_state() -> Optional[dict]:
    raw = Database.get_instance().load("_system", _REINDEX_KEY)
    return None if raw is None else json.loads(str(raw))


def _save_reindex_state(state: dict) -> None:
    Database.get_instance().save("_system", _REINDEX_KEY, json.dumps(state))


def _phase_table(phase: int):
    """The table phase ``phase`` reads, and for a principal phase the field it indexes (None for a listing phase)."""
    if phase < len(LISTING_TABLES):
        return LISTING_TABLES[phase], None
    return PRINCIPAL_INDEXES[phase - len(LISTING_TABLES)]


def start_reindex() -> None:
    """From post_upgrade: a reindex is due, from its first phase.

    The listing phases recompute every listing's ``shown`` and ``queued`` and its
    sorted index entries: an older release that ran since may have changed any
    listing. The principal phases index the purchases and likes above each
    table's record (_PRINCIPAL_INDEXED_UPTO). An upgrade while one runs starts
    it again from the first listing, for the same reason; the principal phases
    go on from their records, which each step keeps up to date.
    """
    _save_reindex_state({"phase": 0, "from_id": 1, "batch": REINDEX_BATCH, "error": "", "skipped": [], "step_at": 0})
    _drop_marker(_RANKING_BACKFILL_KEY)
    _drop_marker(_INDEX_BACKFILL_KEY)


def listing_indexes_ready() -> bool:
    """Whether every listing is in the indexes the verified views and the reviewer queue read."""
    state = _reindex_state()
    return state is None or state["phase"] >= len(LISTING_TABLES)


def reindex_status() -> dict:
    """Where a reindex stands, for admin_status: the table it reads, the id it goes on from, the rows a step takes, the
    time of its last step, its last error and the rows it skipped. ``{"running": False}`` when none runs, with ``last``
    when the one before ended with rows skipped."""
    state = _reindex_state()
    if state is None:
        raw = Database.get_instance().load("_system", _REINDEX_LAST_KEY)
        return {"running": False, **({"last": json.loads(str(raw))} if raw is not None else {})}
    entity_cls, _field = _phase_table(state["phase"])
    return {
        "running": True,
        "table": entity_cls.__name__,
        "from_id": state["from_id"],
        "batch": state["batch"],
        "step_at": state["step_at"],
        "last_error": state["error"],
        "skipped": list(state["skipped"]),
        "listing_indexes_ready": state["phase"] >= len(LISTING_TABLES),
    }


def reindex_step(now: float = 0.0) -> bool:
    """One step of the reindex: up to the state's ``batch`` rows. True while more remain. ``now`` is recorded as the
    time of the step. A step that goes through takes twice the rows the next time, up to REINDEX_BATCH."""
    db = Database.get_instance()
    state = _reindex_state()
    if state is None:
        return False
    phase, from_id, batch = state["phase"], state["from_id"], state["batch"]
    entity_cls, field = _phase_table(phase)
    if field is None:
        listings, next_id = entity_cls.page(from_id, batch)
        for listing in listings:
            refresh_listing_state(listing)
        entity_cls.rebuild_sorted_index(from_id=from_id, batch=batch)
    else:
        key = _PRINCIPAL_INDEXED_UPTO.format(entity_cls.__name__)
        start = int(db.load("_system", key) or 0) + 1
        upto = entity_cls.max_id()
        next_id = entity_cls.rebuild_field_index(field, from_id=start, batch=batch)  # None past the last row
        db.save("_system", key, str(upto if next_id is None else next_id - 1))
    if next_id is None:
        phase, next_id = phase + 1, 1
    if phase >= len(LISTING_TABLES) + len(PRINCIPAL_INDEXES):
        db.delete("_system", _REINDEX_KEY)
        if state["skipped"]:
            last = {"ended_at": float(now), "last_error": state["error"], "skipped": state["skipped"]}
            db.save("_system", _REINDEX_LAST_KEY, json.dumps(last))
        else:
            _drop_marker(_REINDEX_LAST_KEY)
        return False
    state.update(phase=phase, from_id=next_id, batch=min(REINDEX_BATCH, batch * 2), step_at=float(now))
    _save_reindex_state(state)
    return True


def reindex_step_failed(error: str) -> None:
    """The step raised ``error``: it is recorded, and the next try takes half the rows. A row that fails alone is
    skipped and listed in the state (``skipped``, "<Type>:<id>"), and the reindex goes on after it."""
    state = _reindex_state()
    if state is None:
        return
    state["error"] = str(error)[:300]
    if state["batch"] > 1:
        state["batch"] = state["batch"] // 2
        _save_reindex_state(state)
        return
    db = Database.get_instance()
    entity_cls, field = _phase_table(state["phase"])
    key = _PRINCIPAL_INDEXED_UPTO.format(entity_cls.__name__)
    start = state["from_id"] if field is None else int(db.load("_system", key) or 0) + 1
    rows = db.load_page(entity_cls.get_full_type_name(), start, 1)  # the row itself, without building it
    if rows:
        row_id = int(rows[0][0])
        state["skipped"] = (state["skipped"] + [f"{entity_cls.__name__}:{row_id}"])[-_SKIPPED_KEPT:]
        if field is None:
            state["from_id"] = row_id + 1
        else:
            db.save("_system", key, str(row_id))
    state["batch"] = REINDEX_BATCH
    _save_reindex_state(state)
