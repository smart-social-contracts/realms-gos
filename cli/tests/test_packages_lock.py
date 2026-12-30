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


def registry_holding(files_listed, file_text=None):
    """A registry whose release/0.8.4 lists ``files_listed`` and serves ``file_text`` for packages.lock.json."""
    import base64

    seen = []

    def call(method, payload):
        seen.append((method, payload))
        if method == "list_files":
            return files_listed
        data = (file_text or "").encode()
        return {"content_b64": base64.b64encode(data[payload["offset"]:]).decode(), "eof": True}

    return call, seen


def test_no_list_only_where_the_release_folder_names_none():
    call, seen = registry_holding([])
    assert pd.registry_lock(call, "v0.8.4") is None
    assert seen == [("list_files", {"namespace": "release/0.8.4"})]  # read without the v


def test_a_list_that_exists_and_cannot_be_read_stops_the_tool():
    call, _ = registry_holding([{"path": "packages.lock.json"}], "{broken")
    with pytest.raises(ValueError, match="not JSON"):
        pd.registry_lock(call, "0.8.4")
    call, _ = registry_holding({"error": "the registry is out of cycles"})
    with pytest.raises(ValueError, match="out of cycles"):
        pd.registry_lock(call, "0.8.4")


def test_a_list_the_registry_holds_is_read():
    call, _ = registry_holding([{"path": "packages.lock.json"}], lock_of([ENTRY]).decode())
    assert pd.registry_lock(call, "v0.8.4") == {"voting": {"kind": "extension", "version": "2.1.0", "digest": DIGEST}}


def test_an_id_or_version_with_a_slash_is_refused_as_the_installer_refuses_it():
    with pytest.raises(ValueError, match="holds a '/'"):
        pd.read_lock(lock_of([{**ENTRY, "id": "a/b"}]))
    with pytest.raises(ValueError, match="holds a '/'"):
        pd.read_lock(lock_of([{**ENTRY, "version": "1/0"}]))


# ── the release's packages as one tar ────────────────────────────────────────


def packed(tmp_path):
    root = checkout(tmp_path / "repo")
    tar = tmp_path / "packages.tar.gz"
    with patch.object(files, "_find_project_root", return_value=root):
        files.files_pack_packages_command(str(tar))
    return root, tar


def test_the_tar_is_the_same_bytes_each_time_and_gives_the_same_list_as_the_checkout(tmp_path):
    root, tar = packed(tmp_path)
    again = tmp_path / "again.tar.gz"
    with patch.object(files, "_find_project_root", return_value=root):
        files.files_pack_packages_command(str(again))
        files.files_lock_command("0.8.4", str(tmp_path / "from-checkout.json"))
    assert tar.read_bytes() == again.read_bytes()
    files.files_lock_command("0.8.4", str(tmp_path / "from-tar.json"), from_tar=str(tar))
    assert (tmp_path / "from-tar.json").read_bytes() == (tmp_path / "from-checkout.json").read_bytes()
    names = sorted(pd.read_packages_tar(tar.read_bytes()))
    assert names == [("lex", "1.0.0"), ("voting", "2.1.0")]


def tar_of(entries):
    """A gzip tar of ``entries``: (name, bytes) regular files, or (name, kind) for a link or a folder."""
    import gzip
    import io
    import tarfile

    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as tar:
        for name, what in entries:
            info = tarfile.TarInfo(name)
            if what == "link":
                info.type, info.linkname = tarfile.SYMTYPE, "/etc/passwd"
                tar.addfile(info)
            elif what == "dir":
                info.type = tarfile.DIRTYPE
                tar.addfile(info)
            else:
                info.size = len(what)
                tar.addfile(info, io.BytesIO(what))
    return gzip.compress(raw.getvalue())


MANIFEST = json.dumps({"name": "voting", "version": "2.1.0"}).encode()


@pytest.mark.parametrize("entries, refused", [
    ([("ext/voting/2.1.0/manifest.json", MANIFEST), ("ext/voting/2.1.0/frontend/x.js", "link")], "not a regular file"),
    ([("ext/voting/2.1.0/frontend", "dir")], "not a regular file"),
    ([("/ext/voting/2.1.0/manifest.json", MANIFEST)], "not a file under ext/"),
    ([("ext/voting/2.1.0/../../x", MANIFEST)], "not a file under ext/"),
    ([("voting/2.1.0/manifest.json", MANIFEST)], "not a file under ext/"),
    ([("ext/voting/2.1.0/manifest.json", MANIFEST), ("ext/voting/2.1.0/manifest.json", MANIFEST)], "twice"),
])
def test_a_tar_holding_anything_else_is_refused_in_memory(entries, refused):
    with pytest.raises(ValueError, match=refused):
        pd.read_packages_tar(tar_of(entries))


def publishing(tmp_path, tar, lock):
    uploads = []
    with patch.object(files, "_resolve_registry", return_value="reg"), \
         patch.object(files, "_fetch_namespace_hashes", return_value={}), \
         patch.object(files, "_upload_one_file", side_effect=lambda r, ns, path, local, *a: uploads.append(
             (ns, path, Path(local).read_bytes())) or "uploaded"), \
         patch.object(files, "_publish_namespace", return_value=True):
        files.files_publish_packages_command(str(tar), str(lock), "local")
    return uploads


def test_publish_packages_uploads_exactly_what_the_tar_holds_once_all_is_checked(tmp_path):
    root, tar = packed(tmp_path)
    lock = tmp_path / "list.json"
    files.files_lock_command("0.8.4", str(lock), from_tar=str(tar))
    uploads = publishing(tmp_path, tar, lock)
    assert {(ns, path) for ns, path, _ in uploads} == {
        ("ext/lex/1.0.0", "manifest.json"), ("ext/lex/1.0.0", "backend/hooks.py"),
        ("ext/voting/2.1.0", "manifest.json"), ("ext/voting/2.1.0", "backend/entry.py")}
    assert dict(((ns, p), b) for ns, p, b in uploads)[("ext/voting/2.1.0", "backend/entry.py")] == b"x = 1\n"


@pytest.mark.parametrize("change", ["digest", "missing", "extra", "version"])
def test_publish_packages_uploads_nothing_when_one_package_is_not_as_listed(tmp_path, change):
    root, tar = packed(tmp_path)
    lock = tmp_path / "list.json"
    files.files_lock_command("0.8.4", str(lock), from_tar=str(tar))
    listed = json.loads(lock.read_text())
    if change == "digest":
        listed["packages"][1]["digest"] = DIGEST
    elif change == "missing":
        listed["packages"].append({**ENTRY, "id": "vault"})
    elif change == "extra":
        listed["packages"] = listed["packages"][:1]
    else:
        listed["packages"][1]["version"] = "2.2.0"
    lock.write_text(json.dumps(listed))
    with pytest.raises(typer.Exit):
        publishing(tmp_path, tar, lock)


def test_publish_with_the_list_checks_every_package_before_it_uploads_one(tmp_path):
    root, out = written(tmp_path)
    listed = json.loads(out.read_text())
    listed["packages"][1]["digest"] = DIGEST  # voting, as a rebuild elsewhere could make it
    out.write_text(json.dumps(listed))
    with patch.object(files, "_find_project_root", return_value=root), \
         patch.object(files, "_resolve_registry", return_value="reg"), \
         patch.object(files, "publish_codex_command") as codex, \
         patch.object(files, "publish_extension_command") as extension:
        with pytest.raises(typer.Exit):
            files.files_publish_command("local", lock=str(out))
    codex.assert_not_called()  # lex is as listed, and still nothing was published
    extension.assert_not_called()


def test_a_tar_with_one_id_at_two_versions_is_refused_before_any_upload(tmp_path):
    root, tar = packed(tmp_path)
    lock = tmp_path / "list.json"
    files.files_lock_command("0.8.4", str(lock), from_tar=str(tar))
    packages = pd.read_packages_tar(tar.read_bytes())
    older = {**packages[("voting", "2.1.0")],
             "manifest.json": json.dumps({"name": "voting", "version": "2.0.0", "backend": True}).encode()}
    pd.write_packages_tar({**packages, ("voting", "2.0.0"): older}, tmp_path / "two.tar.gz")
    with pytest.raises(typer.Exit):
        publishing(tmp_path, tmp_path / "two.tar.gz", lock)
    with pytest.raises(ValueError, match="voting is in the packages at more than one version"):
        pd.lock_entries({**packages, ("voting", "2.0.0"): older})


def test_a_folder_that_is_not_its_manifests_id_and_version_is_refused(tmp_path):
    root, tar = packed(tmp_path)
    packages = pd.read_packages_tar(tar.read_bytes())
    voting = packages.pop(("voting", "2.1.0"))
    with pytest.raises(ValueError, match="ext/voting/9.9.9 holds the manifest of voting 2.1.0"):
        pd.lock_entries({**packages, ("voting", "9.9.9"): voting})
    with pytest.raises(ValueError, match="ext/ballot/2.1.0 holds the manifest of voting 2.1.0"):
        pd.lock_entries({**packages, ("ballot", "2.1.0"): voting})
    unnamed = {**voting, "manifest.json": json.dumps({"version": "2.1.0", "backend": True}).encode()}
    assert pd.lock_entries({("voting", "2.1.0"): unnamed})[0]["id"] == "voting"  # no id: the folder's name stands
