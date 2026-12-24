"""A banned member reads only what the realm publishes and their own records (GGG).

access_table.md makes one call per operation for each caller, all in one scene. These cases need a scene of their own,
made before the ban: a grant the member holds as a delegate, an organization they administer, a key a department gave
them while they sat in it, and a public reply whose members' part has something in it. Each case makes it, bans the
member, and reads as them. (A read for a member who gave them a grant, ``read_for``, is the table's own row.)

The rule's answer is a refusal, or for a public reply its public part only. The realm still gives these reads in this
release. Like the table's "(not yet)" cells, each case asserts what the realm gives today and ends as an expected
failure (``still_given``); any other answer fails the case, so that its mark goes once the change lands.
"""

import pytest

import fake_chain
import world
from ggg import Member, Organization
from kit import ok

DAY = 86400
BANNED = "banned"
REPORT = {"title": "Inspection report, Clinic B", "ref": "files/health/DOC-1.enc", "hash": "sha256:ab12",
          "languages": ["en"]}


def scene():
    """Agora, with the member to be banned."""
    depts = world.build()
    world.person(BANNED)
    return depts


def ban():
    """Ban the member, after the case has made what they held before."""
    Member[BANNED].status = "banned"


def still_given(what):
    """End a case whose read the realm still gives a banned member: an expected failure until the rule lands."""
    pytest.xfail(f"the realm still gives a banned member {what}")


def greenco():
    """GreenCo, which mallory and the member administer. mallory files a petition for it with Civil Registry, whose
    clerk bob answers on it, and alice files a dispute against it. Returns the petition and the dispute."""
    Organization(id="greenco", description="GreenCo, gardeners", admins=["mallory", BANNED], kind="company")
    petition = ok("request_file", "mallory", organization="greenco", kind="petition",
                  subject="Water for the allotments", body="DOC-allotments", department="Civil Registry")["request"]
    ok("filing_message", "bob", filing=f"Request:{petition}", body="Received; we will look into it")
    dispute = ok("dispute_file", "alice", respondent="Organization:greenco", title="Hedge cut on the wrong side")
    return petition, dispute["dispute"]


def health_staff(depts):
    """carla manages Health's documents; the member holds a seat in Health."""
    world.seat("health.inspector", "carla", depts["Health"], "document.manage")
    world.seat("health.nurse", BANNED, depts["Health"])


def test_a_banned_member_reads_no_activity_of_a_grant_they_hold_as_delegate():
    """What a delegate does under a grant is recorded as the grantor's act, so the grant's activity is the grantor's
    record. A banned member reads none of it, though the ban leaves the grant in force. The rule: refused."""
    scene()
    grant = ok("delegation_grant", "bob", delegate=BANNED, groups=["profile"], expires_in=30 * DAY)["delegation"]
    ok("delegation_accept", BANNED, delegation=grant)
    ok("profile_update", BANNED, nickname="Bobby", on_behalf_of="bob")
    ban()
    reply = ok("delegation_activity", BANNED, delegation=grant)
    assert [(e["op"], e["user"], e["by"]) for e in reply["events"]] == [("profile_update", "bob", BANNED)]
    still_given("the activity of bob's grant to them")


def test_a_banned_member_reads_no_request_of_an_organization_they_administer():
    """A request an organization filed is the organization's record. A banned member, though one of its admins, reads
    none. The rule: refused."""
    scene()
    petition, _ = greenco()
    ban()
    reply = ok("request_get", BANNED, request=petition)
    assert (reply["request"]["by"], reply["request"]["subject"]) == ("Organization:greenco", "Water for the allotments")
    still_given("a request of the organization they administer")


def test_a_banned_member_reads_no_messages_on_an_organizations_filing():
    """The messages on an organization's filing are between it and the department. A banned member, though one of its
    admins, reads none. The rule: refused."""
    scene()
    petition, _ = greenco()
    ban()
    reply = ok("filing_messages", BANNED, filing=f"Request:{petition}")
    assert [(m["sender"], m["body"]) for m in reply["messages"]] == [
        ("Department:Civil Registry", "Received; we will look into it")]
    still_given("the messages on a filing of the organization they administer")


def test_a_banned_member_reads_no_dispute_of_an_organization_they_administer():
    """A dispute against an organization is the organization's. A banned member, though one of its admins, reads none.
    The rule: refused."""
    scene()
    _, dispute = greenco()
    ban()
    reply = ok("dispute_get", BANNED, dispute=dispute)
    assert (reply["dispute"]["claimant"], reply["dispute"]["respondent"]) == ("alice", "Organization:greenco")
    still_given("a dispute against the organization they administer")


def test_a_banned_member_reads_no_key_to_a_department_scope():
    """A key to a department's scope is the department's. A banned member reads none, not even the one they were given
    while they sat in it, which the ban leaves in place. The rule: refused."""
    depts = scene()
    health_staff(depts)
    ok("crypto_grant", "carla", scope="dept:Health:roster", keys={"carla": "env:carla", BANNED: "env:banned"})
    ban()
    reply = ok("crypto_envelope", BANNED, scope="dept:Health:roster")
    assert (reply["wrapped_dek"], reply["granted_by"]) == ("env:banned", "carla")
    still_given("their key to a scope of Health")


def test_a_banned_member_reads_no_department_document_they_hold_a_key_to():
    """A department's document, unpublished, is the department's. A banned member reads none, one whose key they were
    given while they sat in it included. The rule: refused."""
    depts = scene()
    health_staff(depts)
    doc = ok("document_store", "carla", department="Health", keys={"carla": "env:carla", BANNED: "env:banned"},
             **REPORT)["document"]
    ban()
    reply = ok("document_get", BANNED, document=doc)
    assert (reply["document"]["ref"], reply["document"]["hash"], reply["wrapped_dek"]) == (
        REPORT["ref"], REPORT["hash"], "env:banned")
    still_given("a document of Health they hold a key to")


def test_a_banned_member_reads_a_proposal_without_who_voted_how():
    """A proposal and its tally are public; who voted how is the members'. A banned member reads the public view only,
    as anyone does: no votes."""
    scene()
    proposal = ok("proposal_create", "alice", title="Bike lane on Main St")["proposal"]
    for voter in ("alice", "bob"):
        ok("proposal_vote", voter, proposal=proposal, choice="yes")
    ban()
    assert ok("proposal_get", fake_chain.ANONYMOUS, proposal=proposal)["votes"] == []
    reply = ok("proposal_get", BANNED, proposal=proposal)
    assert {(v["voter"], v["choice"]) for v in reply["votes"]} == {("alice", "yes"), ("bob", "yes")}
    still_given("who voted how on a proposal")


def test_a_banned_member_reads_the_codex_status_without_the_members_part():
    """The codex is public; what the IT admin team reads about it is the members'. A banned member reads the public
    part only, as anyone does, without the IT admin team the realm designated."""
    scene()
    ok("it_team_set", "ctl", department="Health")
    ban()
    assert ok("codex_status", fake_chain.ANONYMOUS)["it_team"] == ""
    assert ok("codex_status", BANNED)["it_team"] == "Health"
    still_given("the members' part of the codex status")
