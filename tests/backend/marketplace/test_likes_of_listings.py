"""A like names a listing that exists and is up, once per member, with an id no longer than a listing's."""

from marketplace_backend.api import extensions as ext_api
from marketplace_backend.api import likes as likes_api
from marketplace_backend.core.models import ExtensionListingEntity, LikeEntity

from .test_extensions import _create as create_extension


def test_likes_of_listings_that_do_not_exist_keep_no_row(as_caller):
    as_caller("fan")
    for i in range(50):
        r = likes_api.like_item("fan", "ext", f"nothing-{i}")
        assert r["success"] is False and "is not listed" in r["error"]
    assert LikeEntity.count() == 0


def test_a_listing_taken_down_takes_no_like_and_a_like_of_it_can_still_be_withdrawn(as_caller):
    as_caller("dev-1")
    assert create_extension()["success"]
    as_caller("fan")
    assert likes_api.like_item("fan", "ext", "voting")["action"] == "created"
    as_caller("dev-1")
    assert ext_api.delist_extension("dev-1", "voting")["success"]
    as_caller("other-fan")
    assert likes_api.like_item("other-fan", "ext", "voting")["success"] is False
    as_caller("fan")
    assert likes_api.unlike_item("fan", "ext", "voting")["action"] == "deleted"
    assert ExtensionListingEntity["voting"].likes == 0


def test_an_id_longer_than_a_listings_is_refused(as_caller):
    as_caller("fan")
    r = likes_api.like_item("fan", "ext", "x" * (likes_api.MAX_ITEM_ID_LENGTH + 1))
    assert r["success"] is False and "longer than" in r["error"]
    assert LikeEntity.count() == 0


def test_a_member_likes_a_listing_once(as_caller):
    """Today's use: a like counts once, whatever the member clicks."""
    as_caller("dev-1")
    assert create_extension()["success"]
    as_caller("fan")
    assert likes_api.like_item("fan", "ext", "voting")["action"] == "created"
    assert likes_api.like_item("fan", "ext", "voting")["action"] == "exists"
    assert ExtensionListingEntity["voting"].likes == 1 and LikeEntity.count() == 1
