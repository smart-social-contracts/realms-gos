"""Developer profiles (display name, suspension) and listing ownership transfer.

A listing's ``developer`` is the principal that created it and the only one
(besides admins) that may update or delist it. ``DeveloperProfileEntity``
gives that principal a public name and records whether it is suspended;
``transfer_listing`` hands a listing to another principal without touching
its version or review state.
"""

import json
from typing import Dict

from _cdk import Async, CallResult, Principal, Service, ic, service_update, text
from api.config import ANONYMOUS, caller_is_admin, get_admins, get_file_registry_canister_id, unwrap_call_result
from core.models import (
    AssistantListingEntity,
    CodexListingEntity,
    DeveloperProfileEntity,
    ExtensionListingEntity,
    TransferOfferEntity,
    by_alias,
)
from ic_python_logging import get_logger

logger = get_logger("api.developers")

MAX_NAME_LENGTH = 64
MAX_REASON_LENGTH = 512
TRANSFER_KINDS = ("ext", "codex", "assistant")


def _now() -> float:
    return float(ic.time())


def developer_name(principal: str) -> str:
    if not principal:
        return ""
    profile = by_alias(DeveloperProfileEntity, principal)
    return str(profile.display_name or "") if profile is not None else ""


def developer_names() -> Dict[str, str]:
    return {
        str(p.principal): str(p.display_name)
        for p in DeveloperProfileEntity.instances()
        if p.display_name
    }


def set_developer_name(principal: str, name: str) -> Dict:
    """Admin only. An empty ``name`` removes the display name."""
    if not caller_is_admin():
        return {"success": False, "error": "Unauthorized: admins only"}
    principal = (principal or "").strip()
    name = (name or "").strip()
    if not principal:
        return {"success": False, "error": "principal is required"}
    if len(name) > MAX_NAME_LENGTH:
        return {"success": False, "error": f"name is longer than {MAX_NAME_LENGTH} characters"}
    profile = by_alias(DeveloperProfileEntity, principal)
    if not name:
        if profile is not None:
            if profile.suspended:
                profile.display_name = ""
                profile.updated_at = _now()
            else:
                profile.delete()
        return {"success": True, "action": "removed"}
    if profile is None:
        DeveloperProfileEntity(
            principal=principal, display_name=name, suspended=False,
            suspended_reason="", updated_at=_now(),
        )
        action = "created"
    else:
        profile.display_name = name
        profile.updated_at = _now()
        action = "updated"
    logger.info(f"developer name {principal} = {name!r}")
    return {"success": True, "action": action}


def set_developer_name_from_json(args: str) -> Dict:
    """The sheet-row form: one JSON argument {"principal": str, "name": str},
    sent by the conductor (a controller)."""
    try:
        params = json.loads(args or "{}")
    except (TypeError, ValueError) as exc:
        return {"success": False, "error": f"args must be JSON: {exc}"}
    if not isinstance(params, dict):
        return {"success": False, "error": "args must be a JSON object"}
    return set_developer_name(str(params.get("principal") or ""), str(params.get("name") or ""))


# ---------------------------------------------------------------------------
# Suspension
# ---------------------------------------------------------------------------


def is_suspended(principal: str) -> bool:
    if not principal:
        return False
    profile = by_alias(DeveloperProfileEntity, principal)
    return bool(profile.suspended) if profile is not None else False


def suspension_reason(principal: str) -> str:
    profile = by_alias(DeveloperProfileEntity, principal) if principal else None
    return str(profile.suspended_reason or "") if profile is not None else ""


def set_user_suspended(principal: str, suspended: bool, reason: str = "") -> Dict:
    """Admin only. A suspended principal cannot publish, update its listings
    or request audits. Its existing listings stay as they are; delist them
    separately. Admins cannot be suspended: only controllers decide who is
    one, so they remove the admin first."""
    if not caller_is_admin():
        return {"success": False, "error": "Unauthorized: admins only"}
    principal = (principal or "").strip()
    reason = (reason or "").strip()
    if not principal:
        return {"success": False, "error": "principal is required"}
    if len(reason) > MAX_REASON_LENGTH:
        return {"success": False, "error": f"reason is longer than {MAX_REASON_LENGTH} characters"}
    if suspended and principal in get_admins():
        return {"success": False, "error": "Admins cannot be suspended; a controller must remove the admin first"}
    profile = by_alias(DeveloperProfileEntity, principal)
    if profile is None:
        if not suspended:
            return {"success": True, "action": "unchanged"}
        DeveloperProfileEntity(
            principal=principal, display_name="", suspended=True,
            suspended_reason=reason, updated_at=_now(),
        )
    else:
        profile.suspended = bool(suspended)
        profile.suspended_reason = reason if suspended else ""
        profile.updated_at = _now()
    action = "suspended" if suspended else "reinstated"
    logger.info(f"{principal} {action} by {ic.caller()} (reason: {reason!r})")
    return {"success": True, "action": action}


# ---------------------------------------------------------------------------
# Ownership
# ---------------------------------------------------------------------------


def _listing(item_kind: str, item_id: str):
    alias = (item_id or "").replace("/", "__")
    if item_kind == "ext":
        return by_alias(ExtensionListingEntity, item_id)
    if item_kind == "codex":
        return by_alias(CodexListingEntity, alias)
    return by_alias(AssistantListingEntity, alias)


def listing_id(item_kind: str, listing) -> str:
    """The id a listing of ``item_kind`` holds itself (``extension_id``, ``codex_id``, ``assistant_id``): a codex or an
    assistant "a/b" is found by its alias "a__b" too, and its package is under "a/b"."""
    field = {"ext": "extension_id", "codex": "codex_id", "assistant": "assistant_id"}[item_kind]
    return str(getattr(listing, field) or "")


def namespace_twin(item_kind: str, item_id: str):
    """The listing of the other kind whose package shares this one's registry namespace: an extension and a codex with
    the same own id (``ext/<id>/<version>``). A codex "a/b" is found by "a__b" too, but an extension "a__b" is not its
    twin: its namespace is ext/a__b. None for an assistant, or when there is none."""
    other = {"ext": "codex", "codex": "ext"}.get(item_kind)
    if not other:
        return None
    mine = _listing(item_kind, item_id)
    own = listing_id(item_kind, mine) if mine is not None else (item_id or "")
    twin = _listing(other, own)
    return twin if twin is not None and listing_id(other, twin) == own else None


# An offer of a listing holds this long, unless it is accepted, withdrawn or declined
OFFER_SECONDS = 30 * 24 * 3600


def _offer_key(item_kind: str, item_id: str) -> str:
    return f"{item_kind}:{(item_id or '').replace('/', '__')}"


def id_root(item_id: str) -> str:
    """The first part of an id: "a" of the codex "a/b" and of the extension "a"."""
    return str(item_id or "").split("/")[0]


def registry_root(item_kind: str, item_id: str) -> str:
    """The folder of the file registry that holds the packages of every id that starts as ``item_id`` does, which the
    registry gives one developer: ``ext/<first part>`` for extensions and codices, ``assistant/<first part>``."""
    return f"{'assistant' if item_kind == 'assistant' else 'ext'}/{id_root(item_id)}"


def under_root(item_kind: str, item_id: str):
    """``(kind, listing)`` of every listing whose package is in the registry folder ``registry_root`` names."""
    root = id_root(item_id)
    if item_kind == "assistant":
        tables = (("assistant", AssistantListingEntity),)
    else:
        ext = by_alias(ExtensionListingEntity, root)
        if ext is not None:
            yield "ext", ext
        tables = (("codex", CodexListingEntity),)
    for kind, entity_cls in tables:
        from_id = 1
        while from_id is not None:
            rows, from_id = entity_cls.page(from_id, 100)
            for row in rows:
                if id_root(listing_id(kind, row)) == root:
                    yield kind, row


def going_with(item_kind: str, item_id: str, owner: str) -> list:
    """The listings that change hands with ``item_kind``:``item_id`` when ``owner`` hands it on (``_hand_over``): its
    namespace twin and every other listing of ``owner`` in its registry folder, each "<kind>:<id>", sorted."""
    out = set()
    other = {"ext": "codex", "codex": "ext"}.get(item_kind)
    twin = namespace_twin(item_kind, item_id)
    if twin is not None and str(twin.developer or "") == owner:
        out.add(f"{other}:{item_id}")
    for kind, row in under_root(item_kind, item_id):
        their = listing_id(kind, row)
        if str(row.developer or "") == owner and (kind, their) != (item_kind, item_id):
            out.add(f"{kind}:{their}")
    return sorted(out)


class FileRegistryHandOverService(Service):
    @service_update
    def hand_over_package(self, args: text) -> text: ...


def handed_over(listing, item_kind: str, previous: str, new_developer: str) -> Async[Dict]:
    """Hand ``listing`` to ``new_developer``: the file registry first, which gives ``new_developer`` every namespace
    ``previous`` publishes in the listing's folder (``registry_root``) and takes them from ``previous``, then the
    listings of that folder that are ``previous``'s (``_hand_over``). A registry that refuses, or does not answer,
    leaves every listing with ``previous``, and its reason is the reply's. With no registry configured, there is
    nothing there to hand over."""
    item_id, root = listing_id(item_kind, listing), registry_root(item_kind, listing_id(item_kind, listing))
    registry_id = get_file_registry_canister_id()
    if registry_id:
        registry = FileRegistryHandOverService(Principal.from_str(registry_id))
        try:
            raw: CallResult = yield registry.hand_over_package(
                json.dumps({"root": root, "from": previous, "to": new_developer}))
            response = json.loads(unwrap_call_result(raw))
        except Exception as e:
            logger.error(f"hand_over_package {root} from {previous} to {new_developer} failed: {e}")
            return {"success": False, "error": f"The file registry did not hand over {root}: {e}"}
        if not isinstance(response, dict) or response.get("error") or not response.get("ok"):
            detail = response.get("error") if isinstance(response, dict) else "unexpected response"
            return {"success": False, "error": f"The file registry did not hand over {root}: {detail}"}
    # Other calls ran while the registry answered: read the listing as it is now
    listing = _listing(item_kind, item_id)
    if listing is None or str(listing.developer or "") != previous:
        return {"success": False, "error": f"{item_kind}:{item_id} changed hands or was deleted while the file "
                                           f"registry handed {root} to {new_developer}: an admin hands its listings "
                                           f"over"}
    return _hand_over(listing, item_kind, previous, new_developer)


def _hand_over(listing, item_kind: str, previous: str, new_developer: str) -> Dict:
    """Make ``new_developer`` the owner of ``listing``, and of its namespace twin (``namespace_twin``) when that has the
    same owner (the reply's ``with``), and of every other listing of ``previous`` whose package is in the same registry
    folder (``under_root``; the reply's ``also``), which the registry gives one developer. One that belongs to somebody
    else stays as it is. A pending offer of any of them is void. Everything is worked out from the listing's own id,
    not from how a call spelled it."""
    item_id = listing_id(item_kind, listing)
    listing.developer = new_developer
    reply = {"success": True, "action": "transferred", "developer": new_developer, "previous": previous}
    other = {"ext": "codex", "codex": "ext"}.get(item_kind)
    twin = namespace_twin(item_kind, item_id)
    moved = [(item_kind, item_id)]
    if twin is not None and str(twin.developer or "") == previous:
        twin.developer = new_developer
        reply["with"] = f"{other}:{item_id}"
        moved.append((other, item_id))
    also = []
    for kind, row in under_root(item_kind, item_id):
        if str(row.developer or "") == previous:
            row.developer = new_developer
            also.append(f"{kind}:{listing_id(kind, row)}")
            moved.append((kind, listing_id(kind, row)))
    if also:
        reply["also"] = sorted(also)
    for kind, moved_id in moved:
        offer = by_alias(TransferOfferEntity, _offer_key(kind, moved_id))
        if offer is not None:
            offer.delete()
    logger.info(f"transferred {item_kind}:{item_id}{' and ' + reply['with'] if 'with' in reply else ''} "
                f"from {previous} to {new_developer} (by {ic.caller()})")
    return reply


def transfer_listing(caller: str, item_kind: str, item_id: str, new_developer: str) -> Async[Dict]:
    """Hand a listing to ``new_developer``. An admin's call does it at once. The owner's call offers it: the listing
    changes hands when ``new_developer`` accepts (accept_listing_transfer), with a licence of its own, within
    OFFER_SECONDS, while the listing is still the owner's. A suspended owner offers nothing. Version, files and review
    state stay as they are: the bytes on offer have not changed, only who answers for them. The owner's other
    listings in its registry folder go along (``going_with``): the reply names them (``with``, ``also`` for an admin's
    call, ``along`` for an offer), and the offer keeps them for its acceptance."""
    if item_kind not in TRANSFER_KINDS:
        return {"success": False, "error": f"item_kind must be one of {TRANSFER_KINDS}"}
    new_developer = (new_developer or "").strip()
    if not new_developer:
        return {"success": False, "error": "new_developer is required"}
    if len(new_developer) > 128:
        return {"success": False, "error": "new_developer too long"}
    if new_developer == ANONYMOUS:
        return {"success": False, "error": "A listing is not handed to the anonymous principal"}
    listing = _listing(item_kind, item_id)
    if listing is None:
        return {"success": False, "error": f"{item_kind}:{item_id} not found"}
    item_id = listing_id(item_kind, listing)  # its own id, whatever spelling named it
    previous = str(listing.developer or "")
    if previous == new_developer:
        return {"success": True, "action": "unchanged", "developer": new_developer}
    if caller_is_admin():
        return (yield from handed_over(listing, item_kind, previous, new_developer))
    if previous != caller:
        return {"success": False, "error": "Not the owner"}
    if is_suspended(caller):
        return {"success": False, "error": "This account is suspended: it hands on no listing"}
    # What goes along is named in the offer, and is what the acceptance hands over (api.transfers)
    along = going_with(item_kind, item_id, previous)
    if len(json.dumps(along)) > 16384:
        return {"success": False, "error": f"{len(along)} listings would change hands with {item_kind}:{item_id}, "
                                           "more than an offer names: an admin hands them over"}
    key = _offer_key(item_kind, item_id)
    offer = by_alias(TransferOfferEntity, key)
    if offer is not None:
        offer.delete()
    now = _now()
    expires_at = now + OFFER_SECONDS * 1_000_000_000
    TransferOfferEntity(offer_id=key, item_kind=item_kind, item_id=item_id, offered_by=caller,
                        offered_to=new_developer, offered_at=now, expires_at=expires_at, along=json.dumps(along))
    logger.info(f"{caller} offered {item_kind}:{item_id} to {new_developer}")
    return {"success": True, "action": "offered", "developer": previous, "offered_to": new_developer,
            "expires_at": expires_at, "along": ", ".join(along)}
