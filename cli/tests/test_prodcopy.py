"""`realms prodcopy`: describe prod from recorded replies, plan a local copy, compare it.

The fixtures are real: prod's gaas and realms-product sheets as of 11 Dec 2026 and
every anonymous reply `describe` read for them (tests/fixtures/prodcopy)."""

from __future__ import annotations

import copy
import gzip
import hashlib
import json
from pathlib import Path

import pytest

from realms.cli.commands import prodcopy_describe as d
from realms.cli.commands import prodcopy_local as local

FIXTURES = Path(__file__).parent / "fixtures" / "prodcopy"
CASALS_V071_MODULE = "497f13f45d24427e7f9f7d22bc8b819c825a3a73623b5edc0b0001ea0380ca35"


def _replies() -> dict:
    return json.loads((FIXTURES / "replies-2026-12-11.json").read_text())


def _specs() -> list[dict]:
    bindings = json.loads((FIXTURES / "bindings.json").read_text())
    return [{"sheet": json.loads((FIXTURES / f"sheet-{name}.json").read_text()), "origin": {"path": "casals.json"},
             "sheet_dir": None, **bound} for name, bound in bindings.items()]


@pytest.fixture(scope="module")
def manifest() -> dict:
    return d.describe(d.ReplayReader(_replies()), _specs())


def _canister(manifest: dict, orchestra: str, name: str) -> dict:
    found = [c for o in manifest["orchestras"] if o["name"] == orchestra for c in o["canisters"] if c["name"] == name]
    assert len(found) == 1, (orchestra, name)
    return found[0]


# ── describe ─────────────────────────────────────────────────────────────────


class TestDescribe:
    def test_every_member_the_monitor_lists(self, manifest):
        assert [(o["name"], len(o["canisters"])) for o in manifest["orchestras"]] == [("gaas", 8), ("realms-product", 13)]

    def test_a_canister_on_its_pin(self, manifest):
        c = _canister(manifest, "gaas", "realm-installer")
        assert c["drift"] == "none"
        assert c["artifact"]["source"] == "release:smart-social-contracts/gos-as-a-service@v0.5.0:realm_installer.wasm.gz"
        assert c["module_hash"] == c["artifact"]["module_sha256"] == c["pin"]["sha256"]

    def test_the_conductor_runs_a_release_its_sheet_does_not_pin(self, manifest):
        # c3ygy was upgraded to Casals v0.7.1 from a copy of the sheet; the sheet still pins v0.7.0.
        c = _canister(manifest, "gaas", "casals-backend")
        assert c["drift"] == "differs"
        assert c["pin"]["source"].startswith("release:smart-social-contracts/Casals@v0.7.0:")
        assert c["artifact"]["source"] == "release:smart-social-contracts/Casals@v0.7.1:casals_backend.wasm.gz"
        assert c["module_hash"] == CASALS_V071_MODULE

    def test_a_wasm_casals_ships_itself_has_no_pin_and_no_artifact(self, manifest):
        c = _canister(manifest, "gaas", "casals-frontend")
        assert (c["drift"], c["artifact"]) == ("no-pin", None)

    def test_a_wasm_whose_release_has_only_per_asset_sha256_files(self, manifest):
        c = _canister(manifest, "realms-product", "marketplace-frontend")
        assert c["artifact"]["source"] == "release:smart-social-contracts/ic-frontend@v1.0.1:ic-frontend@1.0.1.wasm.gz"

    def test_controllers_are_written_as_roles(self, manifest):
        assert _canister(manifest, "gaas", "realm-installer")["controllers"] == ["$self", "$multisig"]
        assert _canister(manifest, "gaas", "multisig")["controllers"] == ["$multisig", "$deployer"]
        assert _canister(manifest, "gaas", "casals-backend")["controllers"] == ["$multisig"]

    def test_registry_settings(self, manifest):
        registry = manifest["registry"]
        assert registry["get_env_config"]["can_test_mode"] is False
        assert registry["get_runtime_flags"]["test_mode"] is False
        assert registry["list_versions"]["versions"] == []
        assert registry["realm_count"] == 0

    def test_a_changed_pin_is_drift(self):
        specs = _specs()
        row = d.registry_row(specs[0]["sheet"], "realm-installer@main")
        row["sha256"] = "0" * 64
        changed = d.describe(d.ReplayReader(_replies()), specs)
        c = _canister(changed, "gaas", "realm-installer")
        assert c["drift"] == "differs"
        assert c["artifact"]["source"].endswith("gos-as-a-service@v0.5.0:realm_installer.wasm.gz")

    def test_a_canister_the_sheet_does_not_have(self):
        specs = _specs()
        stands = specs[1]["sheet"]["sections"][0]["stands"]
        specs[1]["sheet"]["sections"][0]["stands"] = [s for s in stands if s["name"] != "forum"]
        c = _canister(d.describe(d.ReplayReader(_replies()), specs), "realms-product", "forum-backend")
        assert (c["drift"], c["wasm"]) == ("not-in-sheet", None)

    def test_a_read_without_a_reply_fails(self):
        replies = _replies()
        replies["status"].pop(next(iter(replies["status"])))
        with pytest.raises(KeyError):
            d.describe(d.ReplayReader(replies), _specs())


class TestChecksums:
    def test_digest_and_module_lines(self):
        text = (f"{'a' * 64}  x.wasm.gz\n{'b' * 64}  x.did\n# module\n{'c' * 64}  x.wasm.gz (module)\n"
                f"{'d' * 64}  site.tar.gz (bundle)\n")
        index = d.parse_checksums(text, "o/r", "v1")
        assert set(index) == {"a" * 64, "c" * 64}
        assert index["a" * 64] == {"source": "release:o/r@v1:x.wasm.gz", "module_sha256": "c" * 64, "gzip_sha256": "a" * 64}

    def test_a_per_asset_sha256_file_names_the_raw_wasm(self):
        index = d.parse_checksums(f"{'e' * 64}  y@1.0.wasm\n", "o/r", "v1")
        assert index["e" * 64]["source"] == "release:o/r@v1:y@1.0.wasm.gz"
        assert index["e" * 64]["module_sha256"] == "e" * 64

    def test_local_files_beside_the_sheet(self, tmp_path):
        module = b"\0asm\1\0\0\0"
        (tmp_path / "seed").mkdir()
        (tmp_path / "seed" / "t.wasm.gz").write_bytes(gzip.compress(module))
        sheet = {"registry": {"wasms": [{"family": "t", "version": "1", "source": "local:seed/t.wasm.gz"}]}}
        index = d.local_artifacts(sheet, tmp_path)
        assert index[hashlib.sha256(module).hexdigest()]["source"] == "local:seed/t.wasm.gz"


class TestReplies:
    def test_text(self):
        body = '{"ok":true}'.encode()
        assert d.decode_text_reply((b"DIDL\x00\x01\x71" + bytes([len(body)]) + body).hex()) == '{"ok":true}'

    def test_anything_but_one_text_is_refused(self):
        with pytest.raises(ValueError, match="not a single text"):
            d.decode_text_reply((b"DIDL\x00\x01\x78" + bytes([3]) + b"abc").hex())  # shaped like text, typed nat64

    def test_bytes_after_the_text_are_refused(self):
        with pytest.raises(ValueError, match="bytes after"):
            d.decode_text_reply((b"DIDL\x00\x01\x71" + bytes([3]) + b"abcd").hex())

    def test_github_repo_of_a_remote(self):
        assert d.github_repo("https://github.com/smart-social-contracts/Casals.git") == "smart-social-contracts/Casals"
        assert d.github_repo("git@github.com:smart-social-contracts/Casals.git") == "smart-social-contracts/Casals"
        assert d.github_repo("/srv/git/casals") is None


# ── apply --to local: refusals and plan ──────────────────────────────────────


class TestRunningCasals:
    def test_casals_finds_the_sheet_from_a_relative_workdir(self, tmp_path, monkeypatch):
        # casals runs in the sheet's directory; a sheet it cannot find there leaves it no orchestra name
        (tmp_path / "workdir" / "gaas").mkdir(parents=True)
        (tmp_path / "workdir" / "gaas" / "casals.json").write_text("{}")
        monkeypatch.chdir(tmp_path)
        seen = {}

        def run(cmd, cwd, **_):
            seen["sheet"] = Path(cwd) / cmd[cmd.index("show") + 1]
            return None

        monkeypatch.setattr(local.subprocess, "run", run)
        local.LocalNetwork().casals_run(Path("workdir") / "gaas" / "casals.json", "show", "--json")
        assert seen["sheet"].is_file()


class TestRefusals:
    @pytest.mark.parametrize("target", ["staging", "production", "ic", "demo", ""])
    def test_only_local(self, target):
        with pytest.raises(ValueError, match="only on local"):
            local.refuse_target(target)
        local.refuse_target("local")

    def test_never_the_production_bindings(self, tmp_path):
        with pytest.raises(ValueError, match="production bindings"):
            local.refuse_casals_home(local.PRODUCTION_HOME)
        (tmp_path / "gaas.production.json").write_text("{}")
        with pytest.raises(ValueError, match="production bindings"):
            local.refuse_casals_home(tmp_path)

    def test_a_sheet_naming_a_prod_canister(self, manifest):
        planted = copy.deepcopy(manifest)
        gaas = planted["orchestras"][0]
        installer = _canister(planted, "gaas", "realm-installer")["canister_id"]
        gaas["sheet"]["document"]["environments"]["production"]["portal_url"] = f"https://{installer}.icp0.io"
        with pytest.raises(ValueError, match="names prod canister ids"):
            local.plan_copy(planted)
        local.plan_copy(manifest)  # and the real one passes


class TestPlan:
    def test_rows_pin_the_artifact_prod_runs(self, manifest):
        gaas = {p.name: p for p in local.plan_copy(manifest)}["gaas"]
        row = d.registry_row(gaas.sheet, "casals-backend")
        assert row["sha256"] == CASALS_V071_MODULE
        assert row["source"].startswith("local:artifacts/")
        fetch = next(f for f in gaas.fetches if f.file == row["source"][len("local:"):])
        assert fetch.source == "release:smart-social-contracts/Casals@v0.7.1:casals_backend.wasm.gz"
        assert fetch.module_sha256 == CASALS_V071_MODULE

    def test_every_source_is_fetched_ahead(self, manifest):
        for plan in local.plan_copy(manifest):
            registry = plan.sheet["registry"]
            assert all(r["source"].startswith("local:") for r in registry["wasms"] + registry["bundles"])

    def test_prod_settings_on_a_local_network(self, manifest):
        gaas = {p.name: p for p in local.plan_copy(manifest)}["gaas"]
        env = gaas.sheet["environments"]["local"]
        prod_env = gaas.sheet["environments"]["production"]
        assert env["network"] == "local" and env["dns"] == {"provider": "none"}
        assert env["can_test_mode"] is False and env["test_flags"] == prod_env["test_flags"]
        assert env["portal_url"] == prod_env["portal_url"]
        assert set(gaas.sheet["environments"]) == {"production", "local"}

    def test_no_hosts_and_no_monitor(self):
        env = local.local_environment({"network": "ic", "marketplace_host": "realmsgos.org", "monitor": {"url": "x"},
                                       "cycles": {"budget_tc": 20}})
        assert env["marketplace_host"] == "" and "monitor" not in env
        assert env["cycles"]["budget_tc"] == local.LOCAL_BUDGET_TC

    def test_a_principal_alias_on_the_conductor_is_written_out(self, manifest):
        aliased = copy.deepcopy(manifest)
        sheet = aliased["orchestras"][0]["sheet"]["document"]
        sheet["conductor"]["store"]["controllers"] = ["$self", "$principal:operator", "$deployer"]
        gaas = {p.name: p for p in local.plan_copy(aliased)}["gaas"]
        assert gaas.sheet["conductor"]["store"]["controllers"] == ["$self", "$deployer"]  # operator is $deployer
        assert any("does not resolve $principal:" in n for n in gaas.notes)

    def test_a_referenced_orchestra_comes_up_first(self, manifest):
        # gaas's environment names $orchestra:realms-product/marketplace-backend.
        assert [p.name for p in local.plan_copy(manifest)] == ["realms-product", "gaas"]

    def test_canisters_sharing_a_row_cannot_run_two_artifacts(self, manifest):
        split = copy.deepcopy(manifest)
        _canister(split, "realms-product", "forum-pages")["artifact"] = _canister(split, "gaas", "casals-store")["artifact"]
        with pytest.raises(ValueError, match="one sheet cannot pin both"):
            local.plan_copy(split)

    def test_an_unexplained_module_falls_back_to_its_family_elsewhere(self, manifest):
        lost = copy.deepcopy(manifest)
        c = _canister(lost, "realms-product", "casals-backend")
        c["artifact"] = None
        plan = {p.name: p for p in local.plan_copy(lost)}["realms-product"]
        assert d.registry_row(plan.sheet, "casals-backend")["sha256"] == CASALS_V071_MODULE
        assert any("no published artifact runs" in n for n in plan.notes)


class TestFetch:
    def test_a_download_that_is_not_the_pinned_module_stops_the_copy(self, manifest, tmp_path):
        plans = [p for p in local.plan_copy(manifest) if p.name == "gaas"]

        def download(repo, tag, asset, target):
            target.write_bytes(gzip.compress(b"\0asm not the release"))

        with pytest.raises(ValueError, match="not the module the manifest pins"):
            local.fetch_all(plans, tmp_path, {}, download, lambda p: hashlib.sha256(gzip.decompress(p.read_bytes())).hexdigest())

    def test_a_missing_local_wasm_needs_a_checkout(self, tmp_path):
        plan = local.OrchestraPlan("casals", {}, [local.Fetch("local:seed/x.wasm.gz", "artifacts/x", "f" * 64)])
        with pytest.raises(ValueError, match="needs --checkout casals="):
            local.fetch_all([plan], tmp_path, {}, None, None)

    def test_a_missing_local_bundle_becomes_a_placeholder(self, tmp_path):
        plan = local.OrchestraPlan("casals", {}, [local.Fetch("local:dist", "bundles/dist")])
        local.fetch_all([plan], tmp_path, {"casals": tmp_path / "nowhere"}, None, None)
        assert (tmp_path / "casals" / "bundles" / "dist" / "index.html").exists()
        assert plan.notes and "placeholder" in plan.notes[0]


# ── compare ──────────────────────────────────────────────────────────────────


def _copy_of(manifest: dict) -> dict:
    """The copy as `read_copy` would report it if every canister ran prod's module under prod's controllers."""
    state = {}
    for o in manifest["orchestras"]:
        local_id = {c["name"]: f"local-{o['name']}-{c['name']}" for c in o["canisters"]}
        conductor, deployer = local_id["casals-backend"], f"deployer-{o['name']}"

        def principal(role: str) -> str:
            if role == "$self":
                return conductor
            if role == "$deployer":
                return deployer
            return local_id[role.removeprefix("$canister:").removeprefix("$")]

        state[o["name"]] = {"conductor": conductor, "deployer": deployer, "canisters": {
            c["name"]: {"canister_id": local_id[c["name"]], "module_hash": c["module_hash"],
                        "controllers": [principal(r) for r in c["controllers"]]} for c in o["canisters"]}}
    return state


class TestCompare:
    def test_the_same_modules_and_controllers(self, manifest):
        rows = local.compare(manifest, _copy_of(manifest))
        assert {r["result"] for r in rows} == {"match"} and {r["controllers"] for r in rows} == {"same"}
        assert not local.comparison_failed(rows, strict=True)

    def test_a_wrong_pin_fails(self, manifest):
        state = _copy_of(manifest)
        state["gaas"]["canisters"]["realm-installer"]["module_hash"] = "7" * 64
        rows = local.compare(manifest, state)
        assert [r["canister"] for r in rows if r["result"] == "differs"] == ["realm-installer"]
        assert local.comparison_failed(rows)

    def test_the_same_release_installed_gzipped(self, manifest):
        state = _copy_of(manifest)
        installer = _canister(manifest, "gaas", "realm-installer")
        installer_gz = installer["artifact"]["gzip_sha256"]
        state["gaas"]["canisters"]["realm-installer"]["module_hash"] = installer_gz
        rows = local.compare(manifest, state)
        assert next(r for r in rows if r["canister"] == "realm-installer")["result"] == "same-artifact"
        assert not local.comparison_failed(rows)

    def test_a_missing_canister_fails(self, manifest):
        state = _copy_of(manifest)
        del state["realms-product"]["canisters"]["forum-images"]
        assert local.comparison_failed(local.compare(manifest, state))

    def test_other_controllers_fail(self, manifest):
        state = _copy_of(manifest)
        installer = state["gaas"]["canisters"]["realm-installer"]
        installer["controllers"] = [state["gaas"]["deployer"]]
        rows = local.compare(manifest, state)
        assert next(r for r in rows if r["canister"] == "realm-installer")["controllers"].startswith("differs")
        assert local.comparison_failed(rows)

    def test_the_asset_canister_icp_cli_ships_is_unreproducible(self, manifest):
        # A conductor's frontend runs the asset canister icp-cli fetched as dfinity/sdk's latest release then.
        state = _copy_of(manifest)
        state["gaas"]["canisters"]["casals-frontend"]["module_hash"] = "9" * 64
        rows = local.compare(manifest, state)
        assert next(r for r in rows if r["orchestra"] == "gaas" and r["canister"] == "casals-frontend")["result"] \
            == "unreproducible"
        assert not local.comparison_failed(rows) and local.comparison_failed(rows, strict=True)

    def test_an_unreproducible_module_fails_only_when_strict(self, manifest):
        lost = copy.deepcopy(manifest)
        c = _canister(lost, "realms-product", "casals-backend")
        c["artifact"] = None
        state = _copy_of(lost)
        state["realms-product"]["canisters"]["casals-backend"]["module_hash"] = "8" * 64
        rows = local.compare(lost, state)
        assert next(r for r in rows if r["orchestra"] == "realms-product" and r["canister"] == "casals-backend")["result"] \
            == "unreproducible"
        assert not local.comparison_failed(rows) and local.comparison_failed(rows, strict=True)


# ── the monitor's key ────────────────────────────────────────────────────────


class _Reply:
    def __init__(self, status, body=None):
        self.status_code, self._body = status, body or {}

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def _monitor(monkeypatch, accepts):
    """A monitor that answers /cycles to a bearer in ``accepts`` (None: to anyone) and 401 otherwise."""
    seen = []

    def get(url, headers=None, timeout=None):
        seen.append(dict(headers or {}))
        given = (headers or {}).get("Authorization", "").removeprefix("Bearer ")
        return _Reply(200, {"canisters": []}) if accepts is None or given in accepts else _Reply(401)

    monkeypatch.setattr(d.requests, "get", get)
    return seen


def test_the_monitor_gets_the_key_from_the_environment_as_a_bearer_and_no_record_keeps_it(monkeypatch):
    monkeypatch.setenv(d.MONITOR_KEY_ENV, "read-key-1")
    seen = _monitor(monkeypatch, {"read-key-1"})
    reader = d.ProdReader("https://monitor.test")
    assert reader.monitor("cond-1") == {"canisters": []}
    assert seen == [{"Authorization": "Bearer read-key-1"}]
    assert "read-key-1" not in json.dumps(reader.record)


def test_without_a_key_a_monitor_that_asks_for_one_says_what_is_missing(monkeypatch):
    monkeypatch.delenv(d.MONITOR_KEY_ENV, raising=False)
    seen = _monitor(monkeypatch, {"read-key-1"})
    with pytest.raises(d.MonitorKeyMissing, match="set CASALS_MONITOR_KEY to the operator's token, or to this "
                                                  "conductor's read key"):
        d.ProdReader("https://monitor.test").monitor("cond-1")
    assert seen == [{}]  # nothing was sent in its place


def test_a_key_the_monitor_refuses_is_named_as_refused(monkeypatch):
    monkeypatch.setenv(d.MONITOR_KEY_ENV, "rotated")
    _monitor(monkeypatch, {"read-key-1"})
    with pytest.raises(d.MonitorKeyMissing, match="refused the key in CASALS_MONITOR_KEY for cond-1"):
        d.ProdReader("https://monitor.test").monitor("cond-1")


def test_a_monitor_that_asks_for_no_key_is_read_as_before(monkeypatch):
    monkeypatch.delenv(d.MONITOR_KEY_ENV, raising=False)
    seen = _monitor(monkeypatch, None)
    assert d.ProdReader("https://monitor.test").monitor("cond-1") == {"canisters": []}
    assert seen == [{}]


class TestTheCopyStaysInItsFolders:
    """A manifest someone else made cannot write outside the copy's folder nor take files from outside the checkout."""

    @pytest.mark.parametrize("name", ["../elsewhere", "/tmp/prodcopy-elsewhere", "Realms Product", ""])
    def test_an_orchestra_name_that_is_not_a_plain_folder_name_is_refused(self, manifest, name):
        bad = copy.deepcopy(manifest)
        bad["orchestras"][0]["sheet"]["document"]["name"] = name
        with pytest.raises(ValueError, match="is not a-z, 0-9 and '-'"):
            local.plan_copy(bad)

    @pytest.mark.parametrize("source", ["local:../../outside", "local:/etc/hostname", "local:a/../../outside"])
    def test_a_local_source_outside_the_checkout_is_refused(self, tmp_path, source):
        (tmp_path / "outside").mkdir()
        (tmp_path / "outside" / "secret").write_text("key")
        checkout = tmp_path / "checkouts" / "casals"
        checkout.mkdir(parents=True)
        plan = local.OrchestraPlan("casals", {}, [local.Fetch(source, "bundles/x")])
        with pytest.raises(ValueError, match="not a path inside the checkout|leads out of"):
            local.fetch_all([plan], tmp_path / "work", {"casals": checkout}, None, None)
        assert not (tmp_path / "work" / "casals" / "bundles" / "x").exists()

    def test_a_link_in_a_local_source_is_refused(self, tmp_path):
        (tmp_path / "outside").mkdir()
        (tmp_path / "outside" / "id_ed25519").write_text("key")
        checkout = tmp_path / "checkout"
        (checkout / "dist").mkdir(parents=True)
        (checkout / "dist" / "index.html").write_text("<html>")
        (checkout / "dist" / "ssh").symlink_to(tmp_path / "outside")
        plan = local.OrchestraPlan("casals", {}, [local.Fetch("local:dist", "bundles/dist")])
        with pytest.raises(ValueError, match="symbolic link"):
            local.fetch_all([plan], tmp_path / "work", {"casals": checkout}, None, None)
        assert not list((tmp_path / "work").rglob("id_ed25519"))


def test_apply_runs_casals_up_on_the_local_copy_without_asking(manifest, tmp_path, monkeypatch):
    import types

    from realms.cli.commands import prodcopy as pc

    calls = []

    class Net:
        def __init__(self, **kw):
            pass

        def casals_run(self, path, *args, capture=False):
            calls.append(args)
            return types.SimpleNamespace(returncode=0)

    monkeypatch.setattr(pc.local_mod, "LocalNetwork", Net)
    monkeypatch.setattr(pc.local_mod, "fetch_all", lambda *a, **k: None)
    monkeypatch.setattr(pc, "_compare_and_report", lambda *a, **k: None)
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest))
    pc.apply_cmd(manifest_path=path, to="local", workdir=tmp_path / "work", checkouts=[], only=[], casals="casals",
                 casals_home=tmp_path / "home", port=8999, dry_run=False)
    ups = [args for args in calls if args[:1] == ("up",)]
    assert ups and all("--local" in args and "--yes" in args for args in ups)
