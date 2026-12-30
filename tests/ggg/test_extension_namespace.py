"""An extension's install names its package by ``ext/<extension>/<version>``, which is also where the realm keeps its
frontend's files: ``extension`` is one part of that namespace (letters, digits, '_', '-' and '.', starting with a letter
or a digit) and ``version`` a semver version, so the two name the extension's own folder and no other."""
import pytest

import world
from kit import call


@pytest.mark.parametrize("extension,version,refused", [
    ("../board", "1.0.0", "extension is an id"), ("a/b", "1.0.0", "extension is an id"),
    (".", "1.0.0", "extension is an id"), ("", "1.0.0", "extension is an id"), ("-board", "1.0.0", "extension is an id"),
    ("board", "1.0.0/../x", "version is semver"), ("board", "1.0", "version is semver"),
    ("board", "latest", "version is semver"), ("board", "", "version is semver"),
])
def test_an_install_names_an_extension_id_and_a_semver_version(extension, version, refused):
    world.build()
    out = call("extension_install", "ctl", extension=extension, version=version)
    assert not out["ok"] and out["kind"] == "invalid_argument" and refused in out["error"], out


@pytest.mark.parametrize("extension,version", [("board", "1.0.0"), ("task_monitor", "1.0.4"), ("a.b-c", "2.0.0-rc.1")])
def test_an_extension_id_and_a_semver_version_pass_the_check(extension, version):
    world.build()
    out = call("extension_install", "ctl", extension=extension, version=version)
    assert "extension is an id" not in str(out.get("error")) and "version is semver" not in str(out.get("error"))
