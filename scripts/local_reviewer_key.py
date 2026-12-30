"""The local replica's marketplace reviewer: an Ed25519 key from a fixed seed, so that casals.local.json can name its
principal (``principals.reviewer``) and scripts/up.sh can import the same key, on a local replica only, as the icp
identity ``local-reviewer``.

The seed is public, like the test identities': the key counts on a local replica only. No other sheet names its
principal, and up.sh refuses ``local-reviewer`` for every environment but local (tests/scripts/test_up_reviewer.py).

    python3 scripts/local_reviewer_key.py --principal
    python3 scripts/local_reviewer_key.py --pem > key.pem
"""

import hashlib
import sys

SEED = hashlib.sha256(b"realms-gos local marketplace reviewer: a public seed, for a local replica only").hexdigest()


def identity():
    from ic.identity import Identity  # ic-py, which up.sh's preflight requires

    return Identity(privkey=SEED, type="ed25519")


def main(argv) -> int:
    if argv == ["--principal"]:
        print(identity().sender().to_str())
        return 0
    if argv == ["--pem"]:
        sys.stdout.write(identity().to_pem().decode())
        return 0
    print("usage: local_reviewer_key.py --principal | --pem", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
