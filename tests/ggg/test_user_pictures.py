"""A member's picture (core.picture, api.members): checked by its bytes, kept outside the User row, read one at a time,
and carried by a move to another quarter. The pictures in tests/fixtures/pictures are real files, as a browser's canvas
writes them."""

import base64
import json
from pathlib import Path

import pytest
from ic_python_db import Database

import fake_chain
import world
from api import quarters
from core import picture
from ggg import FederationMessage, GuestUser, Member, User, UserPicture
from kit import call, denied, ok
from test_quarters import quarter, reply

PICTURES = Path(__file__).resolve().parents[1] / "fixtures" / "pictures"
TYPES = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}


def data_url(name, kind=None, padding=0):
    """The picture file ``name`` as a data URL, declared as ``kind`` (its own type by default), with ``padding`` zero
    bytes after the image, which a viewer ignores and the size counts."""
    raw = (PICTURES / name).read_bytes() + bytes(padding)
    return f"data:{kind or TYPES[name.rsplit('.', 1)[1]]};base64,{base64.b64encode(raw).decode()}"


def svg(text):
    return "data:image/svg+xml;base64," + base64.b64encode(text.encode()).decode()


def stored(entity, key):
    """The row as the database stores it, the text a load decodes; None when there is none."""
    storage = Database.get_instance()._db_storage
    row_id = storage.get(f"{entity}_id_alias@{key}")
    return storage.get(f"{entity}@{json.loads(row_id)}") if row_id else None


@pytest.mark.parametrize("name", ["face.jpg", "progressive.jpg", "face.png", "face.webp", "clear.webp", "lossless.webp"])
def test_a_member_sets_their_picture_and_reads_it_back(name):
    world.build()
    url = data_url(name)
    ok("profile_update", "alice", avatar=url)
    assert User["alice"].avatar == picture.reference(url) and User["alice"].avatar.startswith("picture:")
    assert UserPicture["alice"].data == url
    assert ok("user_picture", "alice", user="alice")["value"] == url


SVG = svg('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>')
REFUSED = {
    "svg": (SVG, "no JPEG, PNG or WebP"),
    "svg as text": ('data:image/svg+xml,<svg xmlns="http://www.w3.org/2000/svg"/>', "not a base64 data URL"),
    "svg declared as png": ("data:image/png;base64," + SVG.partition(",")[2], "no JPEG, PNG or WebP"),
    "not an image": ("data:image/png;base64," + base64.b64encode(b"hello, realm").decode(), "no JPEG, PNG or WebP"),
    "not base64": ("data:image/jpeg;base64,!!!", "not a base64 data URL"),
    "base64 with a stray character": (data_url("face.jpg")[:-4] + "!!!!", "not a base64 data URL"),
    "base64 padded too much": (data_url("face.jpg") + "===", "not a base64 data URL"),
    "a type its bytes are not": (data_url("face.jpg", "image/png"), "says it is image/png but its bytes are image/jpeg"),
    "over the cap": (data_url("face.jpg", padding=picture.MAX_BYTES), "above 40 KiB"),
    "too wide": (data_url("wide.png"), "600 by 20 pixels"),
    "a header without its size": ("data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n").decode(),
                                  "header gives no size"),
    "an address on another site": ("https://agora.example/alice.png", "would tell that site"),
}


@pytest.mark.parametrize("case", sorted(REFUSED))
def test_what_is_no_picture_is_refused_before_anything_is_written(case):
    world.build()
    value, reason = REFUSED[case]
    assert reason in denied("profile_update", "alice", nickname="Renamed", avatar=value)
    assert User["alice"].nickname != "Renamed" and User["alice"].avatar == "" and UserPicture["alice"] is None


def test_a_picture_just_over_the_cap_is_refused_and_one_at_it_is_kept():
    world.build()
    small = (PICTURES / "face.jpg").stat().st_size
    ok("profile_update", "alice", avatar=data_url("face.jpg", padding=picture.MAX_BYTES - small))
    assert "above 40 KiB" in denied("profile_update", "bob", avatar=data_url("face.jpg",
                                                                            padding=picture.MAX_BYTES - small + 1))


def test_the_picture_is_kept_outside_the_user_row():
    world.build()
    url = data_url("face.jpg")
    ok("profile_update", "alice", avatar=url)
    user_row, picture_row = stored("User", "alice"), stored("UserPicture", "alice")
    assert user_row is not None and picture_row is not None
    assert "base64" not in user_row and picture.reference(url) in user_row
    assert url in picture_row


def test_cards_and_lists_carry_the_reference_never_the_picture():
    world.build()
    for name, who in (("face.jpg", "alice"), ("face.webp", "bob")):
        ok("profile_update", who, avatar=data_url(name))
    replies = [ok("user_list", "dana"), ok("user_get", "dana", user="alice"), ok("me", "alice")]
    assert all("base64" not in json.dumps(r) for r in replies)
    cards = {u["id"]: u for u in replies[0]["users"]}
    assert (cards["alice"]["avatar"], cards["bob"]["avatar"]) == (User["alice"].avatar, User["bob"].avatar)
    assert replies[1]["user"]["avatar"] == replies[2]["user"]["avatar"] == User["alice"].avatar


def test_another_members_picture_needs_user_view():
    world.build()
    ok("profile_update", "alice", avatar=data_url("face.jpg"))
    assert "needs user.view" in denied("user_picture", "carla", user="alice")
    assert ok("user_picture", "dana", user="alice")["value"] == UserPicture["alice"].data
    assert ok("user_picture", "dana", user="bob")["value"] == ""


def test_nobody_sets_someone_elses_picture():
    world.build()
    url = data_url("face.jpg")
    assert "may only remove it" in denied("user_edit", "dana", user="alice", avatar=url)
    assert "may only remove it" in denied("user_edit", "dana", user="alice", avatar="https://agora.example/a.png")
    assert User["alice"].avatar == "" and UserPicture["alice"] is None
    assert "power of attorney" in denied("profile_update", "claude-conn", avatar=url, on_behalf_of="alice")
    ok("delegation_grant", "alice", delegate="claude-conn", operations=["self.update_public_profile"], expires_in=86400)
    ok("profile_update", "claude-conn", avatar=url, on_behalf_of="alice")
    assert UserPicture["alice"].data == url and UserPicture["claude-conn"] is None


def test_whoever_edits_users_may_take_a_picture_down():
    world.build()
    ok("profile_update", "alice", avatar=data_url("face.jpg"))
    ok("user_edit", "dana", user="alice", avatar=User["alice"].avatar, nickname="Alice")  # sent back as read: no change
    assert UserPicture["alice"] is not None
    ok("user_edit", "dana", user="alice", avatar="")
    assert User["alice"].avatar == "" and UserPicture["alice"] is None


def test_a_member_removes_or_keeps_their_picture():
    world.build()
    ok("profile_update", "alice", avatar=data_url("face.jpg"))
    ok("profile_update", "alice", nickname="Al", avatar=User["alice"].avatar)  # sent back as read: no change
    assert UserPicture["alice"] is not None and User["alice"].nickname == "Al"
    ok("profile_update", "alice", avatar="")
    assert User["alice"].avatar == "" and UserPicture["alice"] is None
    assert ok("user_picture", "alice", user="alice")["value"] == ""


def test_a_deleted_user_leaves_no_picture():
    world.build()
    ok("profile_update", "mallory", avatar=data_url("face.jpg"))
    ok("user_remove", "ctl", user="mallory")
    assert UserPicture["mallory"] is None


@pytest.mark.parametrize("old", ["https://agora.example/alice.png", "data:image/svg+xml;base64,PHN2Zy8+"])
def test_an_avatar_stored_before_pictures_were_kept_still_shows_and_may_be_sent_back(old):
    world.build()
    User["alice"].avatar = old
    assert ok("user_get", "dana", user="alice")["user"]["avatar"] == old
    ok("profile_update", "alice", nickname="Alice", avatar=old)
    assert User["alice"].avatar == old
    ok("profile_update", "alice", avatar=data_url("face.png"))
    assert User["alice"].avatar.startswith("picture:")


def test_a_move_carries_the_picture_and_leaves_no_copy(monkeypatch):
    quarter(monkeypatch, "north", "south")
    reply("south", "federation_message", member="bob", home_taken=True)
    url = data_url("face.webp")
    ok("profile_update", "bob", avatar=url)
    ok("self_change_quarter", "bob", quarter="south")
    cid, method, arg = fake_chain.state["calls"][-1]
    assert json.loads(arg)["body"]["avatar"] == url
    assert User["bob"].avatar == "" and UserPicture["bob"] is None


def arrive(who, avatar):
    """``who`` arrives in south from north, carrying ``avatar``."""
    moved = {"user": who, "from": "north", "moved_at": fake_chain.now(), "avatar": avatar}
    moved["signature"] = quarters.digest({"subject": f"User:{who}", "from": "north", "to": "south",
                                          "moved_at": moved["moved_at"]})
    return ok("federation_message", "north", topic="user.arrive", body=moved)


def test_an_arrival_keeps_the_picture_and_its_record_only_the_reference(monkeypatch):
    quarter(monkeypatch, "south", "north")
    Member["bob"].delete()
    GuestUser(id="bob", home_quarter="north")
    url = data_url("face.jpg")
    out = arrive("bob", url)
    assert User["bob"].avatar == picture.reference(url) and UserPicture["bob"].data == url
    assert Member["bob"].status == "active"
    record = FederationMessage[out["message"]]
    assert record.body["avatar"] == picture.reference(url) and "base64" not in json.dumps(record.body)


@pytest.mark.parametrize("carried, kept", [(SVG, ""), ("https://agora.example/bob.png", "https://agora.example/bob.png"),
                                           ("", ""), ("picture:0123456789ab", "")])
def test_an_arrival_drops_what_is_no_picture_and_the_move_still_happens(monkeypatch, carried, kept):
    quarter(monkeypatch, "south", "north")
    Member["bob"].delete()
    UserPicture(id="bob", data=data_url("face.png"))
    User["bob"].avatar = picture.reference(UserPicture["bob"].data)
    arrive("bob", carried)
    assert Member["bob"].status == "active" and User["bob"].avatar == kept and UserPicture["bob"] is None


def test_a_new_member_arriving_gets_their_picture(monkeypatch):
    quarter(monkeypatch, "south", "north")
    url = data_url("clear.webp")
    arrive("newcomer", url)
    assert User["newcomer"].avatar == picture.reference(url) and UserPicture["newcomer"].data == url
    assert call("user_picture", "newcomer", user="newcomer")["value"] == url
