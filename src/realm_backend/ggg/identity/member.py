from ic_python_db import Integer, String

from core.db import Row


class Member(Row):
    __alias__ = "id"
    id = String()  # principal
    status = String(default="active", indexed=True)  # active | inactive | suspended | banned
    status_reason = String(default="")  # why the status was set, in the words of who set it ("debt"); "" when unsaid
    joined_at = Integer(default=0)
    # The second the member last became active again, after being inactive or suspended; 0 if never. A vote that opened
    # before then does not count them (api.proposals.in_electorate).
    active_since = Integer(default=0)
    # The realm's own fields, not GGG's, which no ggg_ read returns: while a move to another quarter is under way
    # (api.quarters.self_change_quarter), that quarter and the second the move started; "" and 0 otherwise. A member on
    # the move votes nowhere and moves no further until the move ends (api.members.may_act_now).
    moving_to = String(default="", indexed=True)
    moving_since = Integer(default=0)
    # The email verification codes the member asked for on ``email_codes_day`` (days since 1970, UTC): kept here, not
    # with the address (MemberEmail), which the member may delete (api.email.email_set).
    email_codes = Integer(default=0)
    email_codes_day = Integer(default=0)
    # The realm's terms the member accepted when they joined: the SHA-256 of the text (AcceptedTerms) and the second.
    terms_sha256 = String(default="")
    terms_accepted_at = Integer(default=0)


class AcceptedTerms(Row):
    """A text of the realm's terms that a member accepted, kept once: Realm.terms holds only the current one."""

    __alias__ = "id"
    id = String()  # the SHA-256 of the text, in hex
    text = String(default="")
