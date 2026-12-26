"""Pinned basilisk templates: the only ones realm_backend and marketplace_backend pack on.

Both pack on basilisk's plain CPython template (``cpython_canister_template.wasm``), each of the ic-basilisk its own
environment pins. It has the ``_basilisk_sandbox`` module core/sandbox.py runs on. basilisk honours
``BASILISK_TEMPLATE_WASM`` over its default cache file; left to itself it takes whatever it cached in
``~/.config/basilisk/<version>/``, unchecked. So every pack sets that variable to the pinned template, cached outside
``~/.config/basilisk``.

A template is pinned by version and by sha256: it is checked every time it is used, downloaded or cached, and a
mismatch stops the pack. basilisk checks nothing named by ``BASILISK_TEMPLATE_WASM``, so this pin is the only check
the template gets. basilisk uses that variable only when the path exists, and otherwise falls back to its own
template without saying so, so the path is checked to be a file right before every pack.
"""

from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path
from typing import Mapping, MutableMapping, Optional, Union

PathLike = Union[str, os.PathLike]

TEMPLATE_NAME = "cpython_canister_template.wasm"

# ic-basilisk release whose plain template realm backends pack with. Keep in
# sync with the ``ic-basilisk==`` pin in requirements.txt (a test enforces it).
# The rolling ``cpython-wasm-3.13.0-ic1`` asset changes under us on every
# basilisk main build, which is why it is not used here.
REALM_TEMPLATE_BASILISK_VERSION = "0.15.2"
REALM_TEMPLATE_URL = (
    "https://github.com/smart-social-contracts/basilisk/releases/download/"
    f"v{REALM_TEMPLATE_BASILISK_VERSION}/{TEMPLATE_NAME}"
)

# sha256 of that release's plain template, the same in the release's
# checksums.txt (whose signature, checksums.txt.asc, this does not check) and
# in the asset downloaded on 26 Dec 2026. Change it only with
# REALM_TEMPLATE_BASILISK_VERSION, from that release's checksums.txt.
REALM_TEMPLATE_SHA256 = "9746f8c8e86919d42fe1e24246ab465cc8a0fea6823e9d8068632385b967480e"

# The Python hash seed every pack runs basilisk with. A basilisk that orders
# what it embeds by Python's hash (ic-basilisk 0.14.2 orders its lifecycle
# metadata so) would otherwise pack one tree to different wasms. 0.15.2 packs
# the same wasm at any seed (seeds 0, 1 and 4242, 25 Dec 2026), as 0.15.1 did;
# the seed keeps a later pin from changing that unnoticed.
BUILD_HASH_SEED = "0"

# What basilisk's subinterpreter sandbox leaves in a packed wasm. Without it core/sandbox.py runs chapter code in the
# realm's own interpreter, as the unit tests do, so a realm packed without it must not ship.
SANDBOX_MARKER = b"spawn_subinterpreter"


def require_sandbox(wasm: PathLike) -> None:
    """Fail unless the packed *wasm* has the subinterpreter sandbox the codices run in."""
    if SANDBOX_MARKER not in Path(wasm).read_bytes():
        raise SystemExit(f"{wasm} has no subinterpreter sandbox: refusing the build")


def _cache_path(version: str) -> Path:
    # Scoped by basilisk version so bumping the pin can never reuse a stale
    # cached template from an older release.
    return Path.home() / ".cache" / "realms" / "templates" / f"v{version}" / TEMPLATE_NAME


def realm_template_cache_path() -> Path:
    return _cache_path(REALM_TEMPLATE_BASILISK_VERSION)


def _require_realm_template(path: Path) -> None:
    _require_sha256(path, REALM_TEMPLATE_SHA256, "realm template", REALM_TEMPLATE_BASILISK_VERSION)


def _require_sha256(path: Path, pinned: str, what: str, version: str) -> None:
    got = _sha256(path)
    if got != pinned:
        raise SystemExit(
            f"{what} {path} has sha256 {got}, not the pinned "
            f"{pinned} of ic-basilisk "
            f"{version}: refusing to pack with it. "
            f"Delete it to fetch it again. If a fresh download does not match "
            f"either, the published asset has changed: stop and report it."
        )


def _fetch_pinned(dest: Path, url: str, check) -> None:
    """Download *url* to *dest* unless it is there. The download goes to a
    temporary name and reaches *dest* only once ``check`` accepts it: an
    interrupted or wrong one never lands there."""
    if dest.exists():
        return
    import urllib.request

    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    # On stderr: a shell build takes the path from stdout, and that line alone
    print(f"   ⬇️  fetching template: {url}", file=sys.stderr)
    urllib.request.urlretrieve(url, part)
    try:
        check(part)
    except SystemExit:
        part.unlink()
        raise
    part.replace(dest)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _ensure(dest: Path, url: str, check, what: str) -> str:
    _fetch_pinned(dest, url, check)
    if not dest.is_file():
        raise SystemExit(f"{what} not found: {dest}")
    check(dest)
    return str(dest)


def ensure_realm_template() -> str:
    """Fetch the realm's pinned template into the local cache and return its path.

    The file is checked against ``REALM_TEMPLATE_SHA256`` on every call, so a
    cached copy that changed is refused like a download that does not match.
    """
    return _ensure(realm_template_cache_path(), REALM_TEMPLATE_URL, _require_realm_template, "realm template")


def apply_realm_template_env(
    env: Optional[Mapping[str, str]] = None,
) -> MutableMapping[str, str]:
    """Copy *env* and force ``BASILISK_TEMPLATE_WASM`` to the realm's pinned template.

    An existing value is ignored. ``PYTHONHASHSEED`` is fixed too
    (``BUILD_HASH_SEED``), so that one tree packs to one wasm.
    """
    out: MutableMapping[str, str] = dict(os.environ if env is None else env)
    out["BASILISK_TEMPLATE_WASM"] = ensure_realm_template()
    out["PYTHONHASHSEED"] = BUILD_HASH_SEED
    return out


# ── the marketplace's template ───────────────────────────────────────────────
#
# marketplace_backend packs on the plain template of the ic-basilisk its own
# environment pins (src/marketplace_backend/requirements.txt; a test keeps the
# two in step). Every marketplace build (scripts/up.sh, release.yml,
# scripts/marketplace_candid.py) names this pinned one.

MARKETPLACE_TEMPLATE_BASILISK_VERSION = "0.17.0"
MARKETPLACE_TEMPLATE_URL = (
    "https://github.com/smart-social-contracts/basilisk/releases/download/"
    f"v{MARKETPLACE_TEMPLATE_BASILISK_VERSION}/{TEMPLATE_NAME}"
)
# sha256 of that release's plain template, taken from the asset itself on
# 24 Dec 2026 and the same in three places: what GitHub reports for the asset
# (uploaded by github-actions on 19 Nov 2026, unchanged since), the release's
# checksums.txt (whose signature, checksums.txt.asc, this does not check), and
# the copy basilisk cached on 20 Nov 2026. Change it only with
# MARKETPLACE_TEMPLATE_BASILISK_VERSION, from that release's checksums.txt.
MARKETPLACE_TEMPLATE_SHA256 = "3a73d2eae0e24c1dc289e8de786a4a5486b32bd85f4e3866f2ece37040860595"


def marketplace_template_cache_path() -> Path:
    return _cache_path(MARKETPLACE_TEMPLATE_BASILISK_VERSION)


def _require_marketplace_template(path: Path) -> None:
    _require_sha256(path, MARKETPLACE_TEMPLATE_SHA256, "marketplace template", MARKETPLACE_TEMPLATE_BASILISK_VERSION)


def ensure_marketplace_template() -> str:
    """Fetch the marketplace's pinned template into the local cache and return
    its path, checked against ``MARKETPLACE_TEMPLATE_SHA256`` on every call."""
    return _ensure(marketplace_template_cache_path(), MARKETPLACE_TEMPLATE_URL, _require_marketplace_template,
                   "marketplace template")


def apply_marketplace_template_env(
    env: Optional[Mapping[str, str]] = None,
) -> MutableMapping[str, str]:
    """Copy *env* with ``BASILISK_TEMPLATE_WASM`` set to the marketplace's pinned template, and ``PYTHONHASHSEED`` to
    ``BUILD_HASH_SEED``, as a realm pack has it."""
    out: MutableMapping[str, str] = dict(os.environ if env is None else env)
    out["BASILISK_TEMPLATE_WASM"] = ensure_marketplace_template()
    out["PYTHONHASHSEED"] = BUILD_HASH_SEED
    return out


def main(argv) -> int:
    """``basilisk_template.py marketplace`` prints the marketplace's template path, and nothing else on stdout, for a
    shell build to put in BASILISK_TEMPLATE_WASM; it fails, and prints nothing there, when the template does not check
    out."""
    if argv != ["marketplace"]:
        raise SystemExit("usage: basilisk_template.py marketplace")
    print(ensure_marketplace_template())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
