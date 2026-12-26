"""The update rules of a codex by file (api.update_rules), and what a chapter of the realm's own layer does by itself
(``acts``, core.legislation): in process, with the install job run step by step as tests/ggg/test_installs.py does."""

import inspect
import json
import re

import pytest
import world
from core import op, sandbox
from core.db import Fail
from ggg import Event, Fund, InstallJob, Invoice, LayeredCodex, Proposal, Realm, Task, TaskSchedule, User, UserProfile
from kit import denied, fire_timers, later, ok, rows
from test_packages import package as served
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
        self.ggg.codex_remember(part="worker", memory={"runs": kept.worker.runs + 1 if kept and kept.worker else 1})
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


# ---- a department's word lets the codex do no more than the department may

BYLAW = """
from realms.legislation import above

class Finances(above("finances")):
    surcharge = 5
    acts = [%s]

    def on_codex_activate(self, event):
        self.ggg.%s
"""


@pytest.fixture
def trusting(ruled):
    """``ruled``, with a rule that asks nothing of what Justice puts in a bylaw: what is left to refuse is the realm's."""
    trusts = CONSTITUTION.replace("def by_justice(self, change):", "def by_justice(self, change):\n        return True\n")
    install(change_list({"arcadia/constitution": text(trusts)}, replaces=active_id()))


def test_a_departments_bylaw_never_acts_beyond_the_department(trusting):
    before, held = active_id(), list(UserProfile["justice.judge"].allowed_to)
    grab = BYLAW % ('"profile_edit"', 'profile_edit(profile="justice.judge", allowed_to=["treasury.manage"])')
    assert "nobody votes on what a chapter does by itself" in judges({"arcadia/finances": text(grab)})
    assert active_id() == before and UserProfile["justice.judge"].allowed_to == held
    for act, reason in (("invoice_create", "does not hold treasury.manage"), ("no_such", "no operation of this realm"),
                        ("codex_remember", "goes by who calls"), ("proposal_run_scheduled", "about a proposal or a vote"),
                        ("invite_create", "a department votes on it"), ("representative_add", "hands out permissions"),
                        ("penalty_execute", "depends on its arguments")):
        judge = UserProfile["justice.judge"]
        judge.allowed_to = [*held, "invite.manage", "fine.apply"]
        assert reason in judges({"arcadia/finances": text(BYLAW % (f'"{act}"', "case_list()"))})
    assert active_id() == before


@pytest.mark.parametrize("function", ["compute_federal_vote_finalize(self, vote, action, legs, tally)",
                                      "compute_member_realm_report(self, realm, vote, action)"])
def test_a_departments_bylaw_never_answers_for_the_whole_realm(trusting, function):
    answers = text(FINANCES % 5 + f"\n    def {function}:\n        return True\n")
    assert "it decides for the whole realm" in judges({"arcadia/finances": answers})
    assert everyone({"arcadia/finances": answers}, SEVEN, TWO_THIRDS) == ""  # the realm may
    assert "it decides for the whole realm" in judges({"arcadia/finances": answers.replace(b"5", b"6")})


def test_a_departments_bylaw_does_not_write_what_the_codex_remembers(trusting):
    """The realm's own chapters act on it."""
    assert judges({"arcadia/finances": bylaw('codex_remember(part="payroll", memory={"pay_to": "JUSTICE"})')}) == ""
    fire_timers()
    assert kept() == {} and "goes by who calls" in failures()


def test_a_departments_bylaw_does_what_the_department_may(trusting):
    judge = UserProfile["justice.judge"]
    judge.allowed_to = [*judge.allowed_to, "notification.send"]
    may = BYLAW % ('"notification_send"', 'notification_send(recipient="User:alice", title="Fee")')
    assert judges({"arcadia/finances": text(may)}) == ""
    fire_timers()
    assert ok("codex_status", "alice")["failures"] == {}
    assert [e.origin for e in rows(Event) if e.op == "notification_send"] == ["codex"]


def test_a_department_that_changes_a_chapter_answers_for_the_acts_it_had(trusting):
    """The realm gave ``finances`` an act; Justice, which changes the chapter, changes what the act is used for."""
    assert everyone({"arcadia/finances": text(BYLAW % ('"fund_create"', 'fund_create(fund="CHEST", name="Chest")'))},
                    SEVEN, TWO_THIRDS) == ""
    assert Fund["CHEST"] is not None
    again = BYLAW % ('"fund_create"', 'fund_create(fund="PURSE", name="Purse")')
    assert "finances may not do fund_create" in judges({"arcadia/finances": text(again)})
    assert judges({"arcadia/roads": text(FINANCES.replace("Finances", "Roads").replace("finances", "roads") % 1)}) == ""


FEE = 'invoice_create(payer="User:alice", amount=100, items=[{"concept": "fee", "amount": 100}], reason="fee")'
PLAIN = BYLAW.replace("    acts = [%s]\n", "")  # what no department votes on, a hook does with no acts at all


def bylaw(effect, name="Finances"):
    return text((PLAIN % effect).replace("Finances", name).replace("finances", name.lower()))


def failures():
    return json.dumps(ok("codex_status", "alice")["failures"])


def test_a_departments_bylaw_without_acts_is_held_to_the_department_too(trusting):
    """No vote governs an invoice, so a hook makes one with no ``acts``: the realm asks for it what Justice may do."""
    assert judges({"arcadia/finances": bylaw(FEE)}) == ""
    fire_timers()
    assert rows(Invoice) == [] and "finances is the word of Justice alone: Justice does not hold treasury.manage" in failures()
    judge = UserProfile["justice.judge"]
    judge.allowed_to = [*judge.allowed_to, "treasury.manage"]
    assert judges({"arcadia/finances": bylaw(FEE.replace("100", "101"))}) == ""
    fire_timers()
    assert [i.amount for i in rows(Invoice)] == [101] and failures() == "{}"
    assert judges({"arcadia/finances": bylaw('fund_create(fund="CHEST", name="Chest")')}) == ""
    fire_timers()
    assert rows(Proposal)[-1].action["op"] == "fund_create" and Fund["CHEST"] is None  # what a vote decides is proposed


def test_a_chapter_is_the_word_of_who_last_changed_it(trusting):
    def word():
        return LayeredCodex[active_id()].chapters["arcadia/finances"].get("decided_by")

    assert word() is None and judges({"arcadia/finances": bylaw(FEE)}) == "" and word() == "Justice"
    assert everyone({"arcadia/roads": text(FINANCES.replace("Finances", "Roads").replace("finances", "roads") % 1)},
                    SEVEN, TWO_THIRDS) == ""
    assert word() == "Justice" and rows(Invoice) == []  # the realm changed another chapter
    assert everyone({"arcadia/finances": bylaw(FEE.replace("100", "102"))}, SEVEN, TWO_THIRDS) == ""
    fire_timers()
    assert word() is None and [i.amount for i in rows(Invoice)] == [102]


def test_a_department_does_not_act_through_the_realms_chapter(trusting):
    """The realm's Caller uses Finances, which Justice then changes to make an invoice there."""
    helper = "from realms.legislation import above\n\nclass Finances(above('finances')):\n    def pay(self):\n        %s\n"
    caller = CALLER.replace('["helper"]', '["finances"]').replace("legislation.helper.%s()", "legislation.finances.pay()").replace(
        '        self.ggg.fund_create(fund="CHEST", name="Chest")\n', "")
    assert everyone({"arcadia/caller": text(caller), "arcadia/finances": text(helper % "return 1")}, SEVEN, TWO_THIRDS) == ""
    assert judges({"arcadia/finances": text(helper % ("self.ggg." + FEE))}) == ""
    fire_timers()
    assert rows(Invoice) == [] and "finances is the word of Justice alone" in failures()


def test_every_operation_that_hands_out_permissions_is_kept_from_a_departments_codex():
    """``within`` asks nothing of a codex, so what calls it is governed, or listed in ``members.HANDS_OUT``. An invite is
    governed now (the department of the seat it carries decides it), and stays listed."""
    from api import members

    calling = {n for n, spec in op.ops().items()  # api.tasks has a within of its own: an extension's steps, no permission
               if not spec["governed"] and spec["fn"].__module__ != "api.tasks"
               and re.search(r"\b(within|profile_of)\(c,", inspect.getsource(spec["fn"]))}
    listed = {n for n in members.HANDS_OUT if not op.ops()[n]["governed"]}
    assert calling - {"identity_invite_create"} == listed  # an official makes a letter in person, no codex
    assert op.ops()["invite_create"]["governed"]


def test_no_codex_installs_or_restores_a_codex_by_itself(ruled):
    before = active_id()
    gutted = CONSTITUTION.replace("change.whole_realm and change.votes.yes * 3 >= change.votes.eligible * 2", "True")
    for name, args in (("codex_install", change_list({"arcadia/constitution": text(gutted)}, replaces=before)),
                       ("codex_activate", {"codex": before}), ("codex_uninstall", {}), ("codex_revert", {}),
                       ("codex_revert_fast", {})):
        reply = op.run(sandbox.apply(name, args, (name,), legacy=True))  # refused as no GGG operation, or as a vote's
        assert not reply["ok"] and ("takes the realm's vote" in reply["error"] or "not an operation of GGG's" in reply["error"])
    run_job()
    assert active_id() == before


def test_an_install_nobody_decided_is_not_the_realms(ruled):
    from api import proposals, update_rules

    assert update_rules.decision("")["whole_realm"]  # the root's policy asks for no vote
    world.policy(proposals.root(), 2, 3)
    with pytest.raises(Fail, match="nobody decided"):
        update_rules.decision("")
    assert update_rules.decision("", "Justice")["department"] == "Justice"


def test_a_proposal_of_a_deleted_department_is_not_the_realms(ruled):
    from api import update_rules

    p = ok("proposal_create", "alice", title="x")["proposal"]
    assert update_rules.decision(p)["whole_realm"]
    Proposal[p].department = None
    with pytest.raises(Fail, match="no longer exists"):
        update_rules.decision(p)


def test_only_a_seat_of_the_department_decides_for_it(ruled):
    """Bob holds codex.install by a profile, and no seat in Justice: his install waits for its judge."""
    UserProfile(id="installer", allowed_to=["codex.install"])
    User["bob"].profiles = [*User["bob"].profiles, UserProfile["installer"]]
    before = active_id()
    args = change_list({"arcadia/finances": text(FINANCES % 7)}, replaces=before)
    out = ok("codex_install", "bob", department="Justice", **args)
    run_job()
    assert out["requires_vote"] and active_id() == before
    ok("proposal_vote", "elena", proposal=out["proposal"], choice="yes")
    run_job()
    assert Proposal[out["proposal"]].status == "executed" and active_id() != before


# ---- rules the realm could not ask

BAD = """
from realms.legislation import above

class Constitution(above("constitution")):
    update_rules = %s

    def _hidden(self, change):
        return True

    def breaks(self, change):
        return 1 // 0

    def nothing(self, change):
        return None
"""


@pytest.mark.parametrize("rules, error", [
    ('{"finances": "by_justice"}', "no rule for '*'"), ('{"*": "missing"}', "no method missing"),
    ('{"*": "_hidden"}', "no method _hidden"), ('{"*": "breaks", "x": "update_rules"}', "no method update_rules")])
def test_an_install_whose_rules_cannot_be_asked_is_refused(realm, rules, error):  # noqa: F811
    assert error in failed_install({"arcadia/constitution": text(BAD % rules)})


def test_an_install_with_two_chapters_of_rules_is_refused(realm):  # noqa: F811
    second = CONSTITUTION.replace("Constitution", "Charter").replace("constitution", "charter")
    assert "update_rules is in charter and constitution" in failed_install(
        {"arcadia/constitution": text(CONSTITUTION), "arcadia/charter": text(second)})


def failed_install(chapters):
    out = ok("codex_install", "ctl", **change_list(chapters))
    run_job()
    assert active_id() is None
    return job_error(out["job"])


@pytest.mark.parametrize("rules, error", [('{"*": "breaks"}', "ZeroDivisionError"), ('{"*": "nothing"}', "returned NoneType")])
def test_a_rule_that_fails_refuses(realm, rules, error):  # noqa: F811
    install(change_list({"arcadia/constitution": text(BAD % rules)}))
    Realm["1"].status = "alpha"
    assert error in everyone({"arcadia/finances": text(FINANCES % 5)}, SEVEN)


def test_a_layer_from_above_on_the_same_subject_matter_leaves_the_rules(ruled):
    from api import update_rules
    from core import legislation

    eu = "from realms.legislation import above\n\nclass Constitution(above('constitution')):\n    %s\n"
    sources = {"eu": eu % 'update_rules = overridable({"*": "nobody"}, legislation="EU 1")', "own": CONSTITUTION}
    sources["eu"] = sources["eu"].replace("import above", "import above, overridable")
    built = legislation.build({"realm": "arcadia", "layers": ["eu", "arcadia"], "calendars": [],
                               "chapters": [{"source": "eu", "subject_matter": "constitution", "sha256": "eu"},
                                            {"source": "arcadia", "subject_matter": "constitution", "sha256": "own"}]}, sources)
    assert built["errors"] == []
    subject_matter, rules = legislation.stated_rules(built["views"], "arcadia")
    assert subject_matter == "constitution" and rules["finances"] == "by_justice"
    assert legislation.stated_rules(built["views"], "other") is None
    assert update_rules.rules_of(None) is None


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


def solo(version, source=SINGLE, rules=None, **more):
    return {"manifest": {"id": "solo", "version": version, "codex_api_version": 2, "hooks": ["code", "text"], "capabilities": [],
                         "update_rules": rules or {"backend/hooks.py": "code", "*": "text"}, **more}, "source": source}


def test_a_single_file_codexs_rule_changes_nothing(realm):  # noqa: F811
    """The function that answers for a change is asked, and an effect it queues is not carried out."""
    acting = SINGLE.replace("from ggg_sdk import hook", "from ggg_sdk import hook, realm").replace(
        "    return True", "    realm.effect('fund_create', fund='CHEST', name='Chest')\n    return True")
    Realm["1"].require_marketplace_approval = False
    ok("codex_install", "ctl", **solo("1.0.0", acting, capabilities=["fund_create"]))
    Realm["1"].status = "alpha"
    p = ok("proposal_create", "alice", title="Codex", action={"op": "codex_install", "args": solo("1.1.0", acting)})["proposal"]
    for voter in FOUR:
        ok("proposal_vote", voter, proposal=p, choice="yes")
    assert "it only answers" in str(Proposal[p].result) and active_id() == "solo@1.0.0" and Fund["CHEST"] is None


def test_a_single_file_codexs_rules_are_checked_when_it_is_installed(realm):  # noqa: F811
    Realm["1"].require_marketplace_approval = False
    assert "no rule for '*'" in denied("codex_install", "ctl", **solo("1.0.0", rules={"backend/hooks.py": "code"}))
    assert "missing, which hooks does not list" in denied("codex_install", "ctl", **solo("1.0.0", rules={"*": "missing"}))


def test_a_departments_single_file_codex_never_acts_beyond_the_department(realm):  # noqa: F811
    Realm["1"].require_marketplace_approval = False
    ok("codex_install", "ctl", **solo("1.0.0", rules={"*": "text"}))
    Realm["1"].status, judge = "alpha", UserProfile["justice.judge"]
    judge.allowed_to = [*judge.allowed_to, "codex.install"]
    error = denied("codex_install", "elena", department="Justice", **solo("1.1.0", rules={"*": "text"}, capabilities=["fund_create"]))
    assert "may not do fund_create" in error and active_id() == "solo@1.0.0"
    votes = SINGLE + "\n\n@hook\ndef member_realm_vote(args):\n    return {}\n"
    error = denied("codex_install", "elena", department="Justice",
                   **solo("1.1.0", votes, rules={"*": "text"}, hooks=["code", "text", "member_realm_vote"]))
    assert "it decides for the whole realm" in error
    ok("codex_install", "elena", department="Justice", **solo("1.1.0", rules={"*": "text"}))
    assert active_id() == "solo@1.1.0"


def test_a_single_file_codex_from_an_address_asks_the_rules_too(realm):  # noqa: F811
    """The install task has no caller: it hands the rules the proposal, or the department, its job was started for."""
    source = SINGLE.replace('change["whole_realm"]', 'change["department"] == "Justice" or change["whole_realm"]')

    def listed(version, code):
        manifest = {"id": "solo", "version": version, "kind": "codex", "codex_api_version": 2, "hooks": ["code", "text"],
                    "capabilities": [], "update_rules": {"backend/hooks.py": "code", "*": "text"}}
        return served({"manifest.json": json.dumps(manifest).encode(), "backend/hooks.py": code.encode()},
                      f"https://raw.example.test/solo/{version}/")

    Realm["1"].require_marketplace_approval = False
    ok("codex_install", "ctl", **listed("1.0.0", source), codex="solo", version="1.0.0")
    run_job()
    assert active_id() == "solo@1.0.0"
    Realm["1"].status = "alpha"
    p = ok("proposal_create", "alice", title="Codex",
           action={"op": "codex_install", "args": {**listed("1.1.0", source + "\n"), "codex": "solo",
                                                         "version": "1.1.0"}})["proposal"]
    for voter in FOUR:
        if Proposal[p].status == "voting":
            ok("proposal_vote", voter, proposal=p, choice="yes")
    run_job()
    assert "five must agree" in job_error(rows(InstallJob)[-1].id) and active_id() == "solo@1.0.0"
    judge = UserProfile["justice.judge"]
    judge.allowed_to = [*judge.allowed_to, "codex.install"]
    ok("codex_install", "elena", department="Justice", **listed("1.2.0", source + "\n\n"), codex="solo", version="1.2.0")
    run_job()
    assert job_error(rows(InstallJob)[-1].id) == "" and active_id() == "solo@1.2.0"


# ---- acts


def an_hour_later():
    """An hour on: the schedules fire, and each run they start goes on in messages of its own until it is done
    (api.tasks.fire); a schedule's next run, an hour ahead, is left for later."""
    later(3600)
    fire_timers()
    run_job()


def kept():
    """What the active codex keeps (codex_remember), from its row: nobody but the codex reads it in codex_facts."""
    from api import codex

    return codex.memory() if codex.active() else {}


def ticks():
    return kept().get("worker")


def test_a_chapter_of_the_own_layer_does_what_its_acts_list(realm):  # noqa: F811
    install(change_list({"arcadia/worker": text(WORKER % ACTS)}))  # the first run is among the timers it fires
    assert ok("codex_status", "alice")["failures"] == {}
    assert Task["proposal codex function worker.too_often"] is None
    assert Fund["CHEST"] is not None and ticks() == {"runs": 1}
    an_hour_later()
    assert ticks() == {"runs": 2}
    first = active_id()
    install(change_list({"arcadia/finances": text(FINANCES % 5)}, replaces=first, remove=["arcadia/worker"]))
    an_hour_later()
    assert TaskSchedule["proposal codex function worker.tick@1"].disabled and ticks() == {"runs": 2}
    ok("codex_revert", "ctl", codex=first)  # back to the chapter, which goes on as before
    an_hour_later()  # the message after the revert schedules it, and the run it was owed starts at once
    assert not TaskSchedule["proposal codex function worker.tick@1"].disabled and ticks() == {"runs": 3}


def test_a_scheduled_function_runs_its_own_chapter_and_clears_no_other_failure(realm):  # noqa: F811
    broken = WORKER.replace("Worker", "Broken").replace("worker", "broken").replace(
        '        kept = ', '        1 // 0\n        kept = ') % '"codex_facts"'
    fine = WORKER.replace("Worker", "Zeal").replace("worker", "zeal") % ACTS
    install(change_list({"arcadia/broken": text(broken), "arcadia/zeal": text(fine)}))
    an_hour_later()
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
