from datetime import datetime, timezone

import pytest

import fake_chain
import world
from core import localtime
from ggg import Delegation, License, Organization, Procedure, Proposal, Realm
from kit import call, denied, direct, later, ok
from api.entitlements import active

YEAR = 365 * 86400


def agora():
    depts = world.build()
    world.person("hector")
    world.seat("health.officer", "hector", depts["Health"], "license.issue", "license.revoke")
    return depts


def apply_clinic(**extra):
    return ok("entitlement_apply", "dr-ana", kind="health", holder="Organization:clinic-b", department="Health",
              evidence_ref="file:clinic-b-dossier", **extra)["entitlement"]


def test_story_clinic_b_is_licensed_suspended_and_revoked():
    agora()
    lic = apply_clinic()
    assert License[lic].status == "applied"
    out = ok("entitlement_decide", "hector", entitlement=lic, approve=True)
    assert out["status"] == "active" and License[lic].expires_at == fake_chain.now() + 2 * YEAR
    assert out["expires_at"] == "2028-09-20"  # the day two years on, as GGG writes a Date
    assert License[lic].issued_by.id == "Health"
    patient = fake_chain.ANONYMOUS
    assert ok("entitlement_verify", patient, holder="Organization:clinic-b", kind="health")["valid"]
    assert [x["id"] for x in ok("entitlement_list", patient, holder="Organization:clinic-b")["entitlements"]] == [lic]
    ok("entitlement_suspend", "hector", entitlement=lic)
    assert not ok("entitlement_verify", patient, entitlement=lic)["valid"]
    ok("entitlement_suspend", "hector", entitlement=lic, resume=True)
    assert ok("entitlement_verify", patient, entitlement=lic)["valid"]
    ok("entitlement_revoke", "hector", entitlement=lic)
    assert not ok("entitlement_verify", patient, entitlement=lic)["valid"]
    assert "revoked" in call("entitlement_suspend", "hector", entitlement=lic)["error"]


def test_license_list_pages():
    agora()
    mine = [ok("entitlement_apply", "alice", kind=kind)["entitlement"] for kind in ("professional", "education", "business")]
    apply_clinic()
    pages, cursor = [], 1
    while cursor:
        out = ok("entitlement_list", fake_chain.ANONYMOUS, holder="User:alice", count=2, **{"from": cursor})
        pages.append([x["id"] for x in out["entitlements"]])
        cursor = out["next"]
    assert pages == [mine[:2], mine[2:]]
    out = ok("entitlement_list", fake_chain.ANONYMOUS, count=3, kind="health")
    assert out["entitlements"] == [] and out["next"] == 4
    assert [x["id"] for x in ok("entitlement_list", fake_chain.ANONYMOUS, kind="health", **{"from": 4})["entitlements"]] == [
        "LIC-4"]


def test_apply_and_renew_authorization():
    agora()
    assert "sign in" in denied("entitlement_apply", fake_chain.ANONYMOUS, kind="business")
    assert "cannot apply" in call("entitlement_apply", "alice", kind="health", holder="Organization:clinic-b")["error"]
    mine = ok("entitlement_apply", "alice", kind="professional")["entitlement"]
    assert License[mine].holder == "User:alice"
    Delegation(id="d1", grantor="alice", delegate="claude-conn", link="alice|claude-conn", status="active",
               scope={"operations": ["license.apply"]}, expires_at=fake_chain.now() + 3600)
    ok("entitlement_apply", "claude-conn", kind="education", on_behalf_of="alice")
    assert "is applied" in call("entitlement_renew", "alice", entitlement=mine)["error"]
    ok("entitlement_decide", "hector", entitlement=mine, approve=True, department="Health")
    assert "sign in" in denied("entitlement_renew", fake_chain.ANONYMOUS, entitlement=mine)
    ok("entitlement_renew", "alice", entitlement=mine)


def test_decide_suspend_revoke_need_their_permissions():
    agora()
    lic = apply_clinic()
    assert "license.issue" in denied("entitlement_decide", "alice", entitlement=lic, approve=True)
    Delegation(id="d1", grantor="hector", delegate="claude-conn", link="hector|claude-conn", status="active",
               scope={"operations": ["license.issue"]}, expires_at=fake_chain.now() + 3600)
    denied("entitlement_decide", "claude-conn", entitlement=lic, approve=True, on_behalf_of="hector")
    ok("entitlement_decide", "hector", entitlement=lic, approve=True)
    assert "license.revoke" in denied("entitlement_suspend", "alice", entitlement=lic)
    assert "license.revoke" in denied("entitlement_revoke", "alice", entitlement=lic)
    rejected = apply_clinic()
    assert ok("entitlement_decide", "hector", entitlement=rejected)["status"] == "rejected"
    assert "not an application" in call("entitlement_decide", "hector", entitlement=rejected, approve=True)["error"]


def test_I_LIC_1_nobody_decides_for_themselves_or_their_organization():
    depts = agora()
    world.seat("health.officer", "dr-ana", depts["Health"])
    world.seat("clinic-b.nurse", "carla", Organization["clinic-b"])
    world.seat("health.officer", "carla", depts["Health"])
    world.seat("health.officer", "alice", depts["Health"])
    lic = apply_clinic()
    assert "party" in denied("entitlement_decide", "dr-ana", entitlement=lic, approve=True)
    assert "party" in denied("entitlement_decide", "carla", entitlement=lic, approve=True)
    own = ok("entitlement_apply", "alice", kind="professional", department="Health")["entitlement"]
    assert "party" in denied("entitlement_decide", "alice", entitlement=own, approve=True)
    ok("entitlement_decide", "hector", entitlement=lic, approve=True)
    assert "party" in denied("entitlement_revoke", "dr-ana", entitlement=lic)


def test_I_LIC_2_only_active_unexpired_licences_count():
    agora()
    lic = apply_clinic()
    assert active("Organization:clinic-b", "health") is None
    ok("entitlement_decide", "hector", entitlement=lic, approve=True, expires_at=fake_chain.now() + 100)
    assert active("Organization:clinic-b", "health").id == lic
    later(2 * 86400)  # past the day it expires on: through GGG, a Date, valid until the end of that day
    assert active("Organization:clinic-b", "health") is None
    assert not ok("entitlement_verify", fake_chain.ANONYMOUS, entitlement=lic)["valid"]
    renewal = ok("entitlement_renew", "dr-ana", entitlement=lic)["entitlement"]
    ok("entitlement_decide", "hector", entitlement=renewal, approve=True)
    assert active("Organization:clinic-b", "health").id == renewal and License[lic].status == "expired"


HEALTH = {"kind": "health", "initiated_by": "the applicant", "matter": "licence",
          "decision_deadline": {"count": 3, "unit": "month"}, "silence": "positive", "legislation": "Licensing Act 12"}


def test_story_the_realm_defines_how_health_licences_are_decided():
    depts = agora()
    world.seat("health.drafter", "carla", depts["Infrastructure"], "procedure.define")
    assert "procedure.define" in denied("procedure_define", "alice", **HEALTH)
    assert ok("procedure_define", "carla", **HEALTH)["procedure"] == "health"
    p = Procedure["health"]
    assert (p.initiated_by, p.matter, p.decision_deadline, p.silence, p.legislation, p.facts) == (
        "the applicant", "licence", {"count": 3, "unit": "month"}, "positive", "Licensing Act 12", {})
    ok("procedure_define", "carla", kind="health", initiated_by="the department", facts={"fee": 0})
    p = Procedure["health"]
    assert (p.initiated_by, p.matter, p.decision_deadline, p.silence, p.facts) == ("the department", "", None, "", {"fee": 0})
    ok("procedure_define", "carla", kind="business", initiated_by="the applicant", silence="negative",
       decision_deadline={"count": 30, "unit": "working_day"})
    listed = ok("procedure_list", "alice")
    assert [x["id"] for x in listed["procedures"]] == ["health", "business"] and listed["next"] is None
    assert [x["id"] for x in ok("procedure_list", "alice", count=1)["procedures"]] == ["health"]
    assert "sign in" in denied("procedure_list", fake_chain.ANONYMOUS)


def test_a_procedure_with_no_period_or_a_bad_silence_is_refused_before_anything_is_written():
    """Candid cannot say most of these, so the arguments go to the operation as JSON."""
    agora()
    for bad in ({"decision_deadline": {"count": 3, "unit": "fortnight"}}, {"decision_deadline": {"count": -1, "unit": "day"}},
                {"decision_deadline": {"count": "3", "unit": "day"}}, {"decision_deadline": {"unit": "day"}},
                {"decision_deadline": "soon"}, {"decision_deadline": {"count": 3, "unit": ["day"]}},
                {"decision_deadline": {"count": True, "unit": "day"}}, {"silence": "tacit"}):
        out = direct("procedure_define", "ctl", **{**HEALTH, **bad})
        assert not out["ok"] and out["kind"] == "invalid_argument", bad
    assert Procedure["health"] is None


def test_defining_a_procedure_is_governed_by_the_root_department():
    depts = agora()
    world.policy(depts["Infrastructure"].parent, 2, 3)
    Realm["1"].status = "alpha"  # launched: the root decides by its policy, which in setup it does not
    out = ok("procedure_define", "ctl", **HEALTH)
    assert out["requires_vote"] and Procedure["health"] is None
    assert Proposal[out["proposal"]].action["op"] == "procedure_define"


@pytest.fixture
def utc():
    """The reader keeps its zone in the module, which outlives the test that set it: a canister starts in UTC."""
    localtime.use("UTC")
    yield
    localtime.use("UTC")


def at(*when):
    """The second of a UTC instant, from (year, month, day, hour, minute)."""
    return int(datetime(*when, tzinfo=timezone.utc).timestamp())


def define_deadline(count, unit):
    ok("procedure_define", "ctl", kind="health", initiated_by="the applicant", silence="positive",
       decision_deadline={"count": count, "unit": unit})


def applied_at(*when):
    fake_chain.state["now"] = at(*when)
    return apply_clinic()


def test_a_decision_is_due_at_the_end_of_the_last_day_of_the_deadline(utc):
    """One day from the 21st is the 22nd, and the 22nd counts in full: positive silence applies from the 23rd, never
    during the 22nd."""
    agora()
    define_deadline(1, "day")
    lic = applied_at(2026, 9, 21, 14, 13)
    assert License[lic].decision_due == at(2026, 9, 23)
    assert License[lic].decision_due > at(2026, 9, 22, 23, 59)
    assert ok("entitlement_list", fake_chain.ANONYMOUS, holder="Organization:clinic-b")["entitlements"][0]["decision_due"] \
        == "2026-09-22"  # the last day, as GGG's JSON writes a Date


def test_a_deadline_in_months_ends_with_the_last_day_of_the_month_it_reaches(utc):
    agora()
    define_deadline(3, "month")
    assert License[applied_at(2026, 9, 21, 14, 13)].decision_due == at(2026, 12, 22)
    assert License[applied_at(2026, 11, 30, 9, 0)].decision_due == at(2027, 3, 1)  # February has no 30th: its 28th
    define_deadline(1, "year")
    assert License[applied_at(2028, 2, 29, 9, 0)].decision_due == at(2029, 3, 1)


def test_the_day_is_the_realms_own_not_utc(utc):
    """22:30 UTC on 1 July is already the 2nd in Madrid, where a day is over at 22:00 UTC."""
    agora()
    ok("realm_configure", "ctl", timezone="Europe/Madrid")
    define_deadline(1, "day")
    assert License[applied_at(2026, 7, 1, 22, 30)].decision_due == at(2026, 7, 3, 22)


def test_working_days_fail_closed_while_the_realm_has_no_calendar(utc):
    agora()
    define_deadline(15, "working_day")
    out = call("entitlement_apply", "dr-ana", kind="health", holder="Organization:clinic-b", department="Health")
    assert not out["ok"] and out["kind"] == "unavailable" and "2026" in out["error"]
    assert License.max_id() == 0


def test_a_licence_without_a_procedure_or_a_deadline_has_no_due_date(utc):
    agora()
    assert License[apply_clinic()].decision_due == 0
    ok("procedure_define", "ctl", kind="health", initiated_by="the applicant")
    assert License[apply_clinic()].decision_due == 0
    assert ok("entitlement_list", fake_chain.ANONYMOUS, holder="Organization:clinic-b")["entitlements"][0]["decision_due"] is None


def test_a_renewal_is_dated_by_the_procedure_in_force_and_an_earlier_licence_keeps_its_date(utc):
    agora()
    define_deadline(10, "day")
    first = applied_at(2026, 9, 21, 14, 13)
    ok("entitlement_decide", "hector", entitlement=first, approve=True)
    define_deadline(20, "day")
    renewal = ok("entitlement_renew", "dr-ana", entitlement=first)["entitlement"]
    assert License[first].decision_due == at(2026, 10, 2)
    assert License[renewal].decision_due == at(2026, 10, 12)


def test_a_suspended_admin_who_filed_for_an_organization_writes_on_its_filing_no_more():
    agora()
    lic = apply_clinic()
    ok("filing_message", "dr-ana", filing=f"License:{lic}", body="DOC-1")
    ok("user_set_status", "ctl", user="dr-ana", status="suspended")
    assert "only the filer" in denied("filing_message", "dr-ana", filing=f"License:{lic}", body="DOC-2")
    assert ok("filing_messages", "dr-ana", filing=f"License:{lic}")["messages"]  # reads stay as they are


def test_a_suspended_member_still_writes_on_a_filing_of_their_own():
    agora()
    own = "Request:" + ok("request_file", "dr-ana", kind="access_to_information", body={"text": "my file"})["request"]
    ok("user_set_status", "ctl", user="dr-ana", status="suspended")
    ok("filing_message", "dr-ana", filing=own, body="DOC-3")


def test_which_entitlement_an_application_renews_is_recorded_by_entitlement_renew_only():
    agora()
    lic = apply_clinic()
    ok("entitlement_decide", "hector", entitlement=lic, approve=True)
    out = call("entitlement_apply", "alice", kind="health", department="Health", conditions={"renews": lic})
    assert not out["ok"] and "entitlement_renew records it" in out["error"]
    mine = ok("entitlement_apply", "alice", kind="health", department="Health", conditions={"hours": "9-17"})["entitlement"]
    out = call("entitlement_decide", "hector", entitlement=mine, approve=True, conditions={"renews": lic})
    assert not out["ok"] and "entitlement_renew records it" in out["error"]
    assert License[mine].status == "applied" and not License[mine].issued_at  # refused before anything was written
    ok("entitlement_decide", "hector", entitlement=mine, approve=True)
    assert License[lic].status == "active" and License[mine].status == "active"
    renewal = ok("entitlement_renew", "dr-ana", entitlement=lic)["entitlement"]
    assert License[renewal].conditions["renews"] == lic
    ok("entitlement_decide", "hector", entitlement=renewal, approve=True)
    assert License[lic].status == "expired" and License[mine].status == "active"


@pytest.mark.parametrize("theirs", ["other holder", "other kind"])
def test_granting_a_stored_application_ends_only_the_same_holders_entitlement_of_its_kind(theirs):
    """Stored before the realm recorded it alone: an application whose conditions name an entitlement it does not
    renew. Granting it ends none."""
    agora()
    lic = apply_clinic()
    ok("entitlement_decide", "hector", entitlement=lic, approve=True)
    holder, kind = ("User:alice", "health") if theirs == "other holder" else ("Organization:clinic-b", "pharmacy")
    stored = License(id="LIC-90", kind=kind, holder=holder, by="User:dr-ana", subject="", status="applied",
                     applied_at=fake_chain.now(), conditions={"renews": lic}, issued_by=License[lic].issued_by)
    ok("entitlement_decide", "hector", entitlement=stored.id, approve=True)
    assert License[stored.id].status == "active" and License[lic].status == "active"


def test_whether_someone_holds_an_entitlement_of_a_private_kind_is_told_only_to_who_reads_it():
    agora()
    Procedure(id="health_benefit", department="Health", private_filer=True)
    lic = ok("entitlement_apply", "alice", kind="health_benefit")["entitlement"]
    ok("entitlement_decide", "hector", entitlement=lic, approve=True)
    asked = {"holder": "User:alice", "kind": "health_benefit"}
    nobody = {"holder": "User:bob", "kind": "health_benefit"}
    for who in (fake_chain.ANONYMOUS, "bob"):
        assert ok("entitlement_verify", who, **asked) == ok("entitlement_verify", who, **nobody)
        assert ok("entitlement_verify", who, **asked) == {"ok": True, "valid": False, "entitlement": None}
        assert ok("entitlement_verify", who, entitlement=lic) == {"ok": True, "valid": False, "entitlement": None}
        assert ok("license_verify", who, license=lic) == {"ok": True, "valid": False, "license": None}
    for who in ("alice", "hector"):
        out = ok("entitlement_verify", who, **asked)
        assert out["valid"] and out["entitlement"]["id"] == lic
        assert ok("license_verify", who, license=lic)["valid"]


def test_a_holder_has_at_most_twenty_applications_waiting_at_once():
    agora()
    first = ok("entitlement_apply", "alice", kind="permit-0", department="Health")["entitlement"]
    for n in range(1, 20):
        ok("entitlement_apply", "alice", kind=f"permit-{n}")
    refused = call("entitlement_apply", "alice", kind="permit-20")
    assert refused["kind"] == "conflict" and "at most 20 wait at once" in refused["error"]
    assert ok("entitlement_apply", "bob", kind="permit-0")["entitlement"]
    ok("entitlement_decide", "hector", entitlement=first, approve=False)
    assert ok("entitlement_apply", "alice", kind="permit-20")["entitlement"]


def test_an_organization_has_at_most_a_hundred_applications_waiting_and_its_admin_their_own_twenty():
    agora()
    for n in range(100):
        ok("entitlement_apply", "dr-ana", kind=f"permit-{n}", holder="Organization:clinic-b")
    refused = call("entitlement_apply", "dr-ana", kind="permit-100", holder="Organization:clinic-b")
    assert refused["kind"] == "conflict" and "at most 100 wait at once" in refused["error"]
    for n in range(20):
        ok("entitlement_apply", "dr-ana", kind=f"own-{n}")
    assert "at most 20 wait at once" in call("entitlement_apply", "dr-ana", kind="own-20")["error"]
