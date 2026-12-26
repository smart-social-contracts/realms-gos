"""Pinned Cedar basilisk template — the only realm_backend pack path.

The plain CPython template (``cpython_canister_template.wasm``) has no
``_basilisk_sandbox`` and is not selectable. basilisk honours
``BASILISK_TEMPLATE_WASM`` over its default cache file; every leftover-free
or layered pack must set that variable to the Cedar image
(``cpython_canister_template_cedar.wasm`` from the pinned ic-basilisk release,
see ``CEDAR_TEMPLATE_BASILISK_VERSION``).

The template is pinned by version and by sha256: it is checked against
``CEDAR_TEMPLATE_SHA256`` every time it is used, downloaded or cached, and a
mismatch stops the pack. That check is on basilisk's input only. basilisk
uses ``BASILISK_TEMPLATE_WASM`` only when that path exists, and otherwise
falls back to its plain template without saying so. So every pack also
checks its finished wasm with ``require_cedar_build``.
"""

from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path
from typing import Mapping, MutableMapping, Optional, Union

PathLike = Union[str, os.PathLike]

CEDAR_TEMPLATE_NAME = "cpython_canister_template_cedar.wasm"
PLAIN_TEMPLATE_NAME = "cpython_canister_template.wasm"

# ic-basilisk release whose Cedar template realm backends pack with. Keep in
# sync with the ``ic-basilisk==`` pin in requirements.txt (a test enforces it).
# Versioned releases carry the Cedar asset from v0.15.1 on; the rolling
# ``cpython-wasm-3.13.0-ic1`` asset changes under us on every basilisk main
# build, which is why it is no longer used here.
CEDAR_TEMPLATE_BASILISK_VERSION = "0.15.2"
CEDAR_TEMPLATE_URL = (
    "https://github.com/smart-social-contracts/basilisk/releases/download/"
    f"v{CEDAR_TEMPLATE_BASILISK_VERSION}/{CEDAR_TEMPLATE_NAME}"
)

# sha256 of that release's Cedar template. basilisk checks nothing named by
# BASILISK_TEMPLATE_WASM, so this pin is the only check the template gets. Its
# provenance: the Cedar template built from basilisk's release commit for
# 0.15.2 (cargo build --locked --offline --release --target wasm32-wasip1
# --features cedar, then wasi2ic 0.2.16; rustc 1.99.1, WASI SDK 25, CPython
# artifact cpython-wasm-3.13.0-ic1), 25 Dec 2026, the asset the release carries.
# Change it only with CEDAR_TEMPLATE_BASILISK_VERSION, taking the new value
# from that release's signed checksums.txt.
CEDAR_TEMPLATE_SHA256 = "d220786456c635aca1e852b70e749712ae85abc1a945959d78205d6945a9391a"

# What the Cedar engine leaves in a wasm: the source paths its panic messages
# carry. Do not check for ``sandbox_sha256`` instead: the plain template
# has that symbol too, so a check on it passes on either template. Measured on
# ic-basilisk 0.15.2 (25 Dec 2026), as on 0.15.1 (26 Nov 2026):
# - 36 of these in the Cedar template and in a realm packed on it, of either
#   variant;
# - none in the plain template;
# - none in a realm packed on the plain template, the way basilisk's fallback
#   packs it (measured on 0.15.1).
# A test checks that the Python a realm bundles never contains it.
CEDAR_ENGINE_MARKER = b"cedar-policy-core-"

# The Python hash seed every pack runs basilisk with. A basilisk that orders
# what it embeds by Python's hash (ic-basilisk 0.14.2 orders its lifecycle
# metadata so) would otherwise pack one tree to different wasms. 0.15.2 packs
# the same wasm at any seed (seeds 0, 1 and 4242, 25 Dec 2026), as 0.15.1 did;
# the seed keeps a later pin from changing that unnoticed.
BUILD_HASH_SEED = "0"


def is_plain_cpython_template(path: PathLike) -> bool:
    """True if *path* is the default/plain CPython template (no sandbox)."""
    return Path(path).name == PLAIN_TEMPLATE_NAME


def cedar_template_cache_path() -> Path:
    # Scoped by basilisk version so bumping the pin can never reuse a stale
    # cached template from an older release.
    return (
        Path.home()
        / ".cache"
        / "realms"
        / "templates"
        / f"v{CEDAR_TEMPLATE_BASILISK_VERSION}"
        / CEDAR_TEMPLATE_NAME
    )


def _require_cedar_template(template_path: Path) -> None:
    if is_plain_cpython_template(template_path):
        raise SystemExit(
            f"plain CPython template {template_path} is not a realm_backend "
            f"pack path. Use {CEDAR_TEMPLATE_NAME} "
            f"(ic-basilisk {CEDAR_TEMPLATE_BASILISK_VERSION})."
        )
    if template_path.name != CEDAR_TEMPLATE_NAME:
        raise SystemExit(
            f"realm_backend must pack with {CEDAR_TEMPLATE_NAME}, not "
            f"{template_path.name}"
        )
    if not template_path.is_file():
        raise SystemExit(f"Cedar template not found: {template_path}")
    _require_pinned_sha256(template_path)


def _require_pinned_sha256(path: Path) -> None:
    _require_sha256(path, CEDAR_TEMPLATE_SHA256, "Cedar template", CEDAR_TEMPLATE_BASILISK_VERSION)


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


def ensure_cedar_template() -> str:
    """Fetch the pinned Cedar template into the local cache and return its path.

    The file is checked against ``CEDAR_TEMPLATE_SHA256`` on every call, so a
    cached copy that changed is refused like a download that does not match.
    A download goes to a temporary name and reaches the cache path only once
    it matches: an interrupted or wrong one never lands there.
    """
    dest = cedar_template_cache_path()
    _fetch_pinned(dest, CEDAR_TEMPLATE_URL, _require_pinned_sha256)
    _require_cedar_template(dest)
    return str(dest)


def apply_cedar_template_env(
    env: Optional[Mapping[str, str]] = None,
) -> MutableMapping[str, str]:
    """Copy *env* and force ``BASILISK_TEMPLATE_WASM`` to the Cedar template.

    An existing value — including the plain CPython template — is ignored.
    The old template is not selectable. ``PYTHONHASHSEED`` is fixed too
    (``BUILD_HASH_SEED``), so that one tree packs to one wasm.
    """
    out: MutableMapping[str, str] = dict(os.environ if env is None else env)
    out["BASILISK_TEMPLATE_WASM"] = ensure_cedar_template()
    out["PYTHONHASHSEED"] = BUILD_HASH_SEED
    return out


def require_cedar_build(wasm: PathLike) -> None:
    """Fail unless the finished *wasm* was packed on the Cedar template.

    The template is checked before the pack. Only the output shows whether
    basilisk used it or fell back to the plain template.
    """
    if CEDAR_ENGINE_MARKER not in Path(wasm).read_bytes():
        raise SystemExit(
            f"{wasm} has no Cedar engine, so it was not packed on "
            f"{CEDAR_TEMPLATE_NAME}. basilisk falls back to its plain "
            f"template, silently, when BASILISK_TEMPLATE_WASM names no file. "
            f"Refusing the build."
        )


# ── the marketplace's template ───────────────────────────────────────────────
#
# marketplace_backend packs on basilisk's plain CPython template, of the
# ic-basilisk its own environment pins (src/marketplace_backend/requirements.txt;
# a test keeps the two in step). Left to itself basilisk takes whatever it
# cached in ~/.config/basilisk/<version>/, unchecked; every marketplace build
# (scripts/up.sh, release.yml, scripts/marketplace_candid.py) names this pinned
# one instead, checked on every use and cached outside ~/.config/basilisk.

MARKETPLACE_TEMPLATE_BASILISK_VERSION = "0.17.0"
MARKETPLACE_TEMPLATE_URL = (
    "https://github.com/smart-social-contracts/basilisk/releases/download/"
    f"v{MARKETPLACE_TEMPLATE_BASILISK_VERSION}/{PLAIN_TEMPLATE_NAME}"
)
# sha256 of that release's plain template, taken from the asset itself on
# 24 Dec 2026 and the same in three places: what GitHub reports for the asset
# (uploaded by github-actions on 19 Nov 2026, unchanged since), the release's
# checksums.txt (whose signature, checksums.txt.asc, this does not check), and
# the copy basilisk cached on 20 Nov 2026. Change it only with
# MARKETPLACE_TEMPLATE_BASILISK_VERSION, from that release's checksums.txt.
MARKETPLACE_TEMPLATE_SHA256 = "3a73d2eae0e24c1dc289e8de786a4a5486b32bd85f4e3866f2ece37040860595"


def marketplace_template_cache_path() -> Path:
    return (
        Path.home()
        / ".cache"
        / "realms"
        / "templates"
        / f"v{MARKETPLACE_TEMPLATE_BASILISK_VERSION}"
        / PLAIN_TEMPLATE_NAME
    )


def _require_marketplace_template(path: Path) -> None:
    _require_sha256(path, MARKETPLACE_TEMPLATE_SHA256, "marketplace template", MARKETPLACE_TEMPLATE_BASILISK_VERSION)


def ensure_marketplace_template() -> str:
    """Fetch the marketplace's pinned template into the local cache and return
    its path, checked against ``MARKETPLACE_TEMPLATE_SHA256`` on every call."""
    dest = marketplace_template_cache_path()
    _fetch_pinned(dest, MARKETPLACE_TEMPLATE_URL, _require_marketplace_template)
    if not dest.is_file():
        raise SystemExit(f"marketplace template not found: {dest}")
    _require_marketplace_template(dest)
    return str(dest)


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
    """``basilisk_cedar_template.py marketplace`` prints the marketplace's template path, and nothing else on stdout,
    for a shell build to put in BASILISK_TEMPLATE_WASM; it fails, and prints nothing there, when the template does not
    check out."""
    if argv != ["marketplace"]:
        raise SystemExit("usage: basilisk_cedar_template.py marketplace")
    print(ensure_marketplace_template())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
