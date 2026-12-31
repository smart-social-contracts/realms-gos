"""Stamping a review decision onto the file registry (issue #267).

A listing's ``verification_status`` is a label the marketplace keeps for
itself; no realm reads it. What a realm checks before installing is an
approval recorded against the namespace in the file registry, bound to the
hashes of the exact files that were reviewed. This module is the bridge that
turns a reviewer's decision into that record.

Order matters: the registry is written first and the listing is only updated
if that succeeded. The failure a user can understand is "the approval did not
go through"; the one they cannot is a marketplace that says approved while
realms keep refusing the package.
"""

import json

from _cdk import Async, CallResult, Principal, Service, ic, service_update, text
from api.config import get_file_registry_canister_id, is_id_segment, is_reviewer, is_semver
from api.config import unwrap_call_result as _unwrap_call_result
from api.developers import listing_id
from api.verification import VALID_KINDS, _get_listing, twin_listing
from core.models import refuse_unfit, set_all
from ic_python_logging import get_logger

logger = get_logger("api.approval")


class FileRegistryService(Service):
    @service_update
    def set_namespace_approval(self, args: text) -> text: ...


def _is_controller() -> bool:
    try:
        return bool(ic.is_controller(ic.caller()))
    except Exception:
        return False


def admin_approve_namespace(*, namespace: str, digest: str, notes: str = "") -> Async[dict]:
    """Approve a registry namespace directly, without going through a listing.

    For first-party packages that predate the marketplace pipeline: they have
    no listing to review, but realms still refuse them unapproved. Routing the
    write through this canister (rather than having an operator call the
    registry themselves) means the approval is attributed to the marketplace,
    which is who realms trust by default.

    Controller-only — this is a migration tool, not part of the review flow. It names the package digest the
    controller checked (``digest``): the registry requires one from the marketplace, as from any approver that is not
    one of its controllers, and refuses one that is not the digest of the files it holds.
    """
    if not _is_controller():
        return {"success": False, "error": "Unauthorized: controller-only"}

    namespace = (namespace or "").strip()
    if not namespace:
        return {"success": False, "error": "namespace is required"}
    digest = (digest or "").strip()
    if not valid_digest(digest):
        return {"success": False, "error": "digest must be the package digest checked: sha256: and 64 lowercase hex digits"}

    registry_id = get_file_registry_canister_id()
    if not registry_id:
        return {"success": False, "error": "No file registry configured"}

    registry = FileRegistryService(Principal.from_str(registry_id))
    try:
        raw: CallResult = yield registry.set_namespace_approval(
            json.dumps(
                {"namespace": namespace, "status": "approved", "notes": notes or "", "digest": digest}
            )
        )
        response = json.loads(_unwrap_call_result(raw))
    except Exception as e:
        logger.error(f"admin approval of {namespace} failed: {e}")
        return {"success": False, "error": f"File registry call failed: {e}"}

    if not isinstance(response, dict) or response.get("error"):
        detail = (
            response.get("error")
            if isinstance(response, dict)
            else "unexpected response"
        )
        return {"success": False, "error": f"File registry refused: {detail}"}

    logger.info(f"admin-approved {namespace} ({digest}) on {registry_id}")
    return {"success": True, "namespace": namespace, "digest": response.get("digest") or digest,
            "file_count": response.get("file_count", 0)}


def namespace_refusal(item_kind: str, item_id: str, version: str):
    """Why a listing of ``item_kind`` with ``item_id`` at ``version`` makes no registry namespace of its own, or None.
    An id is one segment, an extension's, or at most two, a codex's or an assistant's ("realm_type/name"), each of
    letters, digits, '_', '-' and '.' starting with a letter or digit; a version is semver. Then each adds exactly the
    segments it names, so the namespace is the listing's alone: a '/' in a version, or an empty, '.' or '..' segment,
    would add a segment or take one away, and land on another listing's package."""
    return id_refusal(item_kind, item_id) or version_refusal_of(item_kind, item_id, version)


def id_refusal(item_kind: str, item_id: str):
    """Why ``item_id`` is no id a registry namespace takes for a listing of ``item_kind`` (``namespace_refusal``). A
    codex's or an assistant's id does not end in a semver version either: "x/2.0.0" would have its package at
    ext/x/2.0.0/<version>, inside the namespace of version 2.0.0 of the extension "x", and the registry keeps files in
    only one of two namespaces where one holds the other."""
    segments = str(item_id or "").split("/")
    most = 1 if item_kind == "ext" else 2
    if len(segments) > most or not all(is_id_segment(segment) for segment in segments):
        return (f"{item_kind}:{item_id} is no id a registry namespace takes: letters, digits, '_', '-' and '.', "
                f"starting with a letter or digit" + ("" if item_kind == "ext" else ", with at most one '/'"))
    if item_kind != "ext" and is_semver(segments[-1]):
        return (f"{item_kind}:{item_id} ends in {segments[-1]!r}, which reads as a version: a {item_kind}'s id names "
                f"its package, and one that ends in a version would put the package inside another listing's version")
    return None


def version_refusal_of(item_kind: str, item_id: str, version: str):
    """Why ``version`` is no version a registry namespace takes (``namespace_refusal``): it is not semver."""
    if is_semver(version):
        return None
    return f"{item_kind}:{item_id} is at version {str(version)[:40]!r}, which is no semver (such as 1.0.0)"


def package_namespace(item_kind: str, item_id: str, version: str) -> str:
    """Where the file registry holds the package of a listing, worked out from its kind, id and version: a realm installs
    an extension and a codex from ``ext/<id>/<version>``, so that is where a review and an upload of either goes; an
    assistant's files are under ``assistant/<id>/<version>``. A listing's own ``file_registry_namespace`` is not used.
    An id or version that would add or take away a segment (``namespace_refusal``) is refused with ValueError: a caller
    checks first and says why."""
    refused = namespace_refusal(item_kind, item_id, version)
    if refused:
        raise ValueError(refused)
    prefix = "assistant" if item_kind == "assistant" else "ext"
    return f"{prefix}/{item_id}/{version}"


def valid_digest(digest: str) -> bool:
    """``sha256:`` and 64 lowercase hex digits: a package digest (docs/architecture/trust-and-registry.md)."""
    return (isinstance(digest, str) and digest.startswith("sha256:") and len(digest) == 71
            and all(ch in "0123456789abcdef" for ch in digest[7:]))


# What a review is of: what a listing says. Not its counters, its review, whether it is listed (an admin's takedown or
# the owner's delisting), when it changed, nor the bookkeeping of the database.
NOT_REVIEWED = frozenset({"installs", "likes", "verification_status", "verification_notes", "shown", "queued",
                          "is_active", "admin_delisted", "created_at", "updated_at", "timestamp_created",
                          "timestamp_updated", "creator", "updater", "owner"})


def reviewed(listing) -> dict:
    """What the reviewer of ``listing`` decides on: everything its owner sets (``NOT_REVIEWED`` aside)."""
    return {k: v for k, v in listing.serialize().items() if k not in NOT_REVIEWED}


def review_package(
    *, caller: str, item_kind: str, item_id: str, version: str, digest: str, approve: bool, notes: str = ""
) -> Async[dict]:
    """Record a reviewer's decision on a listing's package, ``version`` of it, and stamp it on the file registry.

    An approval names the package digest the reviewer saw (``digest``); the registry computes the digest of the files it
    holds and refuses a different one, so the approval vouches for those bytes. The decision goes to the marketplace's
    configured registry and the namespace worked out from kind, id and version (``package_namespace``), never to a
    canister or namespace the listing names. Nobody reviews a listing of their own.

    After the registry's reply the listing is read again: its review status is written, and nothing else, and only while
    the listing is still at ``version``. Requires the marketplace to hold approver rights on the registry: without them
    the registry refuses, and nothing changes here either.
    """
    if not is_reviewer(caller):
        return {"success": False, "error": "Unauthorized: reviewers only"}
    return (yield from _review(caller, item_kind, item_id, version, digest, approve, notes))


def _review(caller, item_kind, item_id, version, digest, approve, notes) -> Async[dict]:
    """review_package for a ``caller`` known to be a reviewer."""
    if item_kind not in VALID_KINDS:
        return {"success": False, "error": f"item_kind must be one of {VALID_KINDS}"}
    listing = _get_listing(item_kind, item_id)
    if listing is None:
        return {"success": False, "error": "Listing not found"}
    if str(listing.developer or "") == caller:
        return {"success": False, "error": "Nobody reviews a listing of their own: another reviewer decides on it"}
    # The listing's own id, not the one asked for: a codex is found by its alias, which "a/b" and "a__b" both name
    item_id = listing_id(item_kind, listing)
    twin = twin_listing(item_kind, item_id)
    if twin is not None and str(twin.developer or "") != str(listing.developer or ""):
        return {"success": False, "error": (
            f"ext:{item_id} and codex:{item_id} belong to different developers and share the registry's "
            f"ext/{item_id}: an admin deletes one of them before either is reviewed")}
    version = (version or "").strip()
    if str(listing.version or "") != version:
        return {
            "success": False,
            "error": f"{item_kind}:{item_id} is at version {listing.version}, not {version}: review the version on offer",
        }
    # Listings stored before ids and versions were checked: the namespace would not be theirs alone
    bad_id = id_refusal(item_kind, item_id)
    if bad_id:
        return {"success": False, "error": f"{bad_id}, so it is not reviewed: an admin deletes it, and its owner lists "
                                           f"the package under such an id"}
    bad_version = version_refusal_of(item_kind, item_id, version)
    if bad_version:
        return {"success": False, "error": f"{bad_version}, so it is not reviewed: its owner lists a semver version of "
                                           f"it first"}
    digest = (digest or "").strip()
    if digest and not valid_digest(digest):
        return {"success": False, "error": "digest must be sha256: and 64 lowercase hex digits"}
    if approve and not digest:
        return {"success": False, "error": "An approval names the package digest the reviewer saw (sha256:...)"}
    registry_id = get_file_registry_canister_id()
    if not registry_id:
        return {"success": False, "error": "No file registry configured"}
    namespace = package_namespace(item_kind, item_id, version)
    status = "approved" if approve else "rejected"
    decision = {"namespace": namespace, "status": status, "notes": notes or ""}
    seen = reviewed(listing)
    try:
        refuse_unfit(listing, verification_notes=notes or "")
    except ValueError as e:
        return {"success": False, "error": str(e)}
    if digest:
        decision["digest"] = digest

    registry = FileRegistryService(Principal.from_str(registry_id))
    try:
        raw: CallResult = yield registry.set_namespace_approval(json.dumps(decision))
        response = json.loads(_unwrap_call_result(raw))
    except Exception as e:
        logger.error(f"approval call to {registry_id} failed for {namespace}: {e}")
        return {"success": False, "error": f"File registry did not accept the decision: {e}"}
    if not isinstance(response, dict) or response.get("error"):
        detail = response.get("error") if isinstance(response, dict) else "unexpected response"
        return {"success": False, "error": f"File registry refused the decision: {detail}"}

    # Other calls ran while the registry answered: read the listing as it is now
    listing = _get_listing(item_kind, item_id)
    if listing is None:
        return {"success": False, "error": f"{item_kind}:{item_id} was deleted while the decision was recorded; "
                                           f"the registry holds it for {namespace}"}
    if str(listing.version or "") != version:
        return {"success": False, "error": f"{item_kind}:{item_id} moved to version {listing.version} while the "
                                           f"decision was recorded; the registry holds it for {namespace}, and the "
                                           f"listing waits for a review of its new version"}
    if reviewed(listing) != seen:
        return {"success": False, "error": f"{item_kind}:{item_id} was changed by its owner while the decision was "
                                           f"recorded; the registry holds it for {namespace}, and the listing waits "
                                           f"for a review of what it holds now"}
    set_all(listing, verification_status="verified" if approve else "rejected", verification_notes=notes or "")
    logger.info(f"{item_kind}:{item_id} {version} {status} by {caller}; stamped on {registry_id}/{namespace}")
    return {
        "success": True,
        "verification_status": listing.verification_status,
        "namespace": namespace,
        "version": version,
        "digest": response.get("digest") or digest,
        "file_registry_canister_id": registry_id,
        "file_count": response.get("file_count", 0),
    }


def review_listing(
    *, caller: str, item_kind: str, item_id: str, approve: bool, notes: str = ""
) -> Async[dict]:
    """review_package of the version on offer, for a client that names no digest: a rejection goes through, an approval
    is refused, since it must name the package digest the reviewer saw."""
    if approve:
        return {"success": False, "error": "An approval names the version and the package digest the reviewer saw: "
                                           "use review_package"}
    listing = _get_listing(item_kind, item_id) if item_kind in VALID_KINDS else None
    version = str(listing.version or "") if listing is not None else ""
    return (yield from review_package(caller=caller, item_kind=item_kind, item_id=item_id, version=version, digest="",
                                      approve=False, notes=notes))


def review_packages(*, caller: str, args: str) -> Async[dict]:
    """review_package of each of a list, from one JSON text, which is all Casals' conductor sends: so a commander reviews
    a whole release by one call. ``args`` is {"reviews": [{"kind", "id", "version", "digest", "approve", "notes"}]}:
    ``approve`` true or false, ``notes`` optional, and ``digest`` too for a rejection.

    A list with a malformed row is refused whole, before anything is sent. Then each row is decided on its own: one that
    is refused is named in ``failed`` and the others go through, and the same list may be sent again."""
    if not is_reviewer(caller):
        return {"success": False, "error": "Unauthorized: reviewers only"}
    try:
        rows = json.loads(args)["reviews"]
        reviews = [(r["kind"], r["id"], r["version"], r.get("digest", ""), r["approve"], r.get("notes", ""))
                   for r in rows]
    except (TypeError, ValueError, KeyError, AttributeError) as e:
        return {"success": False, "error": f"args must be JSON with a list of reviews: {type(e).__name__}: {e}"}
    if not reviews or not all(isinstance(value, bool if i == 4 else str) for r in reviews for i, value in enumerate(r)):
        return {"success": False, "error": "each review has a kind, an id and a version, as text, and approve, true or "
                                           "false"}
    failed = []
    for review in reviews:
        result = yield from _review(caller, *review)
        if not result["success"]:
            failed.append({"kind": review[0], "id": review[1], "error": result["error"]})
    return {"success": not failed, "reviewed": len(reviews) - len(failed), "failed": failed}
