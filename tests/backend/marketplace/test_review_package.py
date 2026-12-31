"""What a review vouches for: the package digest the reviewer saw, of the version on offer, in the namespace a realm
installs from, on the marketplace's own registry. Nobody reviews their own listing, and the decision written after the
registry's reply changes the review status and nothing else."""

import json

import pytest

from marketplace_backend.api import admin as admin_api
from marketplace_backend.api import approval as approval_api
from marketplace_backend.api import config as config_api
from marketplace_backend.api import extensions as ext_api
from marketplace_backend.api import transfers as transfers_api
from marketplace_backend.api import verification as ver_api
from marketplace_backend.core.models import CodexListingEntity, ExtensionListingEntity

from .conftest import grant_license, settle
from .test_approval_pipeline import DIGEST, REGISTRY, FakeRegistry, publish_extension
from .test_codices import _create as create_codex

DEV = "dev-principal"
REVIEWER = "reviewer-principal"


@pytest.fixture(autouse=True)
def _marketplace(as_caller):
    as_caller("controller", controller=True)
    assert config_api.set_file_registry_canister_id(REGISTRY)["success"]
    assert config_api.add_reviewer(REVIEWER)["success"]
    grant_license(DEV)
    as_caller(DEV)
    assert publish_extension(DEV)["success"]
    as_caller(REVIEWER)


def review(monkeypatch, registry, during=None, **kwargs):
    """review_package as REVIEWER, ``during`` run while the registry answers (as other calls would run then)."""
    monkeypatch.setattr(approval_api, "FileRegistryService", lambda principal: registry)
    monkeypatch.setattr(approval_api.Principal, "from_str", staticmethod(lambda v: v), raising=False)
    args = dict(caller=REVIEWER, item_kind="ext", item_id="voting", version="1.0.0", digest=DIGEST, approve=True,
                notes="")
    args.update(kwargs)
    generator = approval_api.review_package(**args)
    try:
        generator.send(None)
        if during is not None:
            during()
        generator.send(registry.response)
    except StopIteration as stop:
        return stop.value
    raise AssertionError("the review asked more than one call")


def status():
    listing = ExtensionListingEntity["voting"]
    return listing.verification_status, bool(listing.is_active)


def test_an_approval_names_the_digest_and_the_registry_is_told_it(monkeypatch):
    registry = FakeRegistry('{"ok": true, "file_count": 3, "digest": "%s"}' % DIGEST)
    r = review(monkeypatch, registry)
    assert r["success"] is True and r["digest"] == DIGEST
    assert json.loads(registry.calls[0]) == {"namespace": "ext/voting/1.0.0", "status": "approved", "notes": "",
                                             "digest": DIGEST}
    assert status() == ("verified", True)


@pytest.mark.parametrize("digest", ["", "sha256:abc", "md5:" + "0" * 32, "sha256:" + "AB" * 32])
def test_an_approval_without_a_well_formed_digest_is_refused_and_nothing_is_sent(monkeypatch, digest):
    registry = FakeRegistry()
    r = review(monkeypatch, registry, digest=digest)
    assert r["success"] is False and "digest" in r["error"]
    assert registry.calls == []
    assert status() == ("pending_review", True)


def test_the_old_name_takes_a_rejection_and_refuses_an_approval(monkeypatch):
    registry = FakeRegistry()
    monkeypatch.setattr(approval_api, "FileRegistryService", lambda principal: registry)
    monkeypatch.setattr(approval_api.Principal, "from_str", staticmethod(lambda v: v), raising=False)
    refused = approval_api.review_listing(caller=REVIEWER, item_kind="ext", item_id="voting", approve=True, notes="")
    with pytest.raises(StopIteration) as stop:
        refused.send(None)
    assert "review_package" in stop.value.value["error"]
    assert registry.calls == []


def test_the_registrys_refusal_of_a_digest_reaches_the_reviewer_and_changes_nothing(monkeypatch):
    registry = FakeRegistry('{"error": "the files changed since the review: reviewed %s, now sha256:%s"}'
                            % (DIGEST, "cd" * 32))
    r = review(monkeypatch, registry)
    assert r["success"] is False and "the files changed since the review" in r["error"]
    assert status() == ("pending_review", True)


def test_notes_longer_than_the_listing_holds_are_refused_before_the_registry_is_asked(monkeypatch):
    registry = FakeRegistry('{"ok": true}')
    monkeypatch.setattr(approval_api, "FileRegistryService", lambda principal: registry)
    row = {"kind": "ext", "id": "voting", "version": "1.0.0", "approve": False, "notes": "n" * 1025}
    with pytest.raises(StopIteration) as done:
        next(approval_api.review_packages(caller=REVIEWER, args=json.dumps({"reviews": [row]})))
    assert "verification_notes" in done.value.value["failed"][0]["error"]
    assert registry.calls == [] and status() == ("pending_review", True)


def test_a_review_of_another_version_than_the_one_on_offer_is_refused(monkeypatch):
    registry = FakeRegistry()
    r = review(monkeypatch, registry, version="0.9.0")
    assert r["success"] is False and "is at version 1.0.0" in r["error"]
    assert registry.calls == []


def test_nobody_reviews_their_own_listing(as_caller, monkeypatch):
    as_caller("controller", controller=True)
    assert config_api.add_reviewer(DEV)["success"]
    as_caller(DEV)
    registry = FakeRegistry()
    r = review(monkeypatch, registry, caller=DEV)
    assert r["success"] is False and "of their own" in r["error"]
    r = ver_api.set_verification_status(item_kind="ext", item_id="voting", status="rejected", notes="")
    assert r["success"] is False and "of their own" in r["error"]
    assert registry.calls == [] and status() == ("pending_review", True)


def test_a_controller_who_owns_the_listing_does_not_review_it_either(as_caller, monkeypatch):
    as_caller("controller", controller=True)
    assert publish_extension("controller", ext_id="mine")["success"]
    registry = FakeRegistry()
    r = review(monkeypatch, registry, caller="controller", item_id="mine")
    assert r["success"] is False and "of their own" in r["error"]


def test_a_new_version_published_while_the_registry_answers_keeps_its_review_pending(as_caller, monkeypatch):
    def owner_publishes_a_new_version():
        as_caller(DEV)
        assert publish_extension(DEV, version="1.1.0")["success"]
        as_caller(REVIEWER)

    r = review(monkeypatch, FakeRegistry(), during=owner_publishes_a_new_version)
    assert r["success"] is False and "moved to version 1.1.0" in r["error"]
    assert status() == ("pending_review", True)
    assert ExtensionListingEntity["voting"].version == "1.1.0"


def resubmit(**change):
    """DEV submits the listing at 1.0.0 again, as publish_extension made it, with ``change``."""
    base = dict(developer=DEV, extension_id="voting", name="Voting", description="", version="1.0.0", price_e8s=0,
                icon="", categories="", screenshots="", file_registry_canister_id=REGISTRY,
                file_registry_namespace="ext/voting/1.0.0", download_url="")
    return ext_api.create_extension(**{**base, **change})


@pytest.mark.parametrize("change", [{"description": "Something else"}, {"name": "Voting 2"},
                                    {"download_url": "https://example.org/other.zip"}, {"screenshots": "shots/b.png"}])
def test_an_owners_change_of_the_version_under_review_while_the_registry_answers_keeps_it_pending(
        as_caller, monkeypatch, change):
    def owner_changes_the_listing():
        as_caller(DEV)
        assert resubmit(**change)["success"]
        as_caller(REVIEWER)

    r = review(monkeypatch, FakeRegistry(), during=owner_changes_the_listing)
    assert r["success"] is False and "changed by its owner while the decision was recorded" in r["error"]
    assert status() == ("pending_review", True)


def test_an_owners_resubmission_of_the_same_listing_while_the_registry_answers_is_reviewed(as_caller, monkeypatch):
    def owner_resubmits():
        as_caller(DEV)
        assert resubmit()["success"]
        as_caller(REVIEWER)

    r = review(monkeypatch, FakeRegistry(), during=owner_resubmits)
    assert r["success"] is True and status() == ("verified", True)


def test_a_like_while_the_registry_answers_leaves_the_review_as_it_is(as_caller, monkeypatch):
    from marketplace_backend.api import likes as likes_api

    def someone_likes_it():
        assert likes_api.like_item("member-1", "ext", "voting")["success"]

    r = review(monkeypatch, FakeRegistry(), during=someone_likes_it)
    assert r["success"] is True and status() == ("verified", True)


def test_an_admins_takedown_while_the_registry_answers_stays(as_caller, monkeypatch):
    def admin_takes_it_down():
        as_caller("controller", controller=True)
        assert admin_api.set_listing_active("ext", "voting", False)["success"]
        as_caller(REVIEWER)

    r = review(monkeypatch, FakeRegistry(), during=admin_takes_it_down)
    assert r["success"] is True
    assert status() == ("verified", False)
    assert ext_api.list_extensions_page(0, 10, True)["listings"] == []


def test_a_codex_is_reviewed_where_a_realm_installs_it_from(as_caller, monkeypatch):
    as_caller("dev-1")
    assert create_codex()["success"]
    codex = CodexListingEntity["syntropia__membership"]
    as_caller(REVIEWER)
    registry = FakeRegistry()
    r = review(monkeypatch, registry, item_kind="codex", item_id=codex.codex_id, version=codex.version)
    assert r["success"] is True
    assert json.loads(registry.calls[0])["namespace"] == f"ext/{codex.codex_id}/{codex.version}"


# ---- an extension and a codex of one id share the registry's ext/<id>: one developer holds that id


def _codex_named(developer, codex_id="voting", version="1.0.0"):
    from marketplace_backend.api import codices as cx_api

    grant_license(developer)
    return cx_api.create_codex(developer=developer, codex_id=codex_id, realm_type="generic", name="c", description="",
                               version=version, price_e8s=0, icon="", categories="", file_registry_canister_id="",
                               file_registry_namespace="")


def test_a_codex_named_like_another_developers_extension_is_refused(as_caller):
    as_caller("someone-else")
    r = _codex_named("someone-else")
    assert r["success"] is False and "belongs to another developer, as an extension" in r["error"]
    assert CodexListingEntity["voting"] is None


def test_an_extension_named_like_another_developers_codex_is_refused(as_caller):
    as_caller("someone-else")
    assert _codex_named("someone-else", codex_id="lex")["success"]
    as_caller(DEV)
    r = publish_extension(DEV, ext_id="lex")
    assert r["success"] is False and "belongs to another developer, as a codex" in r["error"]


def test_one_developer_may_hold_both_kinds_of_one_id(as_caller):
    as_caller(DEV)
    assert _codex_named(DEV)["success"]


def test_an_upload_to_an_id_whose_other_kind_belongs_to_another_developer_is_refused(as_caller):
    from marketplace_backend.api import uploads as up_api

    grant_license("someone-else")
    as_caller("someone-else")
    r = up_api.check_upload(caller="someone-else", item_kind="codex", item_id="voting", version="1.0.0")
    assert r["success"] is False and "belongs to another developer" in r["error"]
    as_caller(DEV)
    assert up_api.check_upload(caller=DEV, item_kind="ext", item_id="voting", version="1.0.0")["success"]


def test_a_pair_of_two_developers_made_before_the_rule_is_not_reviewed(as_caller, monkeypatch):
    CodexListingEntity(codex_alias="voting", codex_id="voting", developer="someone-else", version="1.0.0",
                       verification_status="pending_review", is_active=True, installs=0, likes=0)
    registry = FakeRegistry()
    r = review(monkeypatch, registry)
    assert r["success"] is False and "belong to different developers" in r["error"]
    r = review(monkeypatch, registry, item_kind="codex")
    assert r["success"] is False and "an admin deletes one of them" in r["error"]
    assert registry.calls == []


# ---- a list of reviews in one JSON text, as Casals' conductor sends it


OK = '{"ok": true, "file_count": 3}'
VOTING = {"kind": "ext", "id": "voting", "version": "1.0.0", "digest": DIGEST, "approve": True}


@pytest.fixture
def batch(monkeypatch, as_caller):
    """review_packages as ``caller``, the registry giving ``replies`` in turn. The conductor, which controls the marketplace,
    has no seat of its own."""
    registry = FakeRegistry()
    monkeypatch.setattr(approval_api, "FileRegistryService", lambda principal: registry)
    monkeypatch.setattr(approval_api.Principal, "from_str", staticmethod(lambda v: v), raising=False)
    as_caller(DEV)
    assert create_codex(developer=DEV)["success"]
    as_caller("conductor", controller=True)

    def run(args, *replies, caller="conductor"):
        generator, sent = approval_api.review_packages(caller=caller, args=args), None
        try:
            for reply in [*replies, None]:
                generator.send(sent)
                as_caller("someone-else")  # only the caller the call came with counts once the registry has answered
                sent = reply
        except StopIteration as stop:
            return stop.value, [json.loads(call) for call in registry.calls]
        raise AssertionError("more calls than replies")

    return run


def test_the_conductor_reviews_a_list_in_one_call(batch):
    codex = {"kind": "codex", "id": "syntropia/membership", "version": "0.1.0", "approve": False, "notes": "too broad"}
    r, calls = batch(json.dumps({"reviews": [VOTING, codex]}), OK, OK)
    assert r == {"success": True, "reviewed": 2, "failed": []}
    assert calls == [{"namespace": "ext/voting/1.0.0", "status": "approved", "notes": "", "digest": DIGEST},
                     {"namespace": "ext/syntropia/membership/0.1.0", "status": "rejected", "notes": "too broad"}]
    assert status() == ("verified", True)
    assert CodexListingEntity["syntropia__membership"].verification_status == "rejected"


def test_a_refused_review_is_named_and_the_others_go_through(batch):
    r, calls = batch(json.dumps({"reviews": [{**VOTING, "version": "2.0.0"}, {**VOTING, "id": "nope"}, VOTING]}), OK)
    assert (r["success"], r["reviewed"], len(calls)) == (False, 1, 1)
    assert [(f["kind"], f["id"]) for f in r["failed"]] == [("ext", "voting"), ("ext", "nope")]
    assert "review the version on offer" in r["failed"][0]["error"] and r["failed"][1]["error"] == "Listing not found"
    assert status() == ("verified", True)


@pytest.mark.parametrize("args", ["", "no json", "[]", "{}", '{"reviews": []}', '{"reviews": "voting"}',
                                  json.dumps({"reviews": [VOTING, {"kind": "ext", "id": "voting"}]}),
                                  json.dumps({"reviews": [VOTING, {**VOTING, "approve": "no"}]}),
                                  json.dumps({"reviews": [VOTING, {**VOTING, "version": 1}]})])
def test_a_malformed_list_is_refused_whole_and_nothing_is_sent(batch, args):
    r, calls = batch(args)
    assert r["success"] is False and "review" in r["error"] and calls == []
    assert status() == ("pending_review", True)


def test_a_list_from_anyone_but_a_reviewer_is_refused_and_so_is_ones_own_listing(batch, as_caller):
    as_caller("stranger")
    r, calls = batch(json.dumps({"reviews": [VOTING]}), caller="stranger")
    assert r["error"] == "Unauthorized: reviewers only" and calls == []
    as_caller(DEV, controller=True)
    r, calls = batch(json.dumps({"reviews": [VOTING]}), caller=DEV)
    assert "Nobody reviews a listing of their own" in r["failed"][0]["error"] and calls == []


def test_ones_own_listing_is_refused_after_the_registry_answered_for_another_too(batch, as_caller):
    grant_license("other")
    as_caller("other")
    assert publish_extension("other", ext_id="notes")["success"]
    as_caller(DEV, controller=True)
    r, calls = batch(json.dumps({"reviews": [{**VOTING, "id": "notes"}, VOTING]}), OK, caller=DEV)
    assert (r["reviewed"], len(calls)) == (1, 1) and "Nobody reviews a listing of their own" in r["failed"][0]["error"]


# ---- a controller's approval of a namespace with no listing names its digest


def _approve_namespace(monkeypatch, registry, **kwargs):
    monkeypatch.setattr(approval_api, "FileRegistryService", lambda principal: registry)
    monkeypatch.setattr(approval_api.Principal, "from_str", staticmethod(lambda v: v), raising=False)
    generator = approval_api.admin_approve_namespace(**kwargs)
    try:
        generator.send(None)
        generator.send(registry.response)
    except StopIteration as stop:
        return stop.value


def test_a_controllers_approval_of_a_namespace_names_the_digest(as_caller, monkeypatch):
    as_caller("controller", controller=True)
    registry = FakeRegistry()
    assert "digest must be" in _approve_namespace(monkeypatch, registry, namespace="ext/x/1.0.0", digest="")["error"]
    assert registry.calls == []
    r = _approve_namespace(monkeypatch, registry, namespace="ext/x/1.0.0", digest=DIGEST, notes="first-party")
    assert r["success"] is True
    assert json.loads(registry.calls[0])["digest"] == DIGEST


def test_a_review_stamps_the_id_of_the_listing_it_read_whatever_spelling_found_it(as_caller, monkeypatch):
    as_caller("dev-1")
    assert create_codex()["success"]  # syntropia/membership, found by its alias syntropia__membership too
    as_caller(REVIEWER)
    registry = FakeRegistry()
    r = review(monkeypatch, registry, item_kind="codex", item_id="syntropia__membership", version="0.1.0")
    assert r["success"] is True
    assert json.loads(registry.calls[0])["namespace"] == "ext/syntropia/membership/0.1.0"


def test_a_transfer_takes_the_other_kind_of_the_same_id_along(as_caller):
    from marketplace_backend.api import developers as dev_api

    as_caller(DEV)
    assert _codex_named(DEV)["success"]  # ext:voting and codex:voting, both DEV's
    assert settle(dev_api.transfer_listing(DEV, "ext", "voting", "heir"))["action"] == "offered"
    grant_license("heir")
    as_caller("heir")
    r = settle(transfers_api.accept_listing_transfer("heir", "ext", "voting"))
    assert r["success"] and r["with"] == "codex:voting"
    assert (ExtensionListingEntity["voting"].developer, CodexListingEntity["voting"].developer) == ("heir", "heir")


def test_a_transfer_leaves_another_developers_listing_of_the_same_id_as_it_is(as_caller):
    from marketplace_backend.api import developers as dev_api

    CodexListingEntity(codex_alias="voting", codex_id="voting", developer="someone-else", version="1.0.0",
                       verification_status="pending_review", is_active=True, installs=0, likes=0)
    as_caller(DEV)
    assert settle(dev_api.transfer_listing(DEV, "ext", "voting", "heir"))["action"] == "offered"
    grant_license("heir")
    as_caller("heir")
    r = settle(transfers_api.accept_listing_transfer("heir", "ext", "voting"))
    assert r["success"] and "with" not in r
    assert CodexListingEntity["voting"].developer == "someone-else"
