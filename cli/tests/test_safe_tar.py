"""Release archives are extracted so that nothing in them lands outside the folder they are extracted into: at
``realms new --deploy-mode standalone``, ``realms local`` and scripts/fetch_gos_artifacts.py alike."""

import importlib.util
import io
import os
import sys
import tarfile
from pathlib import Path

import pytest
import typer

import realms
from realms.cli.commands import local, new

SCRIPTS = (Path(realms.__file__).parent / "scripts").resolve()


@pytest.fixture
def safe_tar():
    from realms.scripts import safe_tar

    return safe_tar


def _tar(path: Path, members) -> Path:
    """members: (name, kind, data): kind "file", "dir", "symlink" (data = target) or "fifo"."""
    with tarfile.open(path, "w:gz") as tar:
        for name, kind, data in members:
            info = tarfile.TarInfo(name)
            if kind == "file":
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
            elif kind == "dir":
                info.type, info.mode = tarfile.DIRTYPE, 0o755
                tar.addfile(info)
            elif kind == "symlink":
                info.type, info.linkname = tarfile.SYMTYPE, data
                tar.addfile(info)
            elif kind == "hardlink":
                info.type, info.linkname = tarfile.LNKTYPE, data
                tar.addfile(info)
            elif kind == "fifo":
                info.type = tarfile.FIFOTYPE
                tar.addfile(info)
    return path


HOSTILE = {
    "parent": [("index.html", "file", b"<html>"), ("../escaped.txt", "file", b"x")],
    "absolute": [("index.html", "file", b"<html>"), ("/tmp/realms-safe-tar-absolute.txt", "file", b"x")],
    "link out": [("index.html", "file", b"<html>"), ("out", "symlink", "../../"), ("out/escaped.txt", "file", b"x")],
    "absolute link": [("index.html", "file", b"<html>"), ("home", "symlink", str(Path.home()))],
    "device": [("index.html", "file", b"<html>"), ("pipe", "fifo", None)],
    "through a link": [("index.html", "file", b"<html>"), ("inner", "dir", None), ("sub", "symlink", "inner"),
                       ("sub/x.txt", "file", b"x")],
    "hard link out": [("index.html", "file", b"<html>"), ("hard", "hardlink", "../outside.txt")],
    "symlink chain": [("index.html", "file", b"<html>"), ("a", "dir", None), ("a/x", "symlink", ".."),
                      ("leak", "symlink", "a/x/../outside/file.txt")],
    "hard link through a symlink": [("index.html", "file", b"<html>"), ("a", "dir", None), ("a/x", "symlink", ".."),
                                    ("leak", "hardlink", "a/x/../outside/file.txt")],
    "hard link onto a symlink": [("index.html", "file", b"<html>"), ("up", "symlink", "."),
                                 ("leak", "hardlink", "up")],
}


def _nothing_outside(base: Path, inside: Path) -> None:
    outside = [p for p in base.rglob("*")
               if inside not in p.parents and p != inside and p not in inside.parents and p.name != "a.tar.gz"]
    assert outside == [], outside
    assert not Path("/tmp/realms-safe-tar-absolute.txt").exists()


@pytest.mark.parametrize("filters", [True, False], ids=["tar filter", "no filter"])
@pytest.mark.parametrize("kind", sorted(HOSTILE))
def test_an_archive_with_a_member_that_would_land_outside_is_refused_and_nothing_is_written(tmp_path, monkeypatch,
                                                                                            kind, filters, safe_tar):
    monkeypatch.setattr(safe_tar, "HAS_FILTERS", filters and hasattr(tarfile, "tar_filter"))
    archive = _tar(tmp_path / "a.tar.gz", HOSTILE[kind])
    dest = tmp_path / "x" / "y" / "dest"
    with pytest.raises(safe_tar.UnsafeArchive):
        safe_tar.extract_tar(archive, dest)
    assert not (dest / "index.html").exists()  # checked before anything is written
    _nothing_outside(tmp_path, dest)


@pytest.mark.parametrize("filters", [True, False], ids=["tar filter", "no filter"])
def test_a_plain_archive_is_extracted(tmp_path, monkeypatch, filters, safe_tar):
    monkeypatch.setattr(safe_tar, "HAS_FILTERS", filters and hasattr(tarfile, "tar_filter"))
    archive = _tar(tmp_path / "a.tar.gz", [("dist", "dir", None), ("dist/index.html", "file", b"<html>"),
                                           ("dist/app.js", "file", b"1")])
    safe_tar.extract_tar(archive, tmp_path / "dest")
    assert (tmp_path / "dest/dist/index.html").read_bytes() == b"<html>"


@pytest.mark.parametrize("filters", [True, False], ids=["tar filter", "no filter"])
def test_a_link_that_stays_inside_is_kept_as_realms_extensions_has_them(tmp_path, monkeypatch, filters, safe_tar):
    monkeypatch.setattr(safe_tar, "HAS_FILTERS", filters and hasattr(tarfile, "tar_filter"))
    top = "realms-extensions-abc/extensions"
    archive = _tar(tmp_path / "a.tar.gz", [
        (f"{top}/_shared/testing/e2e/run-e2e-tests.sh", "file", b"echo"),
        (f"{top}/admin_dashboard/tests/e2e/run-e2e-tests.sh", "symlink", "../../../_shared/testing/e2e/run-e2e-tests.sh"),
    ])
    safe_tar.extract_tar(archive, tmp_path / "dest")
    link = tmp_path / "dest" / top / "admin_dashboard/tests/e2e/run-e2e-tests.sh"
    assert link.is_symlink() and link.read_bytes() == b"echo"


def test_realms_new_refuses_a_hostile_frontend_archive(tmp_path):
    archive = _tar(tmp_path / "a.tar.gz", HOSTILE["link out"])
    dest = tmp_path / "x" / "y" / "dest"
    with pytest.raises(new.StageError, match="Refusing a.tar.gz"):
        new._extract_frontend_archive(archive, dest)
    _nothing_outside(tmp_path, dest)


def test_realms_local_refuses_a_hostile_frontend_archive(tmp_path):
    archive = _tar(tmp_path / "a.tar.gz", HOSTILE["parent"])
    dest = tmp_path / "x" / "y" / "dest"
    with pytest.raises(typer.Exit):
        local._extract_frontend(archive, dest)
    _nothing_outside(tmp_path, dest)


def test_fetch_gos_artifacts_refuses_a_hostile_frontend_archive(tmp_path, monkeypatch):
    sys.path.insert(0, str(SCRIPTS))
    try:
        spec = importlib.util.spec_from_file_location("fetch_gos_artifacts_under_test", SCRIPTS / "fetch_gos_artifacts.py")
        fetch = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fetch)
    finally:
        sys.path.remove(str(SCRIPTS))
    hostile = _tar(tmp_path / "hostile.tar.gz", HOSTILE["parent"])
    monkeypatch.setattr(fetch, "REPO_ROOT", tmp_path / "repo")
    monkeypatch.setattr(fetch, "_download", lambda url, dest: (dest.parent.mkdir(parents=True, exist_ok=True),
                                                              dest.write_bytes(hostile.read_bytes())))
    dist = tmp_path / "repo" / ".external-assets" / "fe" / "dist"
    with pytest.raises(SystemExit, match="refusing"):
        fetch._extract_frontend_tarball("fe.tar.gz", dist, "https://example.invalid")
    assert not (tmp_path / "repo" / ".external-assets" / "fe" / "escaped.txt").exists()
    assert not any(p.name == "escaped.txt" for p in tmp_path.rglob("*"))
    assert os.path.isdir(dist)
