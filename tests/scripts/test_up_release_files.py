"""scripts/up.sh off local: the fleet registry gets only what the release signed, and nothing is built or installed
where DFX_HSM_PIN is set.

The script runs as in test_up_reviewer.py, with the tools it calls replaced by stubs that record their calls, in a
sandbox of its own: nothing is built, deployed or signed."""

import hashlib
import json
import os
import shutil
import subprocess
import sys

import pytest

from .test_up_reviewer import REPO, UP, sandbox

PRODUCTION = ("-e", "production", "--identity", "operator-key", "--no-domains", "--yes")
FINGERPRINT = "6B7B038DEB77849F1F615E67CA38831314D6AA09"


def release_files(tmp_path):
    """The release's packages tar, its list and checksums-<tag>.txt listing both (with an empty signature beside it)."""
    tar, lock = tmp_path / "packages-v0.8.3.tar.gz", tmp_path / "packages-v0.8.3.lock.json"
    tar.write_bytes(b"tar")
    lock.write_text('{"format": "realms-packages-lock/1", "packages": {}}')
    checksums = tmp_path / "checksums-v0.8.3.txt"
    checksums.write_text("".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in (tar, lock)))
    (tmp_path / "checksums-v0.8.3.txt.asc").write_text("")
    return tar, lock, checksums


def production(tmp_path, *, check_script=None, cli_installed=True):
    """A production sandbox: (realms dir, env, calls log). ``check_script`` is the text of the release-file check the
    sandbox runs (a stub that records its arguments and passes, by default)."""
    realms, bin_dir, calls = sandbox(tmp_path, node=True)
    (realms / "scripts").mkdir()
    check = realms / "scripts" / "verify_release_files.py"
    check.write_text(check_script or f'import sys\nopen({str(calls)!r}, "a").write("verify " + " ".join(sys.argv[1:]) '
                                     '+ "\\n")\n')
    for tool in ("npm", "make", "curl", "realms"):
        stub = bin_dir / tool
        stub.write_text(f'#!/bin/sh\necho "{tool} $*" >> "{calls}"\nexit 0\n')
        stub.chmod(0o755)
    if not cli_installed:
        (bin_dir / "realms").unlink()
    for tool in ("awk", "grep", "mktemp", "rm", "wc", "tail", "gpg", "gpgconf", "env"):
        found = shutil.which(tool)
        if found and not (bin_dir / tool).exists():
            (bin_dir / tool).symlink_to(found)
    (bin_dir / "python3").unlink()
    (bin_dir / "python3").write_text(f'#!/bin/sh\n[ "$2" = pip ] && {{ echo "pip $*" >> "{calls}"; exit 9; }}\n'
                                     f'exec "{sys.executable}" "$@"\n')
    (bin_dir / "python3").chmod(0o755)
    (bin_dir / "icp").write_text(f'#!/bin/sh\necho "icp $*" >> "{calls}"\n'
                                 'case "$2" in\n  list) echo operator-key ;;\nesac\n')
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    for name in ("basilisk", "ic"):
        (stubs / f"{name}.py").write_text("")
    # The realms CLI of the sandbox's checkout, as `pip install -e cli` would leave it importable.
    pkg = realms / "cli" / "realms" / "cli"
    pkg.mkdir(parents=True)
    for init in (realms / "cli" / "realms" / "__init__.py", pkg / "__init__.py", pkg / "main.py"):
        init.write_text("")
    # A conductor that answers export with the bindings the publish phase reads.
    (tmp_path / "Casals" / "casals_cli" / "main.py").write_text(
        "import json, sys\n"
        "if 'export' in sys.argv:\n"
        "    print(json.dumps({'bindings': {'fleet-file-registry': 'aaaaa-aa', 'marketplace-backend': 'bbbbb-bb'}}))\n")
    home = tmp_path / "casals-home"
    home.mkdir()
    (home / "realms-product.production.json").write_text(json.dumps({"network_url": "", "conductor": {}}))
    path = [str(stubs)] + ([str(realms / "cli")] if cli_installed else [])
    env = {"PATH": str(bin_dir), "HOME": str(tmp_path / "home"), "REALMS_DIR": str(realms),
           "CASALS_DIR": str(tmp_path / "Casals"), "FILE_REGISTRY_DIR": str(tmp_path / "file-registry"),
           "CASALS_HOME": str(home), "PYTHONPATH": os.pathsep.join(path), "TMPDIR": str(tmp_path),
           "DFX_HSM_PIN": "1234", "PYTHONDONTWRITEBYTECODE": "1"}
    return realms, env, calls


def run(env, *args):
    return subprocess.run(["bash", str(UP), *PRODUCTION, *args], capture_output=True, text=True, env=env, timeout=60)


def called(calls):
    return calls.read_text().splitlines() if calls.exists() else []


@pytest.mark.parametrize("leave_out,message", [("--packages-tar", "--packages-tar is required on -e production"),
                                               ("--checksums", "--checksums is required on -e production")])
def test_without_the_releases_signed_files_nothing_runs(tmp_path, leave_out, message):
    tar, lock, checksums = release_files(tmp_path)
    _, env, calls = production(tmp_path)
    args = {"--packages-tar": str(tar), "--packages-lock": str(lock), "--checksums": str(checksums)}
    args.pop(leave_out)
    proc = run(env, *[x for pair in args.items() for x in pair])
    assert proc.returncode == 1 and message in proc.stderr, proc.stderr
    assert called(calls) == []


@pytest.mark.skipif(shutil.which("gpg") is None, reason="needs gpg")
def test_a_checksums_file_not_signed_by_the_release_key_stops_the_run(tmp_path):
    keys = tmp_path / "gnupg"
    keys.mkdir(mode=0o700)
    gpg_env = {**os.environ, "GNUPGHOME": str(keys)}
    subprocess.run(["gpg", "--batch", "--pinentry-mode", "loopback", "--passphrase", "", "--quick-gen-key",
                    "not-the-release <x@example.invalid>", "ed25519", "sign", "1d"], env=gpg_env, check=True,
                   capture_output=True, timeout=60)
    tar, lock, checksums = release_files(tmp_path)
    subprocess.run(["gpg", "--batch", "--yes", "--armor", "--detach-sign", "--output", str(checksums) + ".asc",
                    str(checksums)], env=gpg_env, check=True, capture_output=True, timeout=60)
    try:
        _, env, calls = production(tmp_path, check_script=(REPO / "scripts" / "verify_release_files.py").read_text())
        proc = run({**env, "GNUPGHOME": str(keys)}, "--packages-tar", str(tar), "--packages-lock", str(lock),
                   "--checksums", str(checksums))
    finally:
        subprocess.run(["gpgconf", "--kill", "gpg-agent"], env=gpg_env, check=False, capture_output=True)
    assert proc.returncode == 1
    assert "no good signature by the release key" in proc.stderr
    assert "not the ones the release signed: nothing was built, deployed or published" in proc.stderr
    assert called(calls) == []


def test_off_local_the_cli_is_never_installed_with_the_pin_in_the_environment(tmp_path):
    tar, lock, checksums = release_files(tmp_path)
    _, env, calls = production(tmp_path, cli_installed=False)
    proc = run(env, "--packages-tar", str(tar), "--packages-lock", str(lock), "--checksums", str(checksums))
    assert proc.returncode == 1 and "the realms CLI from this checkout is not installed" in proc.stderr, proc.stderr
    assert not any(line.startswith(("pip", "make", "npm")) for line in called(calls))


def test_off_local_nothing_is_built_and_the_registry_gets_the_releases_tar(tmp_path):
    tar, lock, checksums = release_files(tmp_path)
    _, env, calls = production(tmp_path)
    proc = run(env, "--packages-tar", str(tar), "--packages-lock", str(lock), "--checksums", str(checksums))
    lines = called(calls)
    assert "Build: none on -e production" in proc.stdout, proc.stdout + proc.stderr
    assert f"verify --checksums {checksums} --fingerprint {FINGERPRINT} {tar} {lock}" in lines
    assert not any(line.startswith(("pip", "make", "npm")) for line in lines)
    publish = [line for line in lines if line.startswith("realms files ")]
    assert publish and all(line.startswith(f"realms files publish-packages {tar} --lock {lock} ") for line in publish)
    (listings,) = [line for line in lines if line.startswith("realms marketplace ")]
    reviews = tmp_path / "casals-home" / "realms-product.production.reviews.json"
    assert listings.endswith(f"--identity operator-key --reviews-file {reviews} --packages-lock {lock}")


@pytest.mark.parametrize("status, code, says", [("verified", 0, "is verified"), ("rejected", 1, "is not verified"),
                                                ("pending_review", 0, "waits for a Casals commander's review")])
def test_off_local_a_listing_that_waits_for_its_review_is_no_failure(tmp_path, status, code, says):
    tar, lock, checksums = release_files(tmp_path)
    _, env, _ = production(tmp_path)
    (tmp_path / "bin" / "icp").write_text(
        "#!/bin/sh\ncase \"$*\" in\n  *list_namespaces*) echo '\"namespace\"' ;;\n  *'identity list'*) echo operator-key ;;\n"
        f"  *get_extension_details*) echo 'verification_status = \"{status}\"' ;;\nesac\n")
    proc = run(env, "--packages-tar", str(tar), "--packages-lock", str(lock), "--checksums", str(checksums))
    assert proc.returncode == code and says in proc.stdout + proc.stderr, proc.stdout + proc.stderr


def test_up_sh_pins_the_key_release_verify_checks():
    workflow = (REPO / ".github" / "workflows" / "release-verify.yml").read_text()
    pinned = workflow.split("fingerprint:", 1)[1].split()[0]
    assert pinned == FINGERPRINT
    assert (REPO / "scripts" / "up.sh").read_text().split("RELEASE_KEY_FINGERPRINT=", 1)[1].split()[0] == pinned
