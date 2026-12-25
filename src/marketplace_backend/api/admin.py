"""Admin views across every developer: all listings, all users.

The public browse endpoints hide delisted items and the ``get_my_*`` ones
only show the caller's own. Admins need the whole picture, including what
was taken down, so these read the entities directly. Every function here
is admin-only (controllers included). The lists come in pages, each read
bounded however many rows there are; the unpaged names answer with the
first page.
"""

from typing import Any, Dict, List, Optional

from _cdk import ic
from api.config import (
    caller_is_admin,
    get_admins,
    get_reviewers,
)
from api.developers import _listing, developer_name
from api.licenses import _to_dict as _license_dict, has_active_license
from core.models import (
    AssistantListingEntity,
    CodexListingEntity,
    DeveloperLicenseEntity,
    DeveloperProfileEntity,
    ExtensionListingEntity,
    PAGE_BYTES,
    RetiredListingEntity,
    SCAN_BUDGET,
    by_alias,
    join_cursor,
    json_bytes,
    newest_first,
    split_cursor,
)
from ic_python_logging import get_logger

logger = get_logger("api.admin")

LISTING_KINDS = ("ext", "codex", "assistant")

# Each kind's table and the field that holds its public id, in the order the paged lists walk them
_KIND_TABLES = (
    ("ext", ExtensionListingEntity, "extension_id"),
    ("codex", CodexListingEntity, "codex_id"),
    ("assistant", AssistantListingEntity, "assistant_id"),
)

# Rows a list page returns at most, and what the unpaged names return
PAGE_MAX = 100


def _page_count(count: int) -> int:
    return max(1, min(int(count or 20), PAGE_MAX))


def _is_controller() -> bool:
    try:
        return bool(ic.is_controller(ic.caller()))
    except Exception:
        return False


def _active(listing) -> bool:
    return bool(listing.is_active) if listing.is_active is not None else True


def my_roles() -> Dict[str, bool]:
    caller = str(ic.caller())
    is_controller = _is_controller()
    return {
        "is_controller": is_controller,
        "is_admin": is_controller or caller in get_admins(),
        "is_reviewer": is_controller or caller in get_admins() or caller in get_reviewers(),
    }


def _summary(kind: str, item_id: str, listing) -> Dict[str, Any]:
    developer = str(listing.developer or "")
    return {
        "item_kind": kind,
        "item_id": item_id,
        "name": str(listing.name or ""),
        "developer": developer,
        "developer_name": developer_name(developer),
        "version": str(listing.version or ""),
        "verification_status": str(listing.verification_status or "unverified"),
        "verification_notes": str(listing.verification_notes or ""),
        "is_active": _active(listing),
        "installs": int(listing.installs or 0),
        "likes": int(listing.likes or 0),
        "file_registry_namespace": str(listing.file_registry_namespace or ""),
        "created_at": float(listing.created_at or 0),
        "updated_at": float(listing.updated_at or 0),
    }


def list_listings_page(cursor: int, count: int) -> Dict[str, Any]:
    """One page of every listing, delisted ones included: the extensions newest
    first, then the codices, then the assistants. Start with cursor 0; the
    answer's next_cursor is 0 once every listing has been read. At most
    SCAN_BUDGET ids of each kind are read per call, so a page can be short
    with a non-zero cursor: call again. Empty for non-admins."""
    if not caller_is_admin():
        return {"listings": [], "next_cursor": 0}
    count = _page_count(count)
    part, position = split_cursor(cursor)
    out: List[Dict[str, Any]] = []
    used = 0
    while part < len(_KIND_TABLES) and len(out) < count:
        kind, entity_cls, id_field = _KIND_TABLES[part]
        items, position = newest_first(entity_cls, position, count - len(out), lambda listing: True)
        for item in items:
            row = _summary(kind, str(getattr(item, id_field) or ""), item)
            weight = json_bytes(row)
            if out and used + weight > PAGE_BYTES:  # a page ends by size too: it goes on at this listing
                return {"listings": out, "next_cursor": join_cursor(part, int(item._id))}
            out.append(row)
            used += weight
        if position:
            break  # this kind goes on in the next call
        part += 1
    done = part >= len(_KIND_TABLES)
    return {"listings": out, "next_cursor": 0 if done else join_cursor(part, position)}


def list_all_listings() -> List[Dict[str, Any]]:
    """The first page of each kind: up to PAGE_MAX listings, delisted ones
    included, from the newest SCAN_BUDGET ids, most recently changed first.
    Empty for non-admins. list_listings_page lists every one."""
    if not caller_is_admin():
        return []
    out: List[Dict[str, Any]] = []
    for kind, entity_cls, id_field in _KIND_TABLES:
        items, _ = newest_first(entity_cls, 0, PAGE_MAX, lambda listing: True)
        out.extend(_summary(kind, str(getattr(item, id_field) or ""), item) for item in items)
    out.sort(key=lambda r: r["updated_at"], reverse=True)
    return out


def set_listing_active(item_kind: str, item_id: str, active: bool) -> Dict:
    """Delist or relist anyone's listing. Relisting keeps the review state:
    the files have not changed while it was down."""
    if not caller_is_admin():
        return {"success": False, "error": "Unauthorized: admins only"}
    if item_kind not in LISTING_KINDS:
        return {"success": False, "error": f"item_kind must be one of {LISTING_KINDS}"}
    listing = _listing(item_kind, item_id)
    if listing is None:
        return {"success": False, "error": f"{item_kind}:{item_id} not found"}
    listing.is_active = bool(active)
    listing.admin_delisted = not bool(active)  # only an admin lists again what an admin took down
    listing.updated_at = float(ic.time())
    action = "relisted" if active else "delisted"
    logger.info(f"{item_kind}:{item_id} {action} by {ic.caller()}")
    return {"success": True, "action": action}


def delete_listing(item_kind: str, item_id: str) -> Dict:
    """Delete anyone's listing for good. Its id is retired (RetiredListingEntity): no listing takes it again, so the
    likes and purchases recorded for it, which stay as what members and realms did, never count for another item."""
    if not caller_is_admin():
        return {"success": False, "error": "Unauthorized: admins only"}
    if item_kind not in LISTING_KINDS:
        return {"success": False, "error": f"item_kind must be one of {LISTING_KINDS}"}
    listing = _listing(item_kind, item_id)
    if listing is None:
        return {"success": False, "error": f"{item_kind}:{item_id} not found"}
    key = str(getattr(listing, type(listing).__alias__))
    RetiredListingEntity(retired_id=f"{item_kind}:{key}", retired_by=str(ic.caller()), retired_at=float(ic.time()))
    listing.delete()
    logger.info(f"{item_kind}:{item_id} deleted by {ic.caller()}")
    return {"success": True, "action": "deleted"}


def _user(principal: str, admins, reviewers) -> Dict[str, Any]:
    """What the admin page shows of ``principal``, apart from what they own: the page counts that from the listings."""
    profile = by_alias(DeveloperProfileEntity, principal)
    lic = by_alias(DeveloperLicenseEntity, principal)
    lic_d = _license_dict(lic) if lic is not None else None
    return {
        "principal": principal,
        "display_name": str(profile.display_name or "") if profile else "",
        "is_admin": principal in admins,
        "is_reviewer": principal in reviewers,
        "is_suspended": bool(profile.suspended) if profile else False,
        "suspended_reason": str(profile.suspended_reason or "") if profile else "",
        "has_license": lic is not None,
        "license_active": has_active_license(principal),
        "license_expires_at": float(lic_d["expires_at"]) if lic_d else 0.0,
        "license_payment_method": lic_d["payment_method"] if lic_d else "",
        "license_note": lic_d["note"] if lic_d else "",
    }


# The sources list_users_page walks, in order: licence holders, then named or
# suspended principals without a licence, then admins and reviewers with neither
_USER_PARTS = 3


def list_users_page(cursor: int, count: int) -> Dict[str, Any]:
    """One page of everyone the marketplace keeps a record of: licence holders,
    named or suspended principals, admins and reviewers, each once. Start with
    cursor 0; next_cursor is 0 once all have been read. Owners of listings
    who are none of these are in list_listings_page, and so is what everyone
    owns. At most SCAN_BUDGET rows are read per call, so a page can be short
    with a non-zero cursor: call again. Empty for non-admins."""
    if not caller_is_admin():
        return {"users": [], "next_cursor": 0}
    count = _page_count(count)
    admins, reviewers = set(get_admins()), set(get_reviewers())
    staff = sorted(p for p in admins | reviewers if p)
    part, position = split_cursor(cursor)
    out: List[Dict[str, Any]] = []
    read = 0
    while part < _USER_PARTS and len(out) < count and read < SCAN_BUDGET:
        room = min(count - len(out), SCAN_BUDGET - read)
        next_position: Optional[int]
        if part < 2:
            table = DeveloperLicenseEntity if part == 0 else DeveloperProfileEntity
            rows, next_position = table.page(max(1, position), room)
            read += len(rows)
            for row in rows:
                principal = str(row.principal or "")
                if principal and (part == 0 or by_alias(DeveloperLicenseEntity, principal) is None):
                    out.append(_user(principal, admins, reviewers))
        else:
            batch = staff[position:position + room]
            read += len(batch)
            for principal in batch:
                if by_alias(DeveloperLicenseEntity, principal) is None and by_alias(DeveloperProfileEntity, principal) is None:
                    out.append(_user(principal, admins, reviewers))
            next_position = position + len(batch) if position + len(batch) < len(staff) else None
        if next_position is None:
            part, position = part + 1, 0
        else:
            position = next_position
    if part >= _USER_PARTS:
        return {"users": out, "next_cursor": 0}
    return {"users": out, "next_cursor": join_cursor(part, position)}


def list_users() -> List[Dict[str, Any]]:
    """The first page of list_users_page (PAGE_MAX users), and the owners of
    the listings list_all_listings returns, with what those listings count.
    Empty for non-admins. list_users_page and list_listings_page list every
    one."""
    if not caller_is_admin():
        return []
    admins, reviewers = set(get_admins()), set(get_reviewers())
    users = {u["principal"]: u for u in list_users_page(0, PAGE_MAX)["users"]}
    counted = {"ext": "extensions_count", "codex": "codices_count", "assistant": "assistants_count"}
    for user in users.values():
        user.update({field: 0 for field in counted.values()})
    for kind, entity_cls, _id_field in _KIND_TABLES:
        items, _ = newest_first(entity_cls, 0, PAGE_MAX, lambda listing: True)
        for item in items:
            principal = str(item.developer or "")
            if not principal:
                continue
            if principal not in users:
                users[principal] = _user(principal, admins, reviewers)
                users[principal].update({field: 0 for field in counted.values()})
            users[principal][counted[kind]] += 1
    out = list(users.values())
    out.sort(key=lambda u: (not u["is_admin"], u["display_name"] == "", u["display_name"].lower(), u["principal"]))
    return out
