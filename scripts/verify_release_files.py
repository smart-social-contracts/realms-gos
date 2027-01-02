#!/usr/bin/env python3
"""Whether files are the ones a signed realms-gos release lists: its checksums-<tag>.txt carries a good signature by
the release key (by fingerprint), and lists each file, by name, with the sha256 it has.

The signature is checked with gpg against the keys of the user running this (the operator who signs releases has the
release key): a signature by any other key, or one gpg cannot check (an unknown, expired or revoked key), fails. Exits
0 when every file is listed with its sha256, 1 otherwise; nothing else is read or written.

    python3 scripts/verify_release_files.py --checksums checksums-v0.8.3.txt --fingerprint <40 hex> FILE...
    (the signature is checksums-v0.8.3.txt.asc, or --signature FILE)
"""

from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
from pathlib import Path

SHA256_LINE = re.compile(r"^([0-9a-fA-F]{64})\s+\*?(\S+)$")


class NotTheRelease(ValueError):
    pass


def signed_by(checksums: Path, signature: Path, fingerprint: str, gpg: str = "gpg", home: Path | None = None) -> None:
    """A good signature of ``checksums`` by the key with ``fingerprint`` (its primary key or the signing subkey), in the
    keyring of the user or in ``home``."""
    want = fingerprint.replace(" ", "").upper()
    if not re.fullmatch(r"[0-9A-F]{40}", want):
        raise NotTheRelease(f"{fingerprint!r} is not a key fingerprint")
    if not signature.is_file():
        raise NotTheRelease(f"no signature {signature} beside {checksums}")
    proc = subprocess.run([gpg, *(["--homedir", str(home)] if home else []), "--batch", "--no-tty", "--status-fd", "1",
                           "--verify", str(signature), str(checksums)], capture_output=True, text=True, check=False)
    status = [line.split() for line in proc.stdout.splitlines() if line.startswith("[GNUPG:] ")]
    good = any(fields[1] == "GOODSIG" for fields in status)
    valid = [fields for fields in status if fields[1] == "VALIDSIG"]
    by_key = any(want in (fields[2].upper(), fields[-1].upper()) for fields in valid)
    if proc.returncode != 0 or not good or not by_key:
        seen = ", ".join(sorted({fields[-1] for fields in valid})) or "none gpg could check"
        raise NotTheRelease(f"{checksums} has no good signature by the release key {want} (signatures: {seen})")


def listed(checksums: Path) -> dict:
    sums = {}
    for line in checksums.read_text(encoding="utf-8").splitlines():
        m = SHA256_LINE.match(line.strip())
        if m:
            sums[m.group(2)] = m.group(1).lower()
    return sums


def check_files(checksums: Path, files: list) -> None:
    sums = listed(checksums)
    for path in files:
        want = sums.get(path.name)
        if not want:
            raise NotTheRelease(f"{path.name} is not listed in {checksums.name}")
        have = hashlib.sha256(path.read_bytes()).hexdigest()
        if have != want:
            raise NotTheRelease(f"{path} has sha256 {have}, {checksums.name} lists {want}")


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--checksums", type=Path, required=True)
    parser.add_argument("--signature", type=Path, help="default: <checksums>.asc")
    parser.add_argument("--fingerprint", required=True, help="the release key's fingerprint")
    parser.add_argument("files", type=Path, nargs="+")
    args = parser.parse_args(argv)
    try:
        signed_by(args.checksums, args.signature or Path(str(args.checksums) + ".asc"), args.fingerprint)
        check_files(args.checksums, args.files)
    except (NotTheRelease, OSError) as exc:
        print(f"not the signed release: {exc}", file=sys.stderr)
        return 1
    print(f"{', '.join(p.name for p in args.files)}: listed with their sha256 in {args.checksums.name}, "
          "signed by the release key")
    return 0


if __name__ == "__main__":
    sys.exit(main())
