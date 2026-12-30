"""An operation whose record is its audit event (a report from an outside body, the record of a verdict's enforcement)
writes that event at every call, whatever else it changed, and its reply names it. Its GGG reply is that event, not
the newest one in the log, which may be one written after it by a hook's effects or by another caller."""
import fake_chain
import ggg_methods as g
from core import legislation, op
from ggg import Event
from kit import ok
from test_outside_bodies import outside

REPORT = dict(external="stats-office", topic="duplicate registration", body={"user": "bob"},
              evidence_ref="files/stats/report-17.pdf")


def test_a_report_from_outside_is_its_audit_event_at_every_call_and_its_reply_names_it():
    outside()
    events = []
    for _ in range(2):
        out = ok("external_report", "bob", **REPORT)
        event = Event[out["event"]]
        assert (event.op, event.user, event.args["topic"]) == ("external_report", "bob", "duplicate registration")
        events.append(event.id)
    assert len(set(events)) == 2


def test_the_ggg_reply_of_a_report_is_its_own_event_whatever_was_written_after_it(monkeypatch):
    outside()
    run = legislation.run

    def then_another(*args, **kwargs):  # as a hook's effect, or another caller's act while the call waits
        out = yield from run(*args, **kwargs)
        op.audit("someone_elses", "carla", "carla", "user", {}, {})
        return out
    monkeypatch.setattr(legislation, "run", then_another)
    fake_chain.state["caller"] = "bob"
    report = op.run(g.ggg_external_report({"external": "stats-office", "topic": "duplicate", "body": {"Text": "bob"},
                                           "evidence_ref": "files/r.pdf"}))["Ok"]
    assert (report["op"], report["user"]) == ("external_report", "bob")
    assert Event[str(Event.max_id())].op == "someone_elses"
