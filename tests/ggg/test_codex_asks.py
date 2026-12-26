"""check_appointment asks the codex a question, as assign_quarter does: whether a member may take a seat. Its effects
are never applied. Its refusal stands for any seat but one of the root department, which no codex keeps from being
filled: no codex exempts the realm from its root."""
from api.proposals import root
from ggg import Department, Notification
from kit import denied, ok
from test_codex import build

ASKS = '''
from ggg_sdk import hook, realm


@hook
def check_appointment(args):
    realm.effect("notification_send", recipient="User:alice", title="asked about " + args["user"])
    return {"refuse": "nobody sits here"}
'''


def install():
    manifest = {"id": "seats", "version": "1.0.0", "codex_api_version": 2, "hooks": ["check_appointment"],
                "capabilities": ["notification_send"]}
    ok("codex_install", "ctl", manifest=manifest, source=ASKS)


def asked():
    return [n for n in Notification.instances() if n.title.startswith("asked about")]


def test_a_codex_that_is_asked_about_a_seat_changes_nothing_and_may_refuse_it():
    build()
    install()
    Department["Infrastructure"].policy = {"m": 1, "n": 1}
    ok("position_create", "ctl", department="Infrastructure", position="infrastructure.clerk", headcount=2)
    assert "nobody sits here" in denied("appoint", "ctl", user="bob", position="infrastructure.clerk")
    assert asked() == []  # what it asked to do was not done


def test_no_codex_refuses_a_seat_of_the_root_department():
    build()
    install()
    top = root()
    top.policy = {"m": 1, "n": 1}
    ok("position_create", "ctl", department=top.id, position="root.officer", headcount=2)
    assert ok("appoint", "ctl", user="bob", position="root.officer")["appointment"]
    assert asked() == []


VOTES = '''
from ggg_sdk import hook, realm


@hook
def member_realm_vote(args):
    realm.effect("notification_send", recipient="User:alice", title="asked about " + args["vote"])
    return {"department": "Infrastructure"}


@hook
def federal_vote_outcome(args):
    realm.effect("notification_send", recipient="User:alice", title="asked about the outcome")
    return {"passed": []}
'''


def install_votes():
    manifest = {"id": "votes", "version": "1.0.0", "codex_api_version": 2,
                "hooks": ["member_realm_vote", "federal_vote_outcome"], "capabilities": ["notification_send"]}
    ok("codex_install", "ctl", manifest=manifest, source=VOTES)


def test_a_codex_asked_who_gives_the_realms_word_on_a_vote_of_another_changes_nothing():
    from api import member_realms
    from core.op import run

    build()
    install_votes()
    chosen = run(member_realms.deciding("eu", "FV-1", {"op": "governance_update", "args": {}}))
    assert chosen.id == "Infrastructure"  # its answer stands
    assert asked() == []  # what it asked to do was not done


def test_a_function_the_realm_asks_only_for_an_answer_fails_if_it_asks_for_an_effect():
    from api import codex
    from core.op import run

    build()
    install_votes()
    out = run(codex.hook("federal_vote_outcome", {"votes": []}, effects="refuse"))
    assert not out["ok"] and "asks for notification_send: it only answers" in out["error"]
    assert asked() == []
