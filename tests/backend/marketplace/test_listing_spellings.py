"""A codex or an assistant "a/b" is stored under the alias "a__b", so a call can name it either way. Whatever the
spelling, what the marketplace does acts on the listing's own id: the namespace of its package, its twin, its offer,
its likes. An extension "a__b" is another listing, with another namespace (ext/a__b), whoever owns it."""

import pytest

from marketplace_backend.api import assistants as asst_api
from marketplace_backend.api import codices as codex_api
from marketplace_backend.api import developers as dev_api
from marketplace_backend.api import extensions as ext_api
from marketplace_backend.api import likes as likes_api
from marketplace_backend.api import transfers as transfers_api
from marketplace_backend.api import uploads as uploads_api
from marketplace_backend.core.models import LikeEntity

from .conftest import grant_license, settle
from .test_assistants import _create as create_assistant
from .test_codices import _create as create_codex
from .test_extensions import _create as create_extension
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


RECIPIENT = "dev-2"


@pytest.fixture
def codex_and_extension(as_caller, codex_a_b):
    """OWNER's codex "a/b" and OWNER's extension "a__b": two listings, two namespaces, no twins."""
    grant_license(RECIPIENT)
    as_caller(OWNER)
    assert create_extension(developer=OWNER, extension_id="a__b", version="1.0.0")["success"]


def owner_of(kind, item_id):
    listing = dev_api._listing(kind, item_id)
    return str(listing.developer)


@pytest.mark.parametrize("offered_as, accepted_as", [("a/b", "a__b"), ("a__b", "a/b"), ("a/b", "a/b")])
def test_an_offer_of_a_codex_hands_over_that_codex_and_nothing_else_whatever_the_spelling(
        as_caller, codex_and_extension, offered_as, accepted_as):
    as_caller(OWNER)
    offered = settle(dev_api.transfer_listing(OWNER, "codex", offered_as, RECIPIENT))
    assert offered["action"] == "offered" and offered["along"] == ""  # the extension a__b is no twin of codex a/b
    page = transfers_api.transfer_offers(RECIPIENT)["to_me"]
    assert [(o["item_kind"], o["item_id"], o["along"]) for o in page] == [("codex", "a/b", "")]
    as_caller(RECIPIENT)
    taken = settle(transfers_api.accept_listing_transfer(RECIPIENT, "codex", accepted_as))
    assert taken["action"] == "transferred" and "with" not in taken, taken
    assert owner_of("codex", "a/b") == RECIPIENT
    assert owner_of("ext", "a__b") == OWNER  # never offered, so it stays


def test_handing_over_a_codex_leaves_the_offer_of_another_listing_alone(as_caller, codex_and_extension):
    as_caller(OWNER)
    assert settle(dev_api.transfer_listing(OWNER, "ext", "a__b", "dev-3"))["action"] == "offered"
    assert settle(dev_api.transfer_listing(OWNER, "codex", "a/b", RECIPIENT))["action"] == "offered"
    as_caller(RECIPIENT)
    assert settle(transfers_api.accept_listing_transfer(RECIPIENT, "codex", "a__b"))["action"] == "transferred"
    assert [o["item_id"] for o in transfers_api.transfer_offers("dev-3")["to_me"]] == ["a__b"]


def test_a_real_twin_still_goes_along(as_caller):
    """An extension and a codex with the same own id share ext/<id>: the one goes along with the other."""
    grant_license(OWNER)
    grant_license(RECIPIENT)
    as_caller(OWNER)
    assert create_extension(developer=OWNER, extension_id="dominion", version="1.0.0")["success"]
    assert create_codex(developer=OWNER, codex_id="dominion", version="1.0.0")["success"]
    offered = settle(dev_api.transfer_listing(OWNER, "codex", "dominion", RECIPIENT))
    assert offered["along"] == "ext:dominion"
    as_caller(RECIPIENT)
    taken = settle(transfers_api.accept_listing_transfer(RECIPIENT, "codex", "dominion"))
    assert taken["with"] == "ext:dominion" and owner_of("ext", "dominion") == RECIPIENT


MEMBER = "member-1"


def likes_of_codex():
    return int(dev_api._listing("codex", "a/b").likes or 0)


def test_a_member_likes_a_codex_once_whatever_the_spelling(as_caller, codex_a_b):
    as_caller(MEMBER)
    assert likes_api.like_item(MEMBER, "codex", "a/b")["action"] == "created"
    assert likes_api.like_item(MEMBER, "codex", "a__b")["action"] == "exists"
    assert likes_of_codex() == 1
    assert likes_api.has_liked(MEMBER, "codex", "a/b") and likes_api.has_liked(MEMBER, "codex", "a__b")
    assert [like["item_id"] for like in likes_api.my_likes(MEMBER)] == ["a/b"]  # kept under the listing's own id
    assert likes_api.unlike_item(MEMBER, "codex", "a__b")["action"] == "deleted"
    assert likes_of_codex() == 0 and not likes_api.has_liked(MEMBER, "codex", "a/b")


def test_a_like_kept_under_the_alias_before_counts_as_the_members_one_like(as_caller, codex_a_b):
    as_caller(MEMBER)
    LikeEntity(like_id=f"{MEMBER}|codex|a__b", principal=MEMBER, item_kind="codex", item_id="a__b", created_at=1.0)
    dev_api._listing("codex", "a/b").likes = 1
    assert likes_api.like_item(MEMBER, "codex", "a/b")["action"] == "exists"
    assert likes_of_codex() == 1 and likes_api.has_liked(MEMBER, "codex", "a/b")
    assert likes_api.unlike_item(MEMBER, "codex", "a/b")["action"] == "deleted"
    assert likes_of_codex() == 0


REALM = "realm-1"


def installs_of(kind, item_id):
    return int(dev_api._listing(kind, item_id).installs or 0)


@pytest.mark.parametrize("kind, item_id, alias", [("codex", "a/b", "a__b"), ("assistant", "org/helper", "org__helper")])
def test_a_principal_installs_a_listing_once_whatever_the_spelling(as_caller, kind, item_id, alias):
    grant_license(OWNER)
    as_caller(OWNER)
    made = (create_codex(developer=OWNER, codex_id=item_id, version="1.0.0") if kind == "codex"
            else create_assistant(developer=OWNER, assistant_id=item_id, version="1.0.0"))
    assert made["success"]
    buy = codex_api.buy_codex if kind == "codex" else asst_api.buy_assistant
    has = codex_api.has_purchased_codex if kind == "codex" else asst_api.has_purchased_assistant
    as_caller(REALM)
    assert buy(REALM, item_id)["action"] == "created"
    assert buy(REALM, alias)["action"] == "exists"
    assert installs_of(kind, item_id) == 1
    assert has(REALM, item_id) and has(REALM, alias)
    assert [p["item_id"] for p in ext_api.get_my_purchases(REALM)] == [item_id]  # kept under the listing's own id
