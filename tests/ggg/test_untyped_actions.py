"""A call kept to run later (a proposal's action, a federal vote's, a pending action) has the argument types of its GGG
method, as every GGG reader shows it in Candid: a call whose arguments do not convert is refused when it is filed. A
proposal stored before that, with such an action, reads with its action as the operation's name and its JSON arguments,
as an operation GGG lacks does."""
import fake_chain
import ggg_methods as g
import world
from ggg import PendingAction, Proposal
from kit import call, ok

UNTYPED = {"op": "position_create", "args": {"department": "Civil Registry", "position": "civil-registry.x",
                                              "headcount": "many"}}
TYPED = {"op": "position_create", "args": {"department": "Civil Registry", "position": "civil-registry.x",
                                            "headcount": 2}}


def as_caller(principal):
    fake_chain.state["caller"] = principal


def shown(pid):
    as_caller("alice")
    return g.ggg_proposal_get({"id": pid, "cursor": None, "limit": None})["Ok"]["proposal"]


def test_a_proposal_whose_action_has_arguments_of_other_types_is_not_filed():
    world.build()
    out = call("proposal_create", "alice", title="A clerk", action=UNTYPED)
    assert not out["ok"] and "do not have the types its GGG method takes" in out["error"]
    assert Proposal.count() == 0


def test_a_proposal_with_a_typed_action_is_filed_and_read_in_candid():
    world.build()
    pid = ok("proposal_create", "alice", title="A clerk", action=TYPED)["proposal"]
    assert shown(pid)["action"]["Call"]["method"] == "ggg_position_create"


def test_a_proposal_stored_with_an_untyped_action_reads_as_its_json():
    world.build()
    pid = ok("proposal_create", "alice", title="A clerk")["proposal"]
    Proposal[pid].action = UNTYPED  # as a release before the filing checked it stored it
    action = shown(pid)["action"]["Call"]
    assert action["method"] == "position_create"
    assert bytes(action["arg"]).decode() == '{"department": "Civil Registry", "headcount": "many", ' \
                                            '"position": "civil-registry.x"}'
    listed = g.ggg_proposal_list({"cursor": None, "limit": 100, "status": None, "tags": None})["Ok"]["items"]
    assert pid in [p["id"] for p in listed]


def test_a_delegate_prepares_no_proposal_whose_action_has_arguments_of_other_types():
    world.build()
    ok("delegation_grant", "alice", delegate="claude-conn", groups=["propose"], expires_in=30 * 86400)
    out = call("proposal_create", "claude-conn", on_behalf_of="alice", title="A clerk", action=UNTYPED)
    assert not out["ok"] and "do not have the types its GGG method takes" in out["error"]
    assert PendingAction.count() == 0 and Proposal.count() == 0
