"""A realm's branding images reach its frontend, where its tab icon, its loading screen and a portal's realm card read
them (core.frontend_branding): local València was a "V" on the portal's globe with its coat of arms set (2 Dec 2026)."""

import base64
import json

import fake_chain
import world
from api import listing
from core import frontend_branding
from ggg import Department, Proposal, Realm
from kit import ok

PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(16))
JPEG = b"\xff\xd8\xff\xe0" + bytes(range(16))
LOGO = "data:image/png;base64," + base64.b64encode(PNG).decode()
PHOTO = "data:image/jpeg;base64," + base64.b64encode(JPEG).decode()


def blob(content):
    return 'content = blob "' + "".join("\\%02x" % b for b in content) + '"'


def frontend_calls():
    return [(method, candid) for cid, method, candid in fake_chain.state["calls"] if cid == "frontend"]


def setting_up(frontend="frontend"):
    """A realm in setup whose founder is frank, with its frontend canister named."""
    world.build()
    ok("setup_step", "ctl", step="install", network="local", founder="frank")
    Realm["1"].frontend_canister_id = frontend
    fake_chain.state["calls"].clear()


def test_the_wizard_s_images_are_stored_on_the_frontend_at_the_paths_its_readers_know():
    setting_up()
    ok("setup_step", "frank", step="branding", logo_url=LOGO, background_image_url=PHOTO, primary_color="#1E6B52")
    [(m1, logo), (m2, photo)] = frontend_calls()
    assert m1 == m2 == "store"
    assert 'key = "/custom/logo.png"' in logo and 'content_type = "image/png"' in logo and blob(PNG) in logo
    assert 'key = "/custom/background.png"' in photo and 'content_type = "image/jpeg"' in photo and blob(JPEG) in photo
    assert Realm["1"].logo_url == LOGO and Realm["1"].background_image_url == PHOTO


def test_a_branding_change_says_what_the_frontend_did_with_each_image():
    setting_up()
    out = ok("realm_configure_branding", "frank", logo_url=LOGO)
    assert out["configured"] == ["logo_url"] and out["frontend"] == {"/custom/logo.png": "stored"}
    assert [m for m, _ in frontend_calls()] == ["store"]


def test_a_colour_alone_leaves_the_frontend_alone():
    setting_up()
    out = ok("realm_configure_branding", "frank", primary_color="#1E6B52")
    assert "frontend" not in out and frontend_calls() == []


def test_an_image_taken_away_or_given_as_a_url_is_deleted_from_the_frontend_not_left_stale():
    setting_up()
    out = ok("realm_configure_branding", "frank", logo_url="", background_image_url="https://x.icp0.io/b.jpg")
    assert out["frontend"] == {"/custom/logo.png": "removed", "/custom/background.png": "removed"}
    assert frontend_calls() == [("delete_asset", '(record { key = "/custom/logo.png" })'),
                                ("delete_asset", '(record { key = "/custom/background.png" })')]


def test_a_frontend_that_refuses_leaves_the_branding_set_and_the_reply_says_so():
    setting_up()
    fake_chain.peer("frontend", store=fake_chain.rejects("Caller does not have Commit permission"))
    out = ok("realm_configure_branding", "frank", logo_url=LOGO)
    assert Realm["1"].logo_url == LOGO
    assert out["frontend"]["/custom/logo.png"].startswith("not changed:")
    assert "Commit permission" in out["frontend"]["/custom/logo.png"]


def test_a_realm_without_a_frontend_sets_its_branding_and_calls_nobody():
    setting_up(frontend="")
    out = ok("realm_configure_branding", "frank", logo_url=LOGO)
    assert Realm["1"].logo_url == LOGO and fake_chain.state["calls"] == []
    assert out["frontend"] == {"/custom/logo.png": "not changed: the realm has no frontend"}


def test_only_a_base64_data_url_of_an_image_is_an_image_to_store(monkeypatch):
    # The canister's stdlib has no `re`, which b64decode(validate=True) needs: decoding must not ask for it.
    import base64 as b64

    plain = b64.b64decode
    monkeypatch.setattr(b64, "b64decode", lambda s, *a, **k: (_ for _ in ()).throw(ImportError("no re")) if a or k
                        else plain(s))
    assert frontend_branding.image(LOGO) == ("image/png", PNG)
    for value in ("", "https://x.icp0.io/logo.png", "data:text/html;base64,PGI+", "data:image/svg+xml,<svg/>",
                  "data:image/png;base64,not base64!", "data:image/png;base64"):
        assert frontend_branding.image(value) is None, value


def test_a_launched_realm_changes_its_images_by_vote_and_the_frontend_gets_them_when_it_passes():
    setting_up()
    world.policy(Department["Administration"], 2, 3)
    ok("setup_step", "frank", step="realm", name="Agora")
    ok("governance_update", "frank", voting_window=0)
    ok("setup_launch", "frank")
    fake_chain.state["calls"].clear()
    asked = ok("realm_configure_branding", "ctl", logo_url=LOGO)
    assert asked["requires_vote"] and frontend_calls() == [] and Realm["1"].logo_url != LOGO
    for v in world.PEOPLE:
        if Proposal[asked["proposal"]].status == "voting":
            ok("proposal_vote", v, proposal=asked["proposal"], choice="yes")
    assert Proposal[asked["proposal"]].status == "executed", Proposal[asked["proposal"]].result
    assert Realm["1"].logo_url == LOGO
    [(method, candid)] = frontend_calls()
    assert method == "store" and 'key = "/custom/logo.png"' in candid and blob(PNG) in candid


def test_the_listing_carries_an_https_background_as_it_carries_an_https_logo():
    world.build()
    for photo, published in ((PHOTO, False), ("https://x.icp0.io/b.jpg", True), ("http://x.icp0.io/b.jpg", False),
                             ("https://x.icp0.io/" + "a" * 600, False)):
        Realm["1"].background_image_url = photo
        assert ("background" in listing.figures()) is published, photo
    Realm["1"].background_image_url = "https://x.icp0.io/b.jpg"
    assert listing.figures()["background"] == "https://x.icp0.io/b.jpg"
    assert json.loads(json.dumps(listing.kept_as(listing.figures())))["background"] == "https://x.icp0.io/b.jpg"
