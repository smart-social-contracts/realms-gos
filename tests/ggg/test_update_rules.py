"""The update rules of a codex by file (api.update_rules), and what a chapter of the realm's own layer does by itself
(``acts``, core.legislation): in process, with the install job run step by step as tests/ggg/test_installs.py does."""

import json

import fake_chain
import pytest
import world
from api import setup
from core import op, sandbox
from ggg import Department, Event, Fund, InstallJob, Proposal, Realm, Task, TaskSchedule, UserProfile
from kit import denied, fire_timers, later, ok, rows
from test_installs import FOUR, active_id, change_list, install, job, realm, run_job  # noqa: F401  realm: a fixture

CONSTITUTION = '''
from realms.legislation import above

class Constitution(above("constitution")):
    update_rules = {"finances": "by_justice", "roads": "by_justice", "*": "by_everyone", "*/*": "from_above"}

    def by_justice(self, change):
        if [m for f in change.files for m in f["members"] if m["kind"] != "setting" or m["value"] == 99]:
            return self.deny("a bylaw is only settings")
        return change.whole_realm or change.department == "Justice"

    def by_everyone(self, change):
        return change.whole_realm and change.votes.yes * 3 >= change.votes.eligible * 2

    def from_above(self, change):
        return True
'''
FINANCES = "from realms.legislation import above\n\nclass Finances(above('finances')):\n    surcharge = %s\n"
WORKER = '''
from realms.legislation import above

class Worker(above("worker")):
    acts = [%s]
    schedules = {"tick": 3600, "too_often": 60}

    def on_codex_activate(self, event):
        self.ggg.fund_create(fund="CHEST", name="Chest")

    def on_codex_task_run(self, event):
        if event.args["hook"] != "worker.tick":
            return
        kept = self.realm_read("codex_facts").memory
        self.ggg.codex_remember(part="worker", memory={"runs": kept.worker.runs + 1 if kept.worker else 1})
'''
ACTS = '"fund_create", "codex_facts", "codex_remember"'
SEVEN = (*FOUR, "elena", "erin", "frank")


def text(source):
    return source.encode()


@pytest.fixture
def ruled(realm):  # noqa: F811
    """A launched realm under update rules, whose Justice has one judge and may install a codex."""
    install(change_list({"arcadia/constitution": text(CONSTITUTION), "arcadia/finances": text(FINANCES % 5)}))
    Realm["1"].status = "alpha"
    judge = UserProfile["justice.judge"]
    judge.allowed_to = [*judge.allowed_to, "codex.install"]


def judges(chapters, **more):
    """Justice, whose one seat holder decides alone, installs ``chapters``; the job's reason when it failed."""
    out = ok("codex_install", "elena", department="Justice", **change_list(chapters, replaces=active_id(), **more))
    run_job()
    return job_error(out["job"])


TWO_THIRDS = 66_666_666  # the proposer states it, or a realm with no voting window closes the vote at half


def everyone(chapters, voters=FOUR, threshold=None, **more):
    stated = {"threshold": threshold, "threshold_of": "eligible"} if threshold else {}
    p = ok("proposal_create", "alice", title="Legislation", **stated,
           action={"op": "codex_install", "args": change_list(chapters, replaces=active_id(), **more)})["proposal"]
    for voter in voters:
        if Proposal[p].status == "voting":
            ok("proposal_vote", voter, proposal=p, choice="yes")
    for voter in SEVEN:
        if Proposal[p].status == "voting":
            ok("proposal_vote", voter, proposal=p, choice="abstain")
    run_job()
    return job_error(rows(InstallJob)[-1].id)


def job_error(id):
    found = InstallJob[id]
    assert found.status in ("done", "failed")
    return found.error


def test_a_department_changes_the_files_the_codex_lets_it_and_no_other(ruled):
    assert judges({"arcadia/finances": text(FINANCES % 7)}) == ""
    assert "finances" in ok("codex_status", "alice")["codex"]["layer_paths"]
    before = active_id()
    error = judges({"arcadia/finances": text(FINANCES % 8), "arcadia/constitution": text(CONSTITUTION + "\n")})
    assert "constitution: by_everyone does not allow it" in error and active_id() == before
    assert "by_everyone" in judges({"arcadia/other": text(FINANCES.replace("Finances", "Other").replace("finances", "other") % 1)})
    assert "by_everyone" in judges({}, remove=["arcadia/constitution"])
    assert active_id() == before


def test_a_bylaw_that_is_more_than_settings_is_refused(ruled):
    more = FINANCES % 5 + "\n    def check_transfer_create(self, args):\n        return self.deny('no')\n"
    assert "a bylaw is only settings" in judges({"arcadia/finances": text(more)})
    assert "a bylaw is only settings" in judges({"arcadia/finances": text(FINANCES % 99)})  # it reads the values too


def test_the_whole_realm_needs_the_majority_the_codex_asks(ruled):
    changed = {"arcadia/constitution": text(CONSTITUTION + "\n")}
    assert "by_everyone does not allow it" in everyone(changed)  # four of seven passes the vote, and is under two thirds
    assert everyone(changed, SEVEN[:5], TWO_THIRDS) == ""


def test_a_department_the_codex_cannot_weigh_or_that_lacks_the_power_is_refused(realm):  # noqa: F811
    args = change_list({"arcadia/finances": text(FINANCES % 5)})
    Realm["1"].status = "alpha"
    assert "needs codex.install" in denied("codex_install", "elena", department="Justice", **args)
    UserProfile["justice.judge"].allowed_to = ["codex.install"]
    assert "no update rules" in denied("codex_install", "elena", department="Justice", **args)


def test_a_departments_vote_is_not_the_realms(ruled):
    """A proposal that says it is Justice's while its action asks for the whole realm is refused when it is filed."""
    args = change_list({"arcadia/constitution": text(CONSTITUTION + "\n")}, replaces=active_id())
    denied("proposal_create", "elena", title="x", department="Justice", action={"op": "codex_install", "args": args})


def test_a_revert_asks_no_rule(ruled):
    before = active_id()
    assert judges({"arcadia/finances": text(FINANCES % 7)}) == ""
    refuses = CONSTITUTION.replace("return change.whole_realm and", "return False and").replace(
        '"finances": "by_justice"', '"finances": "by_everyone"')
    assert everyone({"arcadia/constitution": text(refuses)}, SEVEN, TWO_THIRDS) == ""
    assert "does not allow it" in everyone({"arcadia/finances": text(FINANCES % 9)}, SEVEN, TWO_THIRDS)
    ok("codex_revert", "ctl", codex=before)
    for p in rows(Proposal)[-1:]:
        for voter in SEVEN:
            if p.status == "voting":
                ok("proposal_vote", voter, proposal=p.id, choice="yes")
    assert active_id() == before


@pytest.mark.parametrize("rules, error", [
    ('{"finances": "by_justice"}', "no rule for '*'"), ('{"*": "missing"}', "has no method missing"),
    ('{"*": "_hidden"}', "has no method _hidden"), ('{"*": "breaks"}', "ZeroDivisionError"), ('{"*": "nothing"}', "returned NoneType")])
def test_rules_that_cannot_be_asked_refuse(realm, rules, error):  # noqa: F811
    bad = ('from realms.legislation import above\n\nclass Constitution(above("constitution")):\n    update_rules = %s\n\n'
           '    def _hidden(self, change):\n        return True\n\n    def breaks(self, change):\n        return 1 // 0\n\n'
           '    def nothing(self, change):\n        return None\n' % rules)
    install(change_list({"arcadia/constitution": text(bad)}))
    Realm["1"].status = "alpha"
    assert error in everyone({"arcadia/finances": text(FINANCES % 5)}, SEVEN)


SINGLE = '''
from ggg_sdk import hook

@hook
def code(change):
    return change["whole_realm"] and change["votes"]["yes"] >= 5 or "five must agree"

@hook
def text(change):
    return True
'''


def test_a_single_file_codex_has_rules_too(realm):  # noqa: F811
    def package(version, source=SINGLE):
        return {"manifest": {"id": "solo", "version": version, "codex_api_version": 2, "hooks": ["code", "text"],
                             "capabilities": [], "update_rules": {"backend/hooks.py": "code", "*": "text"}}, "source": source}

    def vote(args, voters):
        stated = {"threshold": TWO_THIRDS, "threshold_of": "eligible"} if len(voters) > 4 else {}
        p = ok("proposal_create", "alice", title="Codex", **stated, action={"op": "codex_install", "args": args})["proposal"]
        for voter in voters + tuple(v for v in SEVEN if v not in voters):
            if Proposal[p].status == "voting":
                ok("proposal_vote", voter, proposal=p, choice="yes" if voter in voters else "abstain")
        return Proposal[p]

    Realm["1"].require_marketplace_approval = False
    ok("codex_install", "ctl", **package("1.0.0"))
    Realm["1"].status = "alpha"
    assert vote(package("1.1.0"), FOUR).status == "executed" and active_id() == "solo@1.1.0"
    refused = vote(package("1.2.0", SINGLE + "\n"), FOUR)
    assert "five must agree" in str(refused.result) and active_id() == "solo@1.1.0"
    vote(package("1.2.0", SINGLE + "\n"), SEVEN[:5])
    assert active_id() == "solo@1.2.0"


# ---- acts


def ticks():
    return ok("codex_facts", "ctl")["memory"].get("worker")


def test_a_chapter_of_the_own_layer_does_what_its_acts_list(realm):  # noqa: F811
    install(change_list({"arcadia/worker": text(WORKER % ACTS)}))  # the first run is among the timers it fires
    assert ok("codex_status", "alice")["failures"] == {}
    assert Task["proposal codex function worker.too_often"] is None
    assert Fund["CHEST"] is not None and ticks() == {"runs": 1}
    later(3600)
    fire_timers()
    assert ticks() == {"runs": 2}
    install(change_list({"arcadia/finances": text(FINANCES % 5)}, replaces=active_id(), remove=["arcadia/worker"]))
    later(3600)
    fire_timers()
    assert TaskSchedule["proposal codex function worker.tick@1"].disabled and ticks() == {"runs": 2}


def test_a_scheduled_function_runs_its_own_chapter_and_clears_no_other_failure(realm):  # noqa: F811
    broken = WORKER.replace("Worker", "Broken").replace("worker", "broken").replace(
        '        kept = ', '        1 // 0\n        kept = ') % '"codex_facts"'
    fine = WORKER.replace("Worker", "Zeal").replace("worker", "zeal") % ACTS
    install(change_list({"arcadia/broken": text(broken), "arcadia/zeal": text(fine)}))
    later(3600)
    fire_timers()
    failures = ok("codex_status", "alice")["failures"]
    assert "ZeroDivisionError" in failures["arcadia/broken.py"]["on_codex_task_run"]["error"] and "arcadia/zeal.py" not in failures


def test_without_acts_a_governed_effect_is_only_proposed(realm):  # noqa: F811
    install(change_list({"arcadia/worker": text(WORKER % '"codex_facts"')}))
    fire_timers()
    assert Fund["CHEST"] is None and rows(Proposal)[-1].action["op"] == "fund_create"
    assert "only the active codex keeps its memory" in json.dumps(ok("codex_status", "alice")["failures"])


def test_a_read_outside_acts_is_refused(realm):  # noqa: F811
    install(change_list({"arcadia/worker": text(WORKER % ACTS.replace('"codex_facts", ', ""))}))
    fire_timers()
    assert "codex_facts is not in the acts" in json.dumps(ok("codex_status", "alice")["failures"])


def test_a_layer_from_above_never_acts(realm):  # noqa: F811
    from core import legislation
    from ggg import LayeredCodex

    install(change_list({"arcadia/worker": text(WORKER % ACTS)}))
    codex = LayeredCodex[active_id()]
    entry = {"subject_matter": "worker", "acts": ["fund_create"]}
    assert legislation.acts_of(entry) == ("fund_create",)
    codex.layers = ["eu", "arcadia"]
    for path in (["eu"], ["eu", "arcadia"]):
        codex.layer_paths = {"worker": path}
        assert legislation.acts_of(entry) == ()


HELPER = '''
from realms.legislation import above

class Helper(above("helper")):
    %s

    def pay(self):
        self.ggg.fund_create(fund="HELPED", name="Helped")

    def peek(self):
        return self.realm_read("codex_facts").capital
'''
CALLER = '''
from realms.legislation import above

class Caller(above("caller")):
    uses = ["helper"]
    acts = ["fund_create", "codex_facts"]

    def on_codex_activate(self, event):
        self.ggg.fund_create(fund="CHEST", name="Chest")
        self.legislation.helper.%s()
'''


@pytest.mark.parametrize("acts, created", [("pass", False), ('acts = ["fund_create"]', True)])
def test_a_chapter_does_not_act_through_one_that_may(realm, acts, created):  # noqa: F811
    """What a chapter asks for while another's hook runs it is an act only when both list it: Caller's acts are the realm's
    word on Caller's text, and another body may have changed Helper's."""
    install(change_list({"arcadia/caller": text(CALLER % "pay"), "arcadia/helper": text(HELPER % acts)}))
    fire_timers()
    assert ok("codex_status", "alice")["failures"] == {}
    assert Fund["CHEST"] is not None and (Fund["HELPED"] is not None) == created
    assert [p.action["args"]["fund"] for p in rows(Proposal) if p.action["op"] == "fund_create"] == ([] if created else ["HELPED"])


@pytest.mark.parametrize("acts, reads", [("pass", False), ('acts = ["codex_facts"]', True)])
def test_a_chapter_does_not_read_through_one_that_may(realm, acts, reads):  # noqa: F811
    install(change_list({"arcadia/caller": text(CALLER % "peek"), "arcadia/helper": text(HELPER % acts)}))
    fire_timers()
    assert ("codex_facts is not in the acts of helper" in json.dumps(ok("codex_status", "alice")["failures"])) != reads
