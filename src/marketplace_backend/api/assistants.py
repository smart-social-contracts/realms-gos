"""Assistant listings — CRUD, purchase, query, my-listings.

A direct mirror of ``api/codices.py`` but with the AI-specific fields
called out in plan v2.1 (runtime, endpoint, base model, requested
role / permissions, training disclosure, eval report). Same upsert
semantics, same ownership-or-controller checks, same idempotent buy.

The marketplace stores **what the assistant is** (catalog metadata
and a pointer into a file_registry namespace where prompts, MCP
manifests, and eval transcripts live). Actual inference and the
realm-side runtime are out of scope for this canister.
"""

from typing import Any, Dict, List, Optional

from _cdk import ic
from api.config import (anonymous_refusal, caller_is_admin, canister_refusal, https_refusal, purchase_refusal,
                        version_refusal)
from api.approval import id_refusal
from api.developers import developer_name
from api.verification import root_refusal
from api.licenses import publishing_refusal
from core.models import (
    AssistantListingEntity,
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

logger = get_logger("api.assistants")


VALID_RUNTIMES = ("runpod", "openai", "anthropic", "on_chain_llm", "self_hosted")


def _is_controller() -> bool:
    try:
        return bool(ic.is_controller(ic.caller()))
    except Exception:
        return False


def _now() -> float:
    return float(ic.time())


def _safe_assistant_alias(assistant_id: str) -> str:
    """Replace path separators so the value is safe to use as the entity alias."""
    return (assistant_id or "").replace("/", "__")


def _to_dict(a: AssistantListingEntity) -> Dict[str, Any]:
    return {
        "assistant_id": str(a.assistant_id or ""),
        "assistant_alias": str(a.assistant_alias or ""),
        "developer": str(a.developer or ""),
        "developer_name": developer_name(str(a.developer or "")),
        "name": str(a.name or ""),
        "description": str(a.description or ""),
        "version": str(a.version or ""),
        "price_e8s": int(a.price_e8s or 0),
        "pricing_summary": str(a.pricing_summary or ""),
        "icon": str(a.icon or ""),
        "categories": str(a.categories or ""),
        "runtime": str(a.runtime or ""),
        "endpoint_url": str(a.endpoint_url or ""),
        "base_model": str(a.base_model or ""),
        "requested_role": str(a.requested_role or ""),
        "requested_permissions": str(a.requested_permissions or ""),
        "domains": str(a.domains or ""),
        "languages": str(a.languages or ""),
        "training_data_summary": str(a.training_data_summary or ""),
        "eval_report_url": str(a.eval_report_url or ""),
        "file_registry_canister_id": str(a.file_registry_canister_id or ""),
        "file_registry_namespace": str(a.file_registry_namespace or ""),
        "installs": int(a.installs or 0),
        "likes": int(a.likes or 0),
        "verification_status": str(a.verification_status or "unverified"),
        "verification_notes": str(a.verification_notes or ""),
        "is_active": bool(a.is_active) if a.is_active is not None else True,
        "created_at": float(a.created_at or 0),
        "updated_at": float(a.updated_at or 0),
    }


def _validate_id(assistant_id: str) -> Optional[str]:
    if not assistant_id or not assistant_id.strip():
        return "assistant_id is required"
    if ".." in assistant_id:
        return "assistant_id must not contain '..'"
    if len(assistant_id) > 128:
        return "assistant_id too long"
    if assistant_id.count("/") > 1:
        return "assistant_id may contain at most one '/'"
    return None


def create_assistant(
    *,
    developer: str,
    assistant_id: str,
    name: str,
    description: str,
    version: str,
    price_e8s: int,
    pricing_summary: str,
    icon: str,
    categories: str,
    runtime: str,
    endpoint_url: str,
    base_model: str,
    requested_role: str,
    requested_permissions: str,
    domains: str,
    languages: str,
    training_data_summary: str,
    eval_report_url: str,
    file_registry_canister_id: str,
    file_registry_namespace: str,
) -> Dict:
    err = _validate_id(assistant_id)
    if err:
        return {"success": False, "error": err}
    # The version makes one segment of the package's registry namespace (approval.package_namespace)
    err = version_refusal(version)
    if err:
        return {"success": False, "error": err}
    # Shown as links and fetched by the pages: a canister id is a canister's principal, an address is https
    bad = (canister_refusal("file_registry_canister_id", file_registry_canister_id)
           or https_refusal("endpoint_url", endpoint_url)
           or https_refusal("eval_report_url", eval_report_url))
    if bad:
        return {"success": False, "error": bad}
    if runtime and runtime not in VALID_RUNTIMES:
        return {"success": False, "error": f"runtime must be one of {VALID_RUNTIMES} (got {runtime!r})"}

    refusal = publishing_refusal(developer)
    if refusal:
        return {"success": False, "error": refusal}

    alias = _safe_assistant_alias(assistant_id)
    now = _now()
    existing = by_alias(AssistantListingEntity, alias)
    # "a/b" and "a__b" are one listing's alias: a new id holds no "__", so it can never take another's
    if existing is None and "__" in assistant_id:
        return {"success": False, "error": "assistant_id must not contain '__': 'a/b' is stored as 'a__b'"}
    if existing is None:  # a new id makes a namespace of its own (approval.id_refusal), in a folder of its owner's
        err = id_refusal("assistant", assistant_id) or root_refusal("assistant", assistant_id, developer)
        if err:
            return {"success": False, "error": err}
    held = listings_of(AssistantListingEntity, developer) if existing is None and not _is_controller() else []
    if len(held) >= LISTINGS_MAX:  # what a developer holds bounds what reading their listings costs
        return {"success": False, "error": f"a developer holds at most {LISTINGS_MAX} assistant listings"}
    if existing is None and is_retired("assistant", alias):
        return {"success": False, "error": "This id belonged to a listing an admin deleted, and is not used again"}
    if existing is not None:
        if str(existing.developer) != developer and not _is_controller():
            return {"success": False, "error": "Not the owner of this assistant"}
        existing.name = name
        existing.description = description
        existing.version = version
        existing.price_e8s = int(price_e8s)
        existing.pricing_summary = pricing_summary
        existing.icon = icon
        existing.categories = categories
        existing.runtime = runtime
        existing.endpoint_url = endpoint_url
        existing.base_model = base_model
        existing.requested_role = requested_role
        existing.requested_permissions = requested_permissions
        existing.domains = domains
        existing.languages = languages
        existing.training_data_summary = training_data_summary
        existing.eval_report_url = eval_report_url
        existing.file_registry_canister_id = file_registry_canister_id
        existing.file_registry_namespace = file_registry_namespace
        existing.is_active = not existing.admin_delisted  # an owner's update never undoes an admin's takedown
        existing.updated_at = now
        # New bytes, new review, as for extensions and codices: a review cannot be carried forward across a change.
        was_verified = existing.verification_status == "verified"
        existing.verification_status = "pending_review"
        existing.verification_notes = "Review reset on version update" if was_verified else ""
        logger.info(f"updated assistant listing {assistant_id} v{version}")
        return {"success": True, "assistant_id": assistant_id, "action": "updated"}

    AssistantListingEntity(
        assistant_alias=alias,
        assistant_id=assistant_id,
        developer=developer,
        name=name,
        description=description,
        version=version,
        price_e8s=int(price_e8s),
        pricing_summary=pricing_summary,
        icon=icon,
        categories=categories,
        runtime=runtime,
        endpoint_url=endpoint_url,
        base_model=base_model,
        requested_role=requested_role,
        requested_permissions=requested_permissions,
        domains=domains,
        languages=languages,
        training_data_summary=training_data_summary,
        eval_report_url=eval_report_url,
        file_registry_canister_id=file_registry_canister_id,
        file_registry_namespace=file_registry_namespace,
        installs=0,
        likes=0,
        verification_status="pending_review",  # never live on arrival: a reviewer decides
        verification_notes="",
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    logger.info(f"created assistant listing {assistant_id} v{version} by {developer}")
    return {"success": True, "assistant_id": assistant_id, "action": "created"}


def delist_assistant(developer: str, assistant_id: str) -> Dict:
    alias = _safe_assistant_alias(assistant_id)
    a = by_alias(AssistantListingEntity, alias)
    if a is None:
        return {"success": False, "error": "Assistant not found"}
    if str(a.developer) != developer and not caller_is_admin():
        return {"success": False, "error": "Not the owner"}
    a.is_active = False
    if str(a.developer) != developer:  # an admin took it down: only an admin lists it again
        a.admin_delisted = True
    a.updated_at = _now()
    logger.info(f"delisted assistant {assistant_id}")
    return {"success": True, "message": f"Assistant '{assistant_id}' delisted"}


def get_assistant_details(assistant_id: str) -> Dict:
    alias = _safe_assistant_alias(assistant_id)
    a = by_alias(AssistantListingEntity, alias)
    if a is None or not (a.is_active if a.is_active is not None else True):
        return {"success": False, "error": "Assistant not found"}
    return {"success": True, "assistant": _to_dict(a)}


def list_assistants(page: int, per_page: int, verified_only: bool) -> Dict:
    page = max(1, int(page or 1))
    per_page = max(1, min(int(per_page or 20), 100))
    all_active = [
        a for a in AssistantListingEntity.instances()
        if (a.is_active if a.is_active is not None else True)
    ]
    if verified_only:
        all_active = [a for a in all_active if str(a.verification_status) == "verified"]
    all_active.sort(key=lambda a: float(a.updated_at or 0), reverse=True)
    total = len(all_active)
    start = (page - 1) * per_page
    end = start + per_page
    listings = [_to_dict(a) for a in all_active[start:end]]
    return {
        "success": True,
        "listings": listings,
        "total_count": total,
        "page": page,
        "per_page": per_page,
    }


def _visible(a: AssistantListingEntity, verified_only: bool) -> bool:
    if not (a.is_active if a.is_active is not None else True):
        return False
    return not verified_only or str(a.verification_status) == "verified"


def _matches(a: AssistantListingEntity, q: str) -> bool:
    if not q:
        return True
    haystack = " ".join([
        str(a.name or ""), str(a.description or ""), str(a.categories or ""),
        str(a.assistant_id or ""), str(a.domains or ""), str(a.base_model or ""),
        str(a.requested_role or ""), str(a.runtime or ""),
        str(a.languages or ""),
    ]).lower()
    return q in haystack


def search_assistants(query: str, verified_only: bool) -> List[Dict]:
    q = (query or "").lower().strip()
    out = [
        _to_dict(a) for a in AssistantListingEntity.instances()
        if _visible(a, verified_only) and _matches(a, q)
    ]
    out.sort(key=lambda r: r.get("installs", 0), reverse=True)
    return out


def list_assistants_page(cursor: int, count: int, verified_only: bool) -> Dict:
    """One page of listings, newest first, with a bounded read per call
    (see core.models.listings_newest_first). Returns listings and next_cursor."""
    items, next_cursor = listings_newest_first(
        AssistantListingEntity, cursor, count, verified_only, lambda a: _visible(a, verified_only)
    )
    listings, next_cursor = sized_page(items, _to_dict, next_cursor)  # by size too: a reply carries 2 MiB
    return {"listings": listings, "next_cursor": next_cursor}


def search_assistants_page(query: str, cursor: int, count: int, verified_only: bool) -> Dict:
    """One page of search matches, newest first, with a bounded read per call.
    A page can be short or empty while next_cursor is non-zero."""
    q = (query or "").lower().strip()
    items, next_cursor = listings_newest_first(
        AssistantListingEntity, cursor, count, verified_only,
        lambda a: _visible(a, verified_only) and _matches(a, q),
    )
    listings, next_cursor = sized_page(items, _to_dict, next_cursor)  # by size too: a reply carries 2 MiB
    return {"listings": listings, "next_cursor": next_cursor}


def get_developer_assistants(developer: str) -> List[Dict]:
    return [_to_dict(a) for a in listings_of(AssistantListingEntity, developer)]


# ---------------------------------------------------------------------------
# Purchases
# ---------------------------------------------------------------------------

def buy_assistant(realm_principal: str, assistant_id: str) -> Dict:
    """Record that ``realm_principal`` has hired ``assistant_id``.

    The actual realm-side hiring flow (governance proposal → vote →
    runtime install) is out of scope for the marketplace canister.
    This endpoint is the bookkeeping leg — increments the install
    count and credits the developer balance just like buy_extension /
    buy_codex.
    """
    refused = anonymous_refusal(realm_principal)
    if refused:
        return {"success": False, "error": refused}
    alias = _safe_assistant_alias(assistant_id)
    a = by_alias(AssistantListingEntity, alias)
    if a is None or not (a.is_active if a.is_active is not None else True):
        return {"success": False, "error": "Assistant not found"}

    refusal = purchase_refusal(a.price_e8s)
    if refusal:
        return refusal

    # One purchase per principal and listing, however it is named ("a/b" or its alias "a__b"): kept under its own id
    for p in purchases_of(realm_principal):
        if (
            str(p.realm_principal) == realm_principal
            and str(p.item_kind) == "assistant"
            and _safe_assistant_alias(str(p.item_id)) == alias
        ):
            return {"success": True, "purchase_id": str(p.purchase_id), "action": "exists"}

    now = _now()
    # The row's number and the time: a principal and an id would not fit the field (PurchaseEntity.purchase_id)
    purchase_id = f"assistant_{PurchaseEntity.max_id() + 1}_{int(now)}"
    PurchaseEntity(
        purchase_id=purchase_id,
        realm_principal=realm_principal,
        item_kind="assistant",
        item_id=str(a.assistant_id),
        developer=str(a.developer),
        price_paid_e8s=int(a.price_e8s or 0),
        purchased_at=now,
    )
    a.installs = int(a.installs or 0) + 1
    logger.info(f"hired assistant {assistant_id} by {realm_principal}")
    return {"success": True, "purchase_id": purchase_id, "action": "created"}


def has_purchased_assistant(realm_principal: str, assistant_id: str) -> bool:
    for p in purchases_of(realm_principal):
        if (
            str(p.realm_principal) == realm_principal
            and str(p.item_kind) == "assistant"
            and _safe_assistant_alias(str(p.item_id)) == _safe_assistant_alias(assistant_id)
        ):
            return True
    return False
