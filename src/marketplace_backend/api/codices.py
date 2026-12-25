"""Codex listings — same shape as extensions but with slash-safe aliasing.

Codex IDs commonly contain a ``"/"`` (e.g. ``"syntropia/membership"``).
ic_python_db's ``__alias__`` is used as the storage key, and "/" is
unsafe there, so we maintain two parallel forms:

  * ``codex_id``     — original, e.g. ``"syntropia/membership"``.
  * ``codex_alias``  — alias used as entity key, e.g. ``"syntropia__membership"``.

Lookups accept the original id; we convert before hitting the entity.
"""

from typing import Any, Dict, List, Optional

from _cdk import ic
from api.config import anonymous_refusal, caller_is_admin, canister_refusal, purchase_refusal, version_refusal
from api.approval import id_refusal
from api.developers import developer_name
from api.licenses import publishing_refusal
from api.verification import root_refusal, twin_refusal
from core.models import (
    CodexListingEntity,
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

logger = get_logger("api.codices")


def _is_controller() -> bool:
    try:
        return bool(ic.is_controller(ic.caller()))
    except Exception:
        return False


def _now() -> float:
    return float(ic.time())


def _safe_codex_alias(codex_id: str) -> str:
    """Replace path separators so the value is safe to use as the entity alias."""
    return (codex_id or "").replace("/", "__")


def _to_dict(c: CodexListingEntity) -> Dict[str, Any]:
    return {
        "codex_id": str(c.codex_id or ""),
        "codex_alias": str(c.codex_alias or ""),
        "realm_type": str(c.realm_type or ""),
        "developer": str(c.developer or ""),
        "developer_name": developer_name(str(c.developer or "")),
        "name": str(c.name or ""),
        "description": str(c.description or ""),
        "version": str(c.version or ""),
        "price_e8s": int(c.price_e8s or 0),
        "icon": str(c.icon or ""),
        "categories": str(c.categories or ""),
        "file_registry_canister_id": str(c.file_registry_canister_id or ""),
        "file_registry_namespace": str(c.file_registry_namespace or ""),
        "installs": int(c.installs or 0),
        "likes": int(c.likes or 0),
        "verification_status": str(c.verification_status or "unverified"),
        "verification_notes": str(c.verification_notes or ""),
        "is_active": bool(c.is_active) if c.is_active is not None else True,
        "created_at": float(c.created_at or 0),
        "updated_at": float(c.updated_at or 0),
    }


def _validate_id(codex_id: str) -> Optional[str]:
    if not codex_id or not codex_id.strip():
        return "codex_id is required"
    if ".." in codex_id:
        return "codex_id must not contain '..'"
    if len(codex_id) > 128:
        return "codex_id too long"
    # one optional path level only ("realm_type/codex_id")
    if codex_id.count("/") > 1:
        return "codex_id may contain at most one '/'"
    return None


def create_codex(
    *,
    developer: str,
    codex_id: str,
    realm_type: str,
    name: str,
    description: str,
    version: str,
    price_e8s: int,
    icon: str,
    categories: str,
    file_registry_canister_id: str,
    file_registry_namespace: str,
) -> Dict:
    err = _validate_id(codex_id)
    if err:
        return {"success": False, "error": err}
    # The version makes one segment of the package's registry namespace (approval.package_namespace)
    err = version_refusal(version)
    if err:
        return {"success": False, "error": err}
    # The pages fetch from it: a canister id is a canister's principal
    bad = canister_refusal("file_registry_canister_id", file_registry_canister_id)
    if bad:
        return {"success": False, "error": bad}

    refusal = publishing_refusal(developer)
    if refusal:
        return {"success": False, "error": refusal}

    alias = _safe_codex_alias(codex_id)
    now = _now()
    existing = by_alias(CodexListingEntity, alias)
    # "a/b" and "a__b" are one listing's alias: a new id holds no "__", so it can never take another's
    if existing is None and "__" in codex_id:
        return {"success": False, "error": "codex_id must not contain '__': 'a/b' is stored as 'a__b'"}
    if existing is None:  # a new id makes a namespace of its own (approval.id_refusal)
        err = id_refusal("codex", codex_id)
        if err:
            return {"success": False, "error": err}
    twin = (twin_refusal("codex", codex_id, str(existing.developer) if existing is not None else developer,
                         new=existing is None)
            or (root_refusal("codex", codex_id, developer) if existing is None else None))
    if twin:
        return {"success": False, "error": twin}
    held = listings_of(CodexListingEntity, developer) if existing is None and not _is_controller() else []
    if len(held) >= LISTINGS_MAX:  # what a developer holds bounds what reading their listings costs
        return {"success": False, "error": f"a developer holds at most {LISTINGS_MAX} codex listings"}
    if existing is None and is_retired("codex", alias):
        return {"success": False, "error": "This id belonged to a listing an admin deleted, and is not used again"}
    if existing is not None:
        if str(existing.developer) != developer and not _is_controller():
            return {"success": False, "error": "Not the owner of this codex"}
        existing.realm_type = realm_type
        existing.name = name
        existing.description = description
        existing.version = version
        existing.price_e8s = int(price_e8s)
        existing.icon = icon
        existing.categories = categories
        existing.file_registry_canister_id = file_registry_canister_id
        existing.file_registry_namespace = file_registry_namespace
        existing.is_active = not existing.admin_delisted  # an owner's update never undoes an admin's takedown
        existing.updated_at = now
        # New bytes, new review (issue #267).
        was_verified = existing.verification_status == "verified"
        existing.verification_status = "pending_review"
        existing.verification_notes = (
            "Review reset on version update" if was_verified else ""
        )
        logger.info(f"updated codex listing {codex_id} v{version}")
        return {
            "success": True,
            "codex_id": codex_id,
            "action": "updated",
            "verification_status": "pending_review",
        }

    CodexListingEntity(
        codex_alias=alias,
        codex_id=codex_id,
        realm_type=realm_type,
        developer=developer,
        name=name,
        description=description,
        version=version,
        price_e8s=int(price_e8s),
        icon=icon,
        categories=categories,
        file_registry_canister_id=file_registry_canister_id,
        file_registry_namespace=file_registry_namespace,
        installs=0,
        likes=0,
        verification_status="pending_review",
        verification_notes="",
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    logger.info(f"created codex listing {codex_id} v{version} by {developer}")
    return {"success": True, "codex_id": codex_id, "action": "created"}


def delist_codex(developer: str, codex_id: str) -> Dict:
    alias = _safe_codex_alias(codex_id)
    c = by_alias(CodexListingEntity, alias)
    if c is None:
        return {"success": False, "error": "Codex not found"}
    if str(c.developer) != developer and not caller_is_admin():
        return {"success": False, "error": "Not the owner"}
    c.is_active = False
    if str(c.developer) != developer:  # an admin took it down: only an admin lists it again
        c.admin_delisted = True
    c.updated_at = _now()
    logger.info(f"delisted codex {codex_id}")
    return {"success": True, "message": f"Codex '{codex_id}' delisted"}


def get_codex_details(codex_id: str) -> Dict:
    alias = _safe_codex_alias(codex_id)
    c = by_alias(CodexListingEntity, alias)
    if c is None or not (c.is_active if c.is_active is not None else True):
        return {"success": False, "error": "Codex not found"}
    return {"success": True, "codex": _to_dict(c)}


def list_codices(page: int, per_page: int, verified_only: bool) -> Dict:
    page = max(1, int(page or 1))
    per_page = max(1, min(int(per_page or 20), 100))
    all_active = [
        c for c in CodexListingEntity.instances()
        if (c.is_active if c.is_active is not None else True)
    ]
    if verified_only:
        all_active = [c for c in all_active if str(c.verification_status) == "verified"]
    all_active.sort(key=lambda c: float(c.updated_at or 0), reverse=True)
    total = len(all_active)
    start = (page - 1) * per_page
    end = start + per_page
    listings = [_to_dict(c) for c in all_active[start:end]]
    return {
        "success": True,
        "listings": listings,
        "total_count": total,
        "page": page,
        "per_page": per_page,
    }


def _visible(c: CodexListingEntity, verified_only: bool) -> bool:
    if not (c.is_active if c.is_active is not None else True):
        return False
    return not verified_only or str(c.verification_status) == "verified"


def _matches(c: CodexListingEntity, q: str) -> bool:
    if not q:
        return True
    fields = (c.name, c.description, c.categories, c.codex_id, c.realm_type)
    return any(q in str(f or "").lower() for f in fields)


def search_codices(query: str, verified_only: bool) -> List[Dict]:
    q = (query or "").lower().strip()
    out = [
        _to_dict(c) for c in CodexListingEntity.instances()
        if _visible(c, verified_only) and _matches(c, q)
    ]
    out.sort(key=lambda r: r.get("installs", 0), reverse=True)
    return out


def list_codices_page(cursor: int, count: int, verified_only: bool) -> Dict:
    """One page of listings, newest first, with a bounded read per call
    (see core.models.listings_newest_first). Returns listings and next_cursor."""
    items, next_cursor = listings_newest_first(
        CodexListingEntity, cursor, count, verified_only, lambda c: _visible(c, verified_only)
    )
    listings, next_cursor = sized_page(items, _to_dict, next_cursor)  # by size too: a reply carries 2 MiB
    return {"listings": listings, "next_cursor": next_cursor}


def search_codices_page(query: str, cursor: int, count: int, verified_only: bool) -> Dict:
    """One page of search matches, newest first, with a bounded read per call.
    A page can be short or empty while next_cursor is non-zero."""
    q = (query or "").lower().strip()
    items, next_cursor = listings_newest_first(
        CodexListingEntity, cursor, count, verified_only,
        lambda c: _visible(c, verified_only) and _matches(c, q),
    )
    listings, next_cursor = sized_page(items, _to_dict, next_cursor)  # by size too: a reply carries 2 MiB
    return {"listings": listings, "next_cursor": next_cursor}


def get_developer_codices(developer: str) -> List[Dict]:
    return [_to_dict(c) for c in listings_of(CodexListingEntity, developer)]


# ---------------------------------------------------------------------------
# Purchases
# ---------------------------------------------------------------------------

def buy_codex(realm_principal: str, codex_id: str) -> Dict:
    refused = anonymous_refusal(realm_principal)
    if refused:
        return {"success": False, "error": refused}
    alias = _safe_codex_alias(codex_id)
    c = by_alias(CodexListingEntity, alias)
    if c is None or not (c.is_active if c.is_active is not None else True):
        return {"success": False, "error": "Codex not found"}

    refusal = purchase_refusal(c.price_e8s)
    if refusal:
        return refusal

    # One purchase per principal and listing, however it is named ("a/b" or its alias "a__b"): kept under its own id
    for p in purchases_of(realm_principal):
        if (
            str(p.realm_principal) == realm_principal
            and str(p.item_kind) == "codex"
            and _safe_codex_alias(str(p.item_id)) == alias
        ):
            return {"success": True, "purchase_id": str(p.purchase_id), "action": "exists"}

    now = _now()
    # The row's number and the time: a principal and an id would not fit the field (PurchaseEntity.purchase_id)
    purchase_id = f"codex_{PurchaseEntity.max_id() + 1}_{int(now)}"
    PurchaseEntity(
        purchase_id=purchase_id,
        realm_principal=realm_principal,
        item_kind="codex",
        item_id=str(c.codex_id),
        developer=str(c.developer),
        price_paid_e8s=int(c.price_e8s or 0),
        purchased_at=now,
    )
    c.installs = int(c.installs or 0) + 1
    logger.info(f"bought codex {codex_id} by {realm_principal}")
    return {"success": True, "purchase_id": purchase_id, "action": "created"}


def has_purchased_codex(realm_principal: str, codex_id: str) -> bool:
    for p in purchases_of(realm_principal):
        if (
            str(p.realm_principal) == realm_principal
            and str(p.item_kind) == "codex"
            and _safe_codex_alias(str(p.item_id)) == _safe_codex_alias(codex_id)
        ):
            return True
    return False
