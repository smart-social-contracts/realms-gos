"""A capital adopts a quarter it had built and launches it, with a real quarter on the other side: every step of the
adoption runs the quarter's own operations, in its own database. The quarter starts from the capital's root policy,
without its veto holders, who hold no seat there, and with no founder: its members fill its root by a vote."""

import json

import fake_chain
import pytest
from api import quarters
from core import op
from fake_chain import Peer
from ggg import Department, Realm, UserProfile
from sites import Site


def quarter_in_setup(capital, cid):
    """A quarter canister as Casals builds it: in setup, the capital one of its controllers, answering every operation
    the capital calls by running it in its own database, as the capital."""
    quarter = Site(cid, capital)
    with quarter.here():
        Realm["1"].status = "setup"

    def answer(name):
        def run(args):
            asking = fake_chain.SELF
            with quarter.here():
                fake_chain.state["caller"] = asking
                return op.run(op.dispatch(name, json.dumps(args)))
        return run

    fake_chain.state["peers"][cid] = Peer(cid, {name: answer(name) for name in op.OPS})
    return quarter


def adopt(capital, quarter):
    """Run the capital's adoption of ``quarter`` once, as its timer does, from Casals' report that it is built."""
    fake_chain.state["controllers"].add(capital.cid)  # the capital is one of the quarter's controllers
    with capital.here():
        quarters.set_pending({"member": "agora-quarter-2", "name": "South", "canister": quarter.cid})
        op.run(quarters.adopt())
        return quarters.pending()


@pytest.mark.parametrize("root, alone", [({"m": 1, "n": 1, "quorum": 0, "veto": []}, True),
                                         ({"m": 1, "n": 1, "quorum": 0, "veto": ["alice"]}, True),
                                         ({"m": 1, "n": 1, "threshold_of": "cast", "quorum": 0, "veto": []}, False)])
def test_a_capital_launches_the_quarter_it_adopts_however_its_root_decides(root, alone):
    capital = Site("capital")
    with capital.here():
        Realm["1"].name = "Agora"  # what the quarter takes by sync
        Department["Administration"].policy = root
    south = quarter_in_setup(capital, "south-id")
    left = adopt(capital, south)
    assert left is None, left and left.get("error")  # every step done, nothing left pending
    with south.here():
        assert Realm["1"].status == "beta"  # the capital's stage
        assert op.by_one(Department["Administration"].policy) is alone
        assert not list(UserProfile["admin"].users)
