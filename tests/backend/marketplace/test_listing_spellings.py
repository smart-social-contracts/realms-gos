"""A codex or an assistant "a/b" is stored under the alias "a__b", so a call can name it either way. Whatever the
spelling, what the marketplace does acts on the listing's own id: the namespace of its package, its twin, its offer,
its likes. An extension "a__b" is another listing, with another namespace (ext/a__b), whoever owns it."""

import pytest

from marketplace_backend.api import uploads as uploads_api

from .conftest import grant_license
from .test_codices import _create as create_codex
from .test_uploads import prepare, registry  # noqa: F401 (registry is a fixture)

OWNER = "dev-1"


@pytest.fixture
def codex_a_b(as_caller):
    """OWNER's codex "a/b", stored as "a__b"."""
    grant_license(OWNER)
    as_caller(OWNER)
    assert create_codex(developer=OWNER, codex_id="a/b", version="1.0.0")["success"]


@pytest.mark.parametrize("spelling", ["a/b", "a__b"])
def test_an_upload_of_a_codex_goes_to_its_own_namespace_whatever_the_spelling(as_caller, registry, codex_a_b, spelling):
    as_caller(OWNER)
    checked = uploads_api.check_upload(caller=OWNER, item_kind="codex", item_id=spelling, version="1.1.0")
    assert checked["success"] and checked["namespace"] == "ext/a/b/1.1.0", checked
    prepared = prepare(registry, caller=OWNER, item_kind="codex", item_id=spelling, version="1.1.0")
    assert prepared["success"] and prepared["namespace"] == "ext/a/b/1.1.0"
    # never the namespace of an extension "a__b"
    assert [call["namespace"] for call in registry.calls] == ["ext/a/b/1.1.0"]
