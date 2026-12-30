"""Which developer an id belongs to. The registry keeps the packages of extensions and codices in ext/<id>/<version>,
and of assistants in assistant/<id>/<version>, and gives every namespace under ext/<first part of an id>/ (or
assistant/<first part>/) to one developer: so the first part of an id is one developer's, among extensions and codices
together, and among assistants. A codex "a/b" is also named "a__b", so a new id that reads as another developer's
listing of the other kind is refused too. A listing that exists is never refused for what was made after it."""

from marketplace_backend.api import approval as approval_api
from marketplace_backend.api import uploads as uploads_api
from marketplace_backend.core.models import CodexListingEntity, ExtensionListingEntity

from .conftest import grant_license
from .test_assistants import _create as create_assistant
from .test_codices import _create as create_codex
from .test_extensions import _create as create_extension
from .test_uploads import registry  # noqa: F401 (a fixture)

A, B = "dev-1", "dev-2"


def ext(developer, extension_id, **kw):
    return create_extension(developer=developer, extension_id=extension_id, version="1.0.0", **kw)


def codex(developer, codex_id, **kw):
    return create_codex(developer=developer, codex_id=codex_id, version="1.0.0", **kw)


def upload(developer, item_kind, item_id):
    grant_license(developer)
    return uploads_api.check_upload(caller=developer, item_kind=item_kind, item_id=item_id, version="1.1.0")


# ---- an id that reads as another developer's listing of the other kind


def test_a_new_codex_that_reads_as_another_developers_extension_is_refused(as_caller):
    as_caller(A)
    assert ext(A, "tax__engine")["success"]
    as_caller(B)
    r = codex(B, "tax/engine")
    assert r["success"] is False and "'tax__engine', an extension of another developer" in r["error"]
    assert CodexListingEntity["codex_alias", "tax__engine"] is None
    assert upload(B, "codex", "tax/engine")["success"] is False


def test_a_new_extension_that_reads_as_another_developers_codex_is_refused(as_caller):
    as_caller(A)
    assert codex(A, "tax/engine")["success"]
    as_caller(B)
    r = ext(B, "tax__engine")
    assert r["success"] is False and "'tax/engine', a codex of another developer" in r["error"]
    assert upload(B, "ext", "tax__engine")["success"] is False


def test_a_listing_is_never_refused_for_a_look_alike_made_after_it(as_caller, registry):
    """Rows stored before the look-alike was refused both ways: A's extension "tax__engine" and B's codex "tax/engine",
    in two namespaces, ext/tax__engine/ and ext/tax/engine/. Each one's owner updates it and uploads to it."""
    as_caller(A)
    assert ext(A, "tax__engine")["success"]
    CodexListingEntity(codex_alias="tax__engine", codex_id="tax/engine", developer=B, version="1.0.0",
                       verification_status="pending_review", is_active=True, installs=0, likes=0)
    assert ext(A, "tax__engine", description="a fix")["success"]
    assert upload(A, "ext", "tax__engine")["namespace"] == "ext/tax__engine/1.1.0"
    as_caller(B)
    assert codex(B, "tax/engine", description="a fix")["success"]
    assert upload(B, "codex", "tax/engine")["namespace"] == "ext/tax/engine/1.1.0"
    assert approval_api.twin_listing("ext", "tax__engine") is None
    assert approval_api.twin_listing("codex", "tax/engine") is None


# ---- the first part of an id is one developer's


def test_a_codex_under_another_developers_extension_is_refused(as_caller):
    as_caller(A)
    assert ext(A, "vault")["success"]
    as_caller(B)
    r = codex(B, "vault/tools")
    assert r["success"] is False and "'vault' is the first part of ext:vault" in r["error"]
    assert "ext/vault/" in r["error"]
    assert upload(B, "codex", "vault/tools")["success"] is False


def test_an_extension_named_as_the_first_part_of_another_developers_codex_is_refused(as_caller):
    as_caller(A)
    assert codex(A, "acme/membership")["success"]
    as_caller(B)
    r = ext(B, "acme")
    assert r["success"] is False and "'acme' is the first part of codex:acme/membership" in r["error"]
    assert ExtensionListingEntity["extension_id", "acme"] is None


def test_two_developers_codices_do_not_share_a_first_part(as_caller):
    as_caller(A)
    assert codex(A, "acme/membership")["success"]
    as_caller(B)
    r = codex(B, "acme/tax")
    assert r["success"] is False and "codex:acme/membership" in r["error"]
    assert codex(B, "acme2/tax")["success"]


def test_two_developers_assistants_do_not_share_a_first_part(as_caller):
    as_caller(A)
    assert create_assistant(developer=A, assistant_id="org/helper", version="1.0.0")["success"]
    as_caller(B)
    r = create_assistant(developer=B, assistant_id="org/other", version="1.0.0")
    assert r["success"] is False and "assistant:org/helper" in r["error"] and "assistant/org/" in r["error"]
    assert create_assistant(developer=B, assistant_id="orgs/other", version="1.0.0")["success"]
    # an assistant's folder is not an extension's
    assert ext(B, "org")["success"]


def test_one_developer_holds_every_id_under_a_first_part(as_caller, registry):
    as_caller(A)
    assert ext(A, "vault")["success"]
    assert codex(A, "vault/tools")["success"]
    assert codex(A, "vault/admin")["success"]
    assert ext(A, "vault", description="again")["success"]
    assert upload(A, "codex", "vault/keys")["namespace"] == "ext/vault/keys/1.1.0"


def test_a_listing_is_never_refused_for_a_first_part_another_developer_took_after_it(as_caller):
    as_caller(A)
    assert ext(A, "vault")["success"]
    CodexListingEntity(codex_alias="vault__tools", codex_id="vault/tools", developer=B, version="1.0.0",
                       verification_status="pending_review", is_active=True, installs=0, likes=0)
    assert ext(A, "vault", description="a fix")["success"]
    as_caller(B)
    assert codex(B, "vault/tools", description="a fix")["success"]
