"""A member's picture on the real wasm (api.members, core.picture): the canister's own base64 and sha256 check and keep
it, and what a page of users costs with the pictures kept outside the User row, against the same pictures kept in it,
as an avatar was before. The session's costs table has the numbers."""

import base64
import pathlib

import pytest
from pic import Canister

PICTURES = pathlib.Path(__file__).resolve().parents[1] / "fixtures" / "pictures"
PAGE = 100  # the cards user_list gives by default
PICTURE_BYTES = 30 * 1024
QUERY_LIMIT = 5_000_000_000  # instructions a query may run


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
    for refused, reason in ((svg, "no JPEG, PNG or WebP"), (data_url("face.jpg", 41 * 1024), "above 40 KiB"),
                            (data_url("wide.png"), "600 by 20 pixels")):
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
# What a page of user_list does for each of its users: load the row and make its card.
CARDS = """from api import members
from ggg import User
cards = [members.card(User[f"{kind}-{{i:03d}}"]) for i in range({count})]
"""


def test_a_page_of_cards_costs_its_users_not_their_pictures(realm, costs):
    picture = data_url("face.jpg", PICTURE_BYTES)
    for start in range(0, PAGE, 25):  # a message for each 25 of each kind
        realm.shell(SEED.format(picture=picture, start=start, end=start + 25))
    size = f"{PICTURE_BYTES // 1024} KB"
    apart = costs.measure(realm, f"{PAGE} cards, {size} pictures kept apart", CARDS.format(kind="apart", count=PAGE))
    inline = costs.measure(realm, f"{PAGE} cards, {size} pictures in the User row",
                           CARDS.format(kind="inline", count=PAGE))
    one = costs.measure(realm, f"user_picture of one {size} picture",
                        "from ggg import UserPicture\nvalue = UserPicture['apart-000'].data\n")
    costs.report("instructions per stored picture character, to load", round((inline - apart) / (PAGE * len(picture))))
    assert inline > QUERY_LIMIT > 10 * apart, (inline, apart)  # inline, the page could not be read at all
    assert one < QUERY_LIMIT / 10, one
