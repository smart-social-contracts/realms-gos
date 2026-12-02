from ic_python_db import ManyToMany, String

from core.db import Row


class User(Row):
    __alias__ = "id"
    id = String()  # principal
    nickname = String(default="")
    avatar = String(default="")  # a picture's reference (core.picture.REFERENCE), or as stored before pictures were kept
    home_quarter = String(default="")
    language = String(default="")  # a BCP 47 tag, for notices to the user
    home_zone = String(default="")  # the id of a Zone the realm defined (api.assets.zone_define)
    private_data = String(default="")  # vetKeys ciphertext
    profiles = ManyToMany(["UserProfile"], "users")
    permissions = ManyToMany(["Permission"], "users")


class UserPicture(Row):
    """A member's picture, a data URL (core.picture), kept out of the User row: loading a row decodes all of it, at
    about 3,400 instructions a stored byte, and a picture is up to 54,639 characters where the rest of a user is a few
    hundred. A list of 500 users would carry every picture and pass a query's instruction limit."""

    __alias__ = "id"
    # Rows realm_export returns at most in a page, for the same reason.
    export_most = 10
    id = String()  # the member's principal
    data = String(default="")
