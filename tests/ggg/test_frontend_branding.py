"""A realm's branding images reach its frontend, where its tab icon, its loading screen and a portal's realm card read
them (core.frontend_branding): local València was a "V" on the portal's globe with its coat of arms set (2 Dec 2026)."""

import base64
import json

import asset_canister
import fake_chain
import world
from api import listing
from api import setup
from core import frontend_branding
from ggg import Department, Proposal, Realm
from kit import fire_timers, ok

PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(16))
JPEG = b"\xff\xd8\xff\xe0" + bytes(range(16))
WEBP = b"RIFF\x10\x00\x00\x00WEBPVP8 " + bytes(range(8))
GIF = b"GIF89a" + bytes(range(16))
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
LOGO = "data:image/png;base64," + base64.b64encode(PNG).decode()
PHOTO = "data:image/jpeg;base64," + base64.b64encode(JPEG).decode()


def data_url(kind, content):
    return f"data:{kind};base64," + base64.b64encode(content).decode()


def blob(content):
    return 'blob "' + "".join("\\%02x" % b for b in content) + '"'


def frontend_calls():
    return [(method, candid) for cid, method, candid in fake_chain.state["calls"] if cid == "frontend"]


def images():
    """What the frontend was given to serve: ``(key, content_type, content)``, in order."""
    return [(f["key"], f["content_type"], f["content"]) for f in asset_canister.stored(fake_chain.state["peers"]["frontend"])]


def deleted():
    return [candid for method, candid in frontend_calls() if method == "delete_asset"]


def setting_up(frontend="frontend"):
    """A realm in setup whose founder is frank, with its frontend canister named."""
    world.build()
    ok("setup_step", "ctl", step="install", network="local", founder="frank")
    Realm["1"].frontend_canister_id = frontend
    asset_canister.frontend("frontend")
    fake_chain.state["calls"].clear()


def test_the_wizard_s_images_are_stored_on_the_frontend_at_the_paths_its_readers_know():
    setting_up()
    ok("setup_step", "frank", step="branding", logo_url=LOGO, background_image_url=PHOTO, primary_color="#1E6B52")
    assert images() == [("/custom/logo.png", "image/png", blob(PNG)), ("/custom/background.png", "image/jpeg", blob(JPEG))]
    assert all(f["headers"] == 'opt vec { record { "X-Content-Type-Options"; "nosniff" } }'
               for f in asset_canister.stored(fake_chain.state["peers"]["frontend"]))
    assert Realm["1"].logo_url == LOGO and Realm["1"].background_image_url == PHOTO


def test_a_colour_alone_leaves_the_frontend_alone():
    setting_up()
    ok("realm_configure_branding", "frank", primary_color="#1E6B52")
    assert frontend_calls() == []


def test_an_image_taken_away_or_given_as_a_url_is_deleted_from_the_frontend_not_left_stale():
    setting_up()
    ok("realm_configure_branding", "frank", logo_url="", background_image_url="https://x.icp0.io/b.jpg")
    assert frontend_calls() == [("delete_asset", '(record { key = "/custom/logo.png" })'),
                                ("delete_asset", '(record { key = "/custom/background.png" })')]


def test_a_frontend_that_refuses_leaves_the_branding_set():
    setting_up()
    asset_canister.frontend("frontend", create_batch=fake_chain.rejects("Caller does not have Commit permission"))
    ok("realm_configure_branding", "frank", logo_url=LOGO)
    assert Realm["1"].logo_url == LOGO and [m for m, _ in frontend_calls()] == ["create_batch"]


def test_a_realm_without_a_frontend_sets_its_branding_and_calls_nobody():
    setting_up(frontend="")
    ok("realm_configure_branding", "frank", logo_url=LOGO)
    assert Realm["1"].logo_url == LOGO and fake_chain.state["calls"] == []


def test_images_decode_without_re_and_only_a_base64_image_is_stored(monkeypatch):
    # The canister's stdlib has no `re`, which b64decode(validate=True) needs: decoding must not ask for it.
    import base64 as b64

    plain = b64.b64decode
    monkeypatch.setattr(b64, "b64decode", lambda s, *a, **k: (_ for _ in ()).throw(ImportError("no re")) if a or k
                        else plain(s))
    setting_up()
    ok("realm_configure_branding", "frank", logo_url=LOGO)
    ok("realm_configure_branding", "frank", logo_url="data:image/svg+xml,<svg/>")
    ok("realm_configure_branding", "frank", logo_url="data:text/html;base64,PGI+")
    assert images() == [("/custom/logo.png", "image/png", blob(PNG))]
    assert len(deleted()) == 2


def test_a_launched_realm_changes_its_images_by_vote_and_the_frontend_gets_them_when_it_passes():
    setting_up()
    world.policy(Department["Administration"], 2, 3)
    ok("setup_step", "frank", step="realm", name="Agora")
    ok("governance_update", "frank", voting_window=0)
    world.launch("frank")
    fake_chain.state["calls"].clear()
    asked = ok("realm_configure_branding", "ctl", logo_url=LOGO)
    assert asked["requires_vote"] and frontend_calls() == [] and Realm["1"].logo_url != LOGO
    for v in world.PEOPLE:
        if Proposal[asked["proposal"]].status == "voting":
            ok("proposal_vote", v, proposal=asked["proposal"], choice="yes")
    assert Proposal[asked["proposal"]].status == "executed", Proposal[asked["proposal"]].result
    assert Realm["1"].logo_url == LOGO
    assert images() == [("/custom/logo.png", "image/png", blob(PNG))]


def test_the_listing_carries_an_https_background_as_it_carries_an_https_logo():
    world.build()
    for photo, published in ((PHOTO, False), ("https://x.icp0.io/b.jpg", True), ("http://x.icp0.io/b.jpg", False),
                             ("https://x.icp0.io/" + "a" * 600, False)):
        Realm["1"].background_image_url = photo
        assert ("background" in listing.figures()) is published, photo
    Realm["1"].background_image_url = "https://x.icp0.io/b.jpg"
    assert listing.figures()["background"] == "https://x.icp0.io/b.jpg"
    assert json.loads(json.dumps(listing.kept_as(listing.figures())))["background"] == "https://x.icp0.io/b.jpg"


def test_the_website_takes_png_jpeg_webp_and_gif_served_as_their_bytes_say():
    setting_up()
    for content, served_as in ((PNG, "image/png"), (JPEG, "image/jpeg"), (WEBP, "image/webp"), (GIF, "image/gif")):
        asset_canister.frontend("frontend")
        # The type the data URL names is the sender's word: the bytes decide.
        reply = ok("realm_configure_branding", "frank", logo_url=data_url("image/svg+xml", content))
        assert images() == [("/custom/logo.png", served_as, blob(content))]
        assert "notes" not in reply


def test_an_svg_or_any_other_content_is_not_published_and_the_call_says_so():
    setting_up()
    for value in (data_url("image/svg+xml", SVG), data_url("image/png", SVG), "data:image/svg+xml,<svg/>",
                  data_url("text/html", b"<b>"), "data:image/png;base64,***"):
        fake_chain.state["calls"].clear()
        reply = ok("realm_configure_branding", "frank", logo_url=value)
        assert frontend_calls() == [("delete_asset", '(record { key = "/custom/logo.png" })')], value
        assert reply["notes"] == ["The logo is not on the realm's website (its tab icon and portal card): only a PNG, "
                                  "JPEG, WebP or GIF image is published there."], value
        assert Realm["1"].logo_url == value  # the setting is kept: the realm's own pages show it as an image


def test_the_wizard_hears_it_too():
    setting_up()
    state = ok("setup_step", "frank", step="branding", background_image_url=data_url("image/svg+xml", SVG))
    assert state["notes"] == ["The background image is not on the realm's website (its tab icon and portal card): "
                              "only a PNG, JPEG, WebP or GIF image is published there."]
    assert frontend_calls() == [("delete_asset", '(record { key = "/custom/background.png" })')]


def test_after_an_upgrade_an_image_published_before_this_rule_is_removed_if_it_may_not_stay():
    setting_up()
    Realm["1"].logo_url = data_url("image/svg+xml", SVG)  # published as it was by an earlier release
    Realm["1"].background_image_url = PHOTO
    fake_chain.state["timers"].clear()
    setup.start()
    assert any(cb is frontend_branding.remove_unpublishable for _, cb in fake_chain.state["timers"])
    fake_chain.state["timers"] = [t for t in fake_chain.state["timers"] if t[1] is frontend_branding.remove_unpublishable]
    fire_timers()
    assert frontend_calls() == [("delete_asset", '(record { key = "/custom/logo.png" })')]


def test_after_an_upgrade_images_that_may_stay_are_left_alone():
    setting_up()
    Realm["1"].logo_url, Realm["1"].background_image_url = LOGO, "https://x.icp0.io/b.jpg"
    fake_chain.state["timers"] = []
    setup.start()
    fake_chain.state["timers"] = [t for t in fake_chain.state["timers"] if t[1] is frontend_branding.remove_unpublishable]
    fire_timers()
    assert frontend_calls() == []
