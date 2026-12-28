"""A banned member reads only what is public and their own records (GGG, Permissioning).

What they keep is a set of permissions, core.auth.BANNED_KEEP, of their member profile alone: nothing of their other
profiles, their direct grants or their seats, and not realm.data_view. They read for nobody: not under a grant another
member gave them, not for an organization they run, not with a key given to them in an office.
"""
import pytest

import fake_chain
import world
from api.codex import OPERATIONS
from core import auth, op
from ggg import Delegation, Dispute, KeyEnvelope, Member, Organization
from kit import call, ok

DAY = 86400
# The reads of one's own records that need a permission: everything else a banned member reads is public.
OWN = {"action_get", "action_list", "attribute_list", "crypto_access", "crypto_envelope", "crypto_scopes",
       "delegable_operations", "delegation_activity", "delegation_groups", "delegation_list", "dispute_get",
       "dispute_list_mine", "email_status", "me", "my_invoices", "notification_list", "read_for", "request_get",
       "terms_accepted", "user_picture"}
READS = sorted(name for name, spec in op.ops().items() if spec["read"])


def banned(who="bob"):
    """Agora, with ``who`` (BuildCo's admin, Finance's treasurer here) banned. Grants and seats stay as they were: a ban
    takes the reading of them away, not the rows."""
    depts = world.build()
    world.seat("finance.treasurer", who, depts["Finance"], "treasury.view", "user.view", "realm.data_view")
    ok("user_set_status", "ctl", user=who, status="banned")
    return depts


def test_a_banned_member_holds_only_the_reads_of_their_own_records():
    banned()
    assert auth.permissions("bob") <= auth.BANNED_KEEP and "realm.data_view" not in auth.permissions("bob")
    assert not auth.seats("bob")
    me = ok("me", "bob")
    assert me["user"]["status"] == "banned"  # their own ban
    ok("my_invoices", "bob")
    ok("notification_list", "bob")


@pytest.mark.parametrize("name", READS)
def test_every_read_is_public_or_of_ones_own_records_or_refused(name):
    banned()
    spec = op.ops()[name]
    args = {"user": "bob"} if name in ("terms_accepted", "user_picture") else {}
    out = call(name, "bob", **args)
    if spec["public"] or name in OWN:
        assert not out.get("denied"), out
    else:
        assert out.get("denied") and out["kind"] == "forbidden", out


def test_who_voted_how_and_the_codex_s_members_view_are_not_shown():
    world.build()
    p = ok("proposal_create", "alice", title="Plant trees")["proposal"]
    ok("proposal_vote", "bob", proposal=p, choice="yes")
    assert ok("proposal_get", "alice", proposal=p)["votes"]
    ok("it_team_set", "ctl", department="Finance")
    assert ok("codex_status", "alice")["it_team"] == "Finance"  # what a member reads
    ok("user_set_status", "ctl", user="bob", status="banned")
    assert ok("proposal_get", "bob", proposal=p)["votes"] == []
    assert {k: ok("codex_status", "bob")[k] for k in OPERATIONS} == OPERATIONS


def test_a_banned_member_reads_for_nobody_under_a_grant_given_to_them():
    banned()
    Delegation(id="D-1", grantor="alice", delegate="bob", link="alice|bob", status="active", scope={"operations": ["self.data_view"]},
               expires_at=fake_chain.now() + DAY)  # a ban revokes no grant
    out = call("read_for", "bob", grantor="alice", method="me", args={})
    assert not out["ok"] and "reads for nobody" in out["error"], out
    assert "reads for nobody" in call("delegation_activity", "bob", delegation="D-1")["error"]
    ok("delegation_activity", "alice", delegation="D-1")  # the grantor reads what was done in their name


def test_a_banned_member_reads_their_own_dispute_and_not_their_organization_s():
    world.build()
    own = ok("dispute_file", "bob", respondent="mallory", title="Spam")["dispute"]
    against = ok("dispute_file", "alice", respondent="Organization:buildco", title="Late works")["dispute"]
    ok("dispute_get", "bob", dispute=against)  # BuildCo's admin, before the ban
    ok("user_set_status", "ctl", user="bob", status="banned")
    ok("dispute_get", "bob", dispute=own)
    assert "not your dispute" in call("dispute_get", "bob", dispute=against)["error"]
    ok("dispute_get", "alice", dispute=against)
    assert Dispute["id", against].respondent == "Organization:buildco"


def test_a_banned_member_reads_their_own_request_and_not_their_organization_s():
    world.build()
    body = {"text": "a question"}
    own = ok("request_file", "bob", kind="access_to_information", body=body)["request"]
    firm = ok("request_file", "bob", kind="access_to_information", body=body, organization="buildco")["request"]
    ok("request_get", "bob", request=firm)
    ok("user_set_status", "ctl", user="bob", status="banned")
    ok("request_get", "bob", request=own)
    assert call("request_get", "bob", request=firm)["kind"] == "not_found"
    assert "only the filer" in call("filing_messages", "bob", filing=f"Request:{firm}")["error"]
    ok("filing_messages", "bob", filing=f"Request:{own}")
    assert "bob" in Organization["id", "buildco"].admins  # a ban changes what they read, not who runs it


def test_a_banned_member_keeps_only_the_keys_of_their_own_records():
    depts = world.build()
    world.seat("health.inspector", "carla", depts["Health"], "document.manage")
    report = {"title": "Inspection report", "ref": "files/health/DOC-1.enc", "hash": "sha256:ab12", "languages": ["en"]}
    stored = ok("document_store", "carla", department="Health", keys={"carla": "env:carla", "bob": "env:bob"}, **report)
    office, mine = stored["scope"], "user:bob:notes"
    KeyEnvelope(id=f"{mine}|bob", scope=mine, principal="bob", wrapped_dek=f"env:{mine}", granted_by="bob")
    assert ok("crypto_envelope", "bob", scope=office)["wrapped_dek"] == "env:bob"
    assert ok("document_get", "bob", document=stored["document"])["document"]["ref"] == report["ref"]
    ok("user_set_status", "ctl", user="bob", status="banned")
    assert "not shared with you" in call("document_get", "bob", document=stored["document"])["error"]
    assert "own records" in call("crypto_envelope", "bob", scope=office)["error"]
    assert ok("crypto_envelope", "bob", scope=mine)["wrapped_dek"] == f"env:{mine}"
    assert ok("crypto_scopes", "bob")["scopes"] == [mine]
    assert Member["id", "bob"].status == "banned"
