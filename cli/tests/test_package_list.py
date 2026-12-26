"""``realms extension publish`` and ``package-files`` give a package its list, realms-package.json, which a realm installs
it by; the realm reads what they write."""

import hashlib
import json
from pathlib import Path
from unittest.mock import patch

import pytest
import typer

from realms.cli.commands import extension

BACKEND = str(Path(__file__).parents[2] / "src" / "realm_backend")
FILES = {"manifest.json", "backend/entry.py", "frontend/dist/index.html"}


@pytest.fixture
def source(tmp_path):
    folder = tmp_path / "hello"
    for path, text in {"manifest.json": '{"id": "hello", "version": "1.0.0"}', "backend/entry.py": "x = 1\n",
                       "frontend-rt/dist/index.html": "<html></html>"}.items():
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_text(text)
    return folder


def write(source, out):
    extension.publish_extension_command(None, str(source), out_dir=str(out))
    return json.loads((out / "realms-package.json").read_text())


def test_package_files_writes_the_installed_layout_and_a_list_that_pins_it(source, tmp_path):
    out = tmp_path / "out"
    listed = write(source, out)
    assert {f["path"] for f in listed["files"]} == FILES
    for f in listed["files"]:
        body = (out / f["path"]).read_bytes()
        assert (f["sha256"], f["size"]) == (hashlib.sha256(body).hexdigest(), len(body))


def test_the_realm_reads_the_list(source, tmp_path):
    write(source, tmp_path / "out")
    text = (tmp_path / "out" / "realms-package.json").read_text()
    kind = next(line for line in Path(BACKEND, "core", "packages.py").read_text().splitlines() if line.startswith("KIND"))
    assert json.loads(text)["kind"] == kind.split('"')[1]


def published(source, results):
    sent = []

    def upload(registry, namespace, path, local, *args, **kwargs):
        sent.append((path, Path(local).read_bytes()))
        return results(path)

    with patch.object(extension, "_upload_one_file", upload), patch.object(
            extension, "_fetch_namespace_hashes", return_value={}), patch.object(
            extension, "_publish_namespace", return_value=True):
        extension.publish_extension_command("registry", str(source))
    return sent


def test_publish_uploads_the_list_last(source):
    sent = published(source, lambda path: "uploaded")
    assert sent[-1][0] == "realms-package.json"
    assert {f["path"] for f in json.loads(sent[-1][1])["files"]} == FILES


def test_a_version_already_in_the_registry_gets_no_list_which_would_void_its_approval(source):
    assert "realms-package.json" not in [path for path, _ in published(source, lambda path: "skipped")]


def test_a_failed_upload_leaves_no_list(source):
    with pytest.raises(typer.Exit):
        published(source, lambda path: "failed")
