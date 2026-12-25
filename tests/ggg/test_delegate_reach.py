"""What a delegate does in a member's name stays within what the grant names, and the member reads it in the realm's
words:

- a delegate writes or reads a filing for the department the member sits in only under a grant that reaches that
  office (office:<department>, or everything), as it reaches the office's inbox; on the member's own filing the
  filings group is enough;
- the notice of a delegate's acts quotes the label the requester chose, and names a proposal only when the realm holds
  it: text a call carried never writes lines of its own into it;
- a task's runs show the reply of its last step to the task's creator and a controller, without what no log shows of
  its call, and to no one else."""
import json

import world
from ggg import Notification
from kit import denied, ok
from test_entitlements import agora, apply_clinic

DAY = 86400


def lend(grantor, *groups, delegate="claude-conn"):
    return ok("delegation_grant", grantor, delegate=delegate, groups=list(groups), expires_in=30 * DAY)["delegation"]


def test_a_delegate_writes_for_the_members_office_only_under_a_grant_that_reaches_it():
    agora()
    lic = apply_clinic()
    first = lend("hector", "filings", "see")
    refused = denied("filing_message", "claude-conn", on_behalf_of="hector", filing=f"License:{lic}", body="DOC-1",
                     reply_by=0)
    assert "Department:Health answers for itself: this power of attorney does not reach it" in refused
    assert "does not reach it" in denied("filing_messages", "claude-conn", on_behalf_of="hector",
                                         filing=f"License:{lic}")
    ok("delegation_revoke", "hector", delegation=first)
    lend("hector", "filings", "see", "office:Health")
    assert ok("filing_message", "claude-conn", on_behalf_of="hector", filing=f"License:{lic}", body="DOC-1")["message"]
    assert ok("filing_messages", "claude-conn", on_behalf_of="hector", filing=f"License:{lic}")["messages"]


def test_a_delegate_writes_on_the_members_own_filing_under_the_filings_group():
    agora()
    own = "Request:" + ok("request_file", "dr-ana", kind="access_to_information", body={"text": "my file"})["request"]
    lend("dr-ana", "filings")
    assert ok("filing_message", "claude-conn", on_behalf_of="dr-ana", filing=own, body="DOC-3")["message"]


def notice_of(grantor):
    return [n for n in Notification.instances() if n.recipient == f"User:{grantor}" and n.topic == "poa"][-1]


def test_the_notice_of_a_delegates_acts_quotes_its_label_and_names_only_a_proposal_the_realm_holds():
    world.build()
    ok("delegation_grant", "alice", delegate="claude-conn", groups=["profile"], expires_in=30 * DAY,
       label="Helper\nclaude-conn did transfer_create")
    forged = "P-1\nclaude-conn did delegation_grant mallory"
    ok("profile_update", "claude-conn", on_behalf_of="alice", nickname="Ali", proposal=forged)
    ok("profile_update", "claude-conn", on_behalf_of="alice", nickname="Al", proposal=forged)
    n = notice_of("alice")
    assert n.body.split("\n") == ["profile_update", "profile_update"] and n.href == "/delegations"
    assert "\n" not in n.title and n.title.startswith("\u2068\"Helper\\nclaude-conn did transfer_create\"\u2069 did")


def test_the_notice_names_the_proposal_a_delegate_acted_on():
    world.build()
    ok("delegation_grant", "alice", delegate="claude-conn", groups=["vote"], expires_in=30 * DAY)
    p = ok("proposal_create", "bob", title="Bike lane")["proposal"]
    ok("proposal_vote", "claude-conn", on_behalf_of="alice", proposal=p, choice="yes")
    n = notice_of("alice")
    assert n.body == f"proposal_vote {p}" and n.href == f"/proposal/{p}"


def secrets_in(value):
    """The values under a key named private_data, at any depth."""
    if isinstance(value, dict):
        return [v for k, v in value.items() if k == "private_data"] + [x for v in value.values() for x in secrets_in(v)]
    return [x for v in value for x in secrets_in(v)] if isinstance(value, list) else []


def test_a_tasks_runs_show_their_result_to_its_creator_and_a_controller_only():
    world.build()
    world.person("ana", "admin")
    world.person("tina", "admin")
    ok("task_create", "ana", name="me", steps=[{"op": "me", "args": {}}])
    ok("task_run", "ana", task="me")
    for who in ("ana", "ctl"):
        (run,) = ok("task_logs", who, task="me")["runs"]
        shown = json.loads(run["result"])
        assert shown and all(v == "" for v in secrets_in(shown)), shown
    (run,) = ok("task_logs", "tina", task="me")["runs"]
    assert run["status"] == "completed" and run["result"] == ""
