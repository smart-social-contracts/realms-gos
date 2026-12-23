#!/usr/bin/env python3
"""The frontends' candid declarations (src/declarations/<canister>/) from the canisters' .did files, with didc.

For each canister: a copy of its .did, its JavaScript IDL (.did.js) and its TypeScript types (.did.d.ts). index.js and
index.d.ts are kept as they are. Run it after changing a .did and commit what it writes; with --check it changes
nothing and fails when a committed file is not what didc makes.

realm_backend's declarations hold only the methods its frontends call (SUBSETS), cut from its real .did: the whole
typed interface would put IDL the frontends never use into their bundles.

    python3 scripts/generate_declarations.py                    every canister
    python3 scripts/generate_declarations.py marketplace_backend
    python3 scripts/generate_declarations.py --check

didc is DFINITY's candid tool (https://github.com/dfinity/candid/releases): DIDC names the binary, default `didc` on
the PATH. It replaces `dfx generate`.
"""

import argparse
import difflib
import os
import re
import subprocess
import sys
import tempfile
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

# The methods each frontend-facing subset keeps; the init argument is always kept. The frontends reach the realm only
# through read and run (see tests/scripts/test_realm_backend_exports.py).
SUBSETS = {"realm_backend": ("read", "run")}

# Copies of the declarations kept in git elsewhere: the realm frontend's prebuild (scripts/sync-declarations.mjs)
# overwrites this one from src/declarations, so it is written and checked with it.
MIRRORS = {"realm_backend": ("src/realm_frontend/src/lib/declarations/realm_backend",)}

# The types a subset may use: anything else names a type the subset would have to carry along.
PRIMITIVES = {
    "text", "bool", "null", "reserved", "empty", "principal", "blob", "float32", "float64",
    "nat", "nat8", "nat16", "nat32", "nat64", "int", "int8", "int16", "int32", "int64", "opt", "vec",
}

SERVICE_LINE = re.compile(r"^service\s*:\s*(?:\(([^()]*)\)\s*->\s*)?\{\s*$")
SIGNATURE = re.compile(r"^\(([^()]*)\)\s*->\s*\(([^()]*)\)((?:\s+(?:query|composite_query|oneway))*)$")


class DeclarationError(Exception):
    """A .did the script cannot make declarations from. Nothing is written."""


def _check_types(where: str, types: str) -> None:
    for word in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", types):
        if word not in PRIMITIVES:
            raise DeclarationError(f"{where} uses {word!r}, which a subset cannot carry: only built-in types")


def subset(did_text: str, source: str, methods: tuple) -> str:
    """The service of ``did_text`` cut to ``methods`` and its init argument. Raises unless every one is found once."""
    lines = did_text.splitlines()
    starts = [i for i, line in enumerate(lines) if SERVICE_LINE.match(line)]
    if len(starts) != 1:
        raise DeclarationError(f"{source}: expected one `service : (...) -> {{` line, found {len(starts)}")
    start = starts[0]
    init = SERVICE_LINE.match(lines[start]).group(1) or ""
    _check_types(f"{source}: the init argument", init)
    ends = [i for i in range(start + 1, len(lines)) if lines[i].strip() == "}"]
    if not ends:
        raise DeclarationError(f"{source}: the service has no closing `}}`")
    body = lines[start + 1:ends[0]]
    kept = []
    for method in methods:
        pattern = re.compile(rf'^\s*"?{re.escape(method)}"?\s*:\s*(.*?)\s*;\s*$')
        found = [m.group(1) for m in map(pattern.match, body) if m]
        if len(found) != 1:
            raise DeclarationError(f"{source}: expected {method!r} once in the service, found it {len(found)} times")
        signature = SIGNATURE.match(found[0])
        if not signature:
            raise DeclarationError(f"{source}: cannot read the signature of {method!r}: {found[0]}")
        _check_types(f"{source}: {method!r}", signature.group(1) + " " + signature.group(2))
        kept.append(f'  "{method}" : {found[0]};')
    return "\n".join([
        f"// The methods of {source} that the frontends call, written by scripts/generate_declarations.py.",
        "// Change the .did, not this file.",
        lines[start].strip(),
        *kept,
        "}",
        "",
    ])


def didc() -> str:
    return os.environ.get("DIDC", "didc")


def bind(did: Path, target: str) -> str:
    """What didc makes of ``did`` for ``target`` (js or ts)."""
    return subprocess.run(
        [didc(), "bind", "-t", target, str(did)], check=True, capture_output=True, text=True
    ).stdout


def files_for(canister: str) -> dict:
    """The declaration files of ``canister``, by name, as didc makes them. Raises before anything is written."""
    source = ROOT / SOURCES[canister]
    methods = SUBSETS.get(canister)
    if not methods:
        files = {f"{canister}.did": source.read_text()}
        files.update({f"{canister}.did.js": bind(source, "js"), f"{canister}.did.d.ts": bind(source, "ts")})
        return files
    did_text = subset(source.read_text(), SOURCES[canister], methods)
    with tempfile.TemporaryDirectory() as tmp:
        did = Path(tmp) / f"{canister}.did"
        did.write_text(did_text)
        files = {
            f"{canister}.did": did_text,
            f"{canister}.did.js": bind(did, "js"),
            f"{canister}.did.d.ts": bind(did, "ts"),
        }
    for method in methods:
        for name in (f"{canister}.did.js", f"{canister}.did.d.ts"):
            if f"'{method}' :" not in files[name]:
                raise DeclarationError(f"didc's {name} has no {method!r}: not writing it")
    return files


def outputs(canister: str) -> list:
    """The folders that hold ``canister``'s declarations: src/declarations and its mirrors."""
    return [DECLARATIONS / canister] + [ROOT / m for m in MIRRORS.get(canister, ())]


def generate(canister: str) -> None:
    files = files_for(canister)
    for out in outputs(canister):
        out.mkdir(parents=True, exist_ok=True)
        for name, text in files.items():
            (out / name).write_text(text)


def stale(canister: str) -> list:
    """The committed files of ``canister`` that are not what didc makes, each with the start of its diff."""
    found = []
    files = files_for(canister)
    for out in outputs(canister):
        for name, text in files.items():
            path = out / name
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

    try:
        if not args.check:
            for c in canisters:
                generate(c)
            print(f"Wrote the declarations of {', '.join(canisters)}.")
            return 0
        problems = [s for c in canisters for s in stale(c)]
    except DeclarationError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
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
