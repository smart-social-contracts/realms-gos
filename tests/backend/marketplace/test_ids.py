"""A codex or assistant id "a/b" is stored under the alias "a__b": a new id holds no "__", so no listing can take
another's alias. A listing that already holds one keeps working."""

from marketplace_backend.api import uploads as up_api
from marketplace_backend.core.models import CodexListingEntity

from .conftest import grant_license
from .test_assistants import _create as create_assistant
from .test_codices import _create as create_codex


def test_a_new_codex_or_assistant_id_with_a_double_underscore_is_refused(as_caller):
    as_caller("dev-1")
    r = create_codex(codex_id="syntropia__membership")
    assert r["success"] is False and "must not contain '__'" in r["error"]
    r = create_assistant(assistant_id="acme__helper", file_registry_namespace="assistant/acme__helper/0.4.2")
    assert r["success"] is False and "must not contain '__'" in r["error"]
    grant_license("dev-1")
    r = up_api.check_upload(caller="dev-1", item_kind="codex", item_id="syntropia__membership", version="1.0.0")
    assert r["success"] is False and "must not contain '__'" in r["error"]


def test_the_slash_form_still_lists(as_caller):
    as_caller("dev-1")
    assert create_codex()["success"]  # syntropia/membership
    assert CodexListingEntity["codex_alias", "syntropia__membership"].codex_id == "syntropia/membership"


def test_a_listing_that_already_holds_a_double_underscore_is_still_updated(as_caller):
    CodexListingEntity(codex_alias="old__one", codex_id="old__one", developer="dev-1", version="0.1.0",
                       verification_status="verified", is_active=True, installs=0, likes=0)
    as_caller("dev-1")
    assert create_codex(codex_id="old__one", version="0.2.0", file_registry_namespace="")["success"]
