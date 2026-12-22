#!/usr/bin/env python3
"""The frontends' candid declarations (src/declarations/<canister>/) from the canisters' .did files, with didc.

For each canister: a copy of its .did, its JavaScript IDL (.did.js) and its TypeScript types (.did.d.ts). index.js and
index.d.ts are kept as they are. Run it after changing a .did and commit what it writes; with --check it changes
nothing and fails when a committed file is not what didc makes.

    python3 scripts/generate_declarations.py                    every canister
    python3 scripts/generate_declarations.py marketplace_backend
    python3 scripts/generate_declarations.py --check

didc is DFINITY's candid tool (https://github.com/dfinity/candid/releases): DIDC names the binary, default `didc` on
the PATH. It replaces `dfx generate`.
"""

import argparse
import difflib
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DECLARATIONS = ROOT / "src" / "declarations"

# Where each canister's .did lives. The gos-vendor ones are vendored from gos-as-a-service and file-registry releases.
SOURCES = {
    "realm_backend": "src/realm_backend/realm_backend.did",
    "marketplace_backend": "src/marketplace_backend/marketplace_backend.did",
    "file_registry": "src/gos-vendor/file_registry/file_registry.did",
    "realm_installer": "src/gos-vendor/realm_installer/realm_installer.did",
    "realm_registry_backend": "src/gos-vendor/realm_registry_backend/realm_registry_backend.did",
}


def didc() -> str:
    return os.environ.get("DIDC", "didc")


def bind(did: Path, target: str) -> str:
    """What didc makes of ``did`` for ``target`` (js or ts)."""
    return subprocess.run(
        [didc(), "bind", "-t", target, str(did)], check=True, capture_output=True, text=True
    ).stdout


def files_for(canister: str) -> dict:
    """The declaration files of ``canister``, by name, as didc makes them."""
    did = ROOT / SOURCES[canister]
    return {
        f"{canister}.did": did.read_text(),
        f"{canister}.did.js": bind(did, "js"),
        f"{canister}.did.d.ts": bind(did, "ts"),
    }


def generate(canister: str) -> None:
    out = DECLARATIONS / canister
    out.mkdir(parents=True, exist_ok=True)
    for name, text in files_for(canister).items():
        (out / name).write_text(text)


def stale(canister: str) -> list:
    """The committed files of ``canister`` that are not what didc makes, each with the start of its diff."""
    found = []
    for name, text in files_for(canister).items():
        path = DECLARATIONS / canister / name
        committed = path.read_text() if path.exists() else ""
        if committed != text:
            diff = difflib.unified_diff(committed.splitlines(), text.splitlines(), str(path), "didc", lineterm="")
            found.append((path.relative_to(ROOT), "\n".join(list(diff)[:40])))
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("canisters", nargs="*", help=f"default: all ({', '.join(SOURCES)})")
    parser.add_argument("--check", action="store_true", help="change nothing; fail if a committed file is stale")
    args = parser.parse_args()
    unknown = [c for c in args.canisters if c not in SOURCES]
    if unknown:
        parser.error(f"unknown canister {', '.join(unknown)}: one of {', '.join(SOURCES)}")
    canisters = args.canisters or list(SOURCES)

    if not args.check:
        for c in canisters:
            generate(c)
        print(f"Wrote the declarations of {', '.join(canisters)}.")
        return 0

    problems = [s for c in canisters for s in stale(c)]
    for path, diff in problems:
        print(diff, file=sys.stderr)
    if problems:
        names = ", ".join(str(p) for p, _ in problems)
        print(f"The candid declarations are not what the .did files make: {names}. "
              f"Run scripts/generate_declarations.py and commit the result.", file=sys.stderr)
        return 1
    print(f"The declarations of {', '.join(canisters)} match their .did files.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
