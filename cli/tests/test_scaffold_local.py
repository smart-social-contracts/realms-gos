"""`realms new extension|codex` scaffolding and `realms local` helpers."""

import ast
import hashlib
import json
import re
from pathlib import Path
from unittest.mock import patch

import pytest
import typer
from typer.testing import CliRunner

from realms.cli.commands import local, scaffold
from realms.cli.commands.extension import _candid_unescape, _parse_candid_string
from realms.cli.main import app


def _no_placeholders(root: Path) -> None:
    for path in root.rglob("*"):
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            for marker in ("__EXTENSION_", "__CODEX_"):
                assert marker not in text, f"{path} still contains {marker}"


def test_ids_and_names_from_directory():
    assert scaffold.id_from_name("my-hello-world") == "my_hello_world"
    assert scaffold.id_from_name("MyHelloWorld") == "my_hello_world"
    assert scaffold.display_name_from_name("my-hello-world") == "My Hello World"


@pytest.mark.parametrize("bad", ["x1", "1abc", "Hello", "a-b-c", "a" * 40])
def test_invalid_ids_are_rejected(bad):
    with pytest.raises(typer.Exit):
        scaffold.validate_id("extension", bad)


def test_new_extension_project(tmp_path):
    dest = scaffold.new_extension_command(str(tmp_path / "my-hello-world"), install=False)
    manifest = json.loads((dest / "manifest.json").read_text())
    assert manifest["name"] == "my_hello_world"
    assert manifest["runtime"] == "sandboxed"
    assert manifest["backend"] is True  # without it the 0.8 realm installs no backend/entry.py: "has no backend"
    assert manifest["operations"] == []  # greet calls no realm operation
    assert "call_extension" in manifest["capabilities"]  # the page's bridge lets the frontend call
    assert manifest["entry_access"]["functions"]["greet"] == "member"  # only these functions
    root_pkg = json.loads((dest / "package.json").read_text())
    assert root_pkg["workspaces"] == ["frontend"]
    assert "build" in root_pkg["scripts"]
    app_svelte = (dest / "frontend" / "src" / "App.svelte").read_text()
    assert 'data-testid="hello-button"' in app_svelte
    assert 'data-testid="hello-result"' in app_svelte
    assert "callExtension<string>('greet', {})" in app_svelte
    _no_placeholders(dest)


def test_extension_backend_says_hello_world(tmp_path):
    dest = scaffold.new_extension_command(str(tmp_path / "hello-ext"), install=False)
    namespace: dict = {}
    exec((dest / "backend" / "entry.py").read_text(), namespace)
    # The realm calls a backend function with the page's arguments as keywords and returns its plain-data result.
    assert namespace["greet"]() == "Hello, World!"
    assert namespace["greet"](name="Realm") == "Hello, Realm!"


def test_new_codex_project(tmp_path):
    dest = scaffold.new_codex_command(
        str(tmp_path / "my-hello-codex"), extensions=["my_hello_world"]
    )
    manifest = json.loads((dest / "manifest.json").read_text())
    assert manifest["id"] == "my_hello_codex"
    assert manifest["kind"] == "codex"
    assert manifest["codex_api_version"] == 2  # the hook API the 0.8 realm runs; it refuses any other
    assert manifest["dependencies"] == ["my_hello_world"]
    assert manifest["onboarding"]["registration"]["open_registration"] is True
    assert not (dest / "backend" / "entry.py").exists()
    tree = ast.parse((dest / "backend" / "hooks.py").read_text())
    hooks = {
        n.name for n in tree.body
        if isinstance(n, ast.FunctionDef) and any(isinstance(d, ast.Name) and d.id == "hook" for d in n.decorator_list)
    }
    assert hooks == set(manifest["hooks"]) == {"init", "on_user_register"}
    _no_placeholders(dest)


def test_scaffold_refuses_non_empty_directory(tmp_path):
    (tmp_path / "taken").mkdir()
    (tmp_path / "taken" / "file.txt").write_text("x")
    with pytest.raises(typer.Exit):
        scaffold.new_codex_command(str(tmp_path / "taken"))


def test_cli_routes_new_extension_and_keeps_realm_form(tmp_path):
    runner = CliRunner()
    result = runner.invoke(app, ["new", "codex", str(tmp_path / "cdx"), "--extension", "my_ext"])
    assert result.exit_code == 0, result.output
    assert json.loads((tmp_path / "cdx" / "manifest.json").read_text())["dependencies"] == ["my_ext"]

    result = runner.invoke(app, ["new"])
    assert result.exit_code == 1
    assert "--identity is required" in result.output


@pytest.mark.parametrize(
    "installed,tag",
    [("0.7.0rc3", "v0.7.0-rc3"), ("0.7.0", "v0.7.0"), ("1.2.3b1", "v1.2.3-b1")],
)
def test_cli_release_tag(installed, tag):
    with patch("importlib.metadata.version", return_value=installed):
        assert local.cli_release_tag() == tag


def test_candid_unescape():
    assert _candid_unescape(r"it\'s") == "it's"
    assert _candid_unescape(r"say \"hi\"") == 'say "hi"'
    assert _candid_unescape(r"a\nb") == "a\nb"
    assert _candid_unescape(r"literal \\n") == "literal \\n"
    assert _candid_unescape(r"caf\u{e9}") == "café"
    assert _candid_unescape(r"caf\c3\a9") == "café"


def test_parse_candid_string_with_apostrophe():
    raw = (
        '(\n  "{\\"launch\\":{\\"status\\":\\"failed\\",'
        '\\"error\\":\\"No versions found for extension \\\'role_manager\\\'\\"}}",\n)\n'
    )
    data = json.loads(_parse_candid_string(raw))
    assert data["launch"]["error"] == "No versions found for extension 'role_manager'"


def test_start_refuses_old_node_before_doing_anything(capsys):
    with patch.object(scaffold, "node_major_version", return_value=18), \
         patch.object(scaffold.shutil, "which", return_value="/usr/bin/npm"), \
         patch.object(local, "ensure_icp") as ensure_icp:
        with pytest.raises(typer.Exit):
            local.start_command(port=8000, version="", yes=True, fresh=False)
    ensure_icp.assert_not_called()
    out = re.sub(r"\x1b\[[0-9;]*m", "", capsys.readouterr().out)
    assert "Node.js 18 is too old" in out and "--no-core-ui" in out


def _half_started(tmp_path, monkeypatch, **extra):
    monkeypatch.setenv("REALMS_LOCAL_HOME", str(tmp_path))
    # A machine with no icp-cli installed, such as a CI runner, would be asked whether to install one.
    monkeypatch.setattr(local, "ensure_icp", lambda yes=False: "icp")
    (tmp_path / "icp.yaml").write_text("")
    state = {"version": "v0.7.0-rc5", "port": 8000, "canisters": {"file_registry": "x", "realm_frontend": "y", "realm_backend": "z"}, **extra}
    (tmp_path / "state.json").write_text(json.dumps(state))
    return state


def test_a_release_is_used_only_when_its_checksums_list_every_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("REALMS_HOME", str(tmp_path))
    files = {"realm-backend-v0.8.3.wasm.gz": b"backend", "realm-frontend-v0.8.3.tar.gz": b"frontend"}
    listing = [f"{hashlib.sha256(data).hexdigest()}  {name}" for name, data in files.items()]
    assets = {**files, "file_registry.wasm.gz": b"registry", "checksums-v0.8.3.txt": "\n".join(listing[:1]).encode()}
    monkeypatch.setattr(local, "_read", lambda req, timeout: assets[req.full_url.rsplit("/", 1)[-1]])

    def refused(why):
        with pytest.raises(typer.Exit):
            local.fetch_release("v0.8.3")
        return why in " ".join(capsys.readouterr().out.split())

    assert refused("realm-frontend-v0.8.3.tar.gz is not in the checksums")
    (tmp_path / "cache/realms-gos/v0.8.3/checksums-v0.8.3.txt").write_text("\n".join(listing))
    assert refused("checksum mismatch for file_registry.wasm.gz")
    monkeypatch.setattr(local, "FILE_REGISTRY_SHA256", hashlib.sha256(b"registry").hexdigest())
    assert {name: path.read_bytes() for name, path in local.fetch_release("v0.8.3").items()} == {
        "realm_backend": b"backend", "realm_frontend": b"frontend", "file_registry": b"registry"}


def test_start_resumes_core_extensions_after_a_failed_build(tmp_path, monkeypatch):
    _half_started(tmp_path, monkeypatch, deployed=True)
    with patch.object(local, "ensure_icp"), \
         patch.object(local, "network_running", return_value=True), \
         patch.object(local, "pin_published") as pin, \
         patch.object(local, "write_local_list") as listed, \
         patch.object(local, "seed_core_extensions", return_value=["voting"]) as seed:
        state = local.start_command(port=8000, version="", yes=True, fresh=False, core_ui=False)
    seed.assert_called_once()
    pin.assert_called_once()  # the resumed realm lists and pins what it published, as a first start does
    listed.assert_called_once()
    assert state["core_extensions"] == ["voting"]
    assert json.loads((tmp_path / "state.json").read_text())["core_extensions"] == ["voting"]


def test_start_wants_fresh_when_deploy_never_finished(tmp_path, monkeypatch):
    _half_started(tmp_path, monkeypatch)
    with patch.object(local, "ensure_icp"), \
         patch.object(local, "network_running", return_value=True), \
         patch.object(local, "seed_core_extensions") as seed:
        with pytest.raises(typer.Exit):
            local.start_command(port=8000, version="", yes=True, fresh=False, core_ui=False)
    seed.assert_not_called()


def test_local_call_runs_operations_and_extension_functions(tmp_path, monkeypatch):
    _half_started(tmp_path, monkeypatch, deployed=True)
    replies = {"me": {"ok": True, "user": "u"}, "extension_call": {"ok": True, "result": "Hello, Realm!"}}
    calls = []

    def call_any(canister, name, args, **kw):
        calls.append((canister, name, args))
        return replies[name]

    with patch.object(local, "ensure_icp"), patch("realms.cli.realm_api.call_any", side_effect=call_any):
        assert local.call_command("me", "{}", None, as_json=True)["response"]["user"] == "u"
        assert local.call_command("hello", "greet", '{"name": "Realm"}', as_json=True)["response"] == "Hello, Realm!"
    assert calls == [
        ("z", "me", {}),
        ("z", "extension_call", {"extension": "hello", "function": "greet", "args": {"name": "Realm"}}),
    ]


# ── installs name the digest of what this tool published ─────────────────

D1, D2 = "sha256:" + "1" * 64, "sha256:" + "2" * 64


CHECKS = {"ok": True, "version": "v0.8.4", "installs_by_checksum": True}  # a realm of this release's status reply


def _ops(replies):
    """A stand-in for ``local.op``: records each call and answers from ``replies`` (a dict, or a function of the args);
    ``status`` is a realm that checks checksums unless ``replies`` says otherwise."""
    calls = []
    replies = {"status": CHECKS, **replies}

    def op(state, name, args=None, **kw):
        calls.append((name, args))
        reply = replies.get(name, {"ok": True})
        return reply(args) if callable(reply) else reply

    return op, calls


def test_in_setup_the_tool_pins_what_it_published_and_keeps_approval_on():
    state = {"published": {"voting": {"digest": D1}, "hello": {"digest": D2}, "old": {}}}
    op, calls = _ops({"setup_state": {"ok": True, "status": "setup", "realm": {"trusted_approvers": ["mkt", D1]}}})
    with patch.object(local, "op", op):
        local.pin_published(state)
    assert calls[-1] == ("setup_step", {"step": "trust_policy", "trusted_approvers": ["mkt", D1, D2]})
    assert not any(args and args.get("require_marketplace_approval") is False for _, args in calls)


def test_after_the_launch_or_with_the_flag_nothing_is_pinned():
    state = {"published": {"voting": {"digest": D1}}}
    op, calls = _ops({"setup_state": {"ok": True, "status": "alpha", "realm": {}}})
    with patch.object(local, "op", op):
        local.pin_published(state)
        local.pin_published({**state, "local_no_approval": True})
    assert [name for name, _ in calls if name != "status"] == ["setup_state"]


def test_in_setup_an_install_names_the_digest_the_tool_published():
    state = {"published": {"voting": {"version": "1.2.0", "digest": D1}}}
    op, calls = _ops({"setup_state": {"ok": True, "status": "setup"}})
    with patch.object(local, "op", op):
        local.install(state, "extension_install", {"extension": "voting", "version": "1.2.0"}, "voting")
        local.install(state, "extension_install", {"extension": "voting", "version": "9.9.9"}, "voting")
    installs = [args for name, args in calls if name == "extension_install"]
    assert installs == [{"extension": "voting", "version": "1.2.0", "checksum": D1},
                        {"extension": "voting", "version": "9.9.9"}]  # a version it did not publish names nothing


def test_after_the_launch_an_install_is_a_proposal_that_names_the_digest_and_the_founder_votes_for_it():
    state = {"published": {"lex": {"version": "1.0.0", "digest": D1}}}
    op, calls = _ops({"setup_state": {"ok": True, "status": "alpha"}, "proposal_create": {"ok": True, "proposal": "P-3"},
                      "proposal_get": {"ok": True, "proposal": {"status": "executed"}}})
    with patch.object(local, "op", op):
        out = local.install(state, "codex_install", {"codex": "lex", "version": "1.0.0"}, "lex")
    assert (out["proposal"], out["ran"]) == ("P-3", True)
    filed = dict(calls)["proposal_create"]
    assert filed["action"] == {"op": "codex_install", "args": {"codex": "lex", "version": "1.0.0", "checksum": D1}}
    assert ("proposal_vote", {"proposal": "P-3", "choice": "yes"}) in calls
    assert "codex_install" not in [name for name, _ in calls]  # never a direct call after the launch


def test_a_publish_returns_the_digest_of_the_files_a_realm_takes(tmp_path):
    from realms.cli.commands import extension
    from realms.cli.package_digest import package_digest

    dest = scaffold.new_extension_command(str(tmp_path / "hello-ext"), install=False)
    sent = []
    with patch.object(extension, "_fetch_namespace_hashes", return_value={}), \
         patch.object(extension, "_upload_one_file", side_effect=lambda r, n, p, *a, **k: sent.append(p) or "uploaded"), \
         patch.object(extension, "_publish_namespace", return_value=True):
        out = extension.publish_extension_command("registry", str(dest), network="local")
    assert out["namespace"] == f"ext/hello_ext/{out['version']}" and "manifest.json" in sent
    taken = {p: (dest / p).read_bytes() for p in ("manifest.json", "backend/entry.py")}
    taken.update({p: (dest / "frontend" / "dist" / p[len("frontend/dist/"):]).read_bytes()
                  for p in sent if p.startswith("frontend/")})
    assert out["digest"] == package_digest(taken)


def test_local_start_offers_the_explicit_flag():
    result = CliRunner().invoke(app, ["local", "start", "--help"])
    # A terminal that takes colours (GitHub's runner) gets the help with escape codes between the words.
    assert result.exit_code == 0 and "--local-no-approval" in re.sub(r"\x1b\[[0-9;]*m", "", result.output)


OLDER = {"ok": True, "version": "v0.8.3-rc7"}  # a release that ignores checksum


def test_on_a_realm_that_does_not_check_checksums_the_tool_says_so_and_stops():
    state = {"published": {"voting": {"version": "1.2.0", "digest": D1}}, "version": "v0.8.3-rc7"}
    op, calls = _ops({"status": OLDER, "setup_state": {"ok": True, "status": "setup", "realm": {}}})
    with patch.object(local, "op", op), patch.object(local, "_fail", side_effect=SystemExit) as fail:
        with pytest.raises(SystemExit):
            local.install(state, "extension_install", {"extension": "voting", "version": "1.2.0"}, "voting")
        with pytest.raises(SystemExit):
            local.pin_published(state)
    assert "does not check a package's checksum: use the CLI of that release" in fail.call_args[0][0]
    assert not any(name in ("extension_install", "setup_step") for name, _ in calls)  # nothing installed, approval kept


def test_with_the_explicit_flag_it_installs_on_such_a_realm_without_naming_a_checksum():
    state = {"published": {"voting": {"version": "1.2.0", "digest": D1}}, "local_no_approval": True}
    op, calls = _ops({"status": OLDER, "setup_state": {"ok": True, "status": "setup"}})
    with patch.object(local, "op", op):
        local.install(state, "extension_install", {"extension": "voting", "version": "1.2.0"}, "voting")
    assert ("extension_install", {"extension": "voting", "version": "1.2.0"}) in calls  # no check claimed


def test_the_tool_writes_the_list_of_what_it_published_where_the_wizard_reads_it(tmp_path):
    from realms.cli import package_digest as pd

    state = {"canisters": {"file_registry": "reg"}, "port": 8031,
             "published": {"voting": {"kind": "extension", "version": "1.2.0", "digest": D1, "dependencies": []},
                           "lex": {"kind": "codex", "version": "1.0.0", "digest": D2, "dependencies": ["voting"]},
                           "agora": {"kind": "codex", "version": "1.0.0", "digest": "sha256:" + "3" * 64,
                                     "dependencies": ["land_registry"]},
                           "old": {"kind": "extension", "version": "0.1.0"}}}
    op, _ = _ops({"status": {**CHECKS, "version": "v0.8.4-dev"}})
    uploads = []
    with patch.object(local, "op", op), \
         patch("realms.cli.commands.extension._upload_one_file",
               side_effect=lambda r, ns, path, local_path, *a: uploads.append((r, ns, path, open(local_path, "rb").read()))
               or "uploaded"), \
         patch("realms.cli.commands.extension._publish_namespace", return_value=True):
        local.write_local_list(state)
    [(registry, namespace, path, data)] = uploads
    assert (registry, namespace, path) == ("reg", "release/0.8.4-dev", "packages.lock.json")
    assert pd.read_lock(data, "0.8.4-dev") == {  # agora waits for land_registry; a package with no digest is not listed
        "lex": {"kind": "codex", "version": "1.0.0", "digest": D2},
        "voting": {"kind": "extension", "version": "1.2.0", "digest": D1}}


def test_with_the_flag_no_list_is_written():
    op, calls = _ops({})
    with patch.object(local, "op", op):
        local.write_local_list({"local_no_approval": True, "published": {}})
    assert calls == []


def test_publishing_a_codex_whose_dependencies_are_not_published_says_which_before_uploading(tmp_path, monkeypatch):
    _half_started(tmp_path, monkeypatch, deployed=True, published={"voting": {"version": "1.2.0", "digest": D1}})
    codex = tmp_path / "lex"
    (codex / "backend").mkdir(parents=True)
    (codex / "manifest.json").write_text(json.dumps({"id": "lex", "kind": "codex", "version": "1.0.0",
                                                    "dependencies": ["voting", "land_registry"]}))
    with patch("realms.cli.commands.extension.publish_codex_command") as publish, \
         patch.object(local, "_fail", side_effect=SystemExit) as fail:
        with pytest.raises(SystemExit):
            local.publish_command([str(codex)])
    assert "depends on land_registry: publish it first" in fail.call_args[0][0]
    publish.assert_not_called()


# ── a sandboxed extension's page, wherever its build put it ─────────────────


def _sandboxed(tmp_path, built):
    ext = tmp_path / "system_info"
    (ext / "frontend" / "src").mkdir(parents=True)  # the sources of its page
    (ext / "manifest.json").write_text(json.dumps({"id": "system_info", "version": "1.1.0", "runtime": "sandboxed"}))
    dist = ext / built / "dist"
    dist.mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html>")
    (dist / "index.js").write_text("export default {};")
    return ext


@pytest.mark.parametrize("built", ["frontend-rt", "frontend"])
def test_a_sandboxed_extension_publishes_the_page_its_build_made_in_either_folder(tmp_path, monkeypatch, built):
    _half_started(tmp_path, monkeypatch, deployed=True)
    ext = _sandboxed(tmp_path, built)
    with patch("realms.cli.commands.extension.publish_extension_command",
               return_value={"digest": D1}) as publish, \
         patch.object(local, "write_local_list"), patch.object(local, "pin_published"):
        local.publish_command([str(ext)])
    publish.assert_called_once()


def test_a_sandboxed_extension_with_no_page_built_is_not_published(tmp_path, monkeypatch):
    _half_started(tmp_path, monkeypatch, deployed=True)
    ext = _sandboxed(tmp_path, "frontend-rt")
    for f in (ext / "frontend-rt" / "dist").iterdir():
        f.unlink()
    with patch("realms.cli.commands.extension.publish_extension_command") as publish, \
         patch.object(local, "_fail", side_effect=SystemExit) as fail:
        with pytest.raises(SystemExit):
            local.publish_command([str(ext)])
    assert "no frontend/dist/index.html to publish" in fail.call_args[0][0]
    publish.assert_not_called()


# ── realms local start --founder ────────────────────────────────────────────

TI0 = "2eqns-rmzes-7npxw-dxpw2-qdy2s-mw6ix-svdo2-oya7o-a6ldc-sqgwh-bqe"  # the test variant's ?ti=0
LOCAL = "hzybs-ghufd-lfsws-j2huf-fnyut-hkgom-5htfs-4b2l3-ixnai-cocuu-gae"


@pytest.mark.parametrize("text", [TI0, LOCAL, "ryjl3-tyaaa-aaaaa-aaaba-cai"])
def test_a_principal_is_recognised(text):
    assert local.is_principal(text)


@pytest.mark.parametrize("text", ["", "2vxsx-fae", "aaaaa-aa", TI0.replace("2eqns", "2eqnt"), TI0.upper(), TI0 + "-", "alice",
                                  TI0.replace("-", ""), "frank@example.org"])
def test_what_is_no_principal_or_founds_nothing_is_not_one(text):
    assert not local.is_principal(text)


def _fresh_start(tmp_path, monkeypatch, founder):
    """A first start with every tool and canister call faked; the setup steps it makes."""
    monkeypatch.setenv("REALMS_LOCAL_HOME", str(tmp_path / "home"))
    for name in ("backend.wasm.gz", "registry.wasm.gz", "frontend.tar.gz"):
        (tmp_path / name).write_bytes(b"x")
    artifacts = {"realm_backend": tmp_path / "backend.wasm.gz", "file_registry": tmp_path / "registry.wasm.gz",
                 "realm_frontend": tmp_path / "frontend.tar.gz"}
    created = iter(["realm-id", "frontend-id", "registry-id"])

    def icp(args, **_kw):
        out = next(created) if args[:2] == ["canister", "create"] else ""
        return type("Done", (), {"stdout": out, "returncode": 0})()

    steps = []
    with patch.object(local, "ensure_icp"), patch.object(local, "ensure_identity", return_value=LOCAL), \
         patch.object(local, "fetch_release", return_value=artifacts), patch.object(local, "_extract_frontend"), \
         patch.object(local, "icp", side_effect=icp) as tool, patch.object(local, "_write_canister_ids_js"), \
         patch.object(local, "call"), patch.object(local, "seed_core_extensions", return_value=[]), \
         patch.object(local, "write_local_list"), patch.object(local, "pin_published"), \
         patch.object(local, "op", side_effect=lambda _s, name, args=None, **_kw: steps.append((name, args)) or {}):
        local.start_command(port=8031, version="v0.8.3", yes=True, fresh=False, core_ui=False, founder=founder)
    return steps, tool


def test_a_local_realm_is_founded_by_the_principal_given(tmp_path, monkeypatch):
    steps, _ = _fresh_start(tmp_path, monkeypatch, TI0)
    assert ("setup_step", {"step": "install", "network": "local", "founder": TI0}) in steps


def test_without_a_founder_given_the_local_identity_founds_it(tmp_path, monkeypatch):
    steps, _ = _fresh_start(tmp_path, monkeypatch, None)
    assert ("setup_step", {"step": "install", "network": "local", "founder": LOCAL}) in steps


def test_a_founder_that_is_no_principal_stops_the_start_before_anything_runs(tmp_path, monkeypatch):
    with patch.object(local, "_fail", side_effect=SystemExit) as fail, patch.object(local, "ensure_icp") as tool:
        with pytest.raises(SystemExit):
            local.start_command(port=8031, version="v0.8.3", yes=True, fresh=False, core_ui=False, founder="frank")
    assert "--founder 'frank' is not a principal" in fail.call_args[0][0]
    tool.assert_not_called()


def test_a_founder_is_for_a_local_network_only():
    with patch.object(local, "_fail", side_effect=SystemExit) as fail:
        with pytest.raises(SystemExit):
            local.check_founder(TI0, "ic")
    assert "local network only" in fail.call_args[0][0]


def test_the_cli_hands_the_founder_to_the_start(tmp_path):
    with patch("realms.cli.commands.local.start_command") as start:
        result = CliRunner().invoke(app, ["local", "start", "--founder", TI0, "--version", "v0.8.3"])
    assert result.exit_code == 0, result.output
    assert start.call_args.kwargs["founder"] == TI0


def test_a_start_says_a_launch_needs_a_token_and_names_the_local_ledger(tmp_path, monkeypatch):
    said = []
    monkeypatch.setattr(local.console, "print", lambda *a, **_k: said.append(" ".join(map(str, a))))
    _fresh_start(tmp_path, monkeypatch, None)
    hint = [line for line in said if "a launch needs a treasury token" in line]
    assert hint and local.LOCAL_ICP_LEDGER in hint[0] and local.LOCAL_ICP_INDEX in hint[0]


def test_the_local_setup_default_token_is_the_ledger_the_start_names():
    from realms.cli import main
    import inspect

    default = inspect.signature(main.local_setup).parameters["token_canister"].default.default
    assert default == local.LOCAL_ICP_LEDGER
