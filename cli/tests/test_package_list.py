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


def test_package_files_returns_what_it_wrote_with_the_digest_a_realm_computes(source, tmp_path):
    from realms.cli import package_digest as pd

    out = tmp_path / "out"
    record = extension.publish_extension_command(None, str(source), out_dir=str(out))
    assert {k: record[k] for k in ("namespace", "id", "version")} == {"namespace": "ext/hello/1.0.0", "id": "hello",
                                                                      "version": "1.0.0"}
    written = {path: str(out / path) for path in FILES}
    assert record["digest"] == pd.digest_of_published(written) == extension.checkout_package_digest(str(source))[2]


def nothing_written(out):
    return not out.exists() or not any(out.rglob("*"))


@pytest.mark.parametrize("linked", ["manifest.json", "backend", "backend/entry.py", "screenshots/card.png"])
def test_a_symbolic_link_in_the_package_stops_it_before_anything_is_written(source, tmp_path, linked):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    manifest = {"id": "hello", "version": "1.0.0", "screenshots": ["screenshots/card.png"]}
    (source / "manifest.json").write_text(json.dumps(manifest))
    (source / "screenshots").mkdir()
    (source / "screenshots" / "card.png").write_bytes(b"png")
    target = source / linked
    moved = elsewhere / target.name
    target.rename(moved)
    target.symlink_to(moved, target_is_directory=moved.is_dir())
    out = tmp_path / "out"
    with pytest.raises(typer.Exit):
        extension.publish_extension_command(None, str(source), out_dir=str(out))
    assert nothing_written(out)
    with patch.object(extension, "_upload_one_file", return_value="uploaded") as upload, patch.object(
            extension, "_fetch_namespace_hashes", return_value={}):
        with pytest.raises(typer.Exit):
            extension.publish_extension_command("registry", str(source))
    upload.assert_not_called()


def test_a_bundle_named_by_a_symbolic_link_stops_it(source, tmp_path):
    real = tmp_path / "real.js"
    real.write_text("x")
    (tmp_path / "bundle.js").symlink_to(real)
    out = tmp_path / "out"
    with pytest.raises(typer.Exit):
        extension.publish_extension_command(None, str(source), out_dir=str(out), bundle_path=str(tmp_path / "bundle.js"))
    assert nothing_written(out)


@pytest.mark.parametrize("name", ["a b.js", "é.js", "a%20b.js", "a#b.js"])
def test_a_path_a_realms_list_refuses_stops_it_before_anything_is_written_naming_the_file(source, tmp_path, capsys, name):
    (source / "frontend-rt" / "dist" / name).write_text("x")
    out = tmp_path / "out"
    with pytest.raises(typer.Exit):
        extension.publish_extension_command(None, str(source), out_dir=str(out))
    assert nothing_written(out) and name in capsys.readouterr().out


def test_package_files_writes_through_no_symbolic_link_in_its_folder(source, tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    out = tmp_path / "out"
    out.mkdir()
    (out / "frontend").symlink_to(elsewhere, target_is_directory=True)
    with pytest.raises(typer.Exit):
        extension.publish_extension_command(None, str(source), out_dir=str(out))
    assert not any(elsewhere.rglob("*")) and not (out / "manifest.json").exists()
