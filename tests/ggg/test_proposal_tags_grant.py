"""A delegate replaces the tags of a member's draft only when the draft was filed under the delegate's own grant, as it
withdraws only such a proposal (proposal_withdraw). No grant covers proposal_set_tags in this release (core.poa
ENABLED), so the operation is called here as a delegate's call reaches it, with the grant it acts under."""
import pytest

import world
from api import proposals
from core.db import Forbidden
from core.op import Call
from core import poa
from ggg import Department, Proposal


def draft(filed_under=""):
    return Proposal(id="P-1", title="Draft", proposer="alice", department=Department["Administration"],
                    status="draft", filed_under=filed_under)


def test_no_grant_covers_replacing_a_drafts_tags_in_this_release():
    assert "proposal_set_tags" not in poa.ENABLED


def test_a_delegate_replaces_the_tags_of_a_draft_filed_under_its_own_grant_only():
    world.build()
    draft()  # filed by alice herself
    as_delegate = Call("alice", "claude-conn", "user", grant="D-1")
    with pytest.raises(Forbidden, match="not filed under this power of attorney"):
        proposals.proposal_set_tags(as_delegate, {"proposal": "P-1", "tags": ["parks"]})
    Proposal["P-1"].filed_under = "D-1"
    assert proposals.proposal_set_tags(as_delegate, {"proposal": "P-1", "tags": ["parks"]}) == {"proposal": "P-1"}
    assert proposals.proposal_set_tags(Call("alice", "alice", "user"), {"proposal": "P-1", "tags": ["roads"]})
