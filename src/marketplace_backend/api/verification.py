"""Verification — developer requests audit, controller flips status.

Lifecycle:
    unverified ──request_audit──▶ pending_audit ──set_verification_status──▶ verified | rejected

Only license-holders who are not suspended may call ``request_audit``;
only reviewers (admins and controllers included) may flip the final status. The browse / search endpoints accept a
``verified_only`` flag that gates by ``status == "verified"``.
"""

from typing import Any, Dict, List

from _cdk import ic
from api.config import is_reviewer
from api.developers import is_suspended
from api.licenses import has_active_license
from core.models import (
    AssistantListingEntity,
    CodexListingEntity,
    ExtensionListingEntity,
    QUEUED_STATUSES,
    by_alias,
    index_newest_first,
    join_cursor,
    listing_indexes_ready,
    newest_first,
    split_cursor,
)
from ic_python_logging import get_logger

logger = get_logger("api.verification")


VALID_STATUSES = (
    "unverified",
    "pending_review",
    "pending_audit",
    "verified",
    "rejected",
)
VALID_KINDS = ("ext", "codex", "assistant")


def _is_controller() -> bool:
    try:
        return bool(ic.is_controller(ic.caller()))
    except Exception:
        return False


def _caller_is_reviewer() -> bool:
    return is_reviewer(str(ic.caller()))


def _safe_codex_alias(codex_id: str) -> str:
    return (codex_id or "").replace("/", "__")


def _safe_assistant_alias(assistant_id: str) -> str:
    return (assistant_id or "").replace("/", "__")


def _get_listing(item_kind: str, item_id: str):
    if item_kind == "ext":
        return by_alias(ExtensionListingEntity, item_id)
    if item_kind == "codex":
        return by_alias(CodexListingEntity, _safe_codex_alias(item_id))
    if item_kind == "assistant":
        return by_alias(AssistantListingEntity, _safe_assistant_alias(item_id))
    return None


def listing_id(item_kind: str, listing) -> str:
    """The id a listing of ``item_kind`` holds itself (``extension_id``, ``codex_id``, ``assistant_id``): a codex or an
    assistant "a/b" is found by its alias "a__b" too, and its package is under "a/b"."""
    field = {"ext": "extension_id", "codex": "codex_id", "assistant": "assistant_id"}[item_kind]
    return str(getattr(listing, field) or "")


def twin_listing(item_kind: str, item_id: str):
    """The listing of the other kind whose package lives where this one's does: a realm installs an extension and a
    codex of one id from the same registry namespace, ``ext/<id>/<version>``, so the two would share it. None for an
    assistant, or when there is none."""
    other = {"ext": "codex", "codex": "ext"}.get(item_kind)
    return _get_listing(other, item_id) if other else None


def twin_refusal(item_kind: str, item_id: str, owner: str):
    """Why a listing of ``item_kind``:``item_id`` owned by ``owner`` (the developer of the listing, or who would make
    it) may not be: the listing of the other kind with that id belongs to another developer, and the two would share
    one registry namespace. None when there is no such listing, or it is the same developer's."""
    twin = twin_listing(item_kind, item_id)
    if twin is None or str(twin.developer or "") == owner:
        return None
    other = "an extension" if item_kind == "codex" else "a codex"
    return (f"'{item_id}' belongs to another developer, as {other}: an extension and a codex of one id share the "
            f"registry's ext/{item_id}, so the id is theirs")


def request_audit(*, caller: str, item_kind: str, item_id: str) -> Dict:
    if item_kind not in VALID_KINDS:
        return {"success": False, "error": f"item_kind must be one of {VALID_KINDS}"}
    if is_suspended(caller):
        return {"success": False, "error": "This account is suspended"}
    if not has_active_license(caller):
        return {"success": False, "error": "Active developer license required to request an audit"}
    listing = _get_listing(item_kind, item_id)
    if listing is None:
        return {"success": False, "error": "Listing not found"}
    if str(listing.developer) != caller and not _is_controller():
        return {"success": False, "error": "Only the listing owner can request an audit"}
    listing.verification_status = "pending_audit"
    listing.verification_notes = "Audit requested by developer"
    logger.info(f"audit requested for {item_kind}:{item_id} by {caller}")
    return {"success": True, "verification_status": "pending_audit"}


def set_verification_status(*, item_kind: str, item_id: str, status: str, notes: str) -> Dict:
    """Record a review decision on the listing.

    This only moves the marketplace's own record. Making the decision count
    for realms means stamping the approval onto the file registry, which is
    what ``api.approval.approve_listing`` does — prefer that for approvals.
    """
    if not _caller_is_reviewer():
        return {"success": False, "error": "Unauthorized: reviewers only"}
    if item_kind not in VALID_KINDS:
        return {"success": False, "error": f"item_kind must be one of {VALID_KINDS}"}
    if status not in VALID_STATUSES:
        return {"success": False, "error": f"status must be one of {VALID_STATUSES}"}
    listing = _get_listing(item_kind, item_id)
    if listing is None:
        return {"success": False, "error": "Listing not found"}
    if str(listing.developer or "") == str(ic.caller()):
        return {"success": False, "error": "Nobody reviews a listing of their own: another reviewer decides on it"}
    listing.verification_status = status
    listing.verification_notes = notes or ""
    logger.info(f"verification {item_kind}:{item_id} -> {status} (notes: {notes})")
    return {"success": True, "verification_status": status}


def _queued(kind: str, item_id: str, listing) -> Dict[str, Any]:
    return {
        "item_kind": kind,
        "item_id": item_id,
        "name": str(listing.name),
        "developer": str(listing.developer),
        "version": str(listing.version),
        "updated_at": float(listing.updated_at or 0),
    }


# Each kind's table and the field that holds its public id, in the order the queue pages walk them
_QUEUE_TABLES = (
    ("ext", ExtensionListingEntity, "extension_id"),
    ("codex", CodexListingEntity, "codex_id"),
    ("assistant", AssistantListingEntity, "assistant_id"),
)


def _in_queue(listing) -> bool:
    return str(listing.verification_status) in QUEUED_STATUSES


def list_pending_audits_page(cursor: int, count: int) -> Dict[str, Any]:
    """One page of the reviewer queue: everything waiting on a decision, the
    extensions newest first, then the codices, then the assistants. Start
    with cursor 0; next_cursor is 0 once the whole queue has been read. It
    reads the "queued" index, which holds these listings and no other, once
    listing_indexes_ready(); until then the listings themselves, so a page can
    be short with a non-zero cursor: call again. Empty for non-reviewers."""
    if not _caller_is_reviewer():
        return {"listings": [], "next_cursor": 0}
    count = max(1, min(int(count or 20), 100))
    ready = listing_indexes_ready()
    part, position = split_cursor(cursor)
    out: List[Dict[str, Any]] = []
    while part < len(_QUEUE_TABLES) and len(out) < count:
        kind, entity_cls, id_field = _QUEUE_TABLES[part]
        if ready:
            items, position = index_newest_first(entity_cls, "queued", position, count - len(out), _in_queue)
        else:
            items, position = newest_first(entity_cls, position, count - len(out), _in_queue)
        out.extend(_queued(kind, str(getattr(item, id_field)), item) for item in items)
        if position:
            break  # this kind goes on in the next call
        part += 1
    done = part >= len(_QUEUE_TABLES)
    return {"listings": out, "next_cursor": 0 if done else join_cursor(part, position)}


def list_pending_audits() -> List[Dict[str, Any]]:
    """The first page of the reviewer queue for each kind (up to 100 each),
    most recently changed first. Empty for non-reviewers.
    list_pending_audits_page lists all of it."""
    if not _caller_is_reviewer():
        return []
    ready = listing_indexes_ready()
    out: List[Dict[str, Any]] = []
    for kind, entity_cls, id_field in _QUEUE_TABLES:
        if ready:
            items, _ = index_newest_first(entity_cls, "queued", 0, 100, _in_queue)
        else:
            items, _ = newest_first(entity_cls, 0, 100, _in_queue)
        out.extend(_queued(kind, str(getattr(item, id_field)), item) for item in items)
    out.sort(key=lambda r: r.get("updated_at", 0), reverse=True)
    return out
