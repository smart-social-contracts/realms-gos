"""A listing changes hands when the principal it is offered to accepts it.

The owner's transfer_listing makes an offer; accept_listing_transfer takes the listing over, with an active developer
licence and not suspended, while the offer holds (30 days, and the listing still its offerer's). The owner withdraws
it, the recipient declines it. An admin's transfer needs no acceptance."""

from marketplace_backend.api import config as config_api
from marketplace_backend.api import developers as dev_api
from marketplace_backend.api import transfers as transfers_api
from marketplace_backend.core.models import ExtensionListingEntity

from .conftest import grant_license, settle
from .test_extensions import _create as create_extension

OWNER, HEIR = "dev-1", "heir"


def _offered(as_caller, to=HEIR):
    as_caller(OWNER)
    assert create_extension()["success"]
    r = settle(dev_api.transfer_listing(OWNER, "ext", "voting", to))
    assert r["action"] == "offered", r
    return r


def owner():
    return ExtensionListingEntity["voting"].developer


def test_an_owners_transfer_is_an_offer_and_nothing_changes_until_it_is_accepted(as_caller):
    _offered(as_caller)
    assert owner() == OWNER
    grant_license(HEIR)
    as_caller(HEIR)
    assert settle(transfers_api.accept_listing_transfer(HEIR, "ext", "voting"))["action"] == "transferred"
    assert owner() == HEIR
    assert transfers_api.transfer_offers(HEIR) == {"to_me": [], "by_me": []}  # the offer is used up


def test_only_the_principal_offered_accepts(as_caller):
    _offered(as_caller)
    grant_license("someone")
    as_caller("someone")
    assert "is not offered to you" in settle(transfers_api.accept_listing_transfer("someone", "ext", "voting"))["error"]
    assert owner() == OWNER


def test_the_recipient_needs_a_licence_and_must_not_be_suspended(as_caller):
    _offered(as_caller)
    as_caller(HEIR)
    assert "developer license is required" in settle(transfers_api.accept_listing_transfer(HEIR, "ext", "voting"))["error"]
    grant_license(HEIR)
    as_caller("controller", controller=True)
    assert dev_api.set_user_suspended(HEIR, True, "spam")["success"]
    as_caller(HEIR)
    assert "suspended" in settle(transfers_api.accept_listing_transfer(HEIR, "ext", "voting"))["error"]
    assert owner() == OWNER


def test_a_suspended_owner_offers_nothing(as_caller):
    as_caller(OWNER)
    assert create_extension()["success"]
    as_caller("controller", controller=True)
    assert dev_api.set_user_suspended(OWNER, True, "spam")["success"]
    as_caller(OWNER)
    assert "suspended" in settle(dev_api.transfer_listing(OWNER, "ext", "voting", HEIR))["error"]
    assert transfers_api.transfer_offers(HEIR)["to_me"] == []


def test_nobody_is_offered_a_listing_as_the_anonymous_principal(as_caller):
    as_caller(OWNER)
    assert create_extension()["success"]
    assert settle(dev_api.transfer_listing(OWNER, "ext", "voting", "2vxsx-fae"))["success"] is False


def test_an_offer_expires(as_caller, advance_time):
    _offered(as_caller)
    grant_license(HEIR, duration_seconds=400 * 24 * 3600)
    advance_time(dev_api.OFFER_SECONDS + 60)
    as_caller(HEIR)
    assert transfers_api.transfer_offers(HEIR)["to_me"] == []
    assert "no longer holds" in settle(transfers_api.accept_listing_transfer(HEIR, "ext", "voting"))["error"]
    assert owner() == OWNER


def test_an_offer_no_longer_holds_once_the_listing_changed_hands(as_caller):
    _offered(as_caller)
    as_caller("controller", controller=True)
    assert config_api.add_admin("admin-1")["success"]
    as_caller("admin-1")
    assert settle(dev_api.transfer_listing("admin-1", "ext", "voting", "third"))["action"] == "transferred"  # at once
    grant_license(HEIR)
    as_caller(HEIR)
    assert "is not offered to you" in settle(transfers_api.accept_listing_transfer(HEIR, "ext", "voting"))["error"]
    assert owner() == "third"


def test_a_new_offer_replaces_the_one_before(as_caller):
    _offered(as_caller)
    assert settle(dev_api.transfer_listing(OWNER, "ext", "voting", "other-heir"))["action"] == "offered"
    assert transfers_api.transfer_offers(HEIR)["to_me"] == []
    assert [o["offered_to"] for o in transfers_api.transfer_offers(OWNER)["by_me"]] == ["other-heir"]


def test_the_owner_withdraws_and_the_recipient_declines_and_nobody_else_does_either(as_caller):
    _offered(as_caller)
    as_caller("someone")
    assert "Only the owner or the recipient" in transfers_api.cancel_listing_transfer("someone", "ext", "voting")["error"]
    as_caller(HEIR)
    assert transfers_api.cancel_listing_transfer(HEIR, "ext", "voting")["action"] == "declined"
    as_caller(OWNER)
    assert settle(dev_api.transfer_listing(OWNER, "ext", "voting", HEIR))["action"] == "offered"
    assert transfers_api.cancel_listing_transfer(OWNER, "ext", "voting")["action"] == "withdrawn"
    assert transfers_api.transfer_offers(HEIR)["to_me"] == []


def test_each_side_sees_its_offers(as_caller):
    r = _offered(as_caller)
    expected = {"item_kind": "ext", "item_id": "voting", "offered_by": OWNER, "offered_to": HEIR,
                "expires_at": r["expires_at"], "along": ""}
    assert transfers_api.transfer_offers(HEIR) == {"to_me": [expected], "by_me": []}
    assert transfers_api.transfer_offers(OWNER) == {"to_me": [], "by_me": [expected]}


def test_an_offer_waits_while_its_owner_is_suspended_and_holds_again_once_reinstated(as_caller):
    _offered(as_caller)
    grant_license(HEIR)
    as_caller("controller", controller=True)
    assert dev_api.set_user_suspended(OWNER, True, "under review")["success"]
    as_caller(HEIR)
    r = settle(transfers_api.accept_listing_transfer(HEIR, "ext", "voting"))
    assert r["success"] is False and "is suspended" in r["error"]
    assert owner() == OWNER
    assert [o["item_id"] for o in transfers_api.transfer_offers(HEIR)["to_me"]] == ["voting"]  # the offer stays
    as_caller("controller", controller=True)
    assert dev_api.set_user_suspended(OWNER, False)["success"]
    as_caller(HEIR)
    assert settle(transfers_api.accept_listing_transfer(HEIR, "ext", "voting"))["action"] == "transferred"
    assert owner() == HEIR


def test_an_offer_says_which_listing_of_the_other_kind_goes_along(as_caller):
    from marketplace_backend.api import codices as cx_api

    as_caller(OWNER)
    assert create_extension()["success"]
    assert cx_api.create_codex(developer=OWNER, codex_id="voting", realm_type="generic", name="c", description="",
                               version="1.0.0", price_e8s=0, icon="", categories="", file_registry_canister_id="",
                               file_registry_namespace="")["success"]
    r = settle(dev_api.transfer_listing(OWNER, "ext", "voting", HEIR))
    assert r["along"] == "codex:voting"
    assert transfers_api.transfer_offers(HEIR)["to_me"][0]["along"] == "codex:voting"
