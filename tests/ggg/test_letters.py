"""Registration letters (core.letters): an invite whose code also verifies who joins with it, as a person of the realm's
census. The people and the census ids are invented."""

import json

import fake_chain
import pytest
import world
from core import letters
from fake_chain import Peer
from ggg import CensusRecord, Department, Event, FederationMessage, Human, Identity, Invite, Member, Quarter, RealmSecret
from kit import call, denied, later, ok
from sites import Site

DAY = 86400
MARIA, PAU = "46-000001-X", "46-000002-Y"


def rows(cls):
    return cls.load_some(1, 500)


def letter(record=MARIA, by="dana", **args):
    return ok("identity_invite_create", by, record=record, **args)["invite"]


def identities(user):
    human = next((h for h in rows(Human) if h.user == user), None)
    return [(i.kind, i.issuer, i.status) for i in (human.identities if human else [])]


def test_whoever_joins_with_a_letter_is_verified():
    world.build()
    ok("realm_join", "maria", code=letter()["code"], nickname="Maria")
    assert Member["maria"].status == "active"
    assert identities("maria") == [("registry", fake_chain.SELF, "verified")]
    assert Identity["ID-1"].verified_at == fake_chain.now()
    (proof,) = ok("me", "maria")["identities"]  # what the dashboard reads: not where the proof comes from
    assert (proof["kind"], proof["status"], "subject" in proof) == ("registry", "verified", False)
    found = ok("census_record_get", "dana", record=MARIA)
    assert (found["status"], found["user"], found["quarter"]) == ("joined", "maria", fake_chain.SELF)


def test_an_exported_census_record_names_its_letter_by_the_invites_handle():
    """The letter's invite is named by its handle in an export, as census_record_get names it: never by its id, the
    digest of its code."""
    import hashlib

    world.build()
    made = letter()
    exported = ok("realm_export", "ctl", entity="CensusRecord", count=500)
    assert [row["invite"] for row in exported["rows"]] == [made["id"]]
    assert hashlib.sha256(made["code"].encode()).hexdigest() not in json.dumps(exported)


def test_an_ordinary_invite_verifies_nobody():
    world.build()
    ok("realm_join", "maria", code=ok("invite_create", "bob")["invite"]["code"])
    assert identities("maria") == [] and CensusRecord.count() == 0


def test_a_member_who_joined_with_an_ordinary_invite_is_verified_by_their_letter():
    world.build()
    ok("realm_join", "alice", code=letter()["code"])
    assert identities("alice") == [("registry", fake_chain.SELF, "verified")]


def test_a_used_an_expired_and_a_cancelled_letter_are_refused():
    world.build()
    used = letter()["code"]
    ok("realm_join", "maria", code=used)
    assert "not valid" in denied("realm_join", "thief", code=used)
    lapsed = letter(PAU, expires_in=DAY)["code"]
    later(DAY)
    assert "not valid" in denied("realm_join", "pau", code=lapsed)
    assert ok("census_record_get", "dana", record=PAU)["status"] == "lapsed"
    cancelled = letter(PAU)
    ok("invite_revoke", "bob", invite=cancelled["id"])
    assert "not valid" in denied("realm_join", "pau", code=cancelled["code"])
    assert ok("census_record_get", "dana", record=PAU)["status"] == "cancelled"
    assert Member["thief"] is None and Member["pau"] is None


def test_a_letter_lasts_fifteen_days_unless_its_office_says_otherwise():
    world.build()
    assert letter()["expires_at"] == fake_chain.now() + 15 * DAY
    assert letter(PAU, expires_at=fake_chain.now() + 40 * DAY)["expires_at"] == fake_chain.now() + 40 * DAY
    assert "lapse before" in denied("identity_invite_create", "dana", record=MARIA, expires_at=fake_chain.now())


def test_one_census_record_makes_one_member():
    world.build()
    lost = letter()["code"]
    assert "still works" in denied("identity_invite_create", "dana", record=MARIA)  # a batch run twice cancels nothing
    again = letter(f" {MARIA.lower()} ", replace=True)["code"]  # the same record, typed another way
    assert "not valid" in denied("realm_join", "thief", code=lost)
    ok("realm_join", "maria", code=again)
    assert "already joined" in denied("identity_invite_create", "dana", record=MARIA, replace=True)
    other = letter(PAU)["code"]
    assert "another census record" in denied("realm_join", "maria", code=other)  # nor one member of two records
    ok("realm_join", "pau", code=other)
    subjects = [i.subject for i in rows(Identity)]
    assert len(subjects) == len(set(subjects)) == 2


def test_only_who_may_vouch_for_people_makes_a_letter():
    world.build()
    world.seat("health.reviewer", "carla", Department["Health"], "identity.review")
    assert "identity.review" in denied("identity_invite_create", "bob", record=MARIA)  # he may create invites
    assert "invite.manage" in denied("identity_invite_create", "carla", record=MARIA)  # she may review identities
    assert "identity.review" in denied("census_record_get", "bob", record=MARIA)
    assert Invite.count() == 0 and CensusRecord.count() == 0
    assert not letters.has_key()  # a refused letter leaves the realm without the key of its letters, as it was


def test_no_agent_no_delegate_and_no_vote_makes_a_letter():
    world.build()
    world.seat("civil-registry.assistant", "records-bot", Department["Civil Registry"], "identity.review",
               "invite.manage", agent=True, supervisor="dana")
    assert "must be done by a human" in denied("identity_invite_create", "records-bot", record=MARIA)
    ok("delegation_grant", "dana", delegate="claude-conn", groups=["*"], expires_in=30 * DAY)
    assert "power of attorney" in denied("identity_invite_create", "claude-conn", record=MARIA, on_behalf_of="dana")
    assert "in person" in denied("proposal_create", "dana", title="Maria's letter",
                                 action={"op": "identity_invite_create", "args": {"record": MARIA}})
    assert CensusRecord.count() == 0


def test_an_official_cannot_join_with_a_letter_they_made():
    world.build()
    assert "you made this letter" in denied("realm_join", "dana", code=letter()["code"])
    assert identities("dana") == []


def test_nothing_the_realm_keeps_or_shows_gives_the_census_record_or_the_code_away():
    world.build()
    made = letter()
    ok("realm_join", "maria", code=made["code"])
    entities = ("Invite", "CensusRecord", "Identity", "Human", "Event", "User")
    stored = json.dumps([ok("realm_export", "ctl", entity=e)["rows"] for e in entities])
    for secret in (MARIA, MARIA.replace("-", ""), made["code"]):
        assert secret not in stored
    assert "unknown entity" in denied("realm_export", "ctl", entity="RealmSecret")
    (event,) = [e for e in rows(Event) if e.op == "identity_invite_create"]
    assert (event.user, event.args) == ("dana", {})


def test_the_fingerprint_needs_the_realm_s_own_key():
    """Census ids are few: without a key, whoever holds a fingerprint would try them all."""
    world.build()
    letter()
    first = CensusRecord.load("1").id
    key = RealmSecret["census"]
    assert len(key.value) == 64
    key.value = "0" * 64
    letter()
    assert CensusRecord.load("2").id != first


def test_joining_with_a_letter_says_what_it_verifies():
    world.build()
    ok("delegation_grant", "alice", delegate="claude-conn", groups=["membership"], expires_in=DAY)
    a = ok("realm_join", "claude-conn", on_behalf_of="alice", code=letter()["code"])["pending"]
    lines = {line["label"]: line["value"] for line in ok("action_get", "alice", action=a)["action"]["summary"]}
    assert "the person the realm's letter was sent to" in lines["What it verifies"]


# ---- A realm with quarters: the capital makes the letters and counts their use, the quarters keep the identities

@pytest.fixture
def federation():
    capital = Site("capital")
    north, south = Site("north", capital), Site("south", capital)
    for quarter in (north, south):
        capital.register(quarter)
        assert quarter.catch_up() == ""
    return capital, north, south


def test_a_letter_verifies_a_newcomer_who_joins_a_quarter(federation):
    capital, north, south = federation
    with capital.here():
        code = letter()["code"]
    with north.here():
        ok("realm_join", "maria", code=code)
        assert identities("maria") == [("registry", "capital", "verified")]
        kept = json.dumps([e.args for e in rows(Event)] + [e.result for e in rows(Event)])
        assert Identity["ID-1"].subject not in kept and code not in kept
    with south.here():
        assert "not valid" in denied("realm_join", "thief", code=code) and Member["thief"] is None
    with capital.here():
        found = ok("census_record_get", "dana", record=MARIA)
        assert (found["status"], found["user"], found["quarter"]) == ("joined", "maria", "north")
        assert "already joined" in denied("identity_invite_create", "dana", record=MARIA)
        assert CensusRecord.load("1").id not in json.dumps([e.result for e in rows(Event)])


def test_a_member_of_one_quarter_cannot_be_a_second_person_in_another(federation):
    capital, north, south = federation
    with capital.here():
        first, second = letter(MARIA)["code"], letter(PAU)["code"]
    with north.here():
        ok("realm_join", "maria", code=first)
    with south.here():
        assert "another census record" in denied("realm_join", "maria", code=second)
        assert Member["maria"] is None


def test_an_ordinary_code_of_the_capital_verifies_nobody_in_a_quarter(federation):
    capital, north, _ = federation
    with capital.here():
        code = ok("invite_create", "dana")["invite"]["code"]
    with north.here():
        ok("realm_join", "maria", code=code)
        assert Member["maria"].status == "active" and identities("maria") == []


def test_a_quarter_makes_no_letters(federation):
    _, north, _ = federation
    with north.here():
        assert "the realm's capital makes" in denied("identity_invite_create", "dana", record=MARIA)


def test_the_proof_goes_with_a_member_who_moves_to_another_quarter(federation):
    capital, north, south = federation

    def arrive(args):
        with south.here():
            return call("federation_message", "north", **args)

    for here, there in ((north, "south"), (south, "north")):
        with here.here():
            Quarter[there] or Quarter(id=there, name=there.title(), index=3, status="active")
    fake_chain.state["peers"]["south"] = Peer("south", {"federation_message": arrive})
    with capital.here():
        code = letter()["code"]
    with north.here():
        ok("realm_join", "maria", code=code)
        verified_at = Identity["ID-1"].verified_at
        later(DAY)
        ok("self_change_quarter", "maria", quarter="south")
    with south.here():
        assert identities("maria") == [("registry", "capital", "verified")]
        moved = Identity["ID-1"]
        assert moved.verified_at == verified_at
        kept = json.dumps([m.body for m in rows(FederationMessage)] + [e.args for e in rows(Event)])
        assert moved.subject not in kept
