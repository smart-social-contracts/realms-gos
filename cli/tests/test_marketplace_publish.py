"""`realms marketplace publish`: manifests → listings → create + approve calls."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import typer

from realms.cli.commands import marketplace_publish as mp


def _tree(tmp_path: Path) -> Path:
    ext = tmp_path / "extensions" / "extensions"
    (ext / "llm_chat").mkdir(parents=True)
    (ext / "llm_chat" / "manifest.json").write_text(json.dumps({
        "name": "llm_chat", "version": "1.0.22", "description": "Ask \"things\"",
        "sidebar_label": {"en": "AI Assistant", "es": "Asistente"}, "categories": ["oversight"], "icon": "brain",
        "doc_url": "https://example.org/doc",
    }))
    (ext / "_shared").mkdir()
    (ext / "_shared" / "manifest.json").write_text("{}")
    (ext / "no_manifest").mkdir()
    cdx = tmp_path / "codices" / "codices"
    (cdx / "agora").mkdir(parents=True)
    (cdx / "agora" / "manifest.json").write_text(json.dumps({
        "id": "agora", "version": "0.9.6", "name": "Agora", "description": "Migration codex", "kind": "codex",
        "realm_type": "municipality", "categories": ["governance"],
    }))
    return tmp_path


class TestDiscovery:
    def test_walks_like_files_publish(self, tmp_path):
        listings = mp.discover(_tree(tmp_path))
        assert [(l.kind, l.item_id) for l in listings] == [("codex", "agora"), ("extension", "llm_chat")]

    def test_filters(self, tmp_path):
        root = _tree(tmp_path)
        assert [l.item_id for l in mp.discover(root, extensions_only=True)] == ["llm_chat"]
        assert [l.item_id for l in mp.discover(root, codices={"nope"})] == ["llm_chat"]

    def test_deprecated_extension_is_not_listed(self, tmp_path):
        # Publishing it would relist it (update_extension sets is_active), undoing its delisting.
        root = _tree(tmp_path)
        (root / "extensions" / "extensions" / "census").mkdir()
        (root / "extensions" / "extensions" / "census" / "manifest.json").write_text(json.dumps({
            "name": "census", "version": "0.1.0", "deprecated": True,
        }))
        assert [l.item_id for l in mp.discover(root)] == ["agora", "llm_chat"]
        assert [l.item_id for l in mp.discover(root, extensions={"census"})] == ["agora"]

    def test_extension_fields_and_namespace(self, tmp_path):
        ext = [l for l in mp.discover(_tree(tmp_path)) if l.kind == "extension"][0]
        assert ext.fields["name"] == "AI Assistant"
        assert ext.fields["categories"] == "oversight"
        assert ext.fields["download_url"] == "https://example.org/doc"
        assert mp.namespace_for(ext) == "ext/llm_chat/1.0.22"

    def test_legacy_codex_fields_and_namespace(self, tmp_path):
        # No backend/ dir: the legacy loose-files layout, still under the deprecated codex/ prefix
        cdx = [l for l in mp.discover(_tree(tmp_path)) if l.kind == "codex"][0]
        assert cdx.fields["realm_type"] == "municipality"
        assert cdx.fields["name"] == "Agora"
        assert mp.namespace_for(cdx) == "codex/agora/0.9.6"
        assert mp.item_kind_for(cdx) == "codex"

    def test_unified_codex_is_listed_where_files_publish_put_it(self, tmp_path):
        # kind: codex + backend/ (every first-party codex): `realms files publish`
        # uploads it through the extension pipeline to ext/<id>/<version>, so the
        # listing must name that namespace or review_listing finds "no files".
        root = _tree(tmp_path)
        (root / "codices" / "codices" / "agora" / "backend").mkdir()
        cdx = [l for l in mp.discover(root) if l.kind == "codex"][0]
        assert mp.namespace_for(cdx) == "ext/agora/0.9.6"
        assert mp.item_kind_for(cdx) == "codex"   # still reviewed as a codex
        assert 'file_registry_namespace = "ext/agora/0.9.6"' in mp.listing_input(cdx, "reg")

    def test_extension_screenshots_come_from_the_manifest(self):
        lst = mp.extension_listing({
            "name": "member_dashboard", "version": "1.1.20",
            "screenshots": ["screenshots/01-overview.png", " screenshots/02-detail.png ", "", 7],
        }, "member_dashboard")
        assert lst.fields["screenshots"] == "screenshots/01-overview.png,screenshots/02-detail.png"
        assert 'screenshots = "screenshots/01-overview.png,screenshots/02-detail.png"' in mp.listing_input(lst, "reg")

    def test_extension_without_screenshots_lists_none(self, tmp_path):
        ext = [l for l in mp.discover(_tree(tmp_path)) if l.kind == "extension"][0]
        assert ext.fields["screenshots"] == ""
        assert mp.extension_listing({"name": "x", "version": "1", "screenshots": "a.png"}, "x").fields["screenshots"] == ""

    def test_missing_version_is_refused(self):
        with pytest.raises(ValueError, match="no version"):
            mp.extension_listing({"name": "x"}, "x")


class TestCandid:
    def test_text_escaping(self):
        assert mp.candid_text('a "b" \\ c') == '"a \\"b\\" \\\\ c"'

    def test_record_types(self):
        rec = mp.candid_record({"s": "x", "n": 0, "b": True})
        assert rec == '(record { s = "x"; n = 0 : nat64; b = true })'

    def test_listing_input_carries_registry(self, tmp_path):
        ext = [l for l in mp.discover(_tree(tmp_path)) if l.kind == "extension"][0]
        rec = mp.listing_input(ext, "reg-id")
        assert 'file_registry_canister_id = "reg-id"' in rec
        assert 'file_registry_namespace = "ext/llm_chat/1.0.22"' in rec
        assert 'description = "Ask \\"things\\""' in rec


class TestResults:
    def test_generic_result(self):
        assert mp.parse_generic_result('(variant { Ok = "created:llm_chat" })') == (True, "created:llm_chat")
        ok, msg = mp.parse_generic_result('(variant { Err = "An active developer license is required" })')
        assert ok is False and "license" in msg

    def test_generic_result_with_hashed_variant_tags(self):
        # icp prints candid field-id hashes when it cannot fetch the .did: 17_724 = Ok, 3_456_837 = Err
        assert mp.parse_generic_result('(variant { 17_724 = "updated:hello_world" })') == (True, "updated:hello_world")
        ok, msg = mp.parse_generic_result('(variant { 3_456_837 = "nope" })')
        assert ok is False and msg == "nope"

    def test_review_result(self):
        assert mp.parse_review_result(json.dumps({"success": True, "verification_status": "verified"})) == (True, "verified")
        assert mp.parse_review_result(json.dumps({"success": False, "error": "reviewers only"})) == (False, "reviewers only")


class TestPublish:
    def test_creates_then_reviews_each_listing(self, tmp_path):
        calls = []

        def fake_call(canister, method, arg, network, identity, **kw):
            calls.append((method, arg))
            signers.append((method, identity))
            if method.startswith("create_"):
                return '(variant { Ok = "created:x" })'
            return json.dumps({"success": True, "verification_status": "verified"})

        signers = []
        digests = {}

        def digest_of(namespace):
            digests[namespace] = "sha256:" + f"{len(digests):02x}" * 32
            return digests[namespace]

        root = _tree(tmp_path)
        ok, failed, waiting = mp.publish_listings(mp.discover(root), marketplace="mp", registry="reg",
                                                  network="ic", identity="op", approve=True, call=fake_call,
                                                  digest_of=digest_of, reviewer_identity="rev")
        assert (ok, failed, waiting) == (2, 0, [])
        assert [m for m, _ in calls] == ["create_codex", "review_package", "create_extension", "review_package"]
        # Published by one key, reviewed by the other: nobody reviews a listing of their own
        assert signers == [("create_codex", "op"), ("review_package", "rev"), ("create_extension", "op"),
                           ("review_package", "rev")]
        agora, llm_chat = digests.values()
        # The review names the version on offer and the digest of what the registry holds in its namespace
        assert list(digests) == [mp.namespace_for(lst) for lst in mp.discover(root)]
        assert calls[1][1].startswith('("codex", "agora", ') and calls[1][1].endswith(
            f', "{agora}", true, "first-party package")')
        # review_package speaks the marketplace's item_kind vocabulary: ext, not extension
        assert calls[3][1] == f'("ext", "llm_chat", "1.0.22", "{llm_chat}", true, "first-party package")'

    def test_a_package_the_registry_cannot_hash_is_not_approved(self, tmp_path):
        calls = []

        def fake_call(canister, method, arg, network, identity, **kw):
            calls.append(method)
            return '(variant { Ok = "created:x" })'

        def digest_of(namespace):
            raise ValueError("list_files: no such namespace")

        ok, failed, waiting = mp.publish_listings(mp.discover(_tree(tmp_path)), marketplace="mp", registry="reg",
                                                  network="ic", identity="op", approve=True, call=fake_call,
                                                  digest_of=digest_of, reviewer_identity="rev")
        assert (ok, failed, waiting) == (0, 2, [])
        assert "review_package" not in calls

    def test_failed_create_skips_review_and_counts(self, tmp_path):
        def fake_call(canister, method, arg, network, identity, **kw):
            return '(variant { Err = "An active developer license is required" })'

        ok, failed, waiting = mp.publish_listings(mp.discover(_tree(tmp_path)), marketplace="mp", registry="reg",
                                                  network="ic", identity="op", approve=True, call=fake_call,
                                                  reviewer_identity="rev")
        assert (ok, failed, waiting) == (0, 2, [])

    def test_no_approve_only_creates(self, tmp_path):
        methods = []

        def fake_call(canister, method, arg, network, identity, **kw):
            methods.append(method)
            return '(variant { Ok = "updated:x" })'

        mp.publish_listings(mp.discover(_tree(tmp_path)), marketplace="mp", registry="reg",
                            network="ic", identity=None, approve=False, call=fake_call)
        assert methods == ["create_codex", "create_extension"]


class TestWithoutAReviewer:
    def test_listings_are_published_and_wait_for_a_review(self, tmp_path):
        methods = []

        def fake_call(canister, method, arg, network, identity, **kw):
            methods.append(method)
            return '(variant { Ok = "created:x" })'

        ok, failed, waiting = mp.publish_listings(mp.discover(_tree(tmp_path)), marketplace="mp", registry="reg",
                                                  network="ic", identity="op", approve=True, call=fake_call)
        assert methods == ["create_codex", "create_extension"]
        assert (ok, failed) == (2, 0) and [lst.item_id for lst in waiting] == ["agora", "llm_chat"]

    def test_the_command_says_what_waits_and_how_to_review_it_and_never_calls_it_verified(self, tmp_path, monkeypatch,
                                                                                         capsys):
        root = _tree(tmp_path)

        def fake_publish(listings, **kwargs):
            listings = list(listings)
            return len(listings), 0, listings

        monkeypatch.setattr(mp, "publish_listings", fake_publish)
        mp.marketplace_publish_command(marketplace="mp", registry="reg", network="local", identity="op",
                                       extensions_only=False, codices_only=False, extensions_filter="",
                                       codices_filter="", approve=True, project_root=root)
        out = capsys.readouterr().out
        assert "waiting for a review" in out and "verified" not in out and "live" not in out
        assert "--review-only" in out and "--codices agora" in out and "--extensions llm_chat" in out
        assert "--packages-lock <release packages.lock.json>" in " ".join(out.split())

    def test_off_local_the_review_command_names_the_publishers_list(self, tmp_path, monkeypatch, capsys):
        lock = tmp_path / "packages.lock.json"
        lock.write_text(json.dumps({"format": "realms-packages-lock/1", "packages": {}}))
        monkeypatch.setattr("realms.cli.package_digest.read_lock", lambda raw: {})
        monkeypatch.setattr(mp, "publish_listings", lambda listings, **kw: (1, 0, list(listings)[:1]))
        mp.marketplace_publish_command(marketplace="mp", registry="reg", network="ic", identity="op",
                                       extensions_only=False, codices_only=False, extensions_filter="",
                                       codices_filter="", approve=True, packages_lock=str(lock),
                                       project_root=_tree(tmp_path / "tree"))
        out = "".join(capsys.readouterr().out.split())  # the console wraps long paths
        assert f"--packages-lock{lock}--reviews-file<fileforaCasalscommander>" in out

    def test_review_only_reviews_as_the_reviewer_and_creates_nothing(self, tmp_path):
        calls = []

        def fake_call(canister, method, arg, network, identity, **kw):
            calls.append((method, identity))
            return json.dumps({"success": True, "verification_status": "verified"})

        ok, failed, waiting = mp.publish_listings(mp.discover(_tree(tmp_path)), marketplace="mp", registry="reg",
                                                  network="ic", identity=None, approve=True, call=fake_call,
                                                  reviewer_identity="rev", review_only=True,
                                                  digest_of=lambda ns: "sha256:" + "0" * 64)
        assert calls == [("review_package", "rev"), ("review_package", "rev")]
        assert (ok, failed, waiting) == (2, 0, [])

    def test_a_reviewer_who_is_the_publisher_is_refused_before_anything_is_sent(self, tmp_path):
        with pytest.raises(typer.Exit):
            mp.marketplace_publish_command(marketplace="mp", registry="reg", network="ic", identity="op",
                                           extensions_only=False, codices_only=False, extensions_filter="",
                                           codices_filter="", approve=True, reviewer_identity="op",
                                           project_root=_tree(tmp_path))

    def test_review_only_needs_the_reviewer(self, tmp_path):
        with pytest.raises(typer.Exit):
            mp.marketplace_publish_command(marketplace="mp", registry="reg", network="ic", identity="op",
                                           extensions_only=False, codices_only=False, extensions_filter="",
                                           codices_filter="", approve=True, review_only=True,
                                           project_root=_tree(tmp_path))


class TestForACommander:
    """--reviews-file: every review goes in one text, for the call a Casals commander makes, and none is sent."""

    def run(self, tmp_path, monkeypatch, answer='(variant { Ok = "created:x" })', **kw):
        calls = []

        def call(canister, method, arg, network, identity, **_):
            calls.append((method, identity))
            return answer() if callable(answer) else answer

        monkeypatch.setattr(mp.publish_listings, "__kwdefaults__", {**mp.publish_listings.__kwdefaults__, "call": call,
                                                                    "digest_of": lambda ns: "sha256:" + "0" * 64})
        args = dict(marketplace="mp", registry="reg", network="local", identity="op", extensions_only=False,
                    codices_only=False, extensions_filter="", codices_filter="", approve=True,
                    reviews_file=str(tmp_path / "reviews.json"), project_root=_tree(tmp_path / "tree"))
        try:
            mp.marketplace_publish_command(**{**args, **kw})
        finally:
            self.calls = calls

    def test_it_lists_and_writes_every_review_as_one_text(self, tmp_path, monkeypatch, capsys):
        self.run(tmp_path, monkeypatch)
        assert self.calls == [("create_codex", "op"), ("create_extension", "op")]
        versions = {lst.item_id: lst.fields["version"] for lst in mp.discover(tmp_path / "tree")}
        text = (tmp_path / "reviews.json").read_text()
        assert "\n" not in text and json.loads(text) == {"reviews": [
            {"kind": kind, "id": name, "version": versions[name], "digest": "sha256:" + "0" * 64, "approve": True,
             "notes": "first-party package"} for kind, name in (("codex", "agora"), ("ext", "llm_chat"))]}
        out = capsys.readouterr().out
        assert "2 listing(s) waiting for a review" in out and '"reviewed": 2' in out and "verified" not in out
        assert f"--review-only -m mp -r reg -n local --packages-lock <release packages.lock.json> --reviews-file {tmp_path}" in out

    def test_review_only_sends_nothing_and_takes_the_releases_digests(self, tmp_path, monkeypatch):
        versions = {lst.item_id: (lst.kind, lst.fields["version"]) for lst in mp.discover(_tree(tmp_path / "probe"))}
        lock = {name: {"kind": kind, "version": version, "digest": "sha256:" + "a" * 64}
                for name, (kind, version) in versions.items()}
        monkeypatch.setattr("realms.cli.package_digest.read_lock", lambda raw: lock)
        (tmp_path / "lock.json").write_text("{}")
        self.run(tmp_path, monkeypatch, review_only=True, identity=None, network="ic",
                 packages_lock=str(tmp_path / "lock.json"))
        reviews = json.loads((tmp_path / "reviews.json").read_text())["reviews"]
        assert self.calls == [] and {r["digest"] for r in reviews} == {"sha256:" + "a" * 64}

    def test_the_listings_that_went_through_keep_their_reviews_when_another_fails(self, tmp_path, monkeypatch, capsys):
        answers = iter(['(variant { Err = "no licence" })', '(variant { Ok = "created:x" })'])
        with pytest.raises(typer.Exit) as stopped:
            self.run(tmp_path, monkeypatch, answer=lambda: next(answers))
        assert stopped.value.exit_code == 1 and "1 listing(s) failed, 1 ok" in capsys.readouterr().out
        assert [r["id"] for r in json.loads((tmp_path / "reviews.json").read_text())["reviews"]] == ["llm_chat"]

    def test_no_older_text_stays_when_every_listing_fails(self, tmp_path, monkeypatch):
        (tmp_path / "reviews.json").write_text("an older release")
        with pytest.raises(typer.Exit):
            self.run(tmp_path, monkeypatch, answer='(variant { Err = "no licence" })')
        assert (tmp_path / "reviews.json").read_text() == ""

    def test_a_file_that_cannot_be_written_stops_it_before_anything_is_sent(self, tmp_path, monkeypatch):
        with pytest.raises(typer.Exit) as stopped:
            self.run(tmp_path, monkeypatch, reviews_file=str(tmp_path / "missing" / "reviews.json"))
        assert stopped.value.exit_code == 2 and self.calls == []

    @pytest.mark.parametrize("kw", [{"reviewer_identity": "rev"}, {"approve": False}])
    def test_the_commander_is_the_only_reviewer(self, tmp_path, monkeypatch, kw):
        with pytest.raises(typer.Exit) as stopped:
            self.run(tmp_path, monkeypatch, **kw)
        assert stopped.value.exit_code == 2 and self.calls == []


class TestWithARelease:
    """--packages-lock: a review names the digest the release's list has for the listing's id and version."""

    def _run(self, tmp_path, lock):
        calls = []

        def fake_call(canister, method, arg, network, identity, **kw):
            calls.append((method, arg))
            if method.startswith("create_"):
                return '(variant { Ok = "created:x" })'
            return json.dumps({"success": True, "verification_status": "verified"})

        def registry_must_not_be_asked(namespace):
            raise AssertionError("with a release's list the registry's files are not what the review names")

        result = mp.publish_listings(mp.discover(_tree(tmp_path)), marketplace="mp", registry="reg", network="ic",
                                     identity="op", approve=True, call=fake_call, reviewer_identity="rev",
                                     digest_of=registry_must_not_be_asked, lock=lock)
        return result, calls

    def test_the_review_names_the_listed_digest(self, tmp_path):
        lock = {"agora": {"kind": "codex", "version": "1.0.0", "digest": "sha256:" + "1" * 64},
                "llm_chat": {"kind": "extension", "version": "1.0.22", "digest": "sha256:" + "2" * 64}}
        root = _tree(tmp_path / "probe")
        lock["agora"]["version"] = [lst for lst in mp.discover(root) if lst.item_id == "agora"][0].fields["version"]
        (ok, failed, waiting), calls = self._run(tmp_path, lock)
        assert (ok, failed) == (2, 0)
        reviews = [arg for method, arg in calls if method == "review_package"]
        assert f'"{"sha256:" + "1" * 64}"' in reviews[0] and f'"{"sha256:" + "2" * 64}"' in reviews[1]

    def test_a_listing_the_release_lacks_or_has_at_another_version_is_a_failure_not_a_review(self, tmp_path):
        lock = {"llm_chat": {"kind": "extension", "version": "9.9.9", "digest": "sha256:" + "2" * 64}}
        (ok, failed, waiting), calls = self._run(tmp_path, lock)
        assert (ok, failed) == (0, 2)
        assert [method for method, _ in calls if method == "review_package"] == []

    def test_without_a_list_the_command_says_what_a_review_vouches_for(self, tmp_path, monkeypatch, capsys):
        monkeypatch.setattr(mp, "publish_listings", lambda listings, **kw: (len(list(listings)), 0, []))
        mp.marketplace_publish_command(marketplace="mp", registry="reg", network="local", identity="op",
                                       extensions_only=False, codices_only=False, extensions_filter="",
                                       codices_filter="", approve=True, reviewer_identity="rev",
                                       project_root=_tree(tmp_path))
        out = " ".join(capsys.readouterr().out.split())
        assert "the digest of what the registry holds now" in out and "--packages-lock" in out

    def test_the_list_is_read_with_the_installers_rules(self, tmp_path):
        bad = tmp_path / "packages.lock.json"
        bad.write_text('{"format": "something else"}')
        with pytest.raises(typer.Exit):
            mp.marketplace_publish_command(marketplace="mp", registry="reg", network="ic", identity="op",
                                           extensions_only=False, codices_only=False, extensions_filter="",
                                           codices_filter="", approve=True, reviewer_identity="rev",
                                           packages_lock=str(bad), project_root=_tree(tmp_path / "tree"))


class TestTheReleasesListIsRequired:
    """A review names the digest a release's packages.lock.json lists, not what the registry holds when it runs."""

    def _run(self, tmp_path, monkeypatch, **kw):
        sent = []
        monkeypatch.setattr(mp, "publish_listings", lambda listings, **k: sent.append(1) or (1, 0, []))
        args = dict(marketplace="mp", registry="reg", network="ic", identity="op", extensions_only=False,
                    codices_only=False, extensions_filter="", codices_filter="", approve=True,
                    project_root=_tree(tmp_path / "tree"))
        args.update(kw)
        mp.marketplace_publish_command(**args)
        return sent

    @pytest.mark.parametrize("kw", [
        {"network": "ic", "reviewer_identity": "rev"},
        {"network": "staging"},
        {"network": "local", "review_only": True, "reviewer_identity": "rev"},
        {"network": "ic", "review_only": True, "reviewer_identity": "rev"},
    ], ids=["review on ic", "publish for a later review on staging", "review-only on local", "review-only on ic"])
    def test_without_the_list_nothing_is_sent(self, tmp_path, monkeypatch, capsys, kw):
        sent = []
        with pytest.raises(typer.Exit) as exit_:
            sent = self._run(tmp_path, monkeypatch, **kw)
        assert exit_.value.exit_code == 2 and sent == []
        assert "needs --packages-lock" in " ".join(capsys.readouterr().out.split())

    @pytest.mark.parametrize("kw", [{"network": "ic", "approve": False}, {"network": "local", "reviewer_identity": "rev"}],
                             ids=["no review at all", "a review on a local replica"])
    def test_a_run_that_reviews_nothing_or_reviews_locally_needs_no_list(self, tmp_path, monkeypatch, kw):
        assert self._run(tmp_path, monkeypatch, **kw) == [1]
