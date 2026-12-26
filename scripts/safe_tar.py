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


def _parts(path: str) -> list:
    """The parts of a path, without empty ones and ".": ``a/./b//c`` is a, b, c."""
    return [p for p in path.replace("\\", "/").split("/") if p not in ("", ".")]


def check_members(members: list) -> None:
    """Plain files and folders inside the folder, and links that keep it so:

    - a symbolic link's target is relative, has ".." only at its start (never after another part, which could be a
      link that leads elsewhere), and, read from the link's own folder, stays inside;
    - a hard link's target, read from the top of the folder, has no ".." and goes through no symbolic link;
    - no member is written through a symbolic link, so a link's own folder is always a real one.

    Each link then stays inside on its own, and so does any chain of them. Nothing else is taken."""
    symlinks = {_inside(m.name) for m in members if m.issym()}

    def through(path: str):
        return next((link for link in symlinks if path == link or path.startswith(link + "/")), None)

    for m in members:
        name = _inside(m.name)
        via = next((link for link in symlinks if name.startswith(link + "/")), None)
        if via:
            raise UnsafeArchive(f"{m.name}: written through the link {via}")
        if m.issym():
            target = m.linkname
            if target.startswith(("/", "\\")):
                raise UnsafeArchive(f"{m.name}: links to the absolute path {target}")
            seen = False
            for part in _parts(target):
                if part != "..":
                    seen = True
                elif seen:
                    raise UnsafeArchive(f"{m.name}: links to {target}, which goes up after a folder")
            _inside(posixpath.join(posixpath.dirname(name), target))
        elif m.islnk():
            target = m.linkname
            if target.startswith(("/", "\\")) or ".." in _parts(target):
                raise UnsafeArchive(f"{m.name}: a hard link to {target}, which is not a path from the top down")
            link = through(_inside(target))
            if link:
                raise UnsafeArchive(f"{m.name}: a hard link to {target}, through the link {link}")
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
