#!/usr/bin/env python3
"""Build the realm backend wasm on the Cedar template and check it exports ``read`` and ``run``.

    python3 scripts/pack_realm_backend.py [--version vX.Y.Z] [--variant production|test] [--gzip]

The version ``status()`` reports is stamped into ``api/setup.py`` before packing: ``--version`` when given, otherwise
``local-<commit>`` (the commit the wasm is packed from), so a wasm never reports the placeholder.

basilisk packs the whole ``src/realm_backend`` tree, so test-only code left in that tree would ship to
production even if no setting could reach it. The two variants therefore live in ``scripts/build_variants/``,
outside the packed tree, and exactly one is copied over ``src/realm_backend/core/build_variant.py`` before packing.
Production is the default; a test build has to be asked for. The finished wasm is byte-scanned for the test-only
symbols, so the variant is checked against the artifact rather than assumed from the flags.
"""

import argparse
import gzip
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "realm_backend"
ENTRY = "src/realm_backend/main.py"  # relative to ROOT, where basilisk runs
WASM = ROOT / ".basilisk" / "realm_backend" / "realm_backend.wasm"
ENDPOINTS = ('service : (text) -> {', '"read" : (text, text) -> (text) query;', '"run" : (text, text) -> (text);')
VARIANTS = ("production", "test")
DEFAULT_VARIANT = "production"
ACTIVE_VARIANT = SRC / "core" / "build_variant.py"
VERSION_PLACEHOLDER = 'VERSION = "VERSION_PLACEHOLDER"'
# Defined only in scripts/build_variants/test.py: a wasm that contains them is a test build.
TEST_ONLY_SYMBOLS = (b"REALMS_TEST_BUILD_AUTH_BYPASS", b"NON_PRODUCTION_NETWORKS",
                     b"test_mode_user_self_registration")
sys.path.insert(0, str(ROOT / "scripts"))

from basilisk_cedar_template import apply_cedar_template_env, require_cedar_build  # noqa: E402
from embed_candid_metadata import embed_candid_service_metadata  # noqa: E402


def select_build_variant(variant):
    """Copy the chosen variant over the module the canister imports."""
    shutil.copyfile(ROOT / "scripts" / "build_variants" / f"{variant}.py", ACTIVE_VARIANT)


def verify_build_variant(wasm, variant):
    """Fail unless the wasm holds the test-only symbols exactly when it is the test variant.

    Both directions are checked: a scan that could only ever pass would prove nothing."""
    code = Path(wasm).read_bytes()
    found = [s.decode() for s in TEST_ONLY_SYMBOLS if s in code]
    expected = [s.decode() for s in TEST_ONLY_SYMBOLS] if variant == "test" else []
    if found != expected:
        sys.exit(f"a {variant} wasm must contain the test-only symbols {expected}, but contains {found}")


def snapshot_version():
    """What a build without a release tag reports: the commit it is packed from, or just ``local`` outside git."""
    try:
        sha = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "--short=8", "HEAD"], text=True,
                                      stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        return "local"
    return f"local-{sha}"


def stamp_version(source, version):
    """``api/setup.py``'s source with its version set; fails if the placeholder is gone: it would ship a stale stamp."""
    if VERSION_PLACEHOLDER not in source:
        sys.exit(f"api/setup.py has no {VERSION_PLACEHOLDER!r} line to stamp; "
                 "restore it: git checkout src/realm_backend/api/setup.py")
    return source.replace(VERSION_PLACEHOLDER, f'VERSION = "{version}"')


def pack(version=None, variant=DEFAULT_VARIANT):
    setup = SRC / "api" / "setup.py"
    original = setup.read_text()
    try:
        setup.write_text(stamp_version(original, version or snapshot_version()))
        select_build_variant(variant)
        env = apply_cedar_template_env()
        env["CANISTER_CANDID_PATH"] = str(SRC / "realm_backend.did")
        # The entry relative to the checkout: basilisk reads its types from every file under the first directory
        # named "src" on the entry's path, so an absolute path in a checkout below another "src" directory
        # (…/src/realms-gos/src/…) would build another .did and wasm.
        subprocess.run([sys.executable, "-m", "basilisk", "realm_backend", ENTRY],
                       cwd=ROOT, env=env, check=True)
    finally:
        setup.write_text(original)
        select_build_variant(DEFAULT_VARIANT)
    did = (SRC / "realm_backend.did").read_text()
    missing = [e for e in ENDPOINTS if e not in did]
    if missing:
        sys.exit(f"not exported: {missing}")
    require_cedar_build(WASM)
    verify_build_variant(WASM, variant)
    return WASM


def release_gzip(wasm):
    """What a release publishes: the wasm with its candid:service metadata, gzipped next to it. The gzip header holds
    no time (``mtime=0``), so one wasm gzips to one file."""
    embed_candid_service_metadata(wasm, SRC / "realm_backend.did")
    gz = wasm.with_suffix(".wasm.gz")
    with open(wasm, "rb") as plain, open(gz, "wb") as raw, \
            gzip.GzipFile(fileobj=raw, mode="wb", compresslevel=9, mtime=0) as packed:
        shutil.copyfileobj(plain, packed)
    return gz


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", help="the release tag, e.g. v0.8.0 (default: local-<commit>)")
    parser.add_argument("--variant", choices=VARIANTS, default=DEFAULT_VARIANT)
    parser.add_argument("--gzip", action="store_true", help="embed the candid metadata and gzip, as a release does")
    args = parser.parse_args()
    wasm = pack(args.version, args.variant)
    print(release_gzip(wasm) if args.gzip else wasm)
