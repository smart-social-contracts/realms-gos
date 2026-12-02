"""A member's picture on the real wasm (api.members, core.picture), whose base64 and hashlib are Python and not
CPython's: a picture is checked and kept, and a page of users is measured with the pictures kept outside the User row
and in it, as an avatar was before. The session's costs table has the numbers."""

import base64
import pathlib

import pytest
from pic import Canister

PICTURES = pathlib.Path(__file__).resolve().parents[1] / "fixtures" / "pictures"
PAGE = 100  # the cards user_list gives by default
PICTURE_BYTES = 30 * 1024
QUERY_LIMIT = 5_000_000_000  # instructions a query may run
REPLY_LIMIT = 3 * 1024 * 1024  # bytes a query may answer


def data_url(name, size=0):
    """The picture file ``name`` as a data URL, made ``size`` bytes long with zeros after the image."""
    raw = (PICTURES / name).read_bytes()
    raw += bytes(max(0, size - len(raw)))
    kind = {"jpg": "jpeg", "png": "png", "webp": "webp"}[name.rsplit(".", 1)[1]]
    return f"data:image/{kind};base64,{base64.b64encode(raw).decode()}"


def ok(realm, op, who, query=False, **args):
    out = realm.call(op, args, sender=who, query=query)
    assert out["ok"], (op, out)
    return out


@pytest.fixture(scope="module")
def realm(wasm_of, people):
    realm = Canister(wasm_of("production"), installer=people["installer"])
    founder = people["founder"]
    ok(realm, "setup_step", people["installer"], step="install", network="local", founder=founder)
    ok(realm, "setup_step", founder, step="realm", name="Agora", open_registration=True)
    ok(realm, "setup_launch", founder)
    for member in ("alice", "bob"):
        ok(realm, "realm_join", people[member])
    return realm


def test_a_member_keeps_a_picture_and_reads_it_back(realm, people):
    alice = people["alice"]
    picture = data_url("face.webp")
    ok(realm, "profile_update", alice, avatar=picture)
    avatar = ok(realm, "me", alice, query=True)["user"]["avatar"]
    assert avatar.startswith("picture:") and len(avatar) == len("picture:") + 12
    assert ok(realm, "user_picture", alice, query=True, user=alice)["value"] == picture
    svg = "data:image/svg+xml;base64," + base64.b64encode(b"<svg xmlns='http://www.w3.org/2000/svg'/>").decode()
    # The canister's base64 turns any character into bits: a stray one is refused all the same.
    stray = data_url("face.jpg")[:-4] + "!!!!"
    for refused, reason in ((svg, "no JPEG, PNG or WebP"), (data_url("face.jpg", 41 * 1024), "above 40 KiB"),
                            (data_url("wide.png"), "600 by 20 pixels"), (stray, "not a base64 data URL")):
        out = realm.call("profile_update", {"avatar": refused}, sender=people["bob"])
        assert not out["ok"] and reason in out["error"], out


# Run in the canister: users with the same picture, kept apart (as profile_update keeps it) and in the User row.
SEED = """from api import members
from ggg import User
picture = {picture!r}
for i in range({start}, {end}):
    members.set_avatar(User(id=f"apart-{{i:03d}}", nickname="Member"), picture)
    User(id=f"inline-{{i:03d}}", nickname="Member", avatar=picture)
"""
# What profile_update does with a picture: check it and keep it.
KEEP = """from api import members
from core import picture
from ggg import User
value = {picture!r}
picture.check(value)
members.set_avatar(User(id="kept", nickname="Member"), value)
"""
# What a page of user_list does for each of its users: load the row and make its card.
CARDS = """from api import members
from ggg import User
cards = [members.card(User[f"{kind}-{{i:03d}}"]) for i in range({count})]
"""
REPLY = CARDS + "import json\nprint(len(json.dumps(cards)))\n"


def test_a_page_of_cards_costs_its_users_not_their_pictures(realm, costs):
    picture = data_url("face.jpg", PICTURE_BYTES)
    size = f"{PICTURE_BYTES // 1024} KB"
    keep = costs.measure(realm, f"profile_update of one {size} picture: check and keep it", KEEP.format(picture=picture))
    for start in range(0, PAGE, 5):  # 5 of each kind a message: 25 of each passed the 40 billion instructions of one
        realm.shell(SEED.format(picture=picture, start=start, end=start + 5))
    apart = costs.measure(realm, f"{PAGE} cards, {size} pictures kept apart", CARDS.format(kind="apart", count=PAGE))
    inline = costs.measure(realm, f"{PAGE} cards, {size} pictures in the User row",
                           CARDS.format(kind="inline", count=PAGE))
    one = costs.measure(realm, f"user_picture of one {size} picture",
                        "from ggg import UserPicture\nvalue = UserPicture['apart-000'].data\n")
    costs.report("instructions per stored picture character, to load", round((inline - apart) / (PAGE * len(picture))))
    replies = {kind: int(realm.shell(REPLY.format(kind=kind, count=PAGE)).split()[-1]) for kind in ("apart", "inline")}
    for kind, size in replies.items():
        costs.report(f"characters of the reply of {PAGE} cards, pictures {kind}", size)
    # In the row, the pictures make the page too big to answer; kept apart, a card is a few hundred characters.
    assert replies["inline"] > REPLY_LIMIT > 100 * replies["apart"], replies
    assert apart < inline < QUERY_LIMIT and one < QUERY_LIMIT / 100, (apart, inline, one)
    assert keep < QUERY_LIMIT / 10, keep  # sha256 in the canister's Python cost 3.4 billion alone (core.picture)
