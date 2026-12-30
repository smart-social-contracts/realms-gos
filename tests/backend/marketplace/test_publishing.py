"""Extensions, codices and assistants share one check before a listing is made or updated (api.licenses
publishing_refusal): a signed-in caller, not suspended, with an active developer licence. A new listing, of any kind,
waits for a reviewer."""

import pytest

from marketplace_backend.api import assistants as a_api
from marketplace_backend.api import codices as c_api
from marketplace_backend.api import developers as d_api
from marketplace_backend.api import extensions as e_api

from .conftest import grant_license

ANONYMOUS = "2vxsx-fae"


def create(kind, developer):
    """A listing of ``kind`` by ``developer``, through the module's own create call."""
    common = dict(developer=developer, name="Item", description="", version="1.0.0", price_e8s=0, icon="",
                  categories="", file_registry_canister_id="", file_registry_namespace="")
    if kind == "ext":
        return e_api.create_extension(extension_id="item", screenshots="", **common)
    if kind == "codex":
        return c_api.create_codex(codex_id="item", realm_type="", **common)
    return a_api.create_assistant(
        assistant_id="item", pricing_summary="", runtime="", endpoint_url="", base_model="", requested_role="",
        requested_permissions="", domains="", languages="", training_data_summary="", eval_report_url="", **common)


def status_of(kind):
    if kind == "ext":
        return e_api.get_extension_details("item")["extension"]["verification_status"]
    if kind == "codex":
        return c_api.get_codex_details("item")["codex"]["verification_status"]
    return a_api.get_assistant_details("item")["assistant"]["verification_status"]


KINDS = ("ext", "codex", "assistant")


@pytest.mark.parametrize("kind", KINDS)
def test_no_kind_of_listing_is_made_by_an_anonymous_caller_even_one_with_a_licence(kind, as_caller):
    as_caller(ANONYMOUS, controller=False)
    grant_license(ANONYMOUS)
    refused = create(kind, ANONYMOUS)
    assert refused["success"] is False and "Sign in" in refused["error"]


@pytest.mark.parametrize("kind", KINDS)
def test_no_kind_of_listing_is_made_without_an_active_licence(kind, as_caller):
    as_caller("dev-1", controller=False)
    refused = create(kind, "dev-1")
    assert refused["success"] is False and "license" in refused["error"]


@pytest.mark.parametrize("kind", KINDS)
def test_no_kind_of_listing_is_made_by_a_suspended_developer(kind, as_caller):
    as_caller("dev-1", controller=False)
    grant_license("dev-1")
    as_caller("admin", controller=True)
    assert d_api.set_user_suspended("dev-1", True, "spam")["success"]
    as_caller("dev-1", controller=False)
    refused = create(kind, "dev-1")
    assert refused["success"] is False and "suspended" in refused["error"]


@pytest.mark.parametrize("kind", KINDS)
def test_a_licensed_developers_listing_of_any_kind_waits_for_a_reviewer(kind, as_caller):
    as_caller("dev-1", controller=False)
    grant_license("dev-1")
    assert create(kind, "dev-1")["success"] is True
    assert status_of(kind) == "pending_review"
