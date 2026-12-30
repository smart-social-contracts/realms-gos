"""What a publish uploads from a folder: never a dot folder or dot file (.git, .venv, .env), never through a symbolic
link (a link stops the publish), and a codex only from its manifest unless a checkout's own publish asks otherwise."""

import json
import os

import pytest
import typer

from realms.cli.commands import extension as ext


def _tree(root):
    """A package folder with what must not ship next to what must."""
    for rel, text in {
        "manifest.json": json.dumps({"id": "demo", "version": "1.0.0"}),
        "prompts/system.md": "be kind",
        "backend/__init__.py": "",
        "backend/data.json": "{}",
        ".git/config": "[remote] url = https://token@example.invalid",
        ".git/objects/ab/cdef": "blob",
        ".venv/lib/site.py": "import os",
        "backend/.env": "TOKEN=x",
        "backend/.cache/x.json": "{}",
    }.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


def test_dot_folders_and_dot_files_are_never_uploaded(tmp_path):
    names = sorted(rel for rel, _ in ext.publishable_files(str(_tree(tmp_path))))
    assert names == ["backend/__init__.py", "backend/data.json", "manifest.json", "prompts/system.md"]


@pytest.mark.parametrize("link", ["file", "folder"])
def test_a_symbolic_link_below_the_folder_stops_the_publish(tmp_path, link):
    root = _tree(tmp_path / "pkg")
    secret = tmp_path / "outside"
    secret.mkdir()
    (secret / "id_ed25519.json").write_text("{}")
    if link == "file":
        os.symlink(secret / "id_ed25519.json", root / "backend" / "x.json")
    else:
        os.symlink(secret, root / "backend" / "more")
    with pytest.raises(typer.Exit):
        ext.publishable_files(str(root))
    with pytest.raises(typer.Exit):
        ext.extension_uploads(str(root), {"id": "demo", "version": "1.0.0"}, "demo")


def _uploads(monkeypatch):
    sent = []
    monkeypatch.setattr(ext, "_fetch_namespace_hashes", lambda *a, **k: {})
    monkeypatch.setattr(ext, "_upload_one_file", lambda reg, ns, rel, local, *a, **k: sent.append(rel) or "uploaded")
    monkeypatch.setattr(ext, "_publish_namespace", lambda *a, **k: True)
    return sent


def test_publish_assistant_uploads_no_dot_folder(tmp_path, monkeypatch):
    sent = _uploads(monkeypatch)
    ext.publish_assistant_command("reg", str(_tree(tmp_path)), network="local")
    assert sorted(sent) == ["backend/__init__.py", "backend/data.json", "manifest.json", "prompts/system.md"]


def test_a_codex_is_published_from_its_manifest_and_a_checkouts_own_publish_may_go_without(tmp_path, monkeypatch):
    sent = _uploads(monkeypatch)
    folder = tmp_path / "common"
    folder.mkdir()
    (folder / "__init__.py").write_text("")
    (folder / ".git").mkdir()
    (folder / ".git" / "hooks.json").write_text("{}")
    with pytest.raises(typer.Exit):
        ext.publish_codex_command("reg", str(folder), network="local")
    assert sent == []
    ext.publish_codex_command("reg", str(folder), network="local", without_manifest=True)
    assert sorted(sent) == ["__init__.py", "manifest.json"]
