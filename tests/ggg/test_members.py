import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

from api import members, orgs, proposals
from core import auth, localtime
from core import picture
import fake_chain
import world
from core.db import Conflict, Forbidden, each
from ggg import (AcceptedTerms, Appointment, Attribute, Delegation, Department, Event, Human, Identity, Invite, Member,
                 Organization, Permission, Position, Proposal, Realm, User, UserProfile, Zone)
from kit import call, denied, fire_timers, later, ok
from test_user_pictures import data_url

DAY = 86400


def code_of(out):
    return out["invite"]["code"]


def pass_proposal(p, *voters):
    """The deciding vote settles a department's proposal and runs its action; a timed realm-wide one waits for its
    deadline, and then ``proposal_finalize`` closes it and runs it."""
    for v in voters:
        ok("proposal_vote", v, proposal=p, choice="yes")
    if Proposal[p].status == "voting":
        later(8 * DAY)
        ok("proposal_finalize", "ctl", proposal=p)
    assert Proposal[p].status == "executed", Proposal[p].result


def test_story_agora_registry():
    depts = world.build()
    world.grant(depts["Civil Registry"], "org.appoint")  # an invite to a seat takes what appointing to it takes
    ok("position_edit", "ctl", position="civil-registry.clerk", headcount=51)
    inv = ok("invite_create", "dana", profile="member", department="Civil Registry", position="civil-registry.clerk",
             max_uses=50, expires_in=30 * DAY)
    assert "code" not in str(Event[str(Event.max_id())].result)
    out = ok("realm_join", "newbie", code=code_of(inv), nickname="Newbie")
    assert (out["user"], out["status"], out["profiles"]) == ("newbie", "active", ["member"])
    assert any(a.user == "newbie" for a in Position["civil-registry.clerk"].appointments)
    assert ok("user_get", "dana", user="newbie")["user"]["nickname"] == "Newbie"
    ok("user_edit", "dana", user="newbie", nickname="Newbie Clerk")
    assert ok("user_list", "dana")["users"]
    ok("delegation_grant", "alice", delegate="claude-conn", operations=["self.update_public_profile"], expires_in=DAY)
    ok("profile_update", "claude-conn", avatar=data_url("face.jpg"), on_behalf_of="alice")
    ok("private_data_update", "alice", private_data="vetkeys:ciphertext")
    assert User["alice"].avatar == picture.reference(data_url("face.jpg"))
    i = ok("identity_submit", "alice", kind="passport", issuer="zkpassport", ref="vault:alice-passport")["identity"]
    ok("identity_review", "dana", identity=i, status="verified")
    assert Identity[i].status == "verified" and Identity[i].verified_at
    world.policy(depts["Civil Registry"], 2, 3)
    p = ok("user_set_status", "dana", user="mallory", status="suspended", department="Civil Registry")["proposal"]
    assert Proposal[p].department.id == "Civil Registry" and Member["mallory"].status == "active"
    pass_proposal(p, "dana", "bob")
    assert Member["mallory"].status == "suspended"
    ok("profile_create", "ctl", profile="treasurer", allowed_to=["treasury.view", "transfer.create"])
    ok("role_assign", "ctl", user="bob", profile="treasurer")
    assert "transfer.create" in auth.permissions("bob")
    me = ok("me", "alice")
    assert me["private_data"] == "vetkeys:ciphertext"
    assert me["delegations"]["as_grantor"][0]["delegate"] == "claude-conn"


def test_join_needs_invite_unless_open():
    world.build()
    assert "invite" in denied("realm_join", "zoe")
    Realm["1"].open_registration = True
    ok("realm_join", "zoe")
    assert "already a member" in denied("realm_join", "zoe")
    assert "sign in" in denied("realm_join", fake_chain.ANONYMOUS)


def test_I_ID_1_nobody_acts_as_another_without_a_grant():
    world.build()
    assert "power of attorney" in denied("profile_update", "mallory", nickname="x", on_behalf_of="alice")
    ok("profile_update", "mallory", nickname="Mal")
    assert (User["alice"].nickname, User["mallory"].nickname) == ("Alice", "Mal")
    assert ok("me", "alice")["user"]["id"] == "alice"


def test_I_ID_2_invite_limits():
    world.build()
    one = code_of(ok("invite_create", "dana", max_uses=1, expires_in=DAY))
    ok("realm_join", "zoe", code=one)
    assert User["zoe"].profiles[0].id == "member" and len(User["zoe"].profiles) == 1
    assert "not valid" in denied("realm_join", "yan", code=one)
    late = code_of(ok("invite_create", "dana", max_uses=5, expires_in=DAY))
    later(DAY + 1)
    assert "not valid" in denied("realm_join", "yan", code=late)
    gone = ok("invite_create", "dana", max_uses=5)["invite"]
    ok("invite_revoke", "dana", invite=gone["id"])
    assert "not valid" in denied("realm_join", "yan", code=gone["code"])
    assert Invite[hashlib.sha256(one.encode()).hexdigest()].uses == 1
    world.grant(Department["Civil Registry"], "org.appoint")  # an invite to a seat takes what appointing to it takes
    full = code_of(ok("invite_create", "dana", position="civil-registry.clerk", max_uses=3))
    assert "no free seat" in denied("realm_join", "yan", code=full)
    assert User["yan"] is None


def test_I_ID_3_nobody_hands_out_what_they_lack():
    world.build()
    world.profile("registrar", "role.assign", "permission.grant", "invite.manage")
    world.person("bob", "registrar")
    ok("profile_create", "ctl", profile="treasurer", allowed_to=["treasury.view", "transfer.create"])
    assert "do not hold" in denied("role_assign", "bob", user="alice", profile="treasurer")
    assert "do not hold" in denied("profile_create", "bob", profile="boss", allowed_to=["all"])
    assert "do not hold" in denied("invite_create", "bob", profile="treasurer")
    ok("role_assign", "bob", user="alice", profile="registrar")
    assert "party" in denied("role_assign", "bob", user="bob", profile="member")


def test_I_ID_4_banned_member_only_reads():
    world.build()
    ok("user_set_status", "ctl", user="mallory", status="banned")
    denied("profile_update", "mallory", nickname="spam")
    denied("realm_join", "mallory")
    assert "needs realm.data_view" in denied("department_list", "mallory")  # only public data and their own records
    ok("status", "mallory")
    assert ok("me", "mallory")["user"]["status"] == "banned"
    assert "cannot become" in denied("user_set_status", "ctl", user="mallory", status="active")


def test_a_banned_delegate_acts_and_reads_for_nobody():
    world.build()
    grant = ok("delegation_grant", "alice", delegate="bob", groups=["profile", "vote", "propose", "see"],
               expires_in=DAY)["delegation"]
    ok("delegation_accept", "bob", delegation=grant)
    ok("profile_update", "bob", on_behalf_of="alice", nickname="Ali")
    ok("user_set_status", "ctl", user="bob", status="banned")
    refused = denied("profile_update", "bob", on_behalf_of="alice", nickname="set by bob")
    assert "bob is banned, and a banned member can only read" in refused
    p = ok("proposal_create", "alice", title="Parks")["proposal"]
    assert "banned" in denied("proposal_vote", "bob", on_behalf_of="alice", proposal=p, choice="yes")
    assert "banned" in denied("proposal_create", "bob", on_behalf_of="alice", title="More parks")
    assert "reads for nobody" in denied("me", "bob", on_behalf_of="alice")  # GGG: only public data and their own
    assert ok("me", "bob")["user"]["id"] == "bob"
    ok("profile_update", "alice", nickname="Alice")  # and the member acts in person as before
    assert User["alice"].nickname == "Alice"


def test_a_banned_officer_neither_votes_nor_acts_through_a_seat():
    d = world.build()
    world.policy(d["Civil Registry"], 2, 2)
    p = ok("proposal_create", "bob", title="Opening hours", department="Civil Registry")["proposal"]
    ok("user_set_status", "ctl", user="dana", status="banned")
    assert "dana is banned" in denied("proposal_vote", "dana", proposal=p, choice="yes")
    assert "dana is banned" in denied("invite_create", "dana", profile="member", code="DANA-1")
    assert "needs user.view" in denied("user_get", "dana", user="alice")  # nor reads through it: she acts in no seat
    assert "needs realm.data_view" in denied("department_list", "dana")  # nor what members read: what is public
    assert ok("me", "dana")["user"]["status"] == "banned"  # and her own records


def test_I_ID_5_private_data_only_for_its_owner():
    world.build()
    ok("private_data_update", "alice", private_data="vetkeys:secret")
    assert "private_data" not in ok("user_get", "dana", user="alice")["user"]
    ok("delegation_grant", "alice", delegate="claude-conn", operations=["self.data_view"], expires_in=DAY)
    assert "private_data" not in ok("me", "claude-conn", on_behalf_of="alice")
    assert ok("me", "alice")["private_data"] == "vetkeys:secret"
    assert "private_data" not in Event[str(Event.max_id())].args


def test_user_admin_ops_and_auth():
    world.build()
    i = ok("identity_submit", "bob", kind="email")["identity"]
    for name, args in [("user_add", {"user": "zoe"}), ("user_import", {"users": [{"user": "zoe"}]}),
                       ("user_edit", {"user": "bob"}), ("user_set_status", {"user": "bob", "status": "inactive"}),
                       ("user_remove", {"user": "bob"}), ("user_get", {"user": "bob"}), ("user_list", {}),
                       ("identity_review", {"identity": i, "status": "verified"}),
                       ("invite_create", {}), ("invite_revoke", {"invite": "x"}), ("invite_list", {}),
                       ("profile_create", {"profile": "x"}), ("profile_edit", {"profile": "member"}),
                       ("role_assign", {"user": "bob", "profile": "admin"}),
                       ("role_revoke", {"user": "bob", "profile": "member"})]:
        assert "needs" in denied(name, "alice", **args), name
    for name in ("me", "profile_update", "private_data_update", "identity_submit"):
        assert "sign in" in denied(name, fake_chain.ANONYMOUS)
    ok("user_add", "dana", user="zoe", nickname="Zoe")
    assert "already" in denied("user_import", "dana", users=[{"user": "yan"}, {"user": "zoe"}])
    assert ok("user_import", "dana", users=[{"user": "yan"}, {"user": "xia"}])["added"] == 2
    assert Member["xia"].status == "active"
    ok("user_set_status", "dana", user="zoe", status="inactive")
    assert "holds appointments" in denied("user_remove", "ctl", user="bob")
    ok("user_remove", "ctl", user="zoe")
    assert User["zoe"] is None and Member["zoe"] is None
    assert len(ok("invite_list", "dana")["invites"]) == 0
    ok("profile_edit", "ctl", profile="member", description="Every member")
    ok("role_revoke", "ctl", user="bob", profile="member")
    assert "does not have" in denied("role_revoke", "ctl", user="bob", profile="member")
    assert "does not handle" in denied("user_add", "ctl", user="q", department="Justice")


RAW_RAND = ("aaaaa-aa", "raw_rand")


def test_a_generated_code_is_the_ic_s_randomness_and_nothing_the_realm_or_its_members_know():
    world.build()
    fake_chain.state["replies"][RAW_RAND] = fake_chain.blob(bytes(range(32)))
    first = code_of(ok("invite_create", "dana"))
    assert first == "0123-4567-89AB-CDEF"
    assert "taken" in denied("invite_create", "dana")  # the same randomness again is the same code
    ok("invite_revoke", "dana", invite=hashlib.sha256(first.encode()).hexdigest())
    Invite[hashlib.sha256(first.encode()).hexdigest()].delete()
    later(DAY)
    assert code_of(ok("invite_create", "ctl", max_uses=3)) == first  # another time, number and creator change nothing
    del fake_chain.state["replies"][RAW_RAND]
    codes = {code_of(ok("invite_create", "dana")) for _ in range(20)}
    assert len(codes) == 20 and all(len(c.replace("-", "")) == 16 for c in codes)


def test_without_randomness_no_code_is_made_and_a_code_given_needs_none():
    world.build()
    for reply in ("()", fake_chain.blob(b"short"), '("not a blob")'):
        fake_chain.state["replies"][RAW_RAND] = reply
        assert "no randomness" in denied("invite_create", "dana")
    assert Invite.count() == 0
    before = len(fake_chain.state["calls"])
    assert code_of(ok("invite_create", "dana", code="my-own-code")) == "MY-OWN-CODE"
    assert len(fake_chain.state["calls"]) == before


def test_invites_are_listed_a_page_at_a_time():
    world.build()
    made = [ok("invite_create", "dana", code=f"CODE-{i}")["invite"]["id"] for i in range(3)]
    first = ok("invite_list", "bob", count=2)
    rest = ok("invite_list", "bob", count=2, **{"from": first["next"]})
    assert [i["id"] for i in first["invites"] + rest["invites"]] == made and rest["next"] is None


def test_identity_review_is_signed_by_a_human_not_the_owner():
    world.build()
    world.person("dana")
    i = ok("identity_submit", "dana", kind="email", ref="vault:dana-email")["identity"]
    assert "party" in denied("identity_review", "dana", identity=i, status="verified")
    ok("identity_review", "ctl", identity=i, status="rejected")
    assert "pending" in denied("identity_review", "ctl", identity=i, status="verified")
    Appointment(id="bot", user="registry-bot", agent=True, position=Position["civil-registry.head"])
    assert "human" in denied("identity_review", "registry-bot", identity=i, status="verified")
    assert UserProfile["member"] is not None and Delegation.count() == 0


def define_districts():
    ok("zone_define", "ctl", zone="riverside", name="Riverside", kind="district")
    ok("zone_define", "ctl", zone="hillside", name="Hillside", kind="district")


def test_a_member_states_language_and_home_zone_when_joining():
    world.build()
    define_districts()
    Realm["1"].open_registration = True
    ok("realm_join", "zoe", language="es-ES", home_zone="riverside")
    assert (User["zoe"].language, User["zoe"].home_zone) == ("es-ES", "riverside")
    assert Zone["riverside"].population == 1
    card = ok("user_get", "dana", user="zoe")["user"]
    assert (card["language"], card["home_zone"]) == ("es-ES", "riverside")


def test_joining_with_a_bad_language_or_zone_is_refused_before_anything_is_written():
    world.build()
    define_districts()
    ok("zone_set", "alice", zone="871f1d489ffffff")
    Realm["1"].open_registration = True
    for args in ({"language": "english please"}, {"language": ""}, {"home_zone": "nowhere"},
                 {"home_zone": "871f1d489ffffff"}):
        out = call("realm_join", "zoe", **args)
        assert not out["ok"] and out["kind"] == "invalid_argument", (args, out)
    assert User["zoe"] is None and Member["zoe"] is None
    assert Zone["riverside"].population == 0


def test_a_member_changes_their_own_language_and_a_clerk_moves_their_home_zone():
    world.build()
    define_districts()
    Realm["1"].open_registration = True
    ok("realm_join", "zoe", home_zone="riverside")
    ok("profile_update", "zoe", language="ca")
    assert User["zoe"].language == "ca"
    assert call("profile_update", "zoe", language="x")["kind"] == "invalid_argument"
    ok("user_edit", "dana", user="zoe", home_zone="hillside", language="es")
    assert (User["zoe"].home_zone, User["zoe"].language) == ("hillside", "es")
    assert (Zone["riverside"].population, Zone["hillside"].population) == (0, 1)
    ok("user_edit", "dana", user="zoe", home_zone="hillside")
    assert Zone["hillside"].population == 1
    assert call("user_edit", "dana", user="zoe", home_zone="nowhere")["kind"] == "invalid_argument"
    assert User["zoe"].home_zone == "hillside"


def test_a_removed_member_leaves_the_population_of_their_zone():
    world.build()
    define_districts()
    ok("zone_define", "ctl", zone="other", name="Other", kind="district")
    ok("user_add", "ctl", user="zoe")
    ok("user_edit", "ctl", user="zoe", home_zone="other")
    ok("user_remove", "ctl", user="zoe")
    assert Zone["other"].population == 0


def registry_with_reviewer():
    """Agora, with Dana able to review attributes and Alice holding the member profile as the example has her."""
    world.build()
    world.seat("civil-registry.reviewer", "hector", Department["Civil Registry"], "attribute.review")
    world.person("hector")


def test_an_identity_states_its_category_and_expiry():
    world.build()
    # The end of a day, as GGG 0.3.1's Date keeps it: the same through read/run (seconds) and ggg.did (YYYY-MM-DD).
    expires = localtime.date_seconds(localtime.date_text(fake_chain.now() + 5 * DAY, "expires_at"), "expires_at")
    i = ok("identity_submit", "alice", kind="residence_permit", category="long_term", issuer="ES", ref="vault:p",
           expires_at=expires)["identity"]
    assert (Identity[i].category, Identity[i].expires_at) == ("long_term", expires)
    plain = ok("identity_submit", "alice", kind="passport", ref="vault:q")["identity"]
    assert (Identity[plain].category, Identity[plain].expires_at) == ("", 0)


def test_story_alice_submits_her_large_family_title_and_a_reviewer_verifies_it():
    registry_with_reviewer()
    a = ok("attribute_submit", "alice", kind="large_family", value="general", issuer="regional-government",
           ref="vault:alice-title", expires_at=fake_chain.now() + 365 * DAY)["attribute"]
    assert Attribute[a].status == "pending" and Attribute[a].human == next(each(Human, "user", "alice")).id
    assert call("attribute_review", "alice", attribute=a, status="verified")["denied"]
    out = ok("attribute_review", "hector", attribute=a, status="verified")
    assert out["status"] == "verified" and Attribute[a].verified_at == fake_chain.now()
    assert "pending" in denied("attribute_review", "hector", attribute=a, status="rejected")
    mine = ok("attribute_list", "alice")["attributes"]
    assert [(x["id"], x["kind"], x["value"], x["status"]) for x in mine] == [(a, "large_family", "general", "verified")]
    assert ok("attribute_list", "alice", kind="student")["attributes"] == []
    assert ok("attribute_list", "alice", kind="large_family")["attributes"] == mine


def test_a_reviewer_lists_the_attributes_awaiting_review_and_deciding_a_page_skips_none():
    registry_with_reviewer()
    ids = [ok("attribute_submit", "alice", kind="student", value=str(i), ref="vault:s")["attribute"] for i in range(5)]
    assert "attribute.review" in denied("attribute_pending_list", "bob")
    assert "attribute.review" in denied("attribute_pending_list", "alice")  # not even the person: attribute_list is theirs
    page = ok("attribute_pending_list", "hector", count=2)
    assert [(a["id"], a["kind"], a["value"]) for a in page["attributes"]] == [(ids[0], "student", "0"), (ids[1], "student", "1")]
    for a in page["attributes"]:
        ok("attribute_review", "hector", attribute=a["id"], status="verified")
    rest = ok("attribute_pending_list", "hector", **{"from": page["next"]})
    assert [a["id"] for a in rest["attributes"]] == ids[2:] and rest["next"] is None
    assert [a["id"] for a in ok("attribute_pending_list", "hector")["attributes"]] == ids[2:]  # decided ones are gone


def test_a_rejected_attribute_stays_rejected():
    registry_with_reviewer()
    a = ok("attribute_submit", "alice", kind="disability", value="33", ref="vault:x")["attribute"]
    assert ok("attribute_review", "hector", attribute=a, status="rejected")["status"] == "rejected"
    assert Attribute[a].verified_at == 0
    assert "rejected" in denied("attribute_review", "hector", attribute=a, status="verified")
    assert "verified or rejected" in denied("attribute_review", "hector", attribute=a, status="pending")


def test_I_PRV_1_an_attribute_is_read_only_by_the_person_and_its_reviewers():
    registry_with_reviewer()
    a = ok("attribute_submit", "alice", kind="disability", value="33 percent", ref="vault:x")["attribute"]
    world.seat("civil-registry.monitor", "dana", Department["Civil Registry"], "realm.monitor")
    # nobody else's list shows it, and no other operation returns it
    assert ok("attribute_list", "bob")["attributes"] == []
    assert ok("attribute_list", "hector")["attributes"] == []
    assert "attribute.review" in denied("attribute_review", "bob", attribute=a, status="verified")
    assert "disability" not in str(ok("me", "alice")) and "33 percent" not in str(ok("user_get", "dana", user="alice"))
    # a reviewer reads it in the record they decide, and the audit log keeps neither the kind nor the value
    ok("attribute_review", "hector", attribute=a, status="verified")
    log = str([e["args"] for e in ok("events", "dana")["events"]]) + str([e["result"] for e in ok("events", "dana")["events"]])
    assert "disability" not in log and "33 percent" not in log
    assert {e["op"] for e in ok("events", "dana")["events"]} >= {"attribute_submit", "attribute_review"}


def test_attributes_are_submitted_in_person_and_a_delegate_under_self_data_view_does_not_list_them():
    registry_with_reviewer()
    refused = denied("delegation_grant", "alice", delegate="claude-conn", operations=["attribute.submit"], expires_in=DAY)
    assert "not a delegable" in refused
    ok("delegation_grant", "alice", delegate="claude-conn", operations=["self.data_view"], expires_in=DAY)
    assert "power of attorney" in denied("attribute_submit", "claude-conn", kind="student", value="yes", ref="x",
                                         on_behalf_of="alice")
    ok("attribute_submit", "alice", kind="student", value="yes", ref="vault:s")
    # A grant of self.data_view was consented as profile, notifications and invoices; attributes are personal data.
    assert "power of attorney" in denied("attribute_list", "claude-conn", on_behalf_of="alice")
    assert len(ok("attribute_list", "alice")["attributes"]) == 1
    assert "sign in" in denied("attribute_submit", fake_chain.ANONYMOUS, kind="x", value="y", ref="z")
    assert "sign in" in denied("attribute_list", fake_chain.ANONYMOUS)


def test_an_agent_cannot_review_attributes():
    registry_with_reviewer()
    world.seat("civil-registry.review-bot", "review-bot", Department["Civil Registry"], "attribute.review",
               agent=True, supervisor="dana")
    a = ok("attribute_submit", "alice", kind="student", value="yes", ref="vault:s")["attribute"]
    assert "human" in denied("attribute_review", "review-bot", attribute=a, status="verified")


def test_I_PRV_1_exporting_attributes_takes_the_reviewers_permission_too():
    registry_with_reviewer()
    world.seat("civil-registry.exporter", "carla", Department["Civil Registry"], "db.export")
    world.seat("civil-registry.reviewing-exporter", "elena", Department["Civil Registry"], "db.export",
               "attribute.review")
    ok("attribute_submit", "alice", kind="disability", value="33 percent", ref="vault:x")
    assert "attribute.review" in denied("realm_export", "carla", entity="Attribute")
    assert ok("realm_export", "carla", entity="Member")["rows"]
    rows = ok("realm_export", "elena", entity="Attribute")["rows"]
    assert [(r["kind"], r["value"]) for r in rows] == [("disability", "33 percent")]
    assert ok("realm_export", "ctl", entity="Attribute")["rows"] == rows
    assert "db.export" in denied("realm_export", "hector", entity="Attribute")


@pytest.fixture
def test_build(monkeypatch):
    """The realm as built by ``pack_realm_backend.py --variant test``; the checked-in variant is production."""
    source = Path(__file__).parents[2] / "scripts" / "build_variants" / "test.py"
    spec = importlib.util.spec_from_file_location("test_build_variant", source)
    variant = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(variant)
    monkeypatch.setattr(members, "build_variant", variant)


def test_the_self_registration_flag_lets_anyone_join_without_an_invite_only_in_test_mode(test_build):
    world.build()
    Realm["1"].open_registration = False
    flag = {"test_mode_user_self_registration": True}
    Realm["1"].test_mode, Realm["1"].test_flags = False, flag
    assert "invite code" in call("realm_join", "zoe")["error"]  # the flag is read only in test mode
    Realm["1"].test_mode = True
    assert ok("realm_join", "zoe")["status"] == "active"
    Realm["1"].test_flags = {"test_mode_user_self_registration": False}
    assert "invite code" in call("realm_join", "yan")["error"]


def test_a_production_build_ignores_the_self_registration_flag_whatever_the_row_says():
    world.build()
    Realm["1"].open_registration = False
    Realm["1"].test_mode, Realm["1"].test_flags = True, {"test_mode_user_self_registration": True}
    assert "invite code" in call("realm_join", "zoe")["error"]



# ---- a seat is filled by its department's decision (GGG: each department decides by its own voting policy)

SEAT_CODE = "SEAT-2027-Q9XT-04HB-WZ5R"


def test_an_invite_to_a_seat_takes_what_appointing_to_it_takes():
    depts = world.build()
    assert "org.appoint" in denied("invite_create", "bob", position="civil-registry.head")
    world.grant(depts["Civil Registry"], "org.appoint")
    ok("invite_create", "bob", profile="member", code="PLAIN-JOIN")  # an invite with no seat needs no more than before
    world.grant(depts["Finance"], "transfer.create")  # Finance's own permission, which its seats give
    Position(id="finance.treasurer", department=depts["Finance"], headcount=1)
    # dana holds org.appoint through a seat of Civil Registry, which does not decide for Finance
    assert "Finance's decision: file a proposal in Finance" in denied("invite_create", "dana",
                                                                      position="finance.treasurer", department="Finance")
    # mallory holds it through a profile, which counts in this release, but not what the seat gives
    UserProfile(id="appointer", allowed_to=["org.appoint", "invite.manage"])
    User["mallory"].profiles = [UserProfile["member"], UserProfile["appointer"]]
    assert "you do not hold transfer.create" in denied("invite_create", "mallory", position="finance.treasurer",
                                                       department="Finance")


def voting_civil_registry():
    """Civil Registry deciding 2 of 3, with dana, bob and alice in its seats, each holding org.appoint through it."""
    depts = world.build()
    world.grant(depts["Civil Registry"], "org.appoint")
    world.seat("civil-registry.registrar", "alice", depts["Civil Registry"])
    world.policy(depts["Civil Registry"], 2, 3)
    Position["civil-registry.clerk"].headcount = 2
    return depts


def test_an_invite_to_a_seat_of_a_voting_department_is_refused_as_a_call_and_made_by_its_proposal():
    voting_civil_registry()
    refused = call("invite_create", "bob", position="civil-registry.clerk", code=SEAT_CODE)
    assert refused["kind"] == "forbidden" and "Civil Registry's decision: file a proposal in Civil Registry" in \
        refused["error"]
    assert (Proposal.count(), Invite[members.digest(SEAT_CODE)]) == (0, None)
    p = ok("proposal_create", "bob", title="A clerk", department="Civil Registry",
           action={"op": "invite_create", "args": {"position": "civil-registry.clerk", "code": SEAT_CODE}})["proposal"]
    assert Invite[members.digest(SEAT_CODE)] is None  # nothing until the department decides
    for voter in ("bob", "dana"):
        ok("proposal_vote", voter, proposal=p, choice="yes")
    assert Proposal[p].status == "executed", Proposal[p].result
    ok("realm_join", "newbie", code=SEAT_CODE)
    assert any(a.user == "newbie" and a.status == "active" for a in Position["civil-registry.clerk"].appointments)


def test_no_other_department_decides_an_invite_to_a_seat():
    voting_civil_registry()
    world.seat("finance.clerk", "carla", Department["Finance"])
    refused = call("proposal_create", "carla", title="A clerk", department="Finance",
                   action={"op": "invite_create", "args": {"position": "civil-registry.clerk", "code": SEAT_CODE}})
    assert refused["kind"] == "forbidden" and "not governed by Finance" in refused["error"] and Proposal.count() == 0


def test_a_delegates_invite_to_a_seat_of_a_voting_department_is_refused_when_the_member_approves():
    from test_delegation_keys_people import approved, lend

    voting_civil_registry()
    lend("dana", "office:Civil Registry")
    a = ok("invite_create", "claude-conn", on_behalf_of="dana", position="civil-registry.clerk", code=SEAT_CODE)
    done = approved(a["pending"], "dana")
    assert done["status"] == "failed" and "Civil Registry's decision" in done["result"]["error"]
    assert (Proposal.count(), Invite[members.digest(SEAT_CODE)]) == (0, None)


def test_a_department_with_too_few_seat_holders_has_the_one_above_decide_as_for_an_appointment():
    """As in setup, where a codex seeds departments with policies and nobody in them: the root decides, directly."""
    depts = world.build()
    world.grant(depts["Civil Registry"], "org.appoint")
    world.policy(depts["Infrastructure"], 2, 3)  # carla alone holds a seat there
    Position(id="infrastructure.engineer", department=depts["Infrastructure"], headcount=1)
    made = ok("invite_create", "dana", position="infrastructure.engineer", department="Infrastructure")
    assert made["invite"]["code"] and Proposal.count() == 0


def test_an_invite_to_a_seat_handed_out_before_still_fills_it():
    world.build()
    Position["civil-registry.clerk"].headcount = 2
    Invite(id=members.digest("OLD-SEAT"), profile="member", department="Civil Registry",
           position="civil-registry.clerk", max_uses=1, created_by="bob")  # as an earlier release made it
    ok("realm_join", "newbie", code="OLD-SEAT")
    assert any(a.user == "newbie" for a in Position["civil-registry.clerk"].appointments)


# ---- a suspended member keeps what concerns only themselves (GGG, Permissioning)


def suspended_admin():
    """Mallory administers the realm, holds a direct grant and a Civil Registry seat, then is suspended."""
    depts = world.build()
    world.person("mallory", "admin")
    Permission(id="treasury.view").users = [User["mallory"]]  # a direct grant
    world.seat("civil-registry.archivist", "mallory", depts["Civil Registry"], "user.view")
    ok("user_set_status", "ctl", user="mallory", status="suspended")
    return depts


def test_a_suspended_member_keeps_their_own_affairs_and_none_of_the_powers_of_their_profiles_and_seats():
    suspended_admin()
    assert auth.permissions("mallory") <= auth.SUSPENDED_KEEP
    for name, args in (("governance_update", {"voting_threshold": 1}),
                       ("user_edit", {"user": "alice", "nickname": "x"}),
                       ("proposal_create", {"title": "Parks"}), ("user_get", {"user": "alice"})):
        assert not call(name, "mallory", **args)["ok"], name
    ok("profile_update", "mallory", nickname="Mal")  # what concerns only herself
    ok("private_data_update", "mallory", private_data="vetkeys:mine")
    assert ok("me", "mallory")["private_data"] == "vetkeys:mine"
    moved = call("self_change_quarter", "mallory", quarter="q")
    assert "only an active member of this quarter can move" in moved["error"]


def test_a_member_profile_that_holds_more_gives_a_suspended_member_no_more():
    world.build()
    UserProfile["member"].allowed_to = [*UserProfile["member"].allowed_to, "user.view"]
    ok("user_set_status", "ctl", user="mallory", status="suspended")
    assert "user.view" not in auth.permissions("mallory") and "self.data_view" in auth.permissions("mallory")


def test_a_reinstated_member_has_everything_back_without_a_new_grant():
    suspended_admin()
    ok("delegation_grant", "alice", delegate="claude-conn", groups=["profile"], expires_in=DAY)
    ok("user_set_status", "ctl", user="mallory", status="active")
    assert {"all", "treasury.view", "user.view"} <= auth.permissions("mallory")
    ok("governance_update", "mallory", voting_threshold=60_000_000)


def test_a_suspended_seat_holder_neither_votes_nor_counts_in_a_vote_that_opens_and_keeps_the_seat():
    depts = world.build()
    world.seat("civil-registry.registrar", "alice", depts["Civil Registry"])
    world.policy(depts["Civil Registry"], 2, 3, veto=["dana"])
    before = ok("proposal_create", "bob", title="Hours", department="Civil Registry")["proposal"]
    ok("proposal_vote", "dana", proposal=before, choice="yes")
    opened = ok("proposal_create", "bob", title="Rooms", department="Civil Registry")["proposal"]
    ok("user_set_status", "ctl", user="dana", status="suspended")
    assert "needs proposal.vote" in denied("proposal_vote", "dana", proposal=before, choice="no")
    assert ok("proposal_get", "bob", proposal=before)["tally"]["yes"] == 1  # a vote cast before stays
    assert not proposals.eligible(Proposal[opened], "dana")  # a vote open when she was suspended: she does not vote
    assert ok("proposal_get", "bob", proposal=opened)["eligible"] == 3  # and its electorate stays as it opened
    after = ok("proposal_create", "bob", title="Fees", department="Civil Registry")["proposal"]
    assert ok("proposal_get", "bob", proposal=after)["eligible"] == 2  # bob and alice
    ok("proposal_vote", "bob", proposal=after, choice="yes")
    ok("proposal_vote", "alice", proposal=after, choice="yes")
    assert Proposal[after].status == "accepted"  # dana's veto rests
    # She still occupies her seat: it is not free for another, and a policy naming her as veto holder can be set.
    with pytest.raises(Conflict, match="no free seat"):
        orgs.fill(Position["civil-registry.head"], "carla")
    ok("department_set_policy", "ctl", department="Civil Registry", m=2, n=3, veto=["dana"])


def test_a_department_short_of_seat_holders_who_act_has_the_one_above_appoint():
    depts = world.build()
    world.policy(depts["Civil Registry"], 2, 3)
    ok("user_set_status", "ctl", user="bob", status="suspended")  # dana alone acts there now
    Position["civil-registry.clerk"].headcount = 2
    made = ok("appoint", "ctl", position="civil-registry.clerk", user="carla")
    assert "appointment" in made  # the root decides it, directly, as for a department with too few seats filled


def test_a_suspended_head_manages_no_key_of_the_department():
    world.build()
    ok("user_set_status", "ctl", user="dana", status="suspended")
    refused = call("crypto_grant", "dana", scope="dept:Civil Registry:records", keys={"dana": "env"})
    assert not refused["ok"] and "do not manage keys" in refused["error"]


def test_a_suspended_delegate_acts_for_nobody_and_their_own_delegates_do_only_what_they_still_can():
    world.build()
    grant = ok("delegation_grant", "alice", delegate="bob", groups=["profile", "vote", "see"], expires_in=DAY)
    ok("delegation_accept", "bob", delegation=grant["delegation"])
    ok("delegation_grant", "carla", delegate="claude-conn", groups=["profile", "vote"], expires_in=DAY)
    ok("user_set_status", "ctl", user="bob", status="suspended")
    assert "bob is suspended, and acts for nobody" in denied("profile_update", "bob", on_behalf_of="alice",
                                                             nickname="x")
    assert ok("me", "bob", on_behalf_of="alice")  # reads under the grant stay, as for a ban
    ok("user_set_status", "ctl", user="carla", status="suspended")
    ok("profile_update", "claude-conn", on_behalf_of="carla", nickname="Carla")  # her own affairs
    p = ok("proposal_create", "alice", title="Parks")["proposal"]
    assert not call("proposal_vote", "claude-conn", on_behalf_of="carla", proposal=p, choice="yes")["ok"]


def test_a_task_a_suspended_member_made_runs_with_no_more_than_they_still_hold():
    from ggg import Task

    world.build()
    world.profile("task-runner", "task.create", "task.run", "task.view", "task.schedule", "user.edit")
    world.person("carla", "task-runner")
    ok("task_create", "carla", name="rename", steps=[{"op": "user_edit", "args": {"user": "alice", "nickname": "A"}}])
    ok("task_add_schedule", "carla", task="rename", run_at=fake_chain.now() + 3600)
    ok("user_set_status", "ctl", user="carla", status="suspended")
    later(3600)
    fire_timers()
    assert Task["rename"].status == "failed" and User["alice"].nickname != "A"


def civil_registry_of_three(veto=()):
    """Civil Registry deciding 2 of 3, its seats held by dana, bob and alice."""
    depts = world.build()
    world.seat("civil-registry.registrar", "alice", depts["Civil Registry"])
    world.policy(depts["Civil Registry"], 2, 3, veto=list(veto))
    return depts


def test_a_holder_reinstated_while_a_vote_is_open_waits_for_the_next_one_and_the_others_all_vote():
    civil_registry_of_three()
    ok("user_set_status", "ctl", user="dana", status="suspended")
    p = ok("proposal_create", "bob", title="Hours", department="Civil Registry")["proposal"]
    later(60)
    ok("user_set_status", "ctl", user="dana", status="active")
    assert not proposals.eligible(Proposal[p], "dana") and ok("proposal_get", "bob", proposal=p)["eligible"] == 2
    assert not call("proposal_vote", "dana", proposal=p, choice="no")["ok"]
    ok("proposal_vote", "bob", proposal=p, choice="yes")
    assert Proposal[p].status == "voting"  # alice still votes
    ok("proposal_vote", "alice", proposal=p, choice="yes")
    assert Proposal[p].status == "accepted"
    later(1)
    assert proposals.eligible(Proposal[ok("proposal_create", "bob", title="Fees", department="Civil Registry")
                                       ["proposal"]], "dana")  # a vote opened after she was reinstated counts her


def test_a_holder_suspended_and_reinstated_before_a_vote_opens_votes_in_it():
    civil_registry_of_three()
    ok("user_set_status", "ctl", user="dana", status="suspended")
    ok("user_set_status", "ctl", user="dana", status="active")
    later(60)
    p = ok("proposal_create", "bob", title="Hours", department="Civil Registry")["proposal"]
    ok("proposal_vote", "dana", proposal=p, choice="yes")
    assert ok("proposal_get", "bob", proposal=p)["eligible"] == 3


def test_a_veto_holder_reinstated_while_a_vote_is_open_does_not_hold_it_open():
    civil_registry_of_three(veto=["dana"])
    ok("user_set_status", "ctl", user="dana", status="suspended")
    p = ok("proposal_create", "bob", title="Hours", department="Civil Registry")["proposal"]
    later(60)
    ok("user_set_status", "ctl", user="dana", status="active")
    ok("proposal_vote", "bob", proposal=p, choice="yes")
    ok("proposal_vote", "alice", proposal=p, choice="yes")
    assert Proposal[p].status == "accepted"


def test_a_suspended_admin_acts_for_no_organization_and_its_other_admins_still_do():
    world.build()
    Organization["buildco"].admins = ["bob", "carla"]
    ok("user_set_status", "ctl", user="bob", status="suspended")
    account = dict(organization="buildco", network="ICP", address="buildco-wallet", symbol="REALM")
    assert "act for it again once reinstated" in denied("payment_account_add", "bob", **account)
    assert not call("request_file", "bob", kind="petition", body={}, organization="buildco")["ok"]
    with pytest.raises(Forbidden, match="not while suspended"):
        orgs.administered("bob", {"organization": "buildco"})
    ok("payment_account_add", "carla", **account)
    from api.entitlements import principals

    assert "bob" in principals("Organization:buildco")  # still a party to what concerns it


def test_a_suspended_guardian_still_acts_for_the_person_in_their_care():
    from api.entitlements import acts_for
    from test_ggg_031 import reviewer

    reviewer()
    a = ok("dependant_register", "alice", date_of_birth="2018-03-02", ref="file:birth-certificate")["attribute"]
    ok("attribute_review", "hector", attribute=a, status="verified")
    ok("user_set_status", "ctl", user="alice", status="suspended")
    assert acts_for("alice", f"Human:{Attribute[a].value}")


def test_I_ALL_5_and_I_PRV_1_the_reason_of_a_status_is_kept_from_the_audit_log_and_from_who_does_not_read_it():
    world.build()
    world.seat("civil-registry.exporter", "carla", Department["Civil Registry"], "db.export")
    ok("user_set_status", "ctl", user="alice", status="suspended", reason="unpaid tax of 2026")
    logged = [e for e in ok("realm_export", "ctl", entity="Event", count=100)["rows"] if e.get("op") == "user_set_status"]
    assert logged and "unpaid tax" not in json.dumps(logged)
    alice = lambda who: next(r for r in ok("realm_export", who, entity="Member", count=100)["rows"]  # noqa: E731
                             if r["id"] == "alice")
    assert alice("ctl")["status_reason"] == "unpaid tax of 2026"
    assert alice("carla")["status"] == "suspended" and alice("carla")["status_reason"] == ""


# ---- The realm's terms a person accepted on joining, by the SHA-256 of the text; stating none is allowed


FIRST, SECOND = "Be kind.\n\nRespecta els veïns.", "Be kind, and quiet at night."


def hash_of(text):
    return hashlib.sha256(text.encode()).hexdigest()


def realm_with_terms():
    world.build()
    put_terms(FIRST)
    Realm["1"].open_registration = True


def put_terms(terms):
    Realm["1"].terms = terms


def test_the_terms_a_member_accepted_stay_readable_after_the_realm_changes_them():
    realm_with_terms()
    ok("realm_join", "ana", terms_sha256=hash_of(FIRST))
    joined_at = Member["ana"].joined_at
    later(86400)
    put_terms(SECOND)
    ok("realm_join", "ben", terms_sha256=hash_of(SECOND))

    first = {"ok": True, "user": "ana", "sha256": hash_of(FIRST), "accepted_at": joined_at, "text": FIRST}
    assert ok("terms_accepted", "ana", user="ana") == ok("terms_accepted", "dana", user="ana") == first
    assert ok("terms_accepted", "ben", user="ben")["text"] == SECOND
    ok("realm_join", "cid", terms_sha256=hash_of(SECOND))
    assert AcceptedTerms.count() == 2  # each text once
    denied("terms_accepted", "ben", user="ana")


def test_a_join_is_refused_when_the_terms_changed_and_leaves_nothing():
    realm_with_terms()
    put_terms(SECOND)
    out = call("realm_join", "ana", terms_sha256=hash_of(FIRST))
    assert out["error"].startswith("[terms_changed]") and out["kind"] == "conflict"
    assert Member["ana"] is None and AcceptedTerms.count() == 0
    put_terms("")
    assert "[terms_changed]" in call("realm_join", "ana", terms_sha256=hash_of(""))["error"]
    ok("realm_join", "ana", terms_sha256="")  # was shown that there are none
    assert ok("terms_accepted", "ana", user="ana")["accepted_at"] == 0
    put_terms(FIRST)
    assert "[terms_changed]" in call("realm_join", "ben", terms_sha256="")["error"]


def test_a_join_that_states_no_terms_is_as_before():
    realm_with_terms()
    ok("realm_join", "ana")
    none = {"ok": True, "user": "ana", "sha256": "", "accepted_at": 0, "text": ""}
    assert ok("terms_accepted", "ana", user="ana") == none
    assert ok("terms_accepted", "dana", user="nobody") == {**none, "user": "nobody"}


def test_joining_again_with_a_code_records_the_terms_accepted_then():
    realm_with_terms()
    ok("realm_join", "ana", terms_sha256=hash_of(FIRST))
    put_terms(SECOND)
    code = ok("invite_create", "dana", profile="member", department="Civil Registry")["invite"]["code"]
    ok("realm_join", "ana", code=code)
    assert Member["ana"].terms_sha256 == hash_of(FIRST)  # stated none this time
    code = ok("invite_create", "dana", profile="member", department="Civil Registry")["invite"]["code"]
    ok("realm_join", "ana", code=code, terms_sha256=hash_of(SECOND))
    assert Member["ana"].terms_sha256 == hash_of(SECOND)
