"""scripts/up.sh ends with a check of the marketplace's stored reviewers: it warns while they list the operator, and
calls nothing that changes them.

The check runs here on its own, cut out of up.sh, with a stub icp that answers ``identity principal`` and
``admin_status`` and records every call."""

import pathlib
import subprocess

REPO = pathlib.Path(__file__).resolve().parents[2]
UP = REPO / "scripts" / "up.sh"
OPERATOR = "2vxsx-fae"
REVIEWER = "rrkah-fqaaa-aaaaa-aaaaq-cai"
START = "# A marketplace from before the reviewer form"
END = 'say "Done: $ORCHESTRA -e $ENV"'


def check_block():
    text = UP.read_text()
    start = text.index(START)
    return text[start:text.index(END, start)]


def run_check(tmp_path, admin_status, env="production", operator=OPERATOR):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls = tmp_path / "calls.log"
    (tmp_path / "admin_status.out").write_text(admin_status)
    icp = bin_dir / "icp"
    icp.write_text(
        "#!/bin/sh\n"
        f'echo "icp $*" >> "{calls}"\n'
        f'case "$*" in "identity principal"*) echo "{operator}" ;; *admin_status*) cat "{tmp_path}/admin_status.out" ;; esac\n'
    )
    icp.chmod(0o755)
    script = tmp_path / "check.sh"
    script.write_text(
        "set -euo pipefail\n"
        f'ENV={env}; MARKETPLACE=bkyz2-fmaaa-aaaaa-qaaaq-cai; IDENTITY=operator-key; icp_net=(--network ic)\n'
        + check_block()
        + 'echo "reached the end"\n'
    )
    proc = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=60,
                          env={"PATH": f"{bin_dir}:/usr/bin:/bin"})
    called = calls.read_text().splitlines() if calls.exists() else []
    return proc, called


def status(reviewers):
    """admin_status's text reply as icp prints it: candid text, its quotes escaped."""
    listed = ", ".join(f'\\"{p}\\"' for p in reviewers)
    return f'(\n  "{{\\"reviewers\\": [{listed}], \\"admins\\": [\\"{OPERATOR}\\"], \\"licensed\\": []}}",\n)\n'


def test_the_operator_among_the_reviewers_is_warned_about(tmp_path):
    proc, _ = run_check(tmp_path, status([REVIEWER, OPERATOR]))
    assert proc.returncode == 0 and "reached the end" in proc.stdout
    assert f"still lists the operator ({OPERATOR}) among its reviewers" in proc.stderr


def test_reviewers_without_the_operator_give_no_warning(tmp_path):
    proc, _ = run_check(tmp_path, status([REVIEWER]))
    assert proc.returncode == 0 and "reached the end" in proc.stdout
    assert "warning" not in proc.stderr


def test_a_principal_that_only_contains_the_operators_text_is_not_the_operator(tmp_path):
    proc, _ = run_check(tmp_path, status([OPERATOR + "-aaaaa"]))
    assert proc.returncode == 0 and "warning" not in proc.stderr


def test_an_unreadable_admin_status_asks_for_a_check_by_hand(tmp_path):
    proc, _ = run_check(tmp_path, '(\n  "{\\"error\\": \\"Unauthorized: admins only\\"}",\n)\n')
    assert proc.returncode == 0 and "reached the end" in proc.stdout
    assert "could not read the marketplace's reviewers" in proc.stderr


def test_the_check_asks_as_the_operator_and_changes_nothing(tmp_path):
    _, called = run_check(tmp_path, status([OPERATOR]))
    assert [c for c in called if "canister call" in c] == [
        "icp canister call bkyz2-fmaaa-aaaaa-qaaaq-cai admin_status () --query --network ic --identity operator-key"
    ]


def test_a_local_run_skips_the_check(tmp_path):
    proc, called = run_check(tmp_path, status([OPERATOR]), env="local")
    assert proc.returncode == 0 and called == [] and "warning" not in proc.stderr
