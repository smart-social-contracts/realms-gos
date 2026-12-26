"""A sealed bid's encrypted reference (bid_submit's ``payload_ref``) is secret: until its tender closes, no read shows it
to anyone but through the bid itself once bidding has closed. No audit event keeps it, also in an event an earlier
release kept, nor does a proposal, a task or the legislation that carries the call."""
import json

import fake_chain
import ggg
from api.procurement import seal
from core import legislation
from ggg import Event
from ic_python_db import Entity
from kit import call, later, ok
from test_procurement import DAY, agora, tender

SEALED = "vetkey:buildco:sealed-ciphertext-0001"


def bidding():
    agora()
    t = tender()["tender"]
    ok("tender_open", "carla", tender=t)
    ok("bid_submit", "bob", tender=t, vendor="buildco", payload_ref=SEALED, payload_hash=seal(48000, "n1"))
    return t


def exported(user="ctl"):
    """Every entity the export serves, page by page, as ``user`` reads it."""
    out = {}
    for name in sorted(dir(ggg)):
        cls = getattr(ggg, name)
        if not (isinstance(cls, type) and issubclass(cls, Entity)) or cls in (ggg.RealmSecret, ggg.MemberEmail):
            continue
        rows, start = [], 1
        while start:
            page = call("realm_export", user, entity=name, **{"from": start, "count": 500})
            if not page.get("ok"):
                break
            rows, start = rows + page["rows"], page["next"]
        out[name] = rows
    return out


def holding(found):
    return sorted(name for name, rows in found.items() if SEALED in json.dumps(rows))


def test_until_its_tender_closes_no_read_holds_a_sealed_bid():
    t = bidding()
    assert SEALED not in json.dumps(ok("events", "ctl", count=500))
    found = exported()
    assert found["Bid"] and found["Event"] and holding(found) == []
    assert SEALED not in json.dumps(ok("tender_get", "carla", tender=t))
    later(31 * DAY)
    assert SEALED in json.dumps(ok("tender_get", "carla", tender=t))  # its requester opens it once bidding closed
    assert holding(exported()) == ["Bid"]


def test_an_event_an_earlier_release_kept_shows_no_sealed_bid():
    bidding()
    newest = str(Event.max_id() + 1)
    Event(id=newest, op="bid_submit", user="bob", by="bob", origin="user", at=fake_chain.now(),
          args={"tender": "T-1", "vendor": "buildco", "payload_ref": SEALED, "payload_hash": "sha256:00"},
          result={"bid": "B-1"})
    shown = ok("events", "ctl", count=5)["events"]
    assert shown[0]["op"] == "bid_submit" and shown[0]["args"]["vendor"] == "buildco"
    assert SEALED not in json.dumps(shown) and holding({"Event": exported()["Event"]}) == []


def test_a_task_and_a_proposal_that_carry_a_bid_and_the_legislation_do_not_hold_it():
    t = bidding()
    step = {"op": "bid_submit", "args": {"tender": t, "vendor": "buildco", "payload_ref": SEALED,
                                         "payload_hash": seal(1, "x"), "lot": ""}}
    ok("task_create", "ctl", name="bid again", steps=[step])
    assert SEALED not in json.dumps(ok("task_list", "ctl"))
    p = ok("proposal_create", "alice", title="Bid", action=step)["proposal"]
    assert SEALED not in json.dumps(ok("proposal_get", "alice", proposal=p))
    assert "payload_ref" in legislation._secrets()["bid_submit"]  # nor do a guard, a forbid or a hook see it
    assert holding(exported()) == []
