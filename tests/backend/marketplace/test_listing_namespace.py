"""A listing's registry namespace is its own: ``ext/<id>/<version>`` (``assistant/...`` for an assistant) with an id of
one segment, two for a codex or an assistant, and a semver version, so neither adds nor takes away a segment. A
version is checked where a listing is made or updated; a review refuses a listing stored before that, and
package_namespace refuses what would reach another listing's package."""

import pytest

from marketplace_backend.api import approval as approval_api
from marketplace_backend.api import config as config_api
from marketplace_backend.api import uploads as uploads_api
from marketplace_backend.core.models import CodexListingEntity, ExtensionListingEntity

from .conftest import grant_license
from .test_approval_pipeline import REGISTRY, FakeRegistry
from .test_assistants import _create as create_assistant
from .test_codices import _create as create_codex
from .test_extensions import _create as create_extension
from .test_review_package import REVIEWER, review

CREATE = {"ext": create_extension, "codex": create_codex, "assistant": create_assistant}
NOT_SEMVER = ["membership/1.0.0", "../voting/1.0.0", "1.0", "1.0.0/", "v1.0.0", "1.0.0-", "", "1.0.0 beta"]


@pytest.mark.parametrize("kind", CREATE)
@pytest.mark.parametrize("version", NOT_SEMVER)
def test_a_listing_is_made_and_updated_only_with_a_semver_version(as_caller, kind, version):
    as_caller("dev-1")
    grant_license("dev-1")
    refused = CREATE[kind](version=version)
    assert refused["success"] is False and "version must be semver" in refused["error"], refused
    assert CREATE[kind](version="1.0.0")["success"]
    again = CREATE[kind](version=version)  # an update of the listing just made
    assert again["success"] is False and "version must be semver" in again["error"]
    assert CREATE[kind](version="1.1.0-beta.1")["success"]  # today's use: a pre-release, or a build
    assert CREATE[kind](version="1.1.0+build.7")["success"]


def test_a_version_cannot_put_a_listing_on_another_developers_package(as_caller):
    """The codex syntropia/membership lives at ext/syntropia/membership/1.0.0; an extension syntropia at version
    membership/1.0.0 would have had the same namespace."""
    grant_license("victim")
    grant_license("other")
    as_caller("victim")
    assert create_codex(developer="victim", codex_id="syntropia/membership", version="1.0.0")["success"]
    as_caller("other")
    refused = create_extension(developer="other", extension_id="syntropia", version="membership/1.0.0")
    assert refused["success"] is False and "version must be semver" in refused["error"]


@pytest.fixture
def stored_before(as_caller):
    """An extension listing stored before versions were checked, at version membership/1.0.0."""
    as_caller("controller", controller=True)
    assert config_api.set_file_registry_canister_id(REGISTRY)["success"]
    assert config_api.add_reviewer(REVIEWER)["success"]
    grant_license("other")
    as_caller("other")
    assert create_extension(developer="other", extension_id="syntropia", version="1.0.0")["success"]
    ExtensionListingEntity["syntropia"].version = "membership/1.0.0"
    as_caller(REVIEWER)


@pytest.mark.parametrize("approve", [True, False])
def test_a_review_of_a_listing_stored_with_another_kind_of_version_is_refused_and_nothing_is_sent(
        monkeypatch, stored_before, approve):
    registry = FakeRegistry()
    out = review(monkeypatch, registry, item_id="syntropia", version="membership/1.0.0", approve=approve,
                 **({} if approve else {"digest": ""}))
    assert out["success"] is False and "no semver" in out["error"]
    assert "its owner lists a semver version of it first" in out["error"]
    assert registry.calls == []
    assert ExtensionListingEntity["syntropia"].verification_status == "pending_review"


def test_a_rejection_by_the_old_name_is_refused_too(monkeypatch, stored_before):
    registry = FakeRegistry()
    monkeypatch.setattr(approval_api, "FileRegistryService", lambda principal: registry)
    generator = approval_api.review_listing(caller=REVIEWER, item_kind="ext", item_id="syntropia", approve=False)
    with pytest.raises(StopIteration) as stop:
        generator.send(None)
    assert stop.value.value["success"] is False and "no semver" in stop.value.value["error"]
    assert registry.calls == []


@pytest.mark.parametrize("kind, item_id, version", [
    ("ext", "voting", "membership/1.0.0"), ("ext", "voting", "1.0"), ("ext", "voting", ""),
    ("ext", "a/b", "1.0.0"), ("ext", "..", "1.0.0"), ("ext", ".hidden", "1.0.0"), ("ext", "", "1.0.0"),
    ("codex", "x/", "1.0.0"), ("codex", "/x", "1.0.0"), ("codex", "a/b/c", "1.0.0"), ("codex", "a//b", "1.0.0"),
    ("codex", "a/..", "1.0.0"), ("assistant", "org/name/extra", "1.0.0"), ("assistant", "org/name", "1.0/0"),
])
def test_package_namespace_refuses_what_would_add_or_take_away_a_segment(kind, item_id, version):
    assert approval_api.namespace_refusal(kind, item_id, version)
    with pytest.raises(ValueError):
        approval_api.package_namespace(kind, item_id, version)


@pytest.mark.parametrize("kind, item_id, version, namespace", [
    ("ext", "voting", "1.0.0", "ext/voting/1.0.0"),
    ("codex", "syntropia/membership", "1.0.0", "ext/syntropia/membership/1.0.0"),
    ("codex", "dominion", "2.1.0-rc.1", "ext/dominion/2.1.0-rc.1"),
    ("assistant", "smart-social-contracts/ashoka", "0.4.2", "assistant/smart-social-contracts/ashoka/0.4.2"),
])
def test_package_namespace_of_todays_listings(kind, item_id, version, namespace):
    assert approval_api.namespace_refusal(kind, item_id, version) is None
    assert approval_api.package_namespace(kind, item_id, version) == namespace


ENDS_IN_A_VERSION = [("codex", "x/2.0.0"), ("codex", "x/2.0.0-beta.1"), ("codex", "1.0.0"),
                     ("assistant", "org/1.0.0"), ("assistant", "3.1.4")]


@pytest.mark.parametrize("kind, item_id", ENDS_IN_A_VERSION)
def test_a_codex_or_assistant_id_does_not_end_in_a_version(as_caller, kind, item_id):
    """"x/2.0.0" would put its package at ext/x/2.0.0/<version>, inside version 2.0.0 of the extension "x"."""
    grant_license("dev-1")
    as_caller("dev-1")
    field = "codex_id" if kind == "codex" else "assistant_id"
    refused = CREATE[kind](**{field: item_id})
    assert refused["success"] is False and "reads as a version" in refused["error"], refused
    assert "reads as a version" in approval_api.namespace_refusal(kind, item_id, "1.0.0")
    with pytest.raises(ValueError):
        approval_api.package_namespace(kind, item_id, "1.0.0")
    as_caller("controller", controller=True)
    assert config_api.set_file_registry_canister_id(REGISTRY)["success"]
    as_caller("dev-1")
    checked = uploads_api.check_upload(caller="dev-1", item_kind=kind, item_id=item_id, version="1.0.0")
    assert checked["success"] is False and "reads as a version" in checked["error"]


@pytest.mark.parametrize("kind, item_id", [("codex", "x/v2"), ("codex", "x/2.0"), ("codex", "x/two"),
                                           ("assistant", "org/helper-2")])
def test_an_id_that_only_holds_digits_or_dots_is_still_taken(as_caller, kind, item_id):
    grant_license("dev-1")
    as_caller("dev-1")
    field = "codex_id" if kind == "codex" else "assistant_id"
    assert CREATE[kind](**{field: item_id})["success"]
    assert approval_api.namespace_refusal(kind, item_id, "1.0.0") is None


def test_an_extension_id_is_unchanged_and_its_versions_keep_their_namespaces(as_caller):
    grant_license("dev-1")
    as_caller("dev-1")
    assert create_extension(extension_id="x", version="2.0.0")["success"]
    assert approval_api.package_namespace("ext", "x", "2.0.0") == "ext/x/2.0.0"


def test_a_review_of_a_listing_stored_with_such_an_id_before_is_refused(monkeypatch, as_caller):
    as_caller("controller", controller=True)
    assert config_api.set_file_registry_canister_id(REGISTRY)["success"]
    assert config_api.add_reviewer(REVIEWER)["success"]
    grant_license("other")
    as_caller("other")
    assert create_codex(developer="other", codex_id="x/two", version="1.0.0")["success"]
    CodexListingEntity["x__two"].codex_id = "x/2.0.0"  # as stored before ids were checked
    as_caller(REVIEWER)
    registry = FakeRegistry()
    out = review(monkeypatch, registry, item_kind="codex", item_id="x/two", version="1.0.0", approve=False, digest="")
    assert out["success"] is False and "reads as a version" in out["error"] and registry.calls == []
