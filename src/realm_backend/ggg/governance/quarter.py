from ic_python_db import Integer, String

from core.db import Json, Row


class Quarter(Row):
    __alias__ = "id"
    id = String()  # canister id
    name = String(default="")
    index = Integer(default=0)
    status = String(default="setup", indexed=True)  # setup | active | suspended | splitting | merging
    population = Integer(default=0)
    codex_id = String(default="")
    codex_version = String(default="")
    compliance = String(default='"unknown"')  # the flag as JSON text (core.compliance)
    last_sync = Integer(default=0)
    last_activity_at = Integer(default=0)
    zones = Json({})  # zone id -> members living there, as the quarter last reported (api.quarters.record)
    told_population = Integer(default=0)  # the population its row of the directory last carried to the quarters (announce)
    # On a capital, when the quarter last finished listing its members for the directory of homes (HomeQuarter); 0
    # until it has. The realm's own, not GGG's.
    homes_listed = Integer(default=0)
    # On a capital, how many times the directory of homes has taken someone in there, never less: what a federal vote's
    # bound adds for those who came while the quarters opened their legs (api.quarters.leg_bound). The realm's own.
    homes_taken = Integer(default=0)


class HomeQuarter(Row):
    """On a capital: the quarter one person lives in, for every member of its quarters (api.quarters, the directory of
    homes). It is the realm's own record, not GGG's, and no ggg_ read returns it: GGG has each member's home quarter
    (``User.home_quarter``) and a capital that places new members; this row is how the capital keeps that home one
    across its canisters. The capital's own members have none: its Member rows answer for them. ``moving_to``: the
    quarter the person is moving to, until it takes them. ``also``: other quarters that hold a membership of the same
    person too, found when they listed their members, for the realm's people to settle; ``noted`` is 1 while there are
    any, so that the capital finds them when it counts the people a quarter holds (api.quarters.known_people)."""

    __alias__ = "id"
    id = String()  # the person's principal
    quarter = String(default="", indexed=True)
    moving_to = String(default="")
    also = Json([])
    noted = Integer(default=0, indexed=True)
    since = Integer(default=0)


class Forward(Row):
    __alias__ = "id"
    id = String()
    subject = String(indexed=True)
    origin = String(default="")
    destination = String(default="")
    moved_at = Integer(default=0)
    signature = String(default="")
    codex = String(default="")  # the checksum of the codex this quarter ran when the member moved
    compliance = String(default='"unknown"')  # the destination's flag as this quarter knew it, as JSON text


class SyncChange(Row):
    """A slot of the log of what changed on a capital, which its quarters read at their next sync (core.sync_log). The
    change numbered ``n`` is kept in slot ``n % KEPT`` and the number after it replaces it, so that the log never grows and
    nothing is deleted; the row ``head`` holds the number and time of the last change and the ``epoch`` of the log."""

    __alias__ = "id"
    id = String()  # ``head``, or the name of a slot (core.sync_log)
    n = Integer(default=0)  # the number of the change this slot holds
    epoch = Integer(default=0)  # ``head`` only: the start of the capital the log was last read in (core.sync_log.restart)
    part = String(default="")  # quarter | zone | settings | sweep
    key = String(default="")  # the quarter or zone it is about
    at = Integer(default=0)  # when: with its number, what tells a quarter that this log is the one it read
