"""The list of the packages of a release (packages.lock.json): built from the checkout with the digest a realm's
install computes, read with the installer's rules, published with the release, and used by the tools that install."""

import json
from pathlib import Path
from unittest.mock import patch

import pytest
import typer

from realms.cli import package_digest as pd
from realms.cli.commands import files

DIGEST = "sha256:" + "ab" * 32


def checkout(root: Path, codex_deps=("voting",)):
    """A checkout with one codex (lex, depending on ``codex_deps``) and one extension (voting)."""
    lex = root / "codices" / "codices" / "lex"
    (lex / "backend").mkdir(parents=True)
    (lex / "manifest.json").write_text(json.dumps({"id": "lex", "kind": "codex", "version": "1.0.0",
                                                  "dependencies": list(codex_deps)}))
    (lex / "backend" / "hooks.py").write_text("def init(): pass\n")
    (lex / "frontend").mkdir()
    (lex / "frontend" / "ignored.js").write_text("x")  # a codex install takes no frontend file
    voting = root / "extensions" / "extensions" / "voting"
    (voting / "backend").mkdir(parents=True)
    (voting / "manifest.json").write_text(json.dumps({"name": "voting", "version": "2.1.0", "backend": True}))
    (voting / "backend" / "entry.py").write_text("x = 1\n")
    (root / "extensions" / "extensions" / "_shared").mkdir()  # not a package
    return root


def written(tmp_path, version="0.8.4", **kw):
    root = checkout(tmp_path / "repo", **kw)
    out = tmp_path / "packages.lock.json"
    with patch.object(files, "_find_project_root", return_value=root):
        files.files_lock_command(version, str(out))
    return root, out


def test_the_command_writes_a_list_the_installers_rules_read(tmp_path):
    root, out = written(tmp_path)
    listed = pd.read_lock(out.read_bytes(), "0.8.4")
    lex = {"manifest.json": (root / "codices/codices/lex/manifest.json").read_bytes(),
           "backend/hooks.py": (root / "codices/codices/lex/backend/hooks.py").read_bytes()}
    voting = {"manifest.json": (root / "extensions/extensions/voting/manifest.json").read_bytes(),
              "backend/entry.py": (root / "extensions/extensions/voting/backend/entry.py").read_bytes()}
    assert listed == {"lex": {"kind": "codex", "version": "1.0.0", "digest": pd.package_digest(lex)},
                      "voting": {"kind": "extension", "version": "2.1.0", "digest": pd.package_digest(voting)}}
    lock = json.loads(out.read_text())
    assert lock["format"] == "realms-gos/packages-lock 1" and lock["gos_version"] == "0.8.4"
    assert len(out.read_bytes()) <= pd.LOCK_MAX


def test_main_is_a_version_like_any_other(tmp_path):
    _, out = written(tmp_path, version="main")
    assert json.loads(out.read_text())["gos_version"] == "main"


def test_a_version_with_a_leading_v_or_a_missing_dependency_writes_nothing(tmp_path):
    with pytest.raises(typer.Exit):
        written(tmp_path / "a", version="v0.8.4")
    with pytest.raises(typer.Exit):
        written(tmp_path / "b", codex_deps=("voting", "land_registry"))
    assert not (tmp_path / "a" / "packages.lock.json").exists() and not (tmp_path / "b" / "packages.lock.json").exists()


def lock_of(packages, **top):
    return json.dumps({"format": pd.LOCK_FORMAT, "gos_version": "0.8.4", "packages": packages, **top}).encode()


ENTRY = {"id": "voting", "kind": "extension", "version": "2.1.0", "digest": DIGEST}


@pytest.mark.parametrize("data, refused", [
    (lock_of([ENTRY, ENTRY]), "names voting twice"),
    (lock_of([{**ENTRY, "kind": "theme"}]), "is not codex or extension"),
    (lock_of([{**ENTRY, "version": ""}]), "the version is empty"),
    (lock_of([{**ENTRY, "digest": "sha256:" + "AB" * 32}]), "64 lowercase hex digits"),
    (lock_of([{**ENTRY, "digest": "ab" * 32}]), "64 lowercase hex digits"),
    (lock_of([ENTRY], format="realms-gos/packages-lock 2"), "format"),
    (lock_of([{**ENTRY, "id": ""}]), "has no id"),
    (lock_of([ENTRY], pad="x" * pd.LOCK_MAX), "more than"),
    (b"[]", "format"),
    (b"not json", "not JSON"),
])
def test_the_reader_refuses_what_the_installer_refuses(data, refused):
    with pytest.raises(ValueError, match=refused):
        pd.read_lock(data)


def test_the_reader_ignores_unknown_keys_and_checks_the_version_it_is_asked_for():
    data = lock_of([{**ENTRY, "size": 5}], note="x")
    assert pd.read_lock(data, "0.8.4") == {"voting": {"kind": "extension", "version": "2.1.0", "digest": DIGEST}}
    with pytest.raises(ValueError, match="not '0.8.5'"):
        pd.read_lock(data, "0.8.5")


def test_publish_with_the_list_refuses_a_package_whose_digest_is_not_listed(tmp_path):
    root, out = written(tmp_path)
    listed = json.loads(out.read_text())
    listed["packages"][1]["digest"] = DIGEST  # voting, as a rebuild elsewhere could make it
    out.write_text(json.dumps(listed))
    published = {"id": "voting", "version": "2.1.0", "digest": pd.read_lock(
        json.dumps(json.loads((tmp_path / "packages.lock.json").read_text())).encode())["voting"]["digest"]}
    with patch.object(files, "_find_project_root", return_value=root), \
         patch.object(files, "_resolve_registry", return_value="reg"), \
         patch.object(files, "publish_codex_command", return_value={"id": "lex", "version": "1.0.0",
                                                                    "digest": listed["packages"][0]["digest"]}), \
         patch.object(files, "publish_extension_command", return_value={**published, "digest": "sha256:" + "0" * 64}):
        with pytest.raises(typer.Exit):
            files.files_publish_command("local", lock=str(out), extensions_only=True)


def test_publish_release_uploads_the_list_and_sends_its_sha256_to_the_catalog(tmp_path):
    _, out = written(tmp_path)
    uploads, calls = [], []
    with patch.object(files, "_resolve_registry", return_value="reg"), \
         patch.object(files, "_fetch_namespace_hashes", return_value={}), \
         patch.object(files, "_upload_one_file", side_effect=lambda r, ns, path, local, *a: uploads.append(
             (ns, path, Path(local).read_bytes())) or "uploaded"), \
         patch.object(files, "_publish_namespace", return_value=True), \
         patch.object(files, "_dfx_call", side_effect=lambda c, m, arg, *a, **k: calls.append((c, m, arg)) or "ok"):
        files.files_publish_release_command("local", "realm", "0.8.4", packages_lock=str(out), registry_backend="rb")
    assert uploads == [("release/0.8.4", "packages.lock.json", out.read_bytes())]
    [(canister, method, arg)] = calls
    sent = json.loads(json.loads(arg[1:-1]))
    import hashlib

    assert (canister, method) == ("rb", "publish_version")
    assert sent["packages_lock_sha256"] == hashlib.sha256(out.read_bytes()).hexdigest()


def test_publish_release_refuses_a_list_for_a_version_with_a_v_or_of_another_version(tmp_path):
    _, out = written(tmp_path)
    with patch.object(files, "_resolve_registry", return_value="reg"):
        with pytest.raises(typer.BadParameter, match="no leading v"):
            files.files_publish_release_command("local", "realm", "v0.8.4", packages_lock=str(out))
        with pytest.raises(typer.BadParameter, match="not '0.8.5'"):
            files.files_publish_release_command("local", "realm", "0.8.5", packages_lock=str(out))


def test_realms_new_installs_the_listed_version_and_compares_with_the_listed_digest():
    from realms.cli.commands import new

    listed = {"agora": {"kind": "codex", "version": "1.0.0", "digest": DIGEST}}
    with patch.object(new, "_require_checksum_checks"), patch.object(new, "_release_list", return_value=listed), \
         patch.object(new, "_registry_checksum", return_value=DIGEST) as digest, \
         patch.object(new, "call_op", return_value={"ok": True, "codex": "agora@1.0.0"}) as op, \
         patch.object(new, "_latest_version") as latest:
        new.call_codex_install("be", "agora", None, "test", "alice")
    latest.assert_not_called()  # the list's version, not the registry's newest
    assert digest.call_args.kwargs == {"expected": DIGEST}
    assert op.call_args[0][1:3] == ("codex_install", {"codex": "agora", "version": "1.0.0", "checksum": DIGEST})
    with patch.object(new, "_require_checksum_checks"), patch.object(new, "_release_list", return_value=listed):
        with pytest.raises(new.StageError, match="not in the list of the realm's release"):
            new.call_codex_install("be", "dominion", None, "test", "alice")


def test_the_list_is_read_where_the_release_is_written_without_its_v():
    seen = []

    def call(method, payload):
        seen.append(payload)
        return {"content_b64": "", "eof": True} if method == "get_file_chunk" else []

    with pytest.raises(ValueError):  # an empty file is no list
        pd.registry_lock(call, "v0.8.4")
    assert seen[0] == {"namespace": "release/0.8.4", "path": "packages.lock.json", "offset": 0}
