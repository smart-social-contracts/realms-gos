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
from api.developers import id_root, is_suspended, listing_id, namespace_twin
from api.licenses import has_active_license
from core.models import (
    AssistantListingEntity,
    CodexListingEntity,
    ExtensionListingEntity,
    PAGE_BYTES,
    QUEUED_STATUSES,
    by_alias,
    index_newest_first,
    join_cursor,
    json_bytes,
    listing_indexes_ready,
    newest_first,
    set_all,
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


def twin_listing(item_kind: str, item_id: str):
    """The listing of the other kind whose package lives where this one's does: a realm installs an extension and a
    codex of one id from the same registry namespace, ``ext/<id>/<version>``, so the two would share it. None for an
    assistant, or when there is none."""
    return namespace_twin(item_kind, item_id)


def twin_refusal(item_kind: str, item_id: str, owner: str, new: bool = False):
    """Why a listing of ``item_kind``:``item_id`` owned by ``owner`` (the developer of the listing, or who would make
    it) may not be: the listing of the other kind with that id belongs to another developer, and the two would share
    one registry namespace. A ``new`` listing is refused too when its id reads as the other kind's listing of another
    developer: a codex "a/b" is stored as "a__b", and so is named by the extension id "a__b". None when there is no such
    listing, or it is the same developer's."""
    other_kind = {"ext": "codex", "codex": "ext"}.get(item_kind)
    twin = twin_listing(item_kind, item_id)
    if twin is None and new and other_kind:
        twin = _get_listing(other_kind, (item_id or "").replace("/", "__"))
        if twin is not None and str(twin.developer or "") != owner:
            their = "an extension" if other_kind == "ext" else "a codex"
            return (f"'{item_id}' reads as {listing_id(other_kind, twin)!r}, {their} of another developer: a codex "
                    f"'a/b' is also named 'a__b'")
    if twin is None or str(twin.developer or "") == owner:
        return None
    other = "an extension" if item_kind == "codex" else "a codex"
    return (f"'{item_id}' belongs to another developer, as {other}: an extension and a codex of one id share the "
            f"registry's ext/{item_id}, so the id is theirs")


def root_holder(item_kind: str, item_id: str, owner: str):
    """``(kind, id)`` of a listing of another developer than ``owner`` whose id starts with the same part as
    ``item_id``, among the listings whose packages the registry keeps under the same folder: ``ext/<first part>/`` for
    extensions and codices, ``assistant/<first part>/`` for assistants. The registry gives every namespace under one
    such folder to one developer. None when there is none."""
    root = id_root(item_id)
    if item_kind in ("ext", "codex"):
        ext = by_alias(ExtensionListingEntity, root)
        if ext is not None and str(ext.developer or "") != owner:
            return "ext", listing_id("ext", ext)
        tables = (("codex", CodexListingEntity),)
    else:
        tables = (("assistant", AssistantListingEntity),)
    for kind, entity_cls in tables:
        from_id = 1
        while from_id is not None:
            rows, from_id = entity_cls.page(from_id, 100)
            for row in rows:
                their = listing_id(kind, row)
                if id_root(their) == root and str(row.developer or "") != owner:
                    return kind, their
    return None


def root_refusal(item_kind: str, item_id: str, owner: str):
    """Why a new listing of ``item_kind``:``item_id`` that ``owner`` would make may not be: the first part of its id is
    another developer's (``root_holder``), and the registry would not let ``owner`` upload its package. None when it is
    not."""
    held = root_holder(item_kind, item_id, owner)
    if held is None:
        return None
    kind, their = held
    folder = "assistant" if item_kind == "assistant" else "ext"
    return (f"'{id_root(item_id)}' is the first part of {kind}:{their}, which belongs to another developer: the "
            f"registry keeps the packages of every id that starts with it in {folder}/{id_root(item_id)}/, for one "
            f"developer")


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

    This only moves the marketplace's own record, so it never writes
    "verified": that label means that review_listing (review_package) stamped
    the package on the file registry. It puts a listing back to
    pending_review, as the website does, or rejects one, which a listing
    without a package needs: the registry records no decision on a namespace
    that holds no files.
    """
    if not _caller_is_reviewer():
        return {"success": False, "error": "Unauthorized: reviewers only"}
    if item_kind not in VALID_KINDS:
        return {"success": False, "error": f"item_kind must be one of {VALID_KINDS}"}
    if status not in VALID_STATUSES:
        return {"success": False, "error": f"status must be one of {VALID_STATUSES}"}
    if status == "verified":
        return {"success": False, "error": "A listing is verified when its package is stamped on the file registry: "
                                           "use review_listing, with the package digest the reviewer saw"}
    listing = _get_listing(item_kind, item_id)
    if listing is None:
        return {"success": False, "error": "Listing not found"}
    if str(listing.developer or "") == str(ic.caller()):
        return {"success": False, "error": "Nobody reviews a listing of their own: another reviewer decides on it"}
    set_all(listing, verification_status=status, verification_notes=notes or "")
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
    used = 0
    while part < len(_QUEUE_TABLES) and len(out) < count:
        kind, entity_cls, id_field = _QUEUE_TABLES[part]
        if ready:
            items, position = index_newest_first(entity_cls, "queued", position, count - len(out), _in_queue)
        else:
            items, position = newest_first(entity_cls, position, count - len(out), _in_queue)
        for item in items:
            row = _queued(kind, str(getattr(item, id_field)), item)
            weight = json_bytes(row)
            if out and used + weight > PAGE_BYTES:  # a page ends by size too: it goes on at this listing
                return {"listings": out, "next_cursor": join_cursor(part, int(item._id))}
            out.append(row)
            used += weight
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
