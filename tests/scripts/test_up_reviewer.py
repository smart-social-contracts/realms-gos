"""scripts/up.sh and the marketplace reviewer: another key than --identity reviews what it publishes.

The script runs here with the tools it calls replaced by stubs that record their calls, in a sandbox of its own (the
sheets copied, the sibling checkouts empty), so nothing is built, deployed or signed. Its reviewer checks come before
the build: a run that stops on one has called nothing. The marketplace itself compares principals and refuses a review
by a listing's own developer; up.sh compares names and the sheet's text."""

import json
import pathlib
import shutil
import subprocess
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parents[2]
UP = REPO / "scripts" / "up.sh"
REVIEWER = "rrkah-fqaaa-aaaaa-aaaaq-cai"  # any well-formed principal


def sandbox(tmp_path, reviewer=REVIEWER, node=False):
    """A REALMS_DIR with the two sheets (production's principals.reviewer set to ``reviewer``, or left out when None),
    empty Casals and file-registry checkouts, and a bin of stub tools. ``node`` adds a stub node, else the preflight
    stops at it, right after the reviewer checks."""
    realms = tmp_path / "realms"
    realms.mkdir()
    for name in ("casals.json", "casals.local.json"):
        shutil.copy(REPO / name, realms / name)
    sheet = json.loads((realms / "casals.json").read_text())
    principals = sheet["environments"]["production"].setdefault("principals", {})
    if reviewer is None:
        principals.pop("reviewer", None)
    else:
        principals["reviewer"] = reviewer
    (realms / "casals.json").write_text(json.dumps(sheet))
    (tmp_path / "Casals" / "casals_cli").mkdir(parents=True)
    (tmp_path / "Casals" / "casals_cli" / "main.py").write_text("")
    (tmp_path / "file-registry").mkdir()
    (tmp_path / "file-registry" / "Makefile").write_text("")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls = tmp_path / "calls.log"
    for tool in ("icp",) + (("node",) if node else ()):
        stub = bin_dir / tool
        stub.write_text(f'#!/bin/sh\necho "{tool} $*" >> "{calls}"\nexit 0\n')
        stub.chmod(0o755)
    for tool in ("bash", "python3", "sed", "mkdir", "dirname", "cat", "printf"):
        found = shutil.which(tool)
        if found:
            (bin_dir / tool).symlink_to(found)
    return realms, bin_dir, calls


def up(tmp_path, *args, env=None, release_check=None, **kw):
    """up.sh in a sandbox. ``release_check``: the text of the sandbox's scripts/verify_release_files.py (off local the
    release's files are checked before anything else; tests/scripts/test_up_release_files.py tests that check)."""
    realms, bin_dir, calls = sandbox(tmp_path, **kw)
    if release_check is not None:
        (realms / "scripts").mkdir(exist_ok=True)
        (realms / "scripts" / "verify_release_files.py").write_text(release_check)
    run_env = {"PATH": str(bin_dir), "HOME": str(tmp_path / "home"), "REALMS_DIR": str(realms),
               "CASALS_DIR": str(tmp_path / "Casals"), "FILE_REGISTRY_DIR": str(tmp_path / "file-registry"),
               "CASALS_HOME": str(tmp_path / "casals-home"), **(env or {})}
    proc = subprocess.run(["bash", str(UP), *args], capture_output=True, text=True, env=run_env, timeout=60)
    called = calls.read_text().splitlines() if calls.exists() else []
    return proc, called


PRODUCTION = ("-e", "production", "--identity", "operator-key")


def test_production_needs_a_reviewer_and_stops_before_anything_runs(tmp_path):
    proc, called = up(tmp_path, *PRODUCTION)
    assert proc.returncode == 1
    assert "--reviewer-identity (or REVIEWER_IDENTITY) is required for -e production" in proc.stderr
    assert "Nothing was built or published" in proc.stderr
    assert called == []


def test_the_local_replicas_reviewer_is_refused_outside_local(tmp_path):
    proc, called = up(tmp_path, *PRODUCTION, "--reviewer-identity", "local-reviewer")
    assert proc.returncode == 1 and "never on -e production" in proc.stderr
    assert called == []


def test_the_reviewer_is_another_key_than_the_publisher(tmp_path):
    proc, called = up(tmp_path, *PRODUCTION, "--reviewer-identity", "operator-key")
    assert proc.returncode == 1 and "nobody reviews a listing of their own" in proc.stderr
    assert called == []


@pytest.mark.parametrize("reviewer", [None, "<the reviewer's principal>", "REPLACE-ME"])
def test_a_sheet_without_the_reviewers_principal_is_refused(tmp_path, reviewer):
    proc, called = up(tmp_path, *PRODUCTION, "--reviewer-identity", "reviewer-key", reviewer=reviewer)
    assert proc.returncode == 1 and "principals.reviewer of production" in proc.stderr
    assert "is not a principal" in proc.stderr and "fill in the reviewer's" in proc.stderr
    assert called == []


def test_the_variable_names_the_reviewer_too(tmp_path):
    proc, called = up(tmp_path, *PRODUCTION, env={"REVIEWER_IDENTITY": "operator-key"})
    assert proc.returncode == 1 and "nobody reviews a listing of their own" in proc.stderr


def test_a_packages_lock_that_is_not_there_is_refused(tmp_path):
    proc, called = up(tmp_path, *PRODUCTION, "--reviewer-identity", "reviewer-key", "--packages-lock",
                      str(tmp_path / "missing.json"))
    assert proc.returncode == 1 and "--packages-lock" in proc.stderr and "no such file" in proc.stderr


def test_a_production_run_with_its_reviewer_goes_on_to_the_preflight(tmp_path):
    files = {}
    for name in ("packages.lock.json", "packages.tar.gz", "checksums.txt"):
        files[name] = tmp_path / name
        files[name].write_text("{}")
    proc, called = up(tmp_path, *PRODUCTION, "--reviewer-identity", "reviewer-key",
                      "--packages-lock", str(files["packages.lock.json"]), "--packages-tar", str(files["packages.tar.gz"]),
                      "--checksums", str(files["checksums.txt"]), release_check="")  # a release check that passes
    assert proc.returncode == 1 and "missing tool: node" in proc.stderr  # the first tool the stubs leave out
    assert "reviewer" not in proc.stderr


def test_a_production_run_without_the_releases_list_stops_before_anything_runs(tmp_path):
    proc, called = up(tmp_path, *PRODUCTION, "--reviewer-identity", "reviewer-key")
    assert proc.returncode == 1 and "--packages-lock is required on -e production" in proc.stderr
    assert called == []


def test_no_other_sheet_may_name_the_local_replicas_reviewer(tmp_path):
    local = json.loads((REPO / "casals.local.json").read_text())["environments"]["local"]["principals"]["reviewer"]
    proc, called = up(tmp_path, *PRODUCTION, "--reviewer-identity", "reviewer-key", reviewer=local)
    assert proc.returncode == 1 and "names the local replica's reviewer" in proc.stderr
    assert called == []


def test_a_local_run_needs_no_reviewer_named(tmp_path):
    proc, called = up(tmp_path, "-e", "local")
    assert proc.returncode == 1 and "missing tool: node" in proc.stderr
    assert "reviewer" not in proc.stderr


def local_preflight(tmp_path, held, reviewer_is=None):
    """The local preflight up to its pip install, which the stub python3 refuses: with an icp that holds the identities
    ``held`` and says that any reviewer is ``reviewer_is`` (the principal of the key it was given, by default)."""
    pytest.importorskip("ic")  # local_reviewer_key.py makes the key with it
    realms, bin_dir, calls = sandbox(tmp_path, node=True)
    (realms / "scripts").mkdir()
    shutil.copy(REPO / "scripts" / "local_reviewer_key.py", realms / "scripts" / "local_reviewer_key.py")
    for tool in ("npm", "curl", "make"):
        shutil.copy(bin_dir / "node", bin_dir / tool)
    for tool in ("awk", "grep", "mktemp", "rm"):
        (bin_dir / tool).symlink_to(shutil.which(tool))
    (bin_dir / "python3").unlink()
    (bin_dir / "python3").write_text(f'#!/bin/sh\n[ "$2" = pip ] && exit 9\nexec "{sys.executable}" "$@"\n')
    (bin_dir / "python3").chmod(0o755)
    (tmp_path / "stubs").mkdir()
    (tmp_path / "stubs" / "basilisk.py").write_text("")
    is_principal = reviewer_is or subprocess.run(
        [sys.executable, str(REPO / "scripts" / "local_reviewer_key.py"), "--principal"],
        capture_output=True, text=True, check=True).stdout.strip()
    (bin_dir / "icp").write_text(
        f'#!/bin/sh\necho "icp $*" >> "{calls}"\n'
        f'case "$2" in\n  list) printf "%s\\n" {" ".join(held)} ;;\n  principal) echo {is_principal} ;;\nesac\n')
    env = {"PATH": str(bin_dir), "HOME": str(tmp_path / "home"), "REALMS_DIR": str(realms),
           "CASALS_DIR": str(tmp_path / "Casals"), "FILE_REGISTRY_DIR": str(tmp_path / "file-registry"),
           "CASALS_HOME": str(tmp_path / "casals-home"), "PYTHONPATH": str(tmp_path / "stubs"),
           "TMPDIR": str(tmp_path)}
    proc = subprocess.run(["bash", str(UP), "-e", "local"], capture_output=True, text=True, env=env, timeout=60)
    return proc, [line for line in calls.read_text().splitlines() if line.startswith("icp identity")]


def test_a_local_run_takes_the_local_reviewer_from_its_public_seed_once(tmp_path):
    proc, called = local_preflight(tmp_path, held=["local-dev"])
    assert proc.returncode == 9, proc.stderr  # it got as far as the pip install
    imports = [line for line in called if line.startswith("icp identity import")]
    assert len(imports) == 1 and imports[0].startswith("icp identity import local-reviewer --from-pem ")
    assert not any("default" in line or line.startswith("icp identity new") for line in called)
    assert not list(tmp_path.glob("tmp.*"))  # the key file is gone


def test_a_local_run_keeps_the_local_reviewer_it_has(tmp_path):
    proc, called = local_preflight(tmp_path, held=["local-dev", "local-reviewer"])
    assert proc.returncode == 9, proc.stderr
    assert not any("import" in line for line in called)


def test_a_local_reviewer_the_sheet_does_not_name_is_refused(tmp_path):
    proc, _ = local_preflight(tmp_path, held=["local-dev", "local-reviewer"], reviewer_is=REVIEWER)
    assert proc.returncode == 1 and f"local-reviewer is {REVIEWER}, but" in proc.stderr


def test_the_reviewer_and_the_list_reach_the_marketplace_publish(tmp_path):
    text = UP.read_text()
    assert '[ -n "$REVIEWER_IDENTITY" ] && review_args+=(--reviewer-identity "$REVIEWER_IDENTITY")' in text
    assert '[ -n "$PACKAGES_LOCK" ] && review_args+=(--packages-lock "$PACKAGES_LOCK")' in text
    assert '${review_args[@]+"${review_args[@]}"}' in text
