"""Our codices (realms-codices: agora, dominion, syntropia) on the realm: who decides once a realm has launched.

What each codex promises: an officer alone files a proposal and changes nothing; the vote that follows carries it out.
The root department decides by a vote of the whole realm, every department by more than one of its seats, and a small
realm still decides: with one founder, with three members, and with seats still empty. Everyday work stays one person's.
"""

import pytest

import fake_chain
import world
from api import orgs, setup
from core import auth
from core.op import direct
from core.ratio import PERCENT
from ggg import Department, Member, Proposal, Realm, Token, Transfer, User, UserProfile
from kit import denied, fire_timers, later, ok, rows
from test_codex import package

CODICES = ("agora", "dominion", "syntropia")
SEEDED = ("agora", "syntropia")  # the two that seed departments and seats
REGISTRAR = {"agora": "government.minister", "syntropia": "citizenship-identity.registrar"}  # edits a member alone
# A department with a fund of its own whose officers pay from it, that fund, and an officer's seat there.
PAYING = {"agora": ("Economy", "DEPT-ECONOMY", "economy.tax_officer"),
          "syntropia": ("Social Security", "DEPT-SOC", "social-security.benefits_officer")}
ELSEWHERE = {"agora": "government.minister", "syntropia": "economy.treasurer"}  # who also pays, from another department
LEGISLATOR = {"agora": "parliament.representative", "syntropia": "congress.congress_member"}
VOTES_TOGETHER = ("agora", "syntropia")  # from the launch on, a root that one person decides for goes to a vote
LEDGER = "realm-ledger"
FOUNDER = "frank"
PAYEE = "zoe"
DAY = 86_400


# ---- a realm of one of our codices


def founded(codex):
    """A realm in setup with ``codex`` installed by its founder, whom the host makes an administrator too: the tests seat people
    in setup as them."""
    setup.start()
    Realm["1"].require_marketplace_approval = False  # the package is sent inline, as in test_codex
    Token["REALM"] or Token(id="REALM", ledger=LEDGER, indexer="realm-indexer", decimals=8, fee=10)
    ok("setup_step", "ctl", step="install", network="ic", founder=FOUNDER)
    User[FOUNDER].profiles = list(User[FOUNDER].profiles) + [UserProfile["admin"]]
    ok("setup_step", FOUNDER, step="realm", name=codex.title())
    return ok("codex_install", FOUNDER, **package(codex))


def members(*names):
    for name in names:
        world.person(name)


def seat(name, position):
    """``name`` joins and the founder seats them in ``position`` (the seed's key: department.title). In setup an
    understaffed department's seat is the root's to fill, and the root decides directly until the launch."""
    members(name)
    ok("appoint", FOUNDER, position=position, user=name)


def fund_root(payer=PAYEE, amount=1_000_000):
    """``amount`` paid into the General fund, by an invoice the founder issues and ``payer``, a member, pays."""
    billed = amount + Token["REALM"].fee
    invoice = ok("invoice_create", FOUNDER, payer="User:" + payer, amount=billed,
                 items=[{"concept": "fee", "amount": billed}], reason="registration")["invoice"]
    fake_chain.state["replies"][(LEDGER, "icrc1_balance_of")] = f"({billed:_} : nat)"
    assert ok("invoice_check", payer, invoice=invoice)["status"] == "paid"
    fake_chain.state["replies"][(LEDGER, "icrc1_transfer")] = "(variant { Ok = 7 : nat })"


def fund_department(fund, amount=50_000):
    """``amount`` paid into a department's ``fund`` during setup, where the root decides directly: the treasury books
    one invoice payment there, then books into the General fund again."""
    ok("treasury_configure", FOUNDER, config={"source_fund": fund})
    fund_root(amount=amount)
    ok("treasury_configure", FOUNDER, config={"source_fund": "ROOT"})


def launched(codex, *people):
    """``codex`` installed and launched by its founder, with ``people`` as members and the General fund paid in."""
    founded(codex)
    members(PAYEE, *people)
    fund_root()
    return ok("setup_launch", FOUNDER)


def filed(reply, department):
    """The proposal a call filed in ``department`` instead of acting."""
    assert reply.get("requires_vote"), reply
    proposal = Proposal[reply["proposal"]]
    assert proposal.department.id == department and proposal.status == "voting", proposal.status
    return proposal.id


def everyone_votes(proposal, choice="yes"):
    """Every active member votes; the last vote ends a realm-wide vote."""
    for m in rows(Member):
        if m.status == "active" and Proposal[proposal].status == "voting":
            ok("proposal_vote", m.id, proposal=proposal, choice=choice)
    return Proposal[proposal]


def pay(caller, fund, amount=1_000):
    return ok("transfer_create", caller, fund=fund, to=PAYEE, amount=amount)


def paid():
    return [t for t in rows(Transfer) if t.status == "completed"]


# ---- setup to launch


@pytest.mark.parametrize("codex", CODICES)
def test_the_codex_decides_the_root_policy_and_the_quorum_so_its_realm_launches(codex):
    out = founded(codex)
    assert orgs.policy_chosen_by(Department["Administration"]) == "codex" and out["policies"] == []
    assert orgs.shown_policy(Department["Administration"].policy) == "a majority of the votes cast, quorum 20 %"
    members(PAYEE)
    assert ok("setup_launch", FOUNDER)["status"] == "alpha"
    assert not direct(Department["Administration"]) and "all" in auth.permissions(FOUNDER)  # from their seat of the root
    assert [p.id for p in User[FOUNDER].profiles] == ["member"]
    assert ok("realm_configure", FOUNDER, welcome_message="Hello")["requires_vote"]  # where the members decide


@pytest.mark.parametrize("codex", SEEDED)
def test_every_department_decides_by_more_than_one_of_its_seats(codex):
    founded(codex)
    for d in Department.load_some(1, Department.max_id()):
        if not d.is_root:
            seats = sum(p.headcount for p in d.positions)
            assert 2 <= d.policy["m"] <= d.policy["n"] == seats, (d.id, d.policy, seats)
            assert orgs.policy_chosen_by(d) == "codex"


@pytest.mark.parametrize("codex", CODICES)
def test_the_root_keeps_voting_with_no_quorum(codex):
    """The root's policy is not one person's even when a vote takes its quorum, and the realm's, away."""
    launched(codex, "alice", "bob")
    no_quorum = {"m": 2, "n": 2, "threshold_of": "cast", "quorum": 0}
    p = filed(ok("department_set_policy", FOUNDER, department="Administration", **no_quorum), "Administration")
    assert everyone_votes(p).status == "executed"
    p = filed(ok("governance_update", FOUNDER, voting_quorum=0), "Administration")
    assert everyone_votes(p).status == "executed"
    assert Department["Administration"].policy["quorum"] == 0 and not direct(Department["Administration"])
    filed(pay(FOUNDER, "ROOT"), "Administration")


# ---- an officer alone files a proposal, and the vote carries it out


@pytest.mark.parametrize("codex", SEEDED)
def test_a_payment_from_the_general_fund_is_the_realms_vote(codex):
    founded(codex)
    seat("bob", PAYING[codex][2])
    members(PAYEE, "alice")
    fund_root()
    ok("setup_launch", FOUNDER)
    p = filed(pay("bob", "ROOT"), "Administration")
    assert paid() == []
    assert everyone_votes(p).status == "executed" and len(paid()) == 1


@pytest.mark.parametrize("codex", SEEDED)
def test_a_payment_from_a_department_fund_takes_a_majority_of_its_officers(codex):
    department, fund, officer = PAYING[codex]
    founded(codex)
    officers = ["bob", "dana", "carla"][:Department[department].policy["m"]]  # Agora's 3 of 5, Syntropia's 2 of 6
    for name in officers:
        seat(name, officer)
    seat("erin", ELSEWHERE[codex])
    members(PAYEE)
    fund_department(fund)
    ok("setup_launch", FOUNDER)
    p = filed(pay(officers[0], fund), department)
    assert Proposal[p].status == "voting"
    filed(pay("erin", fund), department)  # an officer elsewhere files there too
    for name in officers[:-1]:
        ok("proposal_vote", name, proposal=p, choice="yes")
        assert Proposal[p].status == "voting"
    ok("proposal_vote", officers[-1], proposal=p, choice="yes")
    assert Proposal[p].status == "executed"


@pytest.mark.parametrize("codex", SEEDED)
def test_changing_the_voting_rules_or_the_root_policy_is_the_realms_vote(codex):
    founded(codex)
    seat("alice", LEGISLATOR[codex])
    members(PAYEE, "bob")
    ok("setup_launch", FOUNDER)
    p = filed(ok("governance_update", "alice", voting_threshold=60 * PERCENT), "Administration")
    assert Realm["1"].manifest_data["governance"]["voting_threshold"] == 50 * PERCENT
    filed(ok("department_set_policy", "alice", department="Administration", m=1, n=1), "Administration")
    assert everyone_votes(p).status == "executed"
    assert Realm["1"].manifest_data["governance"]["voting_threshold"] == 60 * PERCENT


@pytest.mark.parametrize("codex", SEEDED)
def test_an_appointment_is_the_departments_vote_or_while_it_is_understaffed_the_realms(codex):
    founded(codex)
    seat("alice", LEGISLATOR[codex])
    members(PAYEE, "bob", "carla", "dana", "erin")
    ok("setup_launch", FOUNDER)
    officer = "economy.tax_officer" if codex == "agora" else "economy.finance_officer"
    # until Economy has as many holders as its majority asks (Agora's 3 of 5, Syntropia's 2 of 4), the realm decides
    joining = [("economy.treasurer", "alice")] + [(officer, n) for n in ("bob", "carla")][:Department["Economy"].policy["m"] - 1]
    for position, name in joining:
        p = filed(ok("appoint", "alice", position=position, user=name), "Administration")
        assert name not in orgs.holders(Department["Economy"])
        assert everyone_votes(p).status == "executed" and name in orgs.holders(Department["Economy"])
    holders = [name for _, name in joining]
    p = filed(ok("appoint", "alice", position=officer, user="erin"), "Economy")  # then Economy decides who joins it
    for name in holders[:-1]:
        ok("proposal_vote", name, proposal=p, choice="yes")
        assert "erin" not in orgs.holders(Department["Economy"])
    ok("proposal_vote", holders[-1], proposal=p, choice="yes")
    assert "erin" in orgs.holders(Department["Economy"])


@pytest.mark.parametrize("codex", CODICES)
def test_profiles_and_roles_are_the_realms_vote(codex):
    launched(codex, "alice")
    filed(ok("profile_edit", FOUNDER, profile="member", allowed_to=["realm.data_view"]), "Administration")
    filed(ok("role_assign", FOUNDER, user="alice", profile="admin"), "Administration")
    assert UserProfile["member"].allowed_to != ["realm.data_view"]
    assert "admin" not in [p.id for p in User["alice"].profiles]


def test_agora_government_adds_members_by_a_majority_of_its_seats_and_invites_no_one():
    founded("agora")
    ministers = ["carla", "dana", "erin"][:Department["Government"].policy["m"]]  # 3 of its 5 seats
    for name in ministers:
        seat(name, "government.minister")
    members(PAYEE)
    ok("setup_launch", FOUNDER)
    people = [{"user": f"citizen-{i}"} for i in range(3)]
    p = filed(ok("user_import", ministers[0], users=people, department="Government"), "Government")
    for name in ministers[:-1]:
        ok("proposal_vote", name, proposal=p, choice="yes")
        assert User["citizen-0"] is None
    ok("proposal_vote", ministers[-1], proposal=p, choice="yes")
    assert Proposal[p].status == "executed" and Member["citizen-2"].status == "active"
    filed(ok("user_add", ministers[0], user="citizen-9"), "Administration")  # without the department, the realm decides
    assert "invite.manage" in denied("invite_create", ministers[0], max_uses=500)


def test_syntropia_identity_officers_add_no_members():
    founded("syntropia")
    seat("carla", "citizenship-identity.kyc_officer")
    members(PAYEE)
    ok("setup_launch", FOUNDER)
    assert "user.add" in denied("user_import", "carla", users=[{"user": "x"}], department="Citizenship & Identity")
    assert "invite.manage" in denied("invite_create", "carla", max_uses=500)


# ---- day one


@pytest.mark.parametrize("codex", CODICES)
def test_one_founder_decides_alone_by_the_realms_vote(codex):
    founded(codex)
    fund_root(payer=FOUNDER)
    ok("setup_launch", FOUNDER)
    p = filed(pay(FOUNDER, "ROOT"), "Administration")
    ok("proposal_vote", FOUNDER, proposal=p, choice="yes")
    assert Proposal[p].status == "executed" and len(paid()) == 1


@pytest.mark.parametrize("codex", CODICES)
def test_with_three_members_a_proposal_waits_for_the_others_or_its_deadline(codex):
    launched(codex, "alice")  # with the founder and the payer, three members
    p = filed(pay(FOUNDER, "ROOT"), "Administration")
    ok("proposal_vote", FOUNDER, proposal=p, choice="yes")
    assert Proposal[p].status == "voting"  # the others have a week to vote
    later(7 * DAY + 1)
    fire_timers()
    assert Proposal[p].status == "executed"  # one vote of three meets the 20 % quorum
    q = filed(pay(FOUNDER, "ROOT"), "Administration")
    assert everyone_votes(q).status == "executed"  # once all have voted it ends at once


@pytest.mark.parametrize("codex", SEEDED)
def test_a_department_with_too_few_officers_is_decided_by_the_realm(codex):
    department, fund, officer = PAYING[codex]
    founded(codex)
    seat("bob", officer)
    members(PAYEE)
    fund_department(fund)
    ok("setup_launch", FOUNDER)
    stuck = filed(pay("bob", fund), department)  # one officer of the majority it needs
    action = {"op": "transfer_create", "args": {"fund": fund, "to": PAYEE, "amount": 1_000}}
    p = ok("proposal_create", "bob", title=f"Pay from {department}", action=action)["proposal"]
    assert Proposal[p].department.id == "Administration"
    assert everyone_votes(p).status == "executed" and Proposal[stuck].status == "voting"


@pytest.mark.parametrize("codex", SEEDED)
def test_everyday_work_stays_one_officers(codex):
    founded(codex)
    seat("carla", REGISTRAR[codex])
    members(PAYEE, "alice")
    ok("setup_launch", FOUNDER)
    assert ok("user_edit", "carla", user="alice", nickname="Alice B").get("requires_vote") is None
    assert User["alice"].nickname == "Alice B"


# ---- a realm that launched on an earlier version and votes the upgrade


def without_policies(codex):
    """``codex`` as its earlier version declared it: no policy for any department."""
    pkg = package(codex)
    manifest = pkg["manifest"]
    departments = []
    for d in (manifest.get("seed") or {}).get("departments", []):
        d = {k: v for k, v in d.items() if k != "policy"}
        departments.append(d)
    seed = {**manifest.get("seed", {}), "departments": departments}
    return {**pkg, "manifest": {**manifest, "version": "1.0.0", "seed": seed}}


def launched_on_the_earlier_version(codex, root_decided):
    """A realm launched on the earlier version: its founder decided the root's 1 of 1, as the launch now asks, or it
    launched before the launch asked and nobody decided it."""
    setup.start()
    Realm["1"].require_marketplace_approval = False
    Token["REALM"] or Token(id="REALM", ledger=LEDGER, indexer="realm-indexer", decimals=8, fee=10)
    ok("setup_step", "ctl", step="install", network="ic", founder=FOUNDER)
    User[FOUNDER].profiles = list(User[FOUNDER].profiles) + [UserProfile["admin"]]
    ok("setup_step", FOUNDER, step="realm", name=codex.title())
    ok("codex_install", FOUNDER, **without_policies(codex))
    ok("department_set_policy", FOUNDER, department="Administration", m=1, n=1)
    members("alice", "bob")
    ok("setup_launch", FOUNDER)
    # An earlier version left the root as its founder decided it; this one's stage hook puts it to a vote at the launch.
    orgs.set_policy(Department["Administration"], {"department": "Administration", "m": 1, "n": 1}, "governance")
    if not root_decided:
        orgs.choose(Department["Administration"], "")  # as a realm launched before the realm kept who chose it


def upgrade(codex):
    """The realm votes the new version in: one realm-wide proposal that carries codex_install."""
    action = {"op": "codex_install", "args": package(codex)}
    p = ok("proposal_create", "alice", title=f"Install {codex}", action=action)["proposal"]
    assert everyone_votes(p).status == "executed", Proposal[p].result
    return Proposal[p].result


@pytest.mark.parametrize("codex", CODICES)
def test_an_upgrade_brings_the_policies_nobody_chose_and_keeps_the_ones_somebody_did(codex):
    """The seed's policies never replace a chosen one. Agora and Syntropia then ask, as their own effect once the realm
    has launched, that a root one person decides for (1 of 1) goes to a vote of all members (vote_together)."""
    launched_on_the_earlier_version(codex, root_decided=True)
    result = upgrade(codex)
    root = Department["Administration"]
    assert any("Administration" in note for note in result["policies"])
    for d in Department.load_some(1, Department.max_id()):
        if not d.is_root:
            assert d.policy["m"] >= 2 and orgs.policy_chosen_by(d) == "codex", (d.id, d.policy)
    if codex in VOTES_TOGETHER:
        assert (root.policy["m"], root.policy["n"]) == (2, 2) and not direct(root)
        assert orgs.policy_chosen_by(root) == "codex"
        return
    assert (root.policy["m"], root.policy["n"]) == (1, 1) and direct(root)  # the founder's 1 of 1 stands
    # what the realm then votes: the root's policy, by a realm-wide proposal while the root is still direct
    policy = next(d["policy"] for d in package(codex)["manifest"]["seed"]["departments"] if d["name"] == "Administration")
    action = {"op": "department_set_policy", "args": {"department": "Administration", **policy}}
    p = ok("proposal_create", "alice", title="The root decides by the realm's vote", action=action)["proposal"]
    assert everyone_votes(p).status == "executed" and not direct(root)


@pytest.mark.parametrize("codex", CODICES)
def test_an_upgrade_of_a_realm_whose_root_nobody_decided_brings_the_root_policy(codex):
    launched_on_the_earlier_version(codex, root_decided=False)
    upgrade(codex)
    assert not direct(Department["Administration"]) and orgs.policy_chosen_by(Department["Administration"]) == "codex"


@pytest.mark.parametrize("codex", VOTES_TOGETHER)
def test_an_upgrade_leaves_a_stricter_root_rule_that_the_realm_voted(codex):
    launched_on_the_earlier_version(codex, root_decided=True)
    stricter = {"department": "Administration", "m": 2, "n": 2, "threshold_of": "cast", "quorum": 50 * PERCENT}
    p = ok("proposal_create", "alice", title="Half of us vote", action={"op": "department_set_policy", "args": stricter})
    assert everyone_votes(p["proposal"]).status == "executed"
    upgrade(codex)
    root = Department["Administration"]
    assert (root.policy["n"], root.policy["quorum"]) == (2, 50 * PERCENT) and orgs.policy_chosen_by(root) == "governance"


def test_an_agora_upgrade_leaves_the_registry_seats_as_they_are_until_the_realm_votes():
    """A realm launched on Agora 1.x has its Civil Registry, whose seats invited members; Agora 2.0.0 no longer makes it,
    and an upgrade asks its majority (update_older) and leaves what its seats may do to the realm's vote."""
    seats = ("civil-registry.registrar", "civil-registry.clerk")
    launched_on_the_earlier_version("agora", root_decided=False)
    registry = Department(id="Civil Registry", parent=Department["Administration"])
    for s, holder in zip(seats, ("dana", "carla")):
        world.seat(s, holder, registry, "user.view", "user.add", "invite.manage")
    upgrade("agora")
    assert all("invite.manage" in UserProfile[s].allowed_to for s in seats)
    for s in seats:
        allowed = [p for p in UserProfile[s].allowed_to if p != "invite.manage"]
        p = filed(ok("profile_edit", FOUNDER, profile=s, allowed_to=allowed), "Administration")
        assert everyone_votes(p).status == "executed"
    assert not any("invite.manage" in UserProfile[s].allowed_to for s in seats)
