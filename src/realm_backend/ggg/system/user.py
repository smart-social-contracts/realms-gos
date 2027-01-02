from ic_python_db import ManyToMany, String

from core.db import Json, Row


class User(Row):
    __alias__ = "id"
    id = String()  # principal
    nickname = String(default="")
    avatar = String(default="")  # a picture's reference (core.picture.REFERENCE), or as stored before pictures were kept
    home_quarter = String(default="")
    language = String(default="")  # a BCP 47 tag, for notices to the user
    home_zone = String(default="")  # the id of a Zone the realm defined (api.assets.zone_define)
    private_data = String(default="")  # vetKeys ciphertext
    organizations_left = Json([])  # row numbers of those they left and are not back in (api.orgs.organization_leave)
    profiles = ManyToMany(["UserProfile"], "users")
    permissions = ManyToMany(["Permission"], "users")


class UserPicture(Row):
    """A member's picture, a data URL (core.picture), kept out of the User row, whose card every list of users carries:
    100 cards with 30 KB pictures are 4.1 MB of reply, more than a query may answer (3 MiB). A picture is up to 54,639
    characters where the rest of a user is a few hundred (tests/deployed/test_user_pictures.py measures both)."""

    __alias__ = "id"
    # Rows realm_export returns at most in a page: 10 pictures are at most 550 KB of its reply.
    export_most = 10
    id = String()  # the member's principal
    data = String(default="")
