"""The legs of federal votes a realm keeps (ggg FederalVoteLeg), found by the proposal that is the leg."""

from core import chain
from core.db import PAGE_MAX


def leg_of(proposal_id):
    """The leg of a federal vote that this realm's own proposal ``proposal_id`` is, or None. A capital keeps every
    quarter's leg too, under the id that quarter gave its own proposal, so the id alone can name another quarter's leg:
    only the one whose ``quarter`` is this realm is taken. A proposal is the leg of one vote, so an id has at most one
    leg for each quarter, and the search goes through no more rows than the federation has quarters."""
    from ggg import FederalVoteLeg

    here, start = chain.self_id(), 1
    while start is not None:
        rows, start = FederalVoteLeg.find_by("proposal_id", proposal_id, from_id=start, count=PAGE_MAX)
        for leg in rows:
            if leg.quarter == here:
                return leg
    return None
