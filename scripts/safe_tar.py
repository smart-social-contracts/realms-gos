"""Extract a tar archive so that nothing in it lands outside the folder it is extracted into.

Standard library only, so that scripts run on their own (``python3 scripts/fetch_gos_artifacts.py``) and the CLI
(``from realms.scripts.safe_tar import extract_tar``) share it.

The members are checked here on every Python before anything is written. tarfile's own "data" filter is not used
for that: in the backports before 3.10.13, 3.11.5 and 3.12 (CPython gh-107845) it resolves a link's target from the
top of the folder instead of from the link's own folder, and so refuses links that stay inside (realms-extensions
has two). Where tarfile has filters, its "tar" filter still tidies the modes.
"""

from __future__ import annotations

import posixpath
import tarfile
from pathlib import Path

HAS_FILTERS = hasattr(tarfile, "tar_filter")


class UnsafeArchive(ValueError):
    """A member that would land outside the folder, a link out of it, or a device or other special file."""


def _inside(name: str) -> str:
    """``name`` normalised, or UnsafeArchive when it is absolute or goes up out of the folder."""
    if name.startswith(("/", "\\")) or (len(name) > 1 and name[1] == ":"):
        raise UnsafeArchive(f"{name}: an absolute path")
    norm = posixpath.normpath(name.replace("\\", "/"))
    if norm == ".." or norm.startswith("../"):
        raise UnsafeArchive(f"{name}: goes up out of the folder")
    return norm


def check_members(members: list) -> None:
    """Plain files and folders inside the folder; links whose target, read from the link's own folder, stays inside;
    no member written through a link; nothing else."""
    links = set()
    for m in members:
        name = _inside(m.name)
        if any(name == link or name.startswith(link + "/") for link in links):
            raise UnsafeArchive(f"{m.name}: written through the link {next(l for l in links if name.startswith(l))}")
        if m.issym():
            if m.linkname.startswith(("/", "\\")):
                raise UnsafeArchive(f"{m.name}: links to the absolute path {m.linkname}")
            _inside(posixpath.join(posixpath.dirname(name), m.linkname))
            links.add(name)
        elif m.islnk():
            _inside(m.linkname)
            links.add(name)
        elif not (m.isfile() or m.isdir()):
            raise UnsafeArchive(f"{m.name}: a device or other special file")


def _tidy_mode(m: tarfile.TarInfo) -> tarfile.TarInfo:
    """As tarfile's "tar" filter does: no setuid, setgid or sticky bit, no group or other write."""
    if m.mode is not None:
        m.mode &= 0o755
        m.mode |= 0o700 if m.isdir() else 0o600
    return m


def extract_tar(archive, dest) -> Path:
    """Extract ``archive`` (any compression tarfile reads) into ``dest``, which is created if needed. An archive
    with any member check_members refuses raises UnsafeArchive, and nothing of it is written."""
    root = Path(dest)
    root.mkdir(parents=True, exist_ok=True)
    root = root.resolve()
    with tarfile.open(archive) as tar:
        members = tar.getmembers()
        check_members(members)
        members = [_tidy_mode(m) for m in members]
        if HAS_FILTERS:
            try:
                tar.extractall(root, members=members, filter="tar")
            except tarfile.FilterError as exc:
                raise UnsafeArchive(str(exc)) from exc
        else:
            tar.extractall(root, members=members)
    return root
