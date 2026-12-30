"""A package file's path names one file in one way only, as a realm takes it (api.extensions.package_path): the digest's
text has a line per file with its path and a tab, so the tool refuses, where it computes a digest and where it
publishes, the paths a realm refuses, naming the file."""

import hashlib
import json
from unittest.mock import patch

import pytest
import typer

from realms.cli import package_digest as pd
from realms.cli.commands import extension

ODD = ["frontend/a\tb.js", "frontend/a\nb.js", "", "/frontend/a.js", "frontend/a.js/", "frontend//a.js",
       "frontend/./a.js", "frontend/../manifest.json", ".", "..", "frontend/\x7fa.js", "frontend/\x85a.js",
       "frontend/\ud800.js"]


@pytest.mark.parametrize("path", ODD)
def test_a_digest_over_a_path_a_realm_does_not_take_is_refused_naming_it(path):
    with pytest.raises(ValueError, match="is a file path a realm does not take") as refused:
        pd.package_digest({"manifest.json": b"{}", path: b"x"})
    assert repr(path)[:20] in str(refused.value)


def test_two_packages_whose_lines_would_read_the_same_are_never_hashed():
    """With a tab and a line break in its path, one file's line spells the lines of two."""
    two = {"manifest.json": b"{}", "frontend/a.js": b"x", "frontend/b.js": b"y"}
    spelled = f"frontend/a.js\t{hashlib.sha256(b'x').hexdigest()}\nfrontend/b.js"
    assert pd.package_digest(two).startswith("sha256:")
    with pytest.raises(ValueError, match="a realm does not take"):
        pd.package_digest({"manifest.json": b"{}", spelled: b"y"})


@pytest.mark.parametrize("path", ["frontend/assets/a b.js", "frontend/é.js", "backend/entry.py", "manifest.json"])
def test_a_path_a_realm_takes_is_hashed(path):
    assert pd.package_digest({"manifest.json": b"{}", path: b"x"}).startswith("sha256:")


def test_a_registry_that_lists_a_path_a_realm_does_not_take_gives_no_digest():
    def call(method, payload):
        if method == "list_files":
            return [{"path": "manifest.json"}, {"path": "frontend/a\tb.js"}]
        return {"content_b64": "e30=", "eof": True}  # {}

    with pytest.raises(ValueError, match="a realm does not take"):
        pd.registry_package_digest(call, "ext/board/1.0.0")


def test_a_publish_with_a_path_a_realm_does_not_take_uploads_nothing(tmp_path):
    (tmp_path / "manifest.json").write_text(json.dumps({"id": "board", "version": "1.0.0"}))
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend" / "entry.py").write_text("x = 1\n")
    (tmp_path / "backend" / "a\tb.py").write_text("y = 2\n")
    with patch.object(extension, "_fetch_namespace_hashes", return_value={}), \
            patch.object(extension, "_upload_one_file", return_value="uploaded") as upload:
        with pytest.raises(typer.Exit):
            extension.publish_extension_command("reg", str(tmp_path), network="local")
    upload.assert_not_called()
