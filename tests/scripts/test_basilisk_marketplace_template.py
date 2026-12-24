"""The marketplace packs on the plain template of the ic-basilisk it pins, by sha256, checked on every use.

Left to itself basilisk takes whatever it cached in ~/.config/basilisk/<version>/, unchecked. Every marketplace build
(scripts/up.sh, release.yml, scripts/marketplace_candid.py) names the pinned one instead (basilisk_cedar_template)."""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import basilisk_cedar_template as bct  # noqa: E402

FAKE = b"\0asm plain template"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path


def test_the_pin_is_the_version_the_marketplace_environment_installs():
    pinned = re.search(r"^ic-basilisk==(\S+)$", (REPO_ROOT / "src/marketplace_backend/requirements.txt").read_text(),
                       re.M).group(1)
    assert bct.MARKETPLACE_TEMPLATE_BASILISK_VERSION == pinned
    assert bct.MARKETPLACE_TEMPLATE_URL.endswith(f"/v{pinned}/cpython_canister_template.wasm")
    assert re.fullmatch(r"[0-9a-f]{64}", bct.MARKETPLACE_TEMPLATE_SHA256)


def test_the_cache_is_not_basilisks_own(home):
    path = bct.marketplace_template_cache_path()
    assert ".config" not in path.parts and path.name == "cpython_canister_template.wasm"
    assert f"v{bct.MARKETPLACE_TEMPLATE_BASILISK_VERSION}" in path.parts


def test_a_cached_template_with_other_bytes_is_refused(home):
    cached = bct.marketplace_template_cache_path()
    cached.parent.mkdir(parents=True)
    cached.write_bytes(FAKE)
    with pytest.raises(SystemExit, match="not the pinned"):
        bct.ensure_marketplace_template()


def test_a_download_with_other_bytes_is_refused_and_never_cached(home, tmp_path, monkeypatch):
    served = tmp_path / "served.wasm"
    served.write_bytes(FAKE)
    monkeypatch.setattr(bct, "MARKETPLACE_TEMPLATE_URL", served.as_uri())
    with pytest.raises(SystemExit, match="not the pinned"):
        bct.ensure_marketplace_template()
    cached = bct.marketplace_template_cache_path()
    assert not cached.exists() and not cached.with_name(cached.name + ".part").exists()


def test_the_pinned_template_is_downloaded_once_and_named_for_basilisk(home, tmp_path, monkeypatch):
    served = tmp_path / "served.wasm"
    served.write_bytes(FAKE)
    monkeypatch.setattr(bct, "MARKETPLACE_TEMPLATE_URL", served.as_uri())
    monkeypatch.setattr(bct, "MARKETPLACE_TEMPLATE_SHA256", hashlib.sha256(FAKE).hexdigest())
    env = bct.apply_marketplace_template_env({"PATH": "/bin"})
    assert env["BASILISK_TEMPLATE_WASM"] == str(bct.marketplace_template_cache_path())
    assert Path(env["BASILISK_TEMPLATE_WASM"]).read_bytes() == FAKE
    served.unlink()  # a second use reads the cache, checked again
    assert bct.ensure_marketplace_template() == env["BASILISK_TEMPLATE_WASM"]


def test_on_an_empty_cache_the_command_prints_the_path_alone(home, tmp_path, monkeypatch, capsys):
    """The first run downloads; what a shell build reads (stdout) is still the path and nothing else."""
    served = tmp_path / "served.wasm"
    served.write_bytes(FAKE)
    monkeypatch.setattr(bct, "MARKETPLACE_TEMPLATE_URL", served.as_uri())
    monkeypatch.setattr(bct, "MARKETPLACE_TEMPLATE_SHA256", hashlib.sha256(FAKE).hexdigest())
    for run in ("first, downloading", "second, cached"):
        assert bct.main(["marketplace"]) == 0, run
        out = capsys.readouterr()
        assert out.out == f"{bct.marketplace_template_cache_path()}\n", run
    assert Path(out.out.strip()).read_bytes() == FAKE


def test_a_shell_build_stops_unless_the_template_is_a_file():
    for path in ("scripts/up.sh", ".github/workflows/release.yml"):
        text = (REPO_ROOT / path).read_text()
        at = text.index('MARKETPLACE_TEMPLATE="$(python3 scripts/basilisk_cedar_template.py marketplace)"')
        assert '[ -f "$MARKETPLACE_TEMPLATE" ] ||' in text[at:at + 400], path


def test_the_command_prints_nothing_and_fails_when_the_template_does_not_check_out(home):
    cached = bct.marketplace_template_cache_path()
    cached.parent.mkdir(parents=True)
    cached.write_bytes(FAKE)
    proc = subprocess.run([sys.executable, str(REPO_ROOT / "scripts/basilisk_cedar_template.py"), "marketplace"],
                          capture_output=True, text=True, env={"HOME": str(home)})
    assert proc.returncode != 0 and proc.stdout == "" and "not the pinned" in proc.stderr


@pytest.mark.parametrize("path", ["scripts/up.sh", ".github/workflows/release.yml"])
def test_every_shell_build_of_the_marketplace_names_the_pinned_template(path):
    text = (REPO_ROOT / path).read_text()
    builds = [m.start() for m in re.finditer(r"-m basilisk marketplace_backend", text)]
    assert builds
    for at in builds:
        before = text[max(0, at - 800):at]
        assert 'MARKETPLACE_TEMPLATE="$(python3 scripts/basilisk_cedar_template.py marketplace)"' in before
        assert 'BASILISK_TEMPLATE_WASM="$MARKETPLACE_TEMPLATE"' in before


def test_the_candid_script_builds_on_the_pinned_template():
    text = (REPO_ROOT / "scripts/marketplace_candid.py").read_text()
    assert "apply_marketplace_template_env()" in text
