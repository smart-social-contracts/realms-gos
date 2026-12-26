"""The forbids in force (docs/codices/layered-codex.md §9.4, realms-gos#489), in process: a layered codex's forbids,
handed over by the sandbox as data, are rebuilt and checked by the realm when the codex becomes the running one, and
judge the operation's facts, each element of a list a forbid ranges over, and the replay of an accepted proposal. tests/deployed/test_forbids.py runs the
same on the real wasm and measures what it costs."""

import re
from types import SimpleNamespace

import pytest

import world
from core import auth, forbids, layered_codex as store, legislation, localtime, op, sandbox
from core.db import Fail
from ggg import Budget, FederalVote, PaymentAccount, PendingAction, Proposal, TaxPolicy
from kit import call, denied, ok, rows
from realms.legislation import RESERVED
from realms.legislation import binding
from realms.legislation.binding import FactSchema
from realms.legislation.errors import LegislationError
from test_budget_proposal import file_roads_budget, infrastructure_decides, vote
from test_legislation_runtime import activate, layered
from test_treasury import draft, setup_finance

SPAIN, VALENCIA = "eu/es", "eu/es/vc/46250-valencia"
SPAIN_TAX = """
from realms.legislation import F, S, above, forbid, overridable, pct, when

class Tax(above("tax")):
    capital = overridable(False, legislation="TRLRHL Art. 72.3")
    surface_public_transport = overridable(False, legislation="TRLRHL Art. 72.3")

    ibi_rate_required = forbid("tax_policy_propose",
        F.code.in_(["ibi_urban", "ibi_rustic"]) & F.rate.is_none(),
        each="taxes", legislation="TRLRHL Art. 72")

    ibi_urban_range = forbid("tax_policy_propose",
        (F.code == "ibi_urban") & F.rate.is_some() & ~F.rate.between(pct("0.40"), pct("1.30")),
        each="taxes", legislation="TRLRHL Art. 72.1, 72.3")

    ibi_urban_cap = forbid("tax_policy_propose",
        (F.code == "ibi_urban") & F.rate.is_some() & (F.rate > pct("1.10")
            + when(S.capital, pct("0.07")) + when(S.surface_public_transport, pct("0.07"))),
        each="taxes", legislation="TRLRHL Art. 72.3")
"""
VALENCIA_TAX = """
from realms.legislation import above

class Tax(above("tax")):
    capital = True
    surface_public_transport = True
"""
CAP = 1_240_000  # 1.24 %: 1.10 % and 0.07 % for a capital and for surface public transport
BUDGET_CAP = """
from realms.legislation import F, above, forbid

class Treasury(above("treasury")):
    expense_cap = forbid("budget_propose", F.expense > 1000, legislation="a budget spends at most 1000")
"""


def entry(code, rate=None, subject="Land"):
    return {"code": code, "kind": "tax", "subject": subject, **({} if rate is None else {"rate": rate}), "facts": {}}


def drafted(*entries):
    return {"document": {"symbol": "REALM"}, "taxes": list(entries)}


def codex_of(chapters, **fields):
    return activate(layered(chapters, layers=list(dict.fromkeys(source for source, _ in chapters)), **fields))


def valencia():
    return codex_of({(SPAIN, "tax"): SPAIN_TAX, (VALENCIA, "tax"): VALENCIA_TAX})


class Requests:
    """The requests the realm asks its forbids, (action, facts) of each, in order, and the forbids it rebuilds."""

    def __init__(self, monkeypatch):
        self.asked, self.loads, firing, load = [], [], forbids.firing, binding.load

        def counting(loaded, action, facts):
            self.asked.append((action, facts))
            return firing(loaded, action, facts)

        def loading(items, schema):
            self.loads.append(items)
            return load(items, schema)

        monkeypatch.setattr(forbids, "firing", counting)
        monkeypatch.setattr(binding, "load", loading)

    def during(self, *call_args, **call_kwargs):
        before = len(self.asked)
        out = call(*call_args, **call_kwargs)
        return out, self.asked[before:]


@pytest.fixture(autouse=True)
def fresh_realm():
    legislation._state.update(codex=legislation.UNKNOWN, box=None, failing=False)
    localtime.use("UTC")
    yield
    legislation.load(None)


@pytest.fixture
def agora():
    """Agora with Bob as Finance treasurer and an open FY2026: the departments."""
    return setup_finance()


@pytest.fixture
def requests(monkeypatch):
    return Requests(monkeypatch)


# ── The facts ────────────────────────────────────────────────────────────────────────────────────────────────────


def test_the_fact_schema_the_realm_bundles_is_one_the_library_reads():
    from ggg_facts import FACTS

    schema = FactSchema(FACTS)
    taxes = schema.actions["tax_policy_propose.taxes"]
    assert sorted(taxes.facts) == ["amount", "code", "kind", "rate", "subject"]  # TaxEntry.facts is a Value: no fact
    assert (taxes.facts["rate"].type, taxes.facts["rate"].optional, taxes.facts["rate"].range) == ("Long", True, (0, 2**63 - 1))  # a Rate is above 100 % at will: a 64-bit integer bounds it
    assert taxes.also == ("tax_policy_draft.taxes",)
    assert schema.actions["tax_policy_draft.taxes"].shape() == taxes.shape()
    revenue = schema.actions["budget_propose"].facts["revenue"]  # derived by the realm, so a fact like any other
    assert (revenue.type, revenue.optional) == ("Long", False)
    assert schema.actions["procedure_define"].facts["decision_deadline"].type == "Period"
    assert "proposal_create" in schema.actions and "document_share" in schema.actions
    basis = schema.actions["document_share"].facts["basis"]  # §5.4's `F.basis.is_none()`
    assert (basis.type, basis.optional) == ("Record", True) and "facts" not in schema.actions["tax_policy_draft.taxes"].facts


def test_facts_are_values_a_forbid_compares():
    assert forbids.fact_value("String", {"Cast": None}, "x") == "Cast"  # a variant's tag
    assert forbids.fact_value("Set<String>", ["b", "a", "b"], "x") == ["a", "b"]
    assert forbids.fact_value("Period", {"count": 3, "unit": {"Month": None}}, "x") == {"count": 3, "unit": "Month"}
    assert forbids.fact_value("Record", {"legal_basis": "consent"}, "x") == {}  # a forbid only tests that it is there
    for kind, value in (("Long", True), ("Long", 2**63), ("Long", "5"), ("Bool", 1), ("String", 5), ("Set<String>", "ab"), ("Record", "x")):
        with pytest.raises(Fail):
            forbids.fact_value(kind, value, "x")


OPERATIONS = {"tax_policy_propose", "tax_policy_draft", "codex_revert", "a"}


def bound(*actions):
    return SimpleNamespace(actions=actions)


def test_targets_name_the_actions_the_forbids_name_and_refuse_a_reserved_operation():
    two = bound("tax_policy_propose.taxes", "tax_policy_draft.taxes")
    assert forbids.targets([two], OPERATIONS, RESERVED) == {"tax_policy_draft": ["tax_policy_draft.taxes"],
                                                            "tax_policy_propose": ["tax_policy_propose.taxes"]}
    with pytest.raises(Fail, match="no chapter may forbid codex_revert"):
        forbids.targets([bound("codex_revert")], OPERATIONS, RESERVED)
    assert forbids.targets([], OPERATIONS, RESERVED) == {}


def test_a_forbid_reaches_no_further_than_the_operations_it_names():
    """The realm's own registry decides what an action is, not the sandbox."""
    for action in ("call", "x", "a.b.c", "a."):
        with pytest.raises(Fail, match="no operation of this realm"):
            forbids.targets([bound(action)], OPERATIONS, RESERVED)
    assert forbids.targets([bound("a.b")], OPERATIONS, RESERVED) == {"a": ["a.b"]}


def test_a_forbid_that_cannot_judge_the_facts_refuses():
    class Breaks:
        actions = ("a",)

        def evaluate(self, facts):
            raise LegislationError("no")

    assert forbids.firing([Breaks()], "a", {}) and forbids.firing([Breaks()], "b", {}) == []


def test_a_refusal_names_at_most_eight_of_the_forbids_that_fired():
    fired = [SimpleNamespace(id=f"x/{i}", legislation="" if i else "Art. 1") for i in range(20)]
    text = auth.refused_by(fired)
    assert text.startswith(": refused by x/0 (Art. 1), x/1, ") and text.count("x/") == 8


# ── What the legislation never sees ──────────────────────────────────────────────────────────────────────────────


def secret_rule(operation, expression, each=""):
    return ("from realms.legislation import F, above, forbid\nclass Realm(above('realm')):\n"
            f"    rule = forbid('{operation}', {expression}, {f'each={each!r}, ' if each else ''}legislation='x')\n")


def test_a_forbid_cannot_read_what_an_operation_keeps_from_the_legislation(agora):
    """realm_join's `code`, invite_create's `code` and request_decide's `reply` are text, so a forbid could compare them:
    their `secret=` keeps them out of the facts, and a forbid that names one is refused when the codex is built."""
    for operation, fact in (("realm_join", "code"), ("invite_create", "code"), ("request_decide", "reply")):
        chapters = {("x/town", "realm"): secret_rule(operation, f"F.{fact}.is_some()")}
        plan = {"realm": "x/town", "layers": ["x/town"], "calendars": [],
                "chapters": [{"source": s, "subject_matter": d, "sha256": store.checksum(t)} for (s, d), t in chapters.items()]}
        out = legislation.build(plan, {store.checksum(t): t for t in chapters.values()})
        assert out["errors"] and f"{operation} has no fact {fact}" in out["errors"][0], out["errors"]
    keys = {("x/town", "realm"): secret_rule("crypto_grant", "F.principal == 'x'", each="keys")}  # the list is secret
    out = legislation.build({"realm": "x/town", "layers": ["x/town"], "calendars": [], "chapters": [
        {"source": "x/town", "subject_matter": "realm", "sha256": store.checksum(keys[("x/town", "realm")])}]},
        {store.checksum(keys[("x/town", "realm")]): keys[("x/town", "realm")]})
    assert out["errors"] and "crypto_grant.keys" in out["errors"][0], out["errors"]


def test_a_forbid_on_an_operation_with_a_secret_reads_the_facts_that_are_left(agora, requests):
    codex_of({("x/town", "realm"): secret_rule("realm_join", "F.nickname.is_some() & (F.nickname == 'root')")})
    assert auth.live["forbids"]["types"]["realm_join"].keys() == {"nickname", "language", "home_zone"}
    out, asked = requests.during("realm_join", "dana", code="the invite code", nickname="root")
    assert "forbidden by the legislation" in out["error"]
    assert asked[-1] == ("realm_join", {"nickname": "root"})  # the code never reached the forbids
    _, asked = requests.during("realm_join", "dana", code="the invite code", nickname="dana")
    assert asked[-1] == ("realm_join", {"nickname": "dana"})  # asked, and not refused by this rule


# ── Draft and propose ────────────────────────────────────────────────────────────────────────────────────────────


def test_an_entry_the_forbids_refuse_is_refused_at_draft_and_at_propose(agora):
    saved = ok("tax_policy_draft", "bob", **drafted(entry("ibi_urban", CAP + 1)))["policy"]  # before the legislation
    valencia()
    assert "forbidden by the legislation: taxes[0]: refused by eu/es/tax/ibi_urban_cap" in denied(
        "tax_policy_propose", "bob", policy=saved)
    assert TaxPolicy[saved].status == "draft"
    # a proposal that carries the adoption is refused when it is filed, before any vote, and again if it were not
    files = denied("proposal_create", "bob", title="adopt", action={"op": "tax_policy_propose", "args": {"policy": saved}})
    assert "tax_policy_propose is forbidden by the legislation: taxes[0]: refused by eu/es/tax/ibi_urban_cap" in files
    assert Proposal.count() == 0
    for refused, by in ((entry("ibi_urban", CAP + 1), "eu/es/tax/ibi_urban_cap (TRLRHL Art. 72.3)"),
                        (entry("ibi_urban"), "eu/es/tax/ibi_rate_required (TRLRHL Art. 72)"),
                        (entry("ibi_urban", 399_999), "eu/es/tax/ibi_urban_range (TRLRHL Art. 72.1, 72.3)"),
                        (entry("ibi_rustic"), "eu/es/tax/ibi_rate_required (TRLRHL Art. 72)")):
        message = denied("tax_policy_draft", "bob", **drafted(entry("water", 5), refused))
        assert f"forbidden by the legislation: taxes[1]: refused by {by}" in message  # the forbid that fired, no other
    assert TaxPolicy.count() == 1  # nothing was saved


def test_an_entry_within_the_cap_is_saved_and_adopted(agora):
    valencia()
    policy = ok("tax_policy_draft", "bob", **drafted(entry("ibi_urban", CAP), entry("water", 5)))["policy"]
    assert ok("tax_policy_propose", "bob", policy=policy)["status"] == "adopted"


def test_the_cap_follows_the_realms_settings(agora):
    codex_of({(SPAIN, "tax"): SPAIN_TAX, (VALENCIA, "tax"): "from realms.legislation import above\n"
              "class Tax(above('tax')):\n    capital = True\n"})  # a capital without public transport
    assert "taxes[0]" in denied("tax_policy_draft", "bob", **drafted(entry("ibi_urban", 1_170_001)))
    ok("tax_policy_draft", "bob", **drafted(entry("ibi_urban", 1_170_000)))


def test_one_request_asks_each_element_on_the_action_of_its_list(agora, requests):
    valencia()
    out, asked = requests.during("tax_policy_draft", "bob", **drafted(entry("ibi_urban", CAP), entry("water", 5)))
    assert out["ok"]
    assert asked == [("tax_policy_draft.taxes", {"code": "ibi_urban", "kind": "tax", "subject": "Land", "rate": CAP}),
                     ("tax_policy_draft.taxes", {"code": "water", "kind": "tax", "subject": "Land", "rate": 5})]
    policy = out["policy"]
    out, asked = requests.during("tax_policy_propose", "bob", policy=policy)
    assert [action for action, _ in asked] == ["tax_policy_propose.taxes", "tax_policy_propose.taxes"]
    assert asked[0][1]["code"] == "ibi_urban" and asked[1][1]["rate"] == 5  # the saved policy's entries


def test_an_operation_no_forbid_names_asks_the_forbids_nothing(agora, requests):
    valencia()
    out, asked = requests.during("user_list", "bob")
    assert out["ok"] and asked == []


# ── In force once, until the codex goes ──────────────────────────────────────────────────────────────────────────


def test_the_forbids_are_rebuilt_once_when_the_codex_becomes_the_running_one(agora, requests):
    codex = valencia()
    assert len(requests.loads) == 1 and "ibi_urban_cap" in str(requests.loads[0])
    for rate in (CAP, CAP + 1, CAP):
        call("tax_policy_draft", "bob", **drafted(entry("ibi_urban", rate)))
    assert len(requests.loads) == 1  # decisions reuse the forbids in force
    codex_of({(SPAIN, "tax"): SPAIN_TAX}, previous=codex.id)  # other forbids are rebuilt, once
    assert len(requests.loads) == 2


def test_a_realm_without_a_layered_codex_asks_and_loads_as_it_did(agora, requests):
    assert auth.live == {"forbids": None, "unloaded": frozenset()}
    out, asked = requests.during("tax_policy_draft", "bob", **drafted(entry("ibi_urban", CAP + 1)))
    assert out["ok"] and asked == []
    assert requests.loads == []


def test_a_codex_whose_legislation_forbids_nothing_rebuilds_nothing(agora, requests):
    codex_of({("x/town", "procedure"): "from realms.legislation import above\nclass Procedure(above('procedure')):\n    pass\n"})
    assert auth.live["forbids"] is None and requests.loads == []


def test_a_codex_that_goes_takes_its_forbids_with_it(agora, requests):
    valencia()
    assert auth.live["forbids"] is not None
    legislation.load(None)
    assert auth.live["forbids"] is None
    assert ok("tax_policy_draft", "bob", **drafted(entry("ibi_urban", CAP + 1)))["policy"]


def refuses(items, schema):
    raise LegislationError("no")


def test_a_codex_the_realms_checks_refuse_does_not_load_and_the_running_one_stays(agora, monkeypatch):
    first = valencia()
    running = auth.live["forbids"]
    monkeypatch.setattr(binding, "load", refuses)
    other = layered({(SPAIN, "tax"): SPAIN_TAX}, layers=[SPAIN])
    with pytest.raises(Fail, match="does not fit GGG's fact schema: no"):
        legislation.load(other)
    assert auth.live["forbids"] is running and legislation._state["codex"] == first.id


def test_a_sandbox_that_fails_binding_the_forbids_does_not_load_the_codex(agora, monkeypatch):
    first = valencia()
    running = auth.live["forbids"]
    call_in_box = sandbox.Resident.call

    def fails_on_forbids(self, fn, **kwargs):
        if fn == "forbids":
            raise RuntimeError("BudgetExceeded")
        return call_in_box(self, fn, **kwargs)

    monkeypatch.setattr(sandbox.Resident, "call", fails_on_forbids)
    with pytest.raises(Fail, match="the codex does not load: BudgetExceeded"):
        legislation.load(layered({(SPAIN, "tax"): SPAIN_TAX}, layers=[SPAIN]))
    assert auth.live["forbids"] is running and legislation._state["codex"] == first.id


def test_build_checks_the_forbids_without_replacing_the_running_ones(agora, monkeypatch):
    valencia()
    running = dict(auth.live)
    chapters = {(SPAIN, "tax"): SPAIN_TAX}
    sources = {store.checksum(t): t for t in chapters.values()}
    plan = {"realm": SPAIN, "layers": [SPAIN], "calendars": [],
            "chapters": [{"source": s, "subject_matter": d, "sha256": store.checksum(t)} for (s, d), t in chapters.items()]}
    out = legislation.build(plan, sources)
    assert out["errors"] == [] and "@id('eu/es/tax/ibi_rate_required')" in out["forbids"]
    assert auth.live == running
    monkeypatch.setattr(binding, "load", refuses)
    assert legislation.build(plan, sources)["errors"] == ["a forbid does not fit GGG's fact schema: no"]


# ── Facts the operation derives, and the replay ──────────────────────────────────────────────────────────────────


def test_a_forbid_reads_the_facts_the_operation_derives(agora, requests):
    codex_of({("x/town", "treasury"): BUDGET_CAP})
    draft("ROADS", "capital", 600)
    draft("ROADS", "upkeep", 700)
    out, asked = requests.during("budget_propose", "bob", fund="ROADS", period="FY2026")
    assert "forbidden by the legislation: its arguments: refused by x/town/treasury/expense_cap (a budget spends at most 1000)" \
        in out["error"]
    assert asked[-1] == ("budget_propose", {"period": "FY2026", "fund": "ROADS", "expense": 1300, "revenue": 0})
    assert {b.status for b in rows(Budget)} == {"draft"}  # nothing was adopted
    draft("ROOT", "salaries", 500)
    assert ok("budget_propose", "bob", fund="ROOT", period="FY2026")["expense"] == 500
    assert requests.asked[-1] == ("budget_propose", {"period": "FY2026", "fund": "ROOT", "expense": 500, "revenue": 0})


def test_a_proposal_that_carries_a_call_the_forbids_refuse_is_refused_at_filing_and_fixes_nothing(agora):
    """proposal_create files the action it carries as a governed call files its own: the forbids are asked first, so a
    proposal that could only fail is never put to the vote, and the lines it would fix stay drafts."""
    codex_of({("x/town", "treasury"): BUDGET_CAP})
    lines = [draft("ROADS", "capital", 900), draft("ROADS", "upkeep", 600)]
    message = denied("proposal_create", "carla", title="Roads budget", department="Infrastructure",
                     action={"op": "budget_propose", "args": {"fund": "ROADS", "period": "FY2026"}})
    assert "budget_propose is forbidden by the legislation: its arguments: refused by x/town/treasury/expense_cap" in message
    assert Proposal.count() == 0 and [(Budget[b].status, Budget[b].proposal) for b in lines] == [("draft", ""), ("draft", "")]
    cheaper = draft("ROOT", "salaries", 500)  # another fund's lines, within the cap, are filed
    filed = ok("proposal_create", "bob", title="Salaries", action={"op": "budget_propose",
                                                                     "args": {"fund": "ROOT", "period": "FY2026"}})
    assert Budget[cheaper].status == "proposed" and Budget[cheaper].proposal == filed["proposal"]


def test_a_forbid_installed_between_filing_and_execution_refuses_the_execution_and_frees_the_lines(agora):
    lines = [draft("ROADS", "capital", 900), draft("ROADS", "upkeep", 600)]
    filed = file_roads_budget()
    draft("ROADS", "extra", 100)  # a draft after the filing: the next proposal's
    assert [Budget[b].status for b in lines] == ["proposed", "proposed"]
    codex_of({("x/town", "treasury"): BUDGET_CAP})  # the legislation changes while the vote is open
    vote(filed, "carla")
    p = Proposal[filed]
    assert p.status == "failed"
    assert "forbidden by the legislation: its arguments" in p.result["error"] and p.result["denied"]
    # the derived totals at the replay are those of the lines the proposal fixed (1500), not of the drafts (100)
    assert [(Budget[b].status, Budget[b].proposal) for b in lines] == [("draft", ""), ("draft", "")]


def test_a_replay_the_forbids_allow_runs_and_a_legacy_realms_replay_is_untouched(agora, requests):
    draft("ROADS", "capital", 300)
    filed = file_roads_budget()
    vote(filed, "carla")
    assert Proposal[filed].status == "executed"  # no layered codex: the replay asks the forbids nothing
    assert requests.asked == [] and auth.live["forbids"] is None

    draft("ROADS", "capital", 200)
    codex_of({("x/town", "treasury"): BUDGET_CAP})
    second = file_roads_budget()
    before = len(requests.asked)
    vote(second, "carla")
    assert Proposal[second].status == "executed"
    replay = requests.asked[before:]
    assert ("budget_propose", {"period": "FY2026", "fund": "ROADS", "expense": 200, "revenue": 0}) in replay


# ── Who the call acts for, and the proposal a governed call files ────────────────────────────────────────────────

DELEGATES = """
from realms.legislation import F, above, forbid

class LocalRegime(above("local_regime")):
    no_delegate_votes = forbid("proposal_vote", F.on_behalf_of.is_some(), legislation="members vote themselves")
"""
FILINGS = """
from realms.legislation import F, above, forbid

class LocalRegime(above("local_regime")):
    no_infrastructure_filings = forbid("proposal_create", F.department.is_some() & (F.department == "Infrastructure"),
                                       legislation="Infrastructure files nothing")
"""


def test_a_forbid_reads_the_principal_a_call_acts_for(agora):
    """`on_behalf_of` is one of the operation's arguments as GGG defines them: a rule can refuse a delegate's vote."""
    codex_of({("x/town", "local_regime"): DELEGATES})
    motion = ok("proposal_create", "alice", title="a motion")["proposal"]
    ok("delegation_grant", "alice", delegate="claude-conn", operations=["proposal.vote"], expires_in=86400)
    message = denied("proposal_vote", "claude-conn", proposal=motion, choice="yes", on_behalf_of="alice")
    assert "proposal_vote is forbidden by the legislation: its arguments: refused by " \
           "x/town/local_regime/no_delegate_votes (members vote themselves)" in message
    ok("proposal_vote", "alice", proposal=motion, choice="yes")  # her own vote is her own
    another = ok("proposal_create", "alice", title="another motion")["proposal"]
    ok("proposal_vote", "alice", proposal=another, choice="yes", on_behalf_of="alice")  # a claim of oneself is none


def test_a_governed_call_that_becomes_a_proposal_meets_the_forbids_of_proposal_create(agora):
    lines = [draft("ROADS", "capital", 300)]
    infrastructure_decides(agora)  # a vote is needed: bob's call would file a proposal of Infrastructure's
    codex_of({("x/town", "local_regime"): FILINGS})
    message = denied("budget_propose", "bob", fund="ROADS", period="FY2026")
    assert "proposal_create is forbidden by the legislation: its arguments: refused by " \
           "x/town/local_regime/no_infrastructure_filings" in message
    assert Proposal.count() == 0 and Budget[lines[0]].status == "draft"  # nothing was filed, nothing fixed
    root = draft("ROOT", "salaries", 500)  # the realm's own budget is decided directly: no proposal, no forbid
    assert "proposal" not in ok("budget_propose", "bob", fund="ROOT", period="FY2026")
    assert Budget[root].status == "adopted"


LOW_THRESHOLD = """
from realms.legislation import F, above, forbid

class LocalRegime(above("local_regime")):
    low_threshold = forbid("governance_update", F.voting_threshold.is_some() & (F.voting_threshold > 55000000),
                           legislation="at most 55 %")
"""


def test_a_federal_vote_that_carries_a_call_the_forbids_refuse_is_refused_when_proposed(agora):
    codex_of({("x/town", "local_regime"): LOW_THRESHOLD})
    action = {"op": "governance_update", "args": {"voting_threshold": 60_000_000}}
    message = denied("federal_vote_propose", "bob", title="Adopt", action=action)
    assert "governance_update is forbidden by the legislation: its arguments: refused by x/town/local_regime/low_threshold" \
        in message
    assert FederalVote.count() == 0
    action["args"]["voting_threshold"] = 50_000_000
    assert ok("federal_vote_propose", "bob", title="Adopt", action=action)["vote"]


NO_BLOCKED_FEDERAL_VOTE = LOW_THRESHOLD + """
    no_blocked = forbid("federal_vote_propose", F.title == "blocked", legislation="no vote titled blocked")
"""


def test_a_federal_vote_a_quarter_passes_on_is_asked_the_capitals_forbids(agora):
    from test_quarters import reply

    ok("quarter_register", "ctl", quarter="north", name="North")
    ok("quarter_report", "north", population=0)
    reply("north", "federation_message", proposal="P-1", voters=1)
    codex_of({("x/town", "local_regime"): NO_BLOCKED_FEDERAL_VOTE})
    action = {"op": "governance_update", "args": {"voting_threshold": 60_000_000}, "title": "Adopt"}

    def passed_on(action):
        return call("federation_message", "north", topic="federal_vote.propose", body={"action": action, "proposer": "zoe"})

    assert "refused by x/town/local_regime/low_threshold" in passed_on(action)["error"]
    allowed = {**action, "args": {"voting_threshold": 50_000_000}}
    assert "refused by x/town/local_regime/no_blocked" in passed_on({**allowed, "title": "blocked"})["error"]
    assert FederalVote.count() == 0
    assert passed_on(allowed)["vote"] == "FV-1"


NO_MEMBER_REALMS_VOTE = LOW_THRESHOLD + """
    no_member_realms = forbid("federal_vote_propose", F.voters.is_some() & (F.voters == "MemberRealms"),
                              legislation="no vote of the member realms")
"""


def test_the_voters_a_quarter_names_are_among_the_facts_the_capitals_forbids_see_and_must_be_known(agora):
    from test_quarters import reply

    ok("quarter_register", "ctl", quarter="north", name="North")
    ok("quarter_report", "north", population=0)
    reply("north", "federation_message", proposal="P-1", voters=1)
    codex_of({("x/town", "local_regime"): NO_MEMBER_REALMS_VOTE})
    action = {"op": "governance_update", "args": {"voting_threshold": 50_000_000}, "title": "Adopt"}

    def passed_on(**voters):
        return call("federation_message", "north", topic="federal_vote.propose",
                    body={"action": action, "proposer": "zoe", **voters})

    assert "refused by x/town/local_regime/no_member_realms" in passed_on(voters="member_realms")["error"]
    assert "voters is quarters or member_realms" in passed_on(voters="everyone")["error"]
    assert FederalVote.count() == 0
    assert passed_on(voters="quarters")["vote"] == "FV-1"


# ── What the realm will load, and what it can say ────────────────────────────────────────────────────────────────

def tampered(monkeypatch, change):
    call_in_box = sandbox.Resident.call

    def doctors(self, fn, **kwargs):
        reply = call_in_box(self, fn, **kwargs)
        if fn == "forbids" and reply.get("forbids"):
            change(reply["forbids"])
        return reply

    monkeypatch.setattr(sandbox.Resident, "call", doctors)


@pytest.mark.parametrize("change, why", [
    (lambda items: items[0].update(action="call"), "names 'call', which has no facts"),
    (lambda items: items[0].update(action=[]), "names [], which has no facts"),
    (lambda items: items[0].update(action="codex_revert", expression=["literal", True]), "no chapter may forbid"),
    (lambda items: items[0].update(permit=True), "a forbid is {id"),
    (lambda items: items[0].update(expression=["permit"]), "is not a node"),
    (lambda items: items[0].update(expression=["fact", "code"]), "is a condition"),
    (lambda items: items[0].update(expression=["not", ["fact", "nowhere"]]), "has no fact nowhere"),
    (lambda items: items[0]["settings"].update(capital=False), "the settings its tree reads"),
    (lambda items: items.append(dict(items[0])), "share the id"),
    (lambda items: items[0].update(id=""), "a forbid's id is text"),
    (lambda items: items.__setitem__(0, "permit (principal, action, resource);"), "a forbid is {id"),
], ids=["call", "list-action", "reserved", "field", "tag", "not-a-condition", "unknown-fact", "settings", "same-id", "id",
        "text"])
def test_a_codex_whose_sandbox_hands_over_forbids_the_realm_does_not_check_is_not_loaded_nor_built(
        agora, monkeypatch, change, why):
    first = valencia()
    running = dict(auth.live)
    tampered(monkeypatch, change)
    with pytest.raises(Fail, match=re.escape(why)):
        legislation.load(layered({(SPAIN, "tax"): SPAIN_TAX}, layers=[SPAIN]))
    chapters = {(SPAIN, "tax"): SPAIN_TAX}
    plan = {"realm": SPAIN, "layers": [SPAIN], "calendars": [],
            "chapters": [{"source": s, "subject_matter": d, "sha256": store.checksum(t)} for (s, d), t in chapters.items()]}
    built = legislation.build(plan, {store.checksum(t): t for t in chapters.values()})
    assert built["forbids"] is None and any(why in e for e in built["errors"]), built["errors"]
    assert auth.live == running and legislation._state["codex"] == first.id


def test_the_sandbox_hands_over_forbids_and_the_realm_reads_the_fact_types_itself(agora, monkeypatch):
    """What the realm checks the codex's forbids against, and builds its requests from, is its own: a reply that
    carries a schema or fact types of its own changes nothing."""
    row = valencia()
    types = auth.live["forbids"]["types"]
    legislation.load(None)
    call_in_box = sandbox.Resident.call

    def doctors(self, fn, **kwargs):
        reply = call_in_box(self, fn, **kwargs)
        if fn == "forbids":
            reply["schema"] = {"tax_policy_draft.taxes": {"facts": {}}}
            reply["facts"] = {action: {fact: ["Bool", True] for fact in facts} for action, facts in types.items()}
        return reply

    monkeypatch.setattr(sandbox.Resident, "call", doctors)
    legislation.load(row)
    assert auth.live["forbids"]["types"] == types
    plan = {"realm": SPAIN, "layers": [SPAIN], "calendars": [], "chapters": [
        {"source": SPAIN, "subject_matter": "tax", "sha256": store.checksum(SPAIN_TAX)}]}
    assert legislation.build(plan, {store.checksum(SPAIN_TAX): SPAIN_TAX})["errors"] == []
    assert "forbidden by the legislation" in denied("tax_policy_draft", "bob", **drafted(entry("ibi_urban", CAP + 1)))


def test_the_fact_types_the_realm_reads_are_ggg_facts_of_the_actions_named(agora):
    from core.legislation_sandbox import readable
    from ggg_facts import FACTS

    valencia()
    named = sorted(action for actions in auth.live["forbids"]["targeted"].values() for action in actions)
    assert named == ["tax_policy_draft.taxes", "tax_policy_propose.taxes"]
    whole = FactSchema(readable(FACTS, legislation._secrets()))
    assert auth.live["forbids"]["types"] == {a: {n: [f.type, f.optional] for n, f in whole.actions[a].facts.items()}
                                             for a in named}


# ── A codex that does not load, and the lists the forbids judge ──────────────────────────────────────────────────

READS = """
from realms.legislation import F, above, forbid

class Realm(above("realm")):
    no_big_pages = forbid("user_list", F.limit.is_some() & (F.limit > 100), legislation="pages of at most 100")
"""


def test_while_a_codex_does_not_load_a_read_its_forbids_would_judge_is_refused(agora, monkeypatch):
    row = codex_of({(SPAIN, "tax"): SPAIN_TAX, ("x/town", "realm"): READS})
    assert row.forbids == ["tax_policy_draft", "tax_policy_propose", "user_list"]  # kept for the day it does not load
    assert "forbidden by the legislation" in denied("user_list", "dana", limit=101)
    ok("user_list", "dana", limit=100)
    # an upgrade empties the heap, and the codex no longer loads
    legislation._state.update(codex=legislation.UNKNOWN, box=None, failing=False)
    auth.use_forbids(None)

    def boom(plan, texts):
        raise Fail("the library no longer compiles")

    with monkeypatch.context() as m:
        m.setattr(legislation, "_spawn", boom)
        legislation.warm()
        assert "which does not load" in denied("user_list", "dana")  # a read, with no argument that would be refused
        assert "which does not load" in denied("tax_policy_draft", "bob", **drafted(entry("water", 5)))
        ok("codex_status", "ctl")  # what no forbid names still reads
        assert "does not load" not in call("codex_revert", "ctl").get("error", "")  # and a revert is how it ends
    legislation.warm()  # the library compiles again
    ok("user_list", "dana", limit=100)
    assert "forbidden by the legislation" in denied("user_list", "dana", limit=101)


def test_a_list_of_more_than_500_elements_is_refused_where_it_is_given(agora, monkeypatch):
    codex_of({(SPAIN, "tax"): SPAIN_TAX})
    many = [entry(f"tax{i}", 5) for i in range(501)]
    refused = call("tax_policy_draft", "bob", **drafted(*many))
    assert refused["kind"] == "invalid_argument" and "has 501 elements" in refused["error"]
    assert TaxPolicy.count() == 0
    saved = TaxPolicy(id="TAX-POLICY-9", status="draft", document={"symbol": "REALM"}, taxes=many).id  # drafted before
    refused = call("tax_policy_propose", "bob", policy=saved)
    assert refused["kind"] == "invalid_argument" and "has 501 elements" in refused["error"]
    assert forbids.MAX_ELEMENTS == 500
    monkeypatch.setattr(forbids, "MAX_ELEMENTS", 3)  # the limit itself, without 500 requests
    assert "has 4 elements" in denied("tax_policy_draft", "bob", **drafted(*many[:4]))
    assert ok("tax_policy_draft", "bob", **drafted(*many[:3]))["policy"]


NO_ACCOUNTS = """
from realms.legislation import F, above, forbid

class LocalRegime(above("local_regime")):
    no_accounts = forbid("payment_account_add", F.symbol.is_some() & (F.symbol == "REALM"),
                              legislation="no account in REALM")
"""


def test_a_forbid_refuses_a_pending_action_when_it_is_prepared_and_when_it_is_approved(agora):
    from test_pending_actions import ACCOUNT, approved, file, grant

    grant("payout")
    accounts = PaymentAccount.count()
    waiting = file()  # prepared before the forbid exists
    codex_of({("x/town", "local_regime"): NO_ACCOUNTS})
    message = denied("payment_account_add", "claude-conn", on_behalf_of="alice", **ACCOUNT)
    assert "payment_account_add is forbidden by the legislation: its arguments: refused by " \
           "x/town/local_regime/no_accounts (no account in REALM)" in message
    assert PendingAction.count() == 1  # a forbidden action is never prepared
    done = approved(waiting)  # the approval runs the call as the member, and the forbid holds then too
    assert done["status"] == "failed" and "refused by x/town/local_regime/no_accounts" in done["result"]["error"]
    assert PaymentAccount.count() == accounts


def test_a_pending_action_that_carries_a_call_the_forbids_refuse_is_never_prepared(agora):
    """A delegate's proposal_create with an action, and its federal_vote_propose, ask the member each time; the call they
    carry meets the forbids when they are prepared, so the member is never asked to approve what could only fail."""
    from test_pending_actions import grant

    lines = [draft("ROADS", "capital", 900), draft("ROADS", "upkeep", 600), draft("ROOT", "salaries", 500)]
    codex_of({("x/town", "treasury"): BUDGET_CAP, ("x/town", "local_regime"): LOW_THRESHOLD})
    grant("propose")
    for name, args, carried in (
        ("proposal_create", dict(title="Roads"), {"op": "budget_propose", "args": {"fund": "ROADS", "period": "FY2026"}}),
        ("federal_vote_propose", dict(title="Adopt"), {"op": "governance_update", "args": {"voting_threshold": 60_000_000}}),
    ):
        message = denied(name, "claude-conn", on_behalf_of="alice", action=carried, **args)
        assert f"{carried['op']} is forbidden by the legislation" in message and PendingAction.count() == 0
    assert [Budget[b].status for b in lines] == ["draft", "draft", "draft"]
    for name, args, carried in (
        ("proposal_create", dict(title="Salaries"), {"op": "budget_propose", "args": {"fund": "ROOT", "period": "FY2026"}}),
        ("federal_vote_propose", dict(title="Adopt"), {"op": "governance_update", "args": {"voting_threshold": 50_000_000}}),
    ):
        assert ok(name, "claude-conn", on_behalf_of="alice", action=carried, **args)["pending"]
    assert PendingAction.count() == 2


def test_an_approved_call_states_the_member_it_acts_for(agora, monkeypatch):
    """The call a delegate prepares and the member approves is the delegate's: its facts name the member as
    `on_behalf_of` when it is prepared and when it is approved, and the member's own call names no one."""
    from test_pending_actions import approved, grant

    monkeypatch.setitem(op.ops()["proposal_vote"], "tier", "confirm")  # no operation of this release has a fact to read
    motion = ok("proposal_create", "alice", title="a motion")["proposal"]
    grant("vote")
    waiting = ok("proposal_vote", "claude-conn", on_behalf_of="alice", proposal=motion, choice="yes")["pending"]
    codex_of({("x/town", "local_regime"): DELEGATES})
    message = denied("proposal_vote", "claude-conn", on_behalf_of="alice", proposal=motion, choice="yes")
    assert "refused by x/town/local_regime/no_delegate_votes" in message and PendingAction.count() == 1
    done = approved(waiting)
    assert done["status"] == "failed" and "refused by x/town/local_regime/no_delegate_votes" in done["result"]["error"]
    ok("proposal_vote", "alice", proposal=motion, choice="yes")  # her own vote is her own


PROPOSALS = """
from realms.legislation import F, above, forbid

class LocalRegime(above("local_regime")):
    no_blocked = forbid("proposal_create", F.title == "blocked", legislation="x")
    no_yes = forbid("proposal_vote", F.choice == "Yes", legislation="x")
"""


def test_a_reserved_operation_and_a_proposal_about_one_meet_no_forbid(agora, requests):
    """§10.4: no chapter's forbid runs on a reserved operation, nor on the proposal_create, the vote or the execution
    of a proposal whose action is one. The same forbids on proposal_create and proposal_vote hold for any other."""
    earlier = layered({(SPAIN, "tax"): SPAIN_TAX}, layers=[SPAIN], status="inactive")
    codex_of({("x/town", "local_regime"): PROPOSALS, (SPAIN, "tax"): SPAIN_TAX}, previous=earlier.id)
    assert set(auth.live["forbids"]["targeted"]) >= {"proposal_create", "proposal_vote"}
    assert "forbidden by the legislation" in denied("proposal_create", "alice", title="blocked")
    other = ok("proposal_create", "alice", title="a motion")["proposal"]
    assert "forbidden by the legislation" in denied("proposal_vote", "bob", proposal=other, choice="yes")

    revert = {"op": "codex_revert", "args": {"codex": earlier.id}}
    before = len(requests.asked)
    blocked = ok("proposal_create", "alice", title="blocked", action=revert)["proposal"]  # filing: no forbid
    assert requests.asked[before:] == []
    for voter in world.PEOPLE:  # voting and executing: none either
        call("proposal_vote", voter, proposal=blocked, choice="yes")
    assert Proposal[blocked].status in ("executed", "failed")
    assert requests.asked[before:] == []
    out, asked = requests.during("codex_revert", "ctl")  # the operation itself
    assert asked == [] and out["kind"] != "forbidden"
