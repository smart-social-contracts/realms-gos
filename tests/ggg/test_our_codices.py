"""Our codices (realms-codices: agora, dominion, syntropia) on the realm: who decides once a realm has launched.

What each codex promises: one person alone files a proposal and changes nothing; the vote that follows carries it out.
In Agora, a parliamentary democracy, and Syntropia, a direct democracy, every member votes on what the root department
decides; in Dominion, a dictatorship, only those who sit in the Government. A department decides by more than one of its
seats or, where its people work on single cases, not at all. A small realm still decides: with one founder, with three
members, and with seats still empty. Everyday work stays one person's.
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
REGISTRAR = {"agora": "government.minister", "dominion": "government.minister",
             "syntropia": "registry.registrar"}  # edits a member alone
# A department with a fund of its own whose officers pay from it, that fund, and an officer's seat there. Syntropia has
# none: the whole city decides on its money.
PAYING = {"agora": ("Economy", "DEPT-ECONOMY", "economy.tax_officer"),
          "dominion": ("Government", "DEPT-GOVERNMENT", "government.minister")}
CASEWORK = {"agora": set(), "dominion": {"Justice"}, "syntropia": {"Registry", "Justice"}}  # departments that decide nothing
LEGISLATOR = {"agora": "parliament.representative", "dominion": "government.minister"}  # Syntropia: every citizen
QUORUM = {"agora": ", quorum 20 %", "dominion": "", "syntropia": ", quorum 20 %"}
WINDOW = {"agora": 7, "dominion": 1, "syntropia": 7}  # days a realm-wide vote stays open
LEDGER = "realm-ledger"
FOUNDER = "frank"
PAYEE = "zoe"
DAY = 86_400


# ---- a realm of one of our codices


def founded(codex):
    """A realm in setup with ``codex`` installed by its founder."""
    setup.start()
    Realm["1"].require_marketplace_approval = False  # the package is sent inline, as in test_codex
    Token["REALM"] or Token(id="REALM", ledger=LEDGER, indexer="realm-indexer", decimals=8, fee=10)
    ok("setup_step", "ctl", step="install", network="ic", founder=FOUNDER)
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


def asked(caller, op, **args):
    """The proposal the call of ``op`` files with the whole realm, for a ``caller`` who holds its permission."""
    return filed(ok(op, caller, **args), "Administration")


def proposed(caller, op, **args):
    """The proposal a ``caller`` who does not hold the permission of ``op`` writes for it."""
    assert "needs" in denied(op, caller, **args)
    out = ok("proposal_create", caller, title=op, action={"op": op, "args": args})
    return filed({**out, "requires_vote": True}, "Administration")


# How the founder, a minister or a representative asks the whole realm. In Syntropia they are citizens like the others.
ASK = {"agora": asked, "dominion": asked, "syntropia": proposed}


def everyone_votes(proposal, choice="yes"):
    """Everyone who may vote does. The last vote ends a realm-wide vote; where some members have no vote, as Dominion's
    citizens, the realm waits for them until the window ends."""
    active = [m.id for m in rows(Member) if m.status == "active"]
    voters = [m for m in active if auth.permissions(m) & {"proposal.vote", "all"}]
    for m in voters:
        if Proposal[proposal].status == "voting":
            ok("proposal_vote", m, proposal=proposal, choice=choice)
    if voters != active:
        assert Proposal[proposal].status == "voting"
        later(WINDOW["dominion"] * DAY + 1)
        fire_timers()
    return Proposal[proposal]


def payment(fund, amount=1_000):
    return {"fund": fund, "to": PAYEE, "amount": amount}


def pay(caller, fund):
    return ok("transfer_create", caller, **payment(fund))


def paid():
    return [t for t in rows(Transfer) if t.status == "completed"]


# ---- setup to launch


@pytest.mark.parametrize("codex", CODICES)
def test_the_codex_decides_the_root_policy_and_the_quorum_so_its_realm_launches(codex):
    out = founded(codex)
    assert orgs.policy_chosen_by(Department["Administration"]) == "codex" and out["policies"] == []
    assert orgs.shown_policy(Department["Administration"].policy) == "a majority of the votes cast" + QUORUM[codex]
    members(PAYEE)
    assert ok("setup_launch", FOUNDER)["status"] == "alpha"
    assert not direct(Department["Administration"])
    ASK[codex](FOUNDER, "realm_configure", welcome_message="Hello")  # whom a vote decides over, an administrator too


@pytest.mark.parametrize("codex, profiles, office, all_vote", [
    ("agora", ["admin", "member"], set(), True), ("dominion", ["member"], {"Government"}, False),
    ("syntropia", ["member"], set(), True)])
def test_the_founder_goes_on_as_administrator_as_head_of_government_or_as_a_citizen(codex, profiles, office, all_vote):
    launched(codex)
    assert sorted(p.id for p in User[FOUNDER].profiles) == profiles
    assert {d.id for d in rows(Department) if FOUNDER in orgs.holders(d)} == office
    both = {"proposal.create", "proposal.vote"}
    assert auth.permissions(PAYEE) & both == (both if all_vote else set())


@pytest.mark.parametrize("codex", CODICES)
def test_a_department_decides_by_more_than_one_of_its_seats_or_not_at_all(codex):
    founded(codex)
    for d in Department.load_some(1, Department.max_id()):
        if not d.is_root:
            seats = sum(p.headcount for p in d.positions)
            if d.id in CASEWORK[codex]:
                assert d.policy["m"] > seats, (d.id, d.policy, seats)
            else:
                assert 2 <= d.policy["m"] <= d.policy["n"] == seats, (d.id, d.policy, seats)
            assert orgs.policy_chosen_by(d) == "codex"


@pytest.mark.parametrize("codex", CODICES)
def test_the_root_keeps_voting_with_no_quorum(codex):
    """The root's policy is not one person's even when a vote takes its quorum, and the realm's, away."""
    launched(codex, "alice", "bob")
    no_quorum = {"m": 2, "n": 2, "threshold_of": "cast", "quorum": 0}
    ask = ASK[codex]
    p = ask(FOUNDER, "department_set_policy", department="Administration", **no_quorum)
    assert everyone_votes(p).status == "executed"
    p = ask(FOUNDER, "governance_update", voting_quorum=0)
    assert everyone_votes(p).status == "executed"
    assert Department["Administration"].policy["quorum"] == 0 and not direct(Department["Administration"])
    ask(FOUNDER, "transfer_create", **payment("ROOT"))


# ---- one person alone files a proposal, and the vote carries it out


@pytest.mark.parametrize("codex", CODICES)
def test_a_payment_from_the_general_fund_is_the_realms_vote(codex):
    founded(codex)
    seat("bob", PAYING[codex][2]) if codex in PAYING else members("bob")
    members(PAYEE, "alice")
    fund_root()
    ok("setup_launch", FOUNDER)
    p = ASK[codex]("bob", "transfer_create", **payment("ROOT"))
    assert paid() == []
    assert everyone_votes(p).status == "executed" and len(paid()) == 1


@pytest.mark.parametrize("codex", PAYING)
def test_a_payment_from_a_department_fund_takes_a_majority_of_its_officers(codex):
    department, fund, officer = PAYING[codex]
    founded(codex)
    officers = ["bob", "dana", "carla"][:Department[department].policy["m"]]  # 3 of 5
    for name in officers:
        seat(name, officer)
    members(PAYEE)
    if codex == "agora":
        seat("erin", "government.minister")
    fund_department(fund)
    ok("setup_launch", FOUNDER)
    p = filed(pay(officers[0], fund), department)
    assert Proposal[p].status == "voting"
    if codex == "agora":
        filed(pay("erin", fund), department)  # an officer elsewhere files there too
    for name in officers[:-1]:
        ok("proposal_vote", name, proposal=p, choice="yes")
        assert Proposal[p].status == "voting"
    ok("proposal_vote", officers[-1], proposal=p, choice="yes")
    assert Proposal[p].status == "executed"


def test_syntropia_decides_on_a_departments_money_and_seats_all_together():
    founded("syntropia")
    seat("bob", "registry.registrar")
    members(PAYEE, "alice", "carla")
    fund_department("DEPT-REGISTRY")
    ok("setup_launch", FOUNDER)
    for op, args in (("transfer_create", payment("DEPT-REGISTRY")),
                     ("appoint", {"position": "registry.registrar", "user": "carla"})):
        assert "needs" in denied(op, "bob", **args)
        assert everyone_votes(proposed("alice", op, **args)).status == "executed"
    assert len(paid()) == 1 and set(orgs.holders(Department["Registry"])) == {"bob", "carla"}


@pytest.mark.parametrize("codex", CODICES)
def test_changing_the_voting_rules_or_the_root_policy_is_the_realms_vote(codex):
    founded(codex)
    seat("alice", LEGISLATOR[codex]) if codex in LEGISLATOR else members("alice")
    members(PAYEE, "bob")
    ok("setup_launch", FOUNDER)
    p = ASK[codex]("alice", "governance_update", voting_threshold=60 * PERCENT)
    assert Realm["1"].manifest_data["governance"]["voting_threshold"] == 50 * PERCENT
    ASK[codex]("alice", "department_set_policy", department="Administration", m=1, n=1)
    assert everyone_votes(p).status == "executed"
    assert Realm["1"].manifest_data["governance"]["voting_threshold"] == 60 * PERCENT


@pytest.mark.parametrize("codex, department, seats", [
    ("agora", "Economy", ["economy.treasurer", "economy.tax_officer"]),
    ("dominion", "Government", ["government.head_of_government", "government.minister"])])
def test_an_appointment_is_the_departments_vote_or_while_it_is_understaffed_the_realms(codex, department, seats):
    founded(codex)
    seat("alice", LEGISLATOR[codex])
    members(PAYEE, "bob", "carla", "dana", "erin")
    ok("setup_launch", FOUNDER)
    # until the department has as many holders as its majority asks (3 of 5), the realm decides
    joining = [(seats[0], "bob"), (seats[1], "carla"), (seats[1], "dana")]
    if codex == "dominion":  # where Alice sits already
        joining = joining[:2]
    for position, name in joining:
        p = filed(ok("appoint", "alice", position=position, user=name), "Administration")
        assert name not in orgs.holders(Department[department])
        assert everyone_votes(p).status == "executed" and name in orgs.holders(Department[department])
    voters = orgs.holders(Department[department])
    assert len(voters) == Department[department].policy["m"]
    p = filed(ok("appoint", "alice", position=seats[1], user="erin"), department)  # then the department decides who joins it
    for name in voters:
        assert "erin" not in orgs.holders(Department[department])
        ok("proposal_vote", name, proposal=p, choice="yes")
    assert "erin" in orgs.holders(Department[department])


@pytest.mark.parametrize("codex", CODICES)
def test_profiles_and_roles_are_the_realms_vote(codex):
    launched(codex, "alice")
    before = list(UserProfile["member"].allowed_to)
    ask = asked if codex == "agora" else proposed  # no office of Dominion gives permissions either
    ask(FOUNDER, "profile_edit", profile="member", allowed_to=["realm.data_view"])
    ask(FOUNDER, "role_assign", user="alice", profile="admin")
    assert UserProfile["member"].allowed_to == before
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


def test_syntropia_registrars_invite_and_add_no_members():
    founded("syntropia")
    seat("carla", "registry.registrar")
    members(PAYEE)
    ok("setup_launch", FOUNDER)
    assert "user.add" in denied("user_import", "carla", users=[{"user": "x"}], department="Registry")
    assert "invite.manage" in denied("invite_create", FOUNDER, max_uses=500)
    assert ok("invite_create", "carla", max_uses=500)["invite"]["code"]


# ---- day one


@pytest.mark.parametrize("codex", CODICES)
def test_one_founder_decides_alone_by_the_realms_vote(codex):
    founded(codex)
    fund_root(payer=FOUNDER)
    ok("setup_launch", FOUNDER)
    p = ASK[codex](FOUNDER, "transfer_create", **payment("ROOT"))
    ok("proposal_vote", FOUNDER, proposal=p, choice="yes")
    assert Proposal[p].status == "executed" and len(paid()) == 1


@pytest.mark.parametrize("codex", CODICES)
def test_with_three_members_a_proposal_waits_for_the_others_or_its_deadline(codex):
    launched(codex, "alice")  # with the founder and the payer, three members
    p = ASK[codex](FOUNDER, "transfer_create", **payment("ROOT"))
    ok("proposal_vote", FOUNDER, proposal=p, choice="yes")
    assert Proposal[p].status == "voting"  # the others have the whole window to vote
    later(WINDOW[codex] * DAY + 1)
    fire_timers()
    assert Proposal[p].status == "executed"  # one vote of three meets the 20 % quorum of Agora and Syntropia
    q = ASK[codex](FOUNDER, "transfer_create", **payment("ROOT"))
    assert everyone_votes(q).status == "executed"


@pytest.mark.parametrize("codex", PAYING)
def test_a_department_with_too_few_officers_is_decided_by_the_realm(codex):
    department, fund, officer = PAYING[codex]
    founded(codex)
    seat("bob", officer)
    members(PAYEE)
    fund_department(fund)
    ok("setup_launch", FOUNDER)
    stuck = filed(pay("bob", fund), department)  # one officer of the majority it needs
    action = {"op": "transfer_create", "args": payment(fund)}
    p = ok("proposal_create", "bob", title=f"Pay from {department}", action=action)["proposal"]
    assert Proposal[p].department.id == "Administration"
    assert everyone_votes(p).status == "executed" and Proposal[stuck].status != "executed" and len(paid()) == 1


@pytest.mark.parametrize("codex", CODICES)
def test_everyday_work_stays_one_officers(codex):
    founded(codex)
    seat("carla", REGISTRAR[codex])
    members(PAYEE, "alice")
    ok("setup_launch", FOUNDER)
    assert ok("user_edit", "carla", user="alice", nickname="Alice B").get("requires_vote") is None
    assert User["alice"].nickname == "Alice B"


# ---- a realm that launched on an earlier version and votes the upgrade


OLDER = {"agora": "Economy", "dominion": "Government", "syntropia": "Congress"}  # a department it made already


def earlier(codex):
    """An earlier version of ``codex``: it makes one department, decides no policy and keeps no memory."""
    made = {"name": OLDER[codex], "positions": [{"title": "officer"}]}
    source = f"from ggg_sdk import hook, realm\n\n\n@hook\ndef init(args):\n    realm.seed_department({made})\n"
    return {"manifest": {**package(codex)["manifest"], "version": "1.0.0", "hooks": ["init"], "seed": {}}, "source": source}


def launched_on_the_earlier_version(codex, root_decided):
    """A realm launched on the earlier version: its founder decided the root's 1 of 1, as the launch now asks, or it
    launched before the launch asked and nobody decided it."""
    setup.start()
    Realm["1"].require_marketplace_approval = False
    Token["REALM"] or Token(id="REALM", ledger=LEDGER, indexer="realm-indexer", decimals=8, fee=10)
    ok("setup_step", "ctl", step="install", network="ic", founder=FOUNDER)
    ok("setup_step", FOUNDER, step="realm", name=codex.title())
    ok("codex_install", FOUNDER, **earlier(codex))
    ok("department_set_policy", FOUNDER, department="Administration", m=1, n=1)
    members("alice", "bob")
    ok("setup_launch", FOUNDER)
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
    """The seed's policies never replace a chosen one. Each codex then asks, as its own effect once the realm has
    launched, that a root one person decides for (1 of 1) goes to a vote of all members (vote_together)."""
    launched_on_the_earlier_version(codex, root_decided=True)
    result = upgrade(codex)
    root = Department["Administration"]
    assert any("Administration" in note for note in result["policies"])
    others = {d.id: d for d in rows(Department) if not d.is_root}
    assert OLDER[codex] in others
    if codex == "syntropia":  # an older city keeps the departments it has until it votes them away
        others.pop("Congress")
        assert not others
    for d in others.values():
        assert d.policy["m"] >= 2 and orgs.policy_chosen_by(d) == "codex", (d.id, d.policy)
    assert (root.policy["m"], root.policy["n"]) == (2, 2) and not direct(root)
    assert orgs.policy_chosen_by(root) == "codex"


@pytest.mark.parametrize("codex", CODICES)
def test_an_upgrade_takes_neither_the_members_vote_nor_the_administrator(codex):
    """Whoever voted for the new version, Dominion's too, did not vote to lose the vote."""
    launched_on_the_earlier_version(codex, root_decided=True)
    upgrade(codex)
    assert "proposal.vote" in auth.permissions("bob") and "admin" in [p.id for p in User[FOUNDER].profiles]
    assert everyone_votes(proposed("bob", "realm_configure", welcome_message="Still ours")).status == "executed"


@pytest.mark.parametrize("codex", CODICES)
def test_an_upgrade_of_a_realm_whose_root_nobody_decided_brings_the_root_policy(codex):
    launched_on_the_earlier_version(codex, root_decided=False)
    upgrade(codex)
    assert not direct(Department["Administration"]) and orgs.policy_chosen_by(Department["Administration"]) == "codex"


@pytest.mark.parametrize("codex", CODICES)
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
