"""Marketplace singleton configuration.

Stores the file_registry canister id, the billing-service principal
allowed to call ``record_license_payment``, license pricing and the
switch that allows paid purchases.

Canister settings and the admin list are controller-only; the
marketplace canister's controller list is curated by Smart Social
Contracts. Admins may manage the reviewer list.
"""

import json
from typing import Dict, Optional

from _cdk import ic
from core.models import MarketplaceConfigEntity, by_alias
from ic_python_logging import get_logger

# The principal of a caller who is not signed in. Every call that writes refuses it, unless
# tests/backend/marketplace/access_table.md says why the call is open.
ANONYMOUS = "2vxsx-fae"


# The text form of a principal: lower-case base32 of the CRC-32 of its bytes followed by the bytes, in groups of five
# letters joined by dashes. Checked in plain Python, since ``base64``, ``binascii`` and ``zlib`` are stubs or C modules
# in a canister, and its ``Principal`` gives back whatever text it is handed.
_ALPHABET = "abcdefghijklmnopqrstuvwxyz234567"
_INDEX = {letter: i for i, letter in enumerate(_ALPHABET)}
_CRC_BYTES = 4
_MAX_BYTES = 29  # a principal is at most 29 bytes
MANAGEMENT = "aaaaa-aa"


def _crc32(data: bytes) -> int:
    crc = 0xFFFFFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0xEDB88320 if crc & 1 else 0)
    return crc ^ 0xFFFFFFFF


def _text_of(raw: bytes) -> str:
    data = _crc32(raw).to_bytes(_CRC_BYTES, "big") + raw
    count = (len(data) * 8 + 4) // 5
    bits = int.from_bytes(data, "big") << (count * 5 - len(data) * 8)
    letters = "".join(_ALPHABET[(bits >> 5 * (count - 1 - i)) & 31] for i in range(count))
    return "-".join(letters[i:i + 5] for i in range(0, count, 5))


def _principal_bytes(text: str) -> Optional[bytes]:
    """The bytes of the principal ``text`` names, or None when it is not the text form of one: the right checksum,
    groups and letters, and nothing that merely looks like them."""
    if not isinstance(text, str) or not 0 < len(text) <= 63:
        return None
    letters = text.replace("-", "")
    if not all(letter in _INDEX for letter in letters):
        return None
    bits = 0
    for letter in letters:
        bits = bits << 5 | _INDEX[letter]
    size, spare = divmod(len(letters) * 5, 8)
    if not _CRC_BYTES <= size <= _CRC_BYTES + _MAX_BYTES:
        return None
    raw = (bits >> spare).to_bytes(size, "big")[_CRC_BYTES:]
    return raw if _text_of(raw) == text else None


def is_principal_text(text: str) -> bool:
    """Whether ``text`` is a principal in its textual form."""
    return _principal_bytes(text) is not None


def is_canister_id(text: str) -> bool:
    """Whether ``text`` is a canister's principal: an opaque id, whose last byte is 1."""
    raw = _principal_bytes(text)
    return bool(raw) and raw[-1] == 1


def canister_refusal(field: str, value: str) -> Optional[str]:
    """Why ``value`` may not stand in ``field``, a canister id: it is neither empty nor a canister's principal."""
    if value and not is_canister_id(value):
        return f"{field} must be a canister id (a principal), not {str(value)[:80]!r}"
    return None


# basilisk's CPython has no `re` (its import hook hands back an empty stub).
_ALNUM = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789")


def is_id_segment(segment: str) -> bool:
    """Letters, digits, '_', '-' and '.', starting with a letter or digit: one segment of a listing's id, which
    neither adds a segment to a registry namespace nor takes one away ('', '.' and '..' are none)."""
    return bool(segment) and segment[0] in _ALNUM and all(c in _ALNUM or c in "_.-" for c in segment)


def is_semver(version: str) -> bool:
    """1.2.3, optionally followed by -pre or +build of [0-9A-Za-z.-]: a version, which makes one segment of a registry
    namespace."""
    if not isinstance(version, str):
        return False
    cut = min([i for i in (version.find("-"), version.find("+")) if i >= 0], default=len(version))
    core, suffix = version[:cut], version[cut + 1:]
    nums = core.split(".")
    if len(nums) != 3 or not all(n and all(c in "0123456789" for c in n) for n in nums):
        return False
    return cut == len(version) or (bool(suffix) and all(c in _ALNUM or c in ".-" for c in suffix))


def version_refusal(version: str) -> Optional[str]:
    """Why ``version`` may not be a listing's version, or None: it is not semver."""
    if is_semver(version):
        return None
    return f"version must be semver, such as 1.0.0 or 1.0.0-beta.1, not {str(version)[:40]!r}"


def file_path_refusal(field: str, path: str) -> Optional[str]:
    """Why ``path`` may not stand in ``field``, a file path in a package, or None: the realm's rule for the paths it
    takes, so no control character (U+0000 to U+001F, U+007F to U+009F), no lone surrogate, and no empty, '.' or '..'
    part, which also rules out an empty path and a leading or trailing slash."""
    parts = path.split("/") if isinstance(path, str) else [""]
    if any(ord(ch) < 0x20 or 0x7F <= ord(ch) <= 0x9F or 0xD800 <= ord(ch) <= 0xDFFF for ch in path or "\0") \
            or "" in parts or "." in parts or ".." in parts:
        return (f"{field} must be file paths within the package (no control characters, no empty, '.' or '..' part, "
                f"no leading or trailing slash), not {str(path)[:80]!r}")
    return None


def unwrap_call_result(result) -> str:
    """Normalize a basilisk inter-canister call result to its text payload."""
    if isinstance(result, str):
        return result
    if isinstance(result, dict):
        return result.get("Ok", result.get("ok", str(result)))
    if hasattr(result, "Ok"):
        return result.Ok
    return str(result)


def principal_refusal(field: str, value: str) -> Optional[str]:
    """Why ``value`` may not stand in ``field``, a caller's principal: it is neither empty nor a principal that signs,
    which the anonymous principal and the management canister are not."""
    if value and (not is_principal_text(value) or value in (ANONYMOUS, MANAGEMENT)):
        return f"{field} must be a principal that signs its calls, not {str(value)[:80]!r}"
    return None


def https_refusal(field: str, value: str) -> Optional[str]:
    """Why ``value`` may not stand in ``field``, an address: it is neither empty nor an https:// URL with a host."""
    if not value:
        return None
    rest = value[len("https://"):] if value.startswith("https://") else None
    host = (rest or "").split("/")[0].split("?")[0].split("#")[0]
    if rest is None or not host or any(ch.isspace() for ch in value):
        return f"{field} must be an https:// address, not {str(value)[:80]!r}"
    return None


def anonymous_refusal(caller: str) -> Optional[str]:
    """Why a call that writes refuses ``caller``, or None: it is not signed in."""
    if not caller or caller == ANONYMOUS:
        return "Sign in first: this call is not open to an anonymous caller"
    return None

logger = get_logger("api.config")

CONFIG_ID = "config"

DEFAULT_LICENSE_PRICE_USD_CENTS = 2000              # $20 / month
DEFAULT_LICENSE_DURATION_SECONDS = 30 * 24 * 3600   # 1 month
_LEGACY_YEARLY_PRICE_USD_CENTS = 9900
_LEGACY_YEARLY_DURATION_SECONDS = 365 * 24 * 3600


def _is_controller() -> bool:
    try:
        return bool(ic.is_controller(ic.caller()))
    except Exception:
        return False


def _require_controller() -> Dict:
    if not _is_controller():
        return {"success": False, "error": "Unauthorized: controller-only"}
    return {"success": True}


def _ensure_config() -> MarketplaceConfigEntity:
    cfg = by_alias(MarketplaceConfigEntity, CONFIG_ID)
    if cfg is None:
        cfg = MarketplaceConfigEntity(
            id=CONFIG_ID,
            file_registry_canister_id="",
            casals_frontend_canister_id="",
            billing_service_principal="",
            license_price_usd_cents=DEFAULT_LICENSE_PRICE_USD_CENTS,
            license_duration_seconds=DEFAULT_LICENSE_DURATION_SECONDS,
        )
        return cfg
    if (
        int(cfg.license_price_usd_cents or 0) == _LEGACY_YEARLY_PRICE_USD_CENTS
        and int(cfg.license_duration_seconds or 0) == _LEGACY_YEARLY_DURATION_SECONDS
    ):
        cfg.license_price_usd_cents = DEFAULT_LICENSE_PRICE_USD_CENTS
        cfg.license_duration_seconds = DEFAULT_LICENSE_DURATION_SECONDS
        logger.info("migrated license pricing $99/year -> $20/month")
    return cfg


def get_config() -> Dict:
    cfg = _ensure_config()
    return {
        "success": True,
        "config": {
            "file_registry_canister_id": cfg.file_registry_canister_id or "",
            "casals_frontend_canister_id": cfg.casals_frontend_canister_id or "",
            "billing_service_principal": cfg.billing_service_principal or "",
            "license_price_usd_cents": int(cfg.license_price_usd_cents or DEFAULT_LICENSE_PRICE_USD_CENTS),
            "license_duration_seconds": int(cfg.license_duration_seconds or DEFAULT_LICENSE_DURATION_SECONDS),
            "reviewers": get_reviewers(),
            "admins": get_admins(),
        },
    }


# ---------------------------------------------------------------------------
# Reviewers (issue #267)
#
# Reviewing submissions is a job; controlling the canister is a key. Keeping
# them separate means a reviewer can be added and removed without handing out
# (or taking back) the ability to upgrade the marketplace.
# ---------------------------------------------------------------------------


def get_reviewers() -> list:
    cfg = _ensure_config()
    raw = getattr(cfg, "reviewers", "") or ""
    return [p.strip() for p in raw.split(",") if p.strip()]


def is_reviewer(principal: str) -> bool:
    """Controllers are implicitly reviewers, so a fresh marketplace is usable
    before anyone has been appointed; anyone else only once a controller
    appoints them. An admin is not a reviewer for being an admin: an admin
    can hand a listing over at once (transfer_listing), so the key that
    publishes a package could otherwise also approve it. ``principal`` must be
    the caller: the controller check is made against ``ic.caller()``."""
    if _is_controller():
        return True
    return (principal or "").strip() in get_reviewers()


def add_reviewer(principal: str) -> Dict:
    """Appoint a reviewer: a controller's decision, as appointing an admin is."""
    err = _require_controller()
    if not err["success"]:
        return err
    principal = (principal or "").strip()
    if not principal:
        return {"success": False, "error": "principal is required"}
    reviewers = get_reviewers()
    if principal not in reviewers:
        reviewers.append(principal)
        _ensure_config().reviewers = ",".join(reviewers)
        logger.info(f"add_reviewer -> {principal}")
    return {"success": True, "reviewers": reviewers}


def add_reviewer_from_json(args: str) -> Dict:
    """add_reviewer from one JSON argument, {"principal": str}: the shape a Casals sheet config row sends through the
    conductor. A reviewer seat and nothing else: no developer licence."""
    try:
        params = json.loads(args or "{}")
    except (TypeError, ValueError) as exc:
        return {"success": False, "error": f"args must be JSON: {exc}"}
    if not isinstance(params, dict):
        return {"success": False, "error": "args must be a JSON object"}
    return add_reviewer(str(params.get("principal") or ""))


def remove_reviewer(principal: str) -> Dict:
    err = _require_admin()
    if not err["success"]:
        return err
    principal = (principal or "").strip()
    reviewers = [p for p in get_reviewers() if p != principal]
    _ensure_config().reviewers = ",".join(reviewers)
    logger.info(f"remove_reviewer -> {principal}")
    return {"success": True, "reviewers": reviewers}


# ---------------------------------------------------------------------------
# Admins
#
# An admin runs the marketplace from its UI: every listing, every user, every
# license, and the reviewer list. Who is an admin is still a key holder's
# decision, so only controllers add or remove them. Canister settings (file
# registry, billing principal, pricing) stay controller-only.
# ---------------------------------------------------------------------------


def get_admins() -> list:
    cfg = _ensure_config()
    raw = getattr(cfg, "admins", "") or ""
    return [p.strip() for p in raw.split(",") if p.strip()]


def is_admin(principal: str) -> bool:
    """Controllers are implicitly admins. ``principal`` must be the caller:
    the controller check is made against ``ic.caller()``."""
    if _is_controller():
        return True
    return (principal or "").strip() in get_admins()


def caller_is_admin() -> bool:
    try:
        return is_admin(str(ic.caller()))
    except Exception:
        return False


def _require_admin() -> Dict:
    if not caller_is_admin():
        return {"success": False, "error": "Unauthorized: admins only"}
    return {"success": True}


def add_admin(principal: str) -> Dict:
    err = _require_controller()
    if not err["success"]:
        return err
    principal = (principal or "").strip()
    if not principal:
        return {"success": False, "error": "principal is required"}
    if len(principal) > 128:
        return {"success": False, "error": "principal too long"}
    admins = get_admins()
    if principal not in admins:
        admins.append(principal)
        _ensure_config().admins = ",".join(admins)
        logger.info(f"add_admin -> {principal}")
    return {"success": True, "admins": admins}


def remove_admin(principal: str) -> Dict:
    err = _require_controller()
    if not err["success"]:
        return err
    principal = (principal or "").strip()
    admins = [p for p in get_admins() if p != principal]
    _ensure_config().admins = ",".join(admins)
    logger.info(f"remove_admin -> {principal}")
    return {"success": True, "admins": admins}


def get_file_registry_canister_id() -> str:
    cfg = _ensure_config()
    return cfg.file_registry_canister_id or ""


def get_casals_frontend_canister_id() -> str:
    cfg = _ensure_config()
    return cfg.casals_frontend_canister_id or ""


def set_casals_frontend_canister_id(canister_id: str) -> Dict:
    err = _require_controller()
    if not err["success"]:
        return err
    bad = canister_refusal("canister_id", (canister_id or "").strip())
    if bad:
        return {"success": False, "error": bad}
    cfg = _ensure_config()
    cfg.casals_frontend_canister_id = canister_id.strip()
    logger.info(
        f"set_casals_frontend_canister_id -> {cfg.casals_frontend_canister_id!r}"
    )
    return {
        "success": True,
        "casals_frontend_canister_id": cfg.casals_frontend_canister_id,
    }


def set_file_registry_canister_id(canister_id: str) -> Dict:
    err = _require_controller()
    if not err["success"]:
        return err
    bad = canister_refusal("canister_id", (canister_id or "").strip())
    if bad:
        return {"success": False, "error": bad}
    cfg = _ensure_config()
    cfg.file_registry_canister_id = canister_id.strip()
    logger.info(f"set_file_registry_canister_id -> {cfg.file_registry_canister_id!r}")
    return {"success": True, "file_registry_canister_id": cfg.file_registry_canister_id}


def get_billing_service_principal() -> str:
    cfg = _ensure_config()
    return cfg.billing_service_principal or ""


def set_billing_service_principal(principal: str) -> Dict:
    err = _require_controller()
    if not err["success"]:
        return err
    bad = principal_refusal("principal", (principal or "").strip())
    if bad:
        return {"success": False, "error": bad}
    cfg = _ensure_config()
    cfg.billing_service_principal = principal.strip()
    logger.info(f"set_billing_service_principal -> {cfg.billing_service_principal!r}")
    return {"success": True, "billing_service_principal": cfg.billing_service_principal}


def get_license_pricing() -> Dict:
    cfg = _ensure_config()
    return {
        "success": True,
        "pricing": {
            "license_price_usd_cents": int(cfg.license_price_usd_cents or DEFAULT_LICENSE_PRICE_USD_CENTS),
            "license_duration_seconds": int(cfg.license_duration_seconds or DEFAULT_LICENSE_DURATION_SECONDS),
        },
    }


def set_license_pricing(usd_cents: int, duration_seconds: int) -> Dict:
    err = _require_controller()
    if not err["success"]:
        return err
    if usd_cents <= 0 or duration_seconds <= 0:
        return {"success": False, "error": "pricing values must be positive"}
    cfg = _ensure_config()
    cfg.license_price_usd_cents = int(usd_cents)
    cfg.license_duration_seconds = int(duration_seconds)
    logger.info(
        f"set_license_pricing -> {cfg.license_price_usd_cents} cents / {cfg.license_duration_seconds}s"
    )
    return {
        "success": True,
        "license_price_usd_cents": cfg.license_price_usd_cents,
        "license_duration_seconds": cfg.license_duration_seconds,
    }


# ---------------------------------------------------------------------------
# Paid purchases
#
# Off until billing is live (Alpha): the UI offers no buy button, and this
# switch makes the canister refuse paid purchases from direct callers too.
# ---------------------------------------------------------------------------

PURCHASES_COMING_SOON = "Purchases are coming soon"


def purchases_enabled() -> bool:
    return bool(_ensure_config().purchases_enabled)


def set_purchases_enabled(enabled: bool) -> Dict:
    err = _require_admin()
    if not err["success"]:
        return err
    _ensure_config().purchases_enabled = bool(enabled)
    logger.info(f"set_purchases_enabled -> {bool(enabled)}")
    return {"success": True, "purchases_enabled": bool(enabled)}


def purchase_refusal(price_e8s: int) -> Optional[Dict]:
    """The error result for buying a listing at ``price_e8s``, or None when the
    purchase may go ahead. Free listings always may. A paid one may not, whatever
    ``purchases_enabled`` says: nothing checks a payment yet, so a buy would
    record a sale no money backs."""
    if int(price_e8s or 0) > 0:
        return {"success": False, "error": PURCHASES_COMING_SOON}
    return None


def init_config_from_args(file_registry_canister_id: str, billing_service_principal: str) -> None:
    """Best-effort initialisation called from main.py on canister init.

    Empty strings leave the existing value untouched (so a re-deploy
    with no init args doesn't clobber the configured registry id).
    """
    cfg = _ensure_config()
    if file_registry_canister_id:
        cfg.file_registry_canister_id = file_registry_canister_id.strip()
        logger.info(f"init: file_registry_canister_id = {cfg.file_registry_canister_id!r}")
    if billing_service_principal:
        cfg.billing_service_principal = billing_service_principal.strip()
        logger.info(f"init: billing_service_principal = {cfg.billing_service_principal!r}")
    if not cfg.license_price_usd_cents:
        cfg.license_price_usd_cents = DEFAULT_LICENSE_PRICE_USD_CENTS
    if not cfg.license_duration_seconds:
        cfg.license_duration_seconds = DEFAULT_LICENSE_DURATION_SECONDS
