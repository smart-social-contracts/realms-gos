"""Accepting, withdrawing and declining the offer of a listing (api.developers.transfer_listing makes it).

The owner's transfer of a listing is an offer: the listing changes hands when the principal it is offered to accepts
it, with an active developer licence of its own and not suspended, while the offer holds (OFFER_SECONDS, and the listing
still its offerer's) and its offerer is not suspended. An admin's transfer needs no acceptance.
"""

import json
from typing import Dict

from _cdk import Async

from api.config import caller_is_admin
from api.developers import (TRANSFER_KINDS, _listing, _now, _offer_key, going_with, handed_over, is_suspended,
                            listing_id, namespace_twin)
from api.licenses import has_active_license
from core.models import TransferOfferEntity, by_alias


def going_along(item_kind: str, item_id: str, owner: str) -> str:
    """The listing of the other kind that changes hands with ``item_kind``:``item_id`` ("codex:<id>", "ext:<id>"),
    because it has the same owner and the two share one registry namespace; "" when none does."""
    other = {"ext": "codex", "codex": "ext"}.get(item_kind)
    twin = namespace_twin(item_kind, item_id)
    if twin is None or str(twin.developer or "") != owner:
        return ""
    return f"{other}:{listing_id(other, twin)}"


def offered_along(offer) -> list:
    """The listings an offer named as changing hands with its listing. An offer made before offers named them goes
    with the namespace twin alone (``going_along``), as it said then."""
    if offer.along:
        return json.loads(str(offer.along))
    twin = going_along(str(offer.item_kind), str(offer.item_id), str(offer.offered_by))
    return [twin] if twin else []


def _own(item_kind: str, item_id: str):
    """The listing ``item_id`` names, and its own id (the id as named when there is no such listing)."""
    listing = _listing(item_kind, item_id) if item_kind in TRANSFER_KINDS else None
    return listing, (listing_id(item_kind, listing) if listing is not None else (item_id or ""))


def accept_listing_transfer(caller: str, item_kind: str, item_id: str) -> Async[Dict]:
    """``caller`` takes over a listing offered to it: while the offer holds, with an active developer licence of its
    own, and not suspended. The listing's own id decides the offer and what goes along, whatever spelling names it."""
    listing, item_id = _own(item_kind, item_id)
    offer = by_alias(TransferOfferEntity, _offer_key(item_kind, item_id)) if item_kind in TRANSFER_KINDS else None
    if offer is None or str(offer.offered_to or "") != caller:
        return {"success": False,
                "error": f"Only the principal a listing is offered to accepts it: {item_kind}:{item_id} is not offered to you"}
    if float(offer.expires_at or 0) < _now() or listing is None or str(listing.developer or "") != offer.offered_by:
        offer.delete()
        return {"success": False, "error": f"The offer of {item_kind}:{item_id} no longer holds: it expired, or the "
                                           "listing changed hands or was deleted"}
    if is_suspended(caller):
        return {"success": False, "error": "This account is suspended: it takes over no listing"}
    if is_suspended(str(offer.offered_by or "")):
        # The offer stays: it holds again if the suspension is lifted while it lasts
        return {"success": False, "error": f"The owner of {item_kind}:{item_id} is suspended: the listing changes no "
                                           "hands until the suspension is lifted"}
    if not has_active_license(caller):
        return {"success": False, "error": "An active developer license is required to take over a listing"}
    named, now_along = offered_along(offer), going_with(item_kind, item_id, str(offer.offered_by))
    if now_along != named:  # the owner's listings in its folder changed since the offer: they go along too
        offer.delete()
        return {"success": False, "error": f"The offer of {item_kind}:{item_id} named "
                                           f"{', '.join(named) or 'no other listing'} to go along, and "
                                           f"{', '.join(now_along) or 'none'} would now: its owner makes a new offer"}
    return (yield from handed_over(listing, item_kind, str(offer.offered_by), caller))


def cancel_listing_transfer(caller: str, item_kind: str, item_id: str) -> Dict:
    """Withdraw an offer (its owner, or an admin) or decline it (whoever it is offered to)."""
    _, item_id = _own(item_kind, item_id)
    offer = by_alias(TransferOfferEntity, _offer_key(item_kind, item_id)) if item_kind in TRANSFER_KINDS else None
    if offer is None:
        return {"success": False, "error": f"{item_kind}:{item_id} is not on offer"}
    if caller not in (str(offer.offered_by or ""), str(offer.offered_to or "")) and not caller_is_admin():
        return {"success": False, "error": "Only the owner or the recipient of an offer withdraws or declines it"}
    offer.delete()
    return {"success": True, "action": "withdrawn" if caller != str(offer.offered_to or "") else "declined"}


def transfer_offers(caller: str) -> Dict:
    """The offers that still hold to ``caller`` and those ``caller`` made: ``{"to_me": [...], "by_me": [...]}``."""
    now = _now()

    def offers(field):
        found, cursor = [], 1
        while cursor is not None:
            page, cursor = TransferOfferEntity.find_by(field, caller, from_id=cursor, count=100)
            found.extend(page)
        return found

    def row(offer):
        return {"item_kind": str(offer.item_kind), "item_id": str(offer.item_id), "offered_by": str(offer.offered_by),
                "offered_to": str(offer.offered_to), "expires_at": float(offer.expires_at or 0),
                "along": ", ".join(offered_along(offer))}

    return {"to_me": [row(o) for o in offers("offered_to") if float(o.expires_at or 0) >= now],
            "by_me": [row(o) for o in offers("offered_by") if float(o.expires_at or 0) >= now]}
