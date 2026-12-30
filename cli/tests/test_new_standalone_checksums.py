"""`realms new --deploy-mode standalone` installs a release's realm only when both files are the ones the release's
checksums-<tag>.txt lists, and asks with the release it resolved."""

import hashlib
import io
from unittest.mock import patch

import pytest
import typer

from realms.cli import release_assets
from realms.cli.commands import new
from realms.cli.commands.new import StageError, deploy_standalone_realm, new_command

TAG = "v0.8.3"
BACKEND, FRONTEND = b"\0asm" + b"b" * 200, b"frontend-tarball" * 20


def _listing(**override):
    sums = {f"realm-backend-{TAG}.wasm.gz": hashlib.sha256(BACKEND).hexdigest(),
            f"realm-frontend-{TAG}.tar.gz": hashlib.sha256(FRONTEND).hexdigest(),
            f"realms_gos-0.8.3.tar.gz": "ab" * 32}
    sums.update(override)
    return "".join(f"{v}  {k}\n" for k, v in sums.items() if v is not None)


@pytest.fixture
def release(monkeypatch, tmp_path):
    """The release as GitHub would serve it, and what got installed."""
    state = {"checksums": _listing(), "installed": []}

    def urlopen(url, timeout=None):
        assert url.endswith(f"/{TAG}/checksums-{TAG}.txt"), url
        if isinstance(state["checksums"], Exception):
            raise state["checksums"]
        return io.BytesIO(state["checksums"].encode())

    def download(url, dest):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(BACKEND if "realm-backend" in url else FRONTEND)
        return dest

    monkeypatch.setattr(new.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(new, "_download_release_file", download)
    monkeypatch.setattr(new, "_extract_frontend_archive", lambda archive, dest: dest)
    monkeypatch.setattr(new, "_install_standalone",
                        lambda work, wasm, dist, **kw: state["installed"].append(wasm.read_bytes()) or ("b", "f"))
    monkeypatch.setattr(new.tempfile, "mkdtemp", lambda prefix="": str(tmp_path / "work"))
    (tmp_path / "work").mkdir()
    return state


def test_both_files_listed_with_their_sha256_are_installed(release):
    assert deploy_standalone_realm(version=TAG, network="demo", identity="alice", slug="acme") == ("b", "f")
    assert release["installed"] == [BACKEND]


@pytest.mark.parametrize("change", [
    {f"realm-backend-{TAG}.wasm.gz": "cd" * 32},
    {f"realm-frontend-{TAG}.tar.gz": "cd" * 32},
    {f"realm-backend-{TAG}.wasm.gz": None},
    {f"realm-frontend-{TAG}.tar.gz": None},
], ids=["backend differs", "frontend differs", "backend not listed", "frontend not listed"])
def test_a_file_that_differs_from_the_list_or_is_not_on_it_installs_nothing(release, change):
    release["checksums"] = _listing(**change)
    with pytest.raises(StageError, match="nothing was installed"):
        deploy_standalone_realm(version=TAG, network="demo", identity="alice", slug="acme")
    assert release["installed"] == []


@pytest.mark.parametrize("listing", [OSError("404"), "", "not a checksums file\n"], ids=["unreadable", "empty", "junk"])
def test_a_list_that_cannot_be_read_installs_nothing(release, listing):
    release["checksums"] = listing
    with pytest.raises(StageError, match="nothing was installed"):
        deploy_standalone_realm(version=TAG, network="demo", identity="alice", slug="acme")
    assert release["installed"] == []


@patch("realms.cli.commands.new.deploy_standalone_realm")
@patch("realms.cli.commands.new.resolve_identity_principal", return_value="aaaaa-aaaaa-aaaaa-aaaaa-aaa")
@patch("realms.cli.commands.new.assert_identity_is_ii_linked")
def test_the_confirmation_shows_the_release_latest_resolves_to_and_that_release_is_the_one_deployed(
        _linked, _principal, mock_deploy, monkeypatch, capsys):
    monkeypatch.setattr(release_assets, "latest_tag", lambda **_: TAG)
    monkeypatch.setattr(typer, "confirm", lambda *a, **k: False)
    with pytest.raises(typer.Exit):
        new_command(spec_file=None, identity="alice", network="demo", name="Acme Realm", slug="acme", codex="agora",
                    deploy_mode="standalone", version="latest")
    assert f"(release {TAG})" in capsys.readouterr().out
    mock_deploy.assert_not_called()
    monkeypatch.setattr(typer, "confirm", lambda *a, **k: True)
    mock_deploy.side_effect = StageError("deploy", "stop here")
    with pytest.raises((typer.Exit, SystemExit, StageError)):
        new_command(spec_file=None, identity="alice", network="demo", name="Acme Realm", slug="acme", codex="agora",
                    deploy_mode="standalone", version="latest")
    assert mock_deploy.call_args.kwargs["version"] == TAG
