"""scripts/verify_release_files.py: files are taken as a release's only when its checksums file carries a good
signature by the release key, by fingerprint, and lists each file with the sha256 it has.

A throwaway signing key in a keyring made for the test stands in for the release key."""

import hashlib
import os
import pathlib
import shutil
import subprocess
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "verify_release_files.py"

pytestmark = pytest.mark.skipif(shutil.which("gpg") is None, reason="needs gpg")


@pytest.fixture(scope="module")
def keyring(tmp_path_factory):
    """(GNUPGHOME, fingerprint of a fresh signing key, fingerprint of another key) in a keyring only the test uses."""
    home = tmp_path_factory.mktemp("gnupg")
    home.chmod(0o700)
    env = {**os.environ, "GNUPGHOME": str(home)}
    fprs = []
    for who in ("release-test", "someone-else"):
        subprocess.run(["gpg", "--batch", "--pinentry-mode", "loopback", "--passphrase", "", "--quick-gen-key",
                        f"{who} <{who}@example.invalid>", "ed25519", "sign", "1d"], env=env, check=True,
                       capture_output=True, timeout=60)
        out = subprocess.run(["gpg", "--batch", "--with-colons", "--list-keys", f"{who}@example.invalid"], env=env,
                             check=True, capture_output=True, text=True).stdout
        fprs.append(next(line.split(":")[9] for line in out.splitlines() if line.startswith("fpr:")))
    yield env, fprs[0], fprs[1]
    subprocess.run(["gpgconf", "--kill", "gpg-agent"], env=env, check=False, capture_output=True)


def _release(tmp_path, env, signer, files=None):
    files = files or {"packages-v0.8.3.tar.gz": b"tar bytes", "packages-v0.8.3.lock.json": b'{"format": 1}'}
    for name, data in files.items():
        (tmp_path / name).write_bytes(data)
    lines = [f"{hashlib.sha256(data).hexdigest()}  {name}" for name, data in files.items()]
    checksums = tmp_path / "checksums-v0.8.3.txt"
    checksums.write_text("# SHA-256 checksums for release assets\n" + "\n".join(lines) + "\n")
    subprocess.run(["gpg", "--batch", "--pinentry-mode", "loopback", "--passphrase", "", "--yes", "--local-user",
                    signer, "--armor", "--detach-sign", "--output", str(checksums) + ".asc", str(checksums)], env=env,
                   check=True, capture_output=True, timeout=60)
    return checksums, [tmp_path / name for name in files]


def _verify(env, checksums, fingerprint, files, *extra):
    return subprocess.run([sys.executable, str(SCRIPT), "--checksums", str(checksums), "--fingerprint", fingerprint,
                           *extra, *map(str, files)], env=env, capture_output=True, text=True, timeout=60)


def test_the_release_files_signed_by_the_release_key_pass(keyring, tmp_path):
    env, release_key, _ = keyring
    checksums, files = _release(tmp_path, env, release_key)
    proc = _verify(env, checksums, release_key, files)
    assert proc.returncode == 0, proc.stderr


def test_a_checksums_file_signed_by_another_key_is_refused(keyring, tmp_path):
    env, release_key, other = keyring
    checksums, files = _release(tmp_path, env, other)
    proc = _verify(env, checksums, release_key, files)
    assert proc.returncode == 1 and "no good signature by the release key" in proc.stderr


def test_a_checksums_file_changed_after_signing_is_refused(keyring, tmp_path):
    env, release_key, _ = keyring
    checksums, files = _release(tmp_path, env, release_key)
    checksums.write_text(checksums.read_text() + f"{'0' * 64}  realm-backend-v0.8.3.wasm.gz\n")
    proc = _verify(env, checksums, release_key, files)
    assert proc.returncode == 1 and "no good signature" in proc.stderr


def test_a_missing_signature_is_refused(keyring, tmp_path):
    env, release_key, _ = keyring
    checksums, files = _release(tmp_path, env, release_key)
    os.remove(str(checksums) + ".asc")
    proc = _verify(env, checksums, release_key, files)
    assert proc.returncode == 1 and "no signature" in proc.stderr


def test_a_file_that_is_not_listed_or_differs_is_refused(keyring, tmp_path):
    env, release_key, _ = keyring
    checksums, files = _release(tmp_path, env, release_key)
    extra = tmp_path / "packages-v0.8.3.extra"
    extra.write_bytes(b"x")
    proc = _verify(env, checksums, release_key, [*files, extra])
    assert proc.returncode == 1 and "is not listed" in proc.stderr
    files[0].write_bytes(b"other tar bytes")
    proc = _verify(env, checksums, release_key, files)
    assert proc.returncode == 1 and "has sha256" in proc.stderr


def test_up_sh_and_release_verify_pin_the_same_release_key():
    workflow = (REPO / ".github" / "workflows" / "release-verify.yml").read_text()
    pinned = workflow.split("fingerprint:", 1)[1].split()[0]
    up = (REPO / "scripts" / "up.sh").read_text()
    if "RELEASE_KEY_FINGERPRINT=" not in up:
        pytest.skip("up.sh does not check the release files yet")
    assert up.split("RELEASE_KEY_FINGERPRINT=", 1)[1].split()[0] == pinned
