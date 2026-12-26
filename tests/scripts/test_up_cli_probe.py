"""scripts/up.sh asks Python where the realms CLI is installed without importing anything from the folder it runs
in: a realms/ planted there (as in a shared /tmp) never runs in up.sh's environment."""

import pathlib
import re
import subprocess
import sys

REPO = pathlib.Path(__file__).resolve().parents[2]
UP = REPO / "scripts" / "up.sh"


def probe() -> str:
    """The python -c program up.sh runs to find the installed realms CLI."""
    m = re.search(r"python3 -c '([^']*import realms\.cli\.main[^']*)'", UP.read_text())
    assert m, "up.sh no longer probes realms.cli.main with python3 -c"
    return m.group(1)


def test_a_realms_package_planted_in_the_current_folder_is_not_imported(tmp_path):
    planted = tmp_path / "realms" / "cli"
    planted.mkdir(parents=True)
    marker = tmp_path / "planted-code-ran"
    for d in (tmp_path / "realms", planted):
        (d / "__init__.py").write_text("")
    (planted / "main.py").write_text(f"open({str(marker)!r}, 'w').write('ran')\n")
    proc = subprocess.run([sys.executable, "-c", probe()], cwd=tmp_path, capture_output=True, text=True, timeout=60,
                          env={"PYTHONPATH": str(REPO / "cli"), "PYTHONDONTWRITEBYTECODE": "1", "PATH": "/usr/bin:/bin"})
    assert not marker.exists()
    assert str(tmp_path) not in proc.stdout
