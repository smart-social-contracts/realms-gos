"""Extension listings — CRUD, purchase, query, my-listings.

The marketplace stores **metadata + a pointer** to a file_registry
namespace; actual files are uploaded directly from the developer's
browser to the file_registry (see file-registry-client.ts on the
frontend). Purchase increments ``installs`` (the new counter that
``top_*_by_downloads`` ranks on).
"""

from typing import Any, Dict, List, Optional

from _cdk import ic
from api.config import (anonymous_refusal, caller_is_admin, canister_refusal, file_path_refusal, https_refusal,
                        purchase_refusal, version_refusal)
from api.developers import developer_name
from api.licenses import publishing_refusal
from api.verification import root_refusal, twin_refusal
from core.models import (
    ExtensionListingEntity,
    PurchaseEntity,
    by_alias,
    is_retired,
    LISTINGS_MAX,
    listings_newest_first,
    listings_of,
    purchases_of,
    sized_page,
)
from ic_python_logging import get_logger

logger = get_logger("api.extensions")


VERIFY_STATUSES = (
    "unverified",
    "pending_review",
    "pending_audit",
    "verified",
    "rejected",
)


def _is_controller() -> bool:
    try:
        return bool(ic.is_controller(ic.caller()))
    except Exception:
        return False


def _now() -> float:
    return float(ic.time())


def _to_dict(ext: ExtensionListingEntity) -> Dict[str, Any]:
    return {
        "extension_id": str(ext.extension_id or ""),
        "developer": str(ext.developer or ""),
        "developer_name": developer_name(str(ext.developer or "")),
        "name": str(ext.name or ""),
        "description": str(ext.description or ""),
        "version": str(ext.version or ""),
        "price_e8s": int(ext.price_e8s or 0),
        "icon": str(ext.icon or ""),
        "categories": str(ext.categories or ""),
        "screenshots": str(ext.screenshots or ""),
        "file_registry_canister_id": str(ext.file_registry_canister_id or ""),
        "file_registry_namespace": str(ext.file_registry_namespace or ""),
        "download_url": str(ext.download_url or ""),
        "installs": int(ext.installs or 0),
        "likes": int(ext.likes or 0),
        "verification_status": str(ext.verification_status or "unverified"),
        "verification_notes": str(ext.verification_notes or ""),
        "is_active": bool(ext.is_active) if ext.is_active is not None else True,
        "created_at": float(ext.created_at or 0),
        "updated_at": float(ext.updated_at or 0),
    }


def _validate_id(extension_id: str) -> Optional[str]:
    if not extension_id or not extension_id.strip():
        return "extension_id is required"
    if "/" in extension_id or ".." in extension_id:
        return "extension_id must not contain '/' or '..'"
    if len(extension_id) > 128:
        return "extension_id too long"
    return None


def create_extension(
    *,
    developer: str,
    extension_id: str,
    name: str,
    description: str,
    version: str,
    price_e8s: int,
    icon: str,
    categories: str,
    screenshots: str,
    file_registry_canister_id: str,
    file_registry_namespace: str,
    download_url: str = "",
) -> Dict:
    """Submit (or resubmit) an extension listing for review.

    Requires an active developer license (issue #267): the license is what
    ties a submission to an accountable identity, so it gates publishing and
    not just audit eligibility. Updates additionally require ownership
    (developer == caller) unless the caller is a controller.

    A submission is never live on arrival — it starts in ``pending_review``
    and a reviewer decides. Resubmitting resets that, since the reviewed
    bytes are no longer the bytes on offer.
    """
    err = _validate_id(extension_id)
    if err:
        return {"success": False, "error": err}
    # The version makes one segment of the package's registry namespace (approval.package_namespace)
    err = version_refusal(version)
    if err:
        return {"success": False, "error": err}
    # Shown as links and fetched by the pages: a canister id is a canister's principal, an address is https
    bad = (canister_refusal("file_registry_canister_id", file_registry_canister_id)
           or https_refusal("download_url", download_url))
    if bad:
        return {"success": False, "error": bad}
    # Paths in the listing's package, comma-separated, which the pages fetch: each one a path the realm takes
    for shot in (screenshots or "").split(","):
        bad = file_path_refusal("screenshots", shot.strip(" ")) if shot.strip(" ") else None
        if bad:
            return {"success": False, "error": bad}

    refusal = publishing_refusal(developer)
    if refusal:
        return {"success": False, "error": refusal}

    now = _now()
    existing = by_alias(ExtensionListingEntity, extension_id)
    twin = (twin_refusal("ext", extension_id, str(existing.developer) if existing is not None else developer,
                         new=existing is None)
            or (root_refusal("ext", extension_id, developer) if existing is None else None))
    if twin:
        return {"success": False, "error": twin}
    held = listings_of(ExtensionListingEntity, developer) if existing is None and not _is_controller() else []
    if len(held) >= LISTINGS_MAX:  # what a developer holds bounds what reading their listings costs
        return {"success": False, "error": f"a developer holds at most {LISTINGS_MAX} extension listings"}
    if existing is None and is_retired("ext", extension_id):
        return {"success": False, "error": "This id belonged to a listing an admin deleted, and is not used again"}
    if existing is not None:
        if str(existing.developer) != developer and not _is_controller():
            return {"success": False, "error": "Not the owner of this extension"}
        existing.name = name
        existing.description = description
        existing.version = version
        existing.price_e8s = int(price_e8s)
        existing.icon = icon
        existing.categories = categories
        existing.screenshots = screenshots
        existing.file_registry_canister_id = file_registry_canister_id
        existing.file_registry_namespace = file_registry_namespace
        existing.download_url = download_url
        existing.is_active = not existing.admin_delisted  # an owner's update never undoes an admin's takedown
        existing.updated_at = now
        # New bytes mean the previous review no longer describes what is on
        # offer, whatever it concluded. Back to the queue.
        was_verified = existing.verification_status == "verified"
        existing.verification_status = "pending_review"
        existing.verification_notes = (
            "Review reset on version update" if was_verified else ""
        )
        logger.info(f"updated extension listing {extension_id} v{version}")
        return {
            "success": True,
            "extension_id": extension_id,
            "action": "updated",
            "verification_status": "pending_review",
        }

    ExtensionListingEntity(
        extension_id=extension_id,
        developer=developer,
        name=name,
        description=description,
        version=version,
        price_e8s=int(price_e8s),
        icon=icon,
        categories=categories,
        screenshots=screenshots,
        file_registry_canister_id=file_registry_canister_id,
        file_registry_namespace=file_registry_namespace,
        download_url=download_url,
        installs=0,
        likes=0,
        verification_status="pending_review",
        verification_notes="",
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    logger.info(f"created extension listing {extension_id} v{version} by {developer}")
    return {
        "success": True,
        "extension_id": extension_id,
        "action": "created",
        "verification_status": "pending_review",
    }


def delist_extension(developer: str, extension_id: str) -> Dict:
    ext = by_alias(ExtensionListingEntity, extension_id)
    if ext is None:
        return {"success": False, "error": "Extension not found"}
    if str(ext.developer) != developer and not caller_is_admin():
        return {"success": False, "error": "Not the owner"}
    ext.is_active = False
    if str(ext.developer) != developer:  # an admin took it down: only an admin lists it again
        ext.admin_delisted = True
    ext.updated_at = _now()
    logger.info(f"delisted extension {extension_id}")
    return {"success": True, "message": f"Extension '{extension_id}' delisted"}


def get_extension_details(extension_id: str) -> Dict:
    ext = by_alias(ExtensionListingEntity, extension_id)
    if ext is None or not (ext.is_active if ext.is_active is not None else True):
        return {"success": False, "error": "Extension not found"}
    return {"success": True, "extension": _to_dict(ext)}


def list_extensions(page: int, per_page: int, verified_only: bool) -> Dict:
    page = max(1, int(page or 1))
    per_page = max(1, min(int(per_page or 20), 100))
    all_active = [
        e for e in ExtensionListingEntity.instances()
        if (e.is_active if e.is_active is not None else True)
    ]
    if verified_only:
        all_active = [e for e in all_active if str(e.verification_status) == "verified"]
    all_active.sort(key=lambda e: float(e.updated_at or 0), reverse=True)
    total = len(all_active)
    start = (page - 1) * per_page
    end = start + per_page
    listings = [_to_dict(e) for e in all_active[start:end]]
    return {
        "success": True,
        "listings": listings,
        "total_count": total,
        "page": page,
        "per_page": per_page,
    }


def _visible(e: ExtensionListingEntity, verified_only: bool) -> bool:
    if not (e.is_active if e.is_active is not None else True):
        return False
    return not verified_only or str(e.verification_status) == "verified"


def _matches(e: ExtensionListingEntity, q: str) -> bool:
    if not q:
        return True
    fields = (e.name, e.description, e.categories, e.extension_id)
    return any(q in str(f or "").lower() for f in fields)


def search_extensions(query: str, verified_only: bool) -> List[Dict]:
    q = (query or "").lower().strip()
    out = [
        _to_dict(e) for e in ExtensionListingEntity.instances()
        if _visible(e, verified_only) and _matches(e, q)
    ]
    out.sort(key=lambda r: r.get("installs", 0), reverse=True)
    return out


def list_extensions_page(cursor: int, count: int, verified_only: bool) -> Dict:
    """One page of listings, newest first, with a bounded read per call
    (see core.models.listings_newest_first). Returns listings and next_cursor."""
    items, next_cursor = listings_newest_first(
        ExtensionListingEntity, cursor, count, verified_only, lambda e: _visible(e, verified_only)
    )
    listings, next_cursor = sized_page(items, _to_dict, next_cursor)  # by size too: a reply carries 2 MiB
    return {"listings": listings, "next_cursor": next_cursor}


def search_extensions_page(query: str, cursor: int, count: int, verified_only: bool) -> Dict:
    """One page of search matches, newest first, with a bounded read per call.
    A page can be short or empty while next_cursor is non-zero."""
    q = (query or "").lower().strip()
    items, next_cursor = listings_newest_first(
        ExtensionListingEntity, cursor, count, verified_only,
        lambda e: _visible(e, verified_only) and _matches(e, q),
    )
    listings, next_cursor = sized_page(items, _to_dict, next_cursor)  # by size too: a reply carries 2 MiB
    return {"listings": listings, "next_cursor": next_cursor}


def get_developer_extensions(developer: str) -> List[Dict]:
    return [_to_dict(e) for e in listings_of(ExtensionListingEntity, developer)]


# ---------------------------------------------------------------------------
# Purchases
# ---------------------------------------------------------------------------

def buy_extension(realm_principal: str, extension_id: str) -> Dict:
    refused = anonymous_refusal(realm_principal)
    if refused:
        return {"success": False, "error": refused}
    ext = by_alias(ExtensionListingEntity, extension_id)
    if ext is None or not (ext.is_active if ext.is_active is not None else True):
        return {"success": False, "error": "Extension not found"}

    refusal = purchase_refusal(ext.price_e8s)
    if refusal:
        return refusal

    # Idempotent — repeat buys by the same principal are no-ops, return the
    # existing purchase id. Otherwise the install count would over-inflate.
    for p in purchases_of(realm_principal):
        if (
            str(p.realm_principal) == realm_principal
            and str(p.item_kind) == "ext"
            and str(p.item_id) == extension_id
        ):
            return {"success": True, "purchase_id": str(p.purchase_id), "action": "exists"}

    now = _now()
    # The row's number and the time: a principal and an id would not fit the field (PurchaseEntity.purchase_id)
    purchase_id = f"ext_{PurchaseEntity.max_id() + 1}_{int(now)}"
    PurchaseEntity(
        purchase_id=purchase_id,
        realm_principal=realm_principal,
        item_kind="ext",
        item_id=extension_id,
        developer=str(ext.developer),
        price_paid_e8s=int(ext.price_e8s or 0),
        purchased_at=now,
    )
    ext.installs = int(ext.installs or 0) + 1
    logger.info(f"bought ext {extension_id} by {realm_principal}")
    return {"success": True, "purchase_id": purchase_id, "action": "created"}


def has_purchased_extension(realm_principal: str, extension_id: str) -> bool:
    for p in purchases_of(realm_principal):
        if (
            str(p.realm_principal) == realm_principal
            and str(p.item_kind) == "ext"
            and str(p.item_id) == extension_id
        ):
            return True
    return False


def get_my_purchases(realm_principal: str) -> List[Dict]:
    out = []
    for p in purchases_of(realm_principal):
        if str(p.realm_principal) != realm_principal:
            continue
        out.append({
            "purchase_id": str(p.purchase_id),
            "item_kind": str(p.item_kind),
            "item_id": str(p.item_id),
            "developer": str(p.developer),
            "price_paid_e8s": int(p.price_paid_e8s or 0),
            "purchased_at": float(p.purchased_at or 0),
        })
    out.sort(key=lambda r: r.get("purchased_at", 0), reverse=True)
    return out
