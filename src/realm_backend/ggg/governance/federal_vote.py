from ic_python_db import Integer, ManyToOne, OneToMany, String

from core.db import Json, Row
from core.ratio import upgrade_call, upgrade_federal_rule


class FederalVote(Row):
    __alias__ = "id"
    __version__ = 2  # 2: the action's arguments and the rule's threshold in hundred-millionths
    id = String()
    origin_quarter = String(default="")
    voters = String(default="quarters")  # quarters | member_realms (api.member_realms)
    open_to = String(default="", indexed=True)  # member_realms while a vote of theirs is open, "" for any other
    action = Json({})
    rule = Json({"kind": "majority_of_quarters"})
    hash = String(default="")
    deadline = Integer(default=0)
    status = String(default="open", indexed=True)  # open | passed | failed | cancelled
    tally = Json({})
    legs = OneToMany("FederalVoteLeg", "vote")

    @classmethod
    def migrate(cls, obj, from_version, to_version):
        # The hash was made of the action and the rule as they were published, and stays so: the quarters answer with it.
        if obj.get("action"):
            obj["action"] = upgrade_call(obj["action"])
        if obj.get("rule"):
            obj["rule"] = upgrade_federal_rule(obj["rule"])
        return obj


class FederalVoteLeg(Row):
    __alias__ = "id"
    id = String()
    vote = ManyToOne("FederalVote", "legs")
    quarter = String(default="")  # who casts it: the quarter, or the member realm
    population = Integer(default=0)  # of the member realm, when the vote opened
    proposal_id = String(default="", indexed=True)  # the local proposal that is this leg
    outcome = String(default="")
    yes = Integer(default=0)
    no = Integer(default=0)
    abstain = Integer(default=0)
    eligible = Integer(default=0)
    status = String(default="open")
    hash = String(default="")
    codex = String(default="")  # the checksum of the codex the quarter ran when it reported the leg
    compliance = String(default='"unknown"')  # the quarter's flag when it reported, as JSON text (core.compliance)
    # The realm's own, not GGG's: on the capital, the most voters it knew in the quarter when the vote opened, which the
    # leg it reports may not exceed (api.federation.record_leg); -1 for a leg from before, which is held to what the
    # capital knows when it reports.
    bound = Integer(default=-1)
    # The realm's own too: on the capital, the quarter of this leg while it has not taken how the vote ended, which the
    # capital tells it again at its reports (api.federation.tell_owed); "" for nothing owed, and for a leg from before.
    owed_to = String(default="", indexed=True)
