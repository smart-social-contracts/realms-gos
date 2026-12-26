"""What a realm of realms can make its member realm keep and do: at most OPEN_MAX open votes per membership, the rest
begun at a later look; votes of a bounded size, checked before anything is hashed; each membership looked at in a message
of its own, so that one that traps or never answers holds up no other, and none looked at twice at once; and a
membership that ends at once in one small message, its open votes withdrawn in batches after it: a realm can always
leave."""

import json

import fake_chain
import world
from api import federation, member_realms
from core import op
from ggg import FederalVote, Membership, MembershipVote, Proposal
from kit import ok, rows
from test_member_realm_looks import member_of_the_eu, run_timers
from test_member_realms import ACTION, EU, QUALIFIED, VOTED, info, realm, their_vote  # noqa: F401  the realm fixture
from test_task_traps import message

UN = "un"


def open_of(key=EU):
    return [m for m in rows(MembershipVote) if m.status == "open" and m.realm == key]


def endless(state):
    """A realm of realms that lists 60 new votes at every look, and always more to come."""
    return lambda args: {"ok": True, "votes": [their_vote(f"FV-{state['round']}-{i}") for i in range(60)], "next": 999}


def test_a_membership_holds_at_most_OPEN_MAX_open_votes_and_begins_the_rest_at_a_later_look():
    state = {"round": 0}
    listed = endless(state)
    eu = member_of_the_eu({"ok": True, "votes": [], "next": None})
    eu.answer("federal_vote_list", listed)
    for r in range(20):
        state["round"] = r
        run_timers(member_realms.HOUR)
    assert len(open_of()) == member_realms.OPEN_MAX
    # The EU lists two new votes and no others: the open ones there ended, and the new ones are begun.
    eu.answer("federal_vote_list", {"ok": True, "votes": [their_vote("FV-new-1"), their_vote("FV-new-2")], "next": None})
    run_timers(member_realms.HOUR)
    assert sorted(m.vote for m in open_of()) == ["FV-new-1", "FV-new-2"]


def test_a_vote_larger_than_the_limits_is_left_out_before_it_is_hashed(monkeypatch):
    rule = {**QUALIFIED, "pad": "x" * member_realms.RULE_MAX}
    deadline = fake_chain.now() + 7 * 86400
    big = {"id": "FV-9", "action": {**ACTION, "title": "big"}, "rule": rule, "deadline": deadline, "status": "open",
           "hash": federation.freeze({**ACTION, "title": "big"}, rule, deadline)}
    fine = their_vote("FV-10")
    hashed = []
    real = federation.freeze
    monkeypatch.setattr(federation, "freeze", lambda *a: hashed.append(a) or real(*a))
    member_of_the_eu({"ok": True, "votes": [big, fine], "next": None})
    assert len(hashed) == 1 and hashed[0][0]["title"] == fine["action"]["title"]  # the big one was never hashed
    assert MembershipVote["id", f"{EU}:FV-9"] is None and MembershipVote["id", f"{EU}:FV-10"] is not None
    assert not member_realms.readable({**fine, "pad": "x" * member_realms.VOTE_MAX})


def test_the_largest_vote_accepted_is_hashed_once():
    pad = member_realms.ACTION_MAX - len('{"op": "governance_update", "args": {}, "title": ""}') - 10
    action = {"op": "governance_update", "args": {}, "title": "t" * pad}
    rule = {**QUALIFIED, "note": "n" * (member_realms.RULE_MAX - len(str(QUALIFIED)) - 40)}
    deadline = fake_chain.now() + 86400
    vote = {"id": "FV-1", "action": action, "rule": rule, "deadline": deadline,
            "hash": federation.freeze(action, rule, deadline)}
    assert member_realms.readable(vote)


def messages(elapsed=0):
    """As run_timers, each timer a message of its own: one that traps undoes only itself (test_task_traps.message)."""
    fake_chain.state["now"] += elapsed
    for _ in range(20):
        timers, fake_chain.state["timers"][:] = list(fake_chain.state["timers"]), []
        now = [cb for secs, cb in timers if secs <= elapsed]
        fake_chain.state["timers"] += [(secs - elapsed, cb) for secs, cb in timers if secs > elapsed]
        elapsed = 0
        for cb in now:
            message(cb)
        if not now:
            return


def test_a_membership_whose_visit_traps_holds_up_no_other_which_begins_and_reports_its_vote_within_the_hour():
    def trapping(args):
        fake_chain.trap("the EU's answer costs more than a message may spend")

    member_of_the_eu()
    fake_chain.state["peers"][EU].answer("federal_vote_list", trapping)
    un = fake_chain.peer(UN, realm_info=info(), link_notify=VOTED,
                         federal_vote_list={"ok": True, "votes": [their_vote("FV-2")], "next": None},
                         member_realm_report={"ok": True}, my_invoices={"ok": True, "invoices": [], "next": None})
    ok("membership_add", "ctl", realm=UN, name="The UN")
    messages(member_realms.LOOK_PAUSE)  # the look its link asked for, a pause after the last
    mine = MembershipVote["id", f"{UN}:FV-2"]
    assert mine is not None and mine.status == "open"  # begun, though the EU's visit trapped
    p = Proposal[mine.proposal_id]
    for who in world.PEOPLE:  # every member votes yes: the last vote ends it
        if Proposal[p.id].status == "voting":
            ok("proposal_vote", who, proposal=p.id, choice="yes")
    assert Proposal[p.id].status != "voting"
    messages(member_realms.HOUR)  # the hour's look
    legs = [r["leg"] for r in un.sent("member_realm_report") if r.get("leg")]
    assert [leg["vote"] for leg in legs] == ["FV-2"] and legs[0]["outcome"] == "passed"
    assert MembershipVote["id", f"{UN}:FV-2"].status == "reported"
    assert MembershipVote["id", f"{EU}:FV-1"] is None


def test_a_visit_taken_for_dead_clears_no_newer_visits_mark():
    member_realms._visiting[EU] = 5
    out = member_realms.visit_alone(EU, 4)  # the visit begun at 4 ends after the one begun at 5 took its place
    try:
        while True:
            next(out)
    except StopIteration:
        pass
    except Exception:  # noqa: BLE001  no membership: the visit fails, and its mark is what counts here
        pass
    assert member_realms._visiting == {EU: 5}


def test_a_membership_being_looked_at_is_not_looked_at_again_until_it_ends_or_lapses():
    eu = member_of_the_eu()
    before = len(eu.sent("federal_vote_list"))
    member_realms._visiting[EU] = fake_chain.now()  # a visit of the EU is under way, waiting for an answer
    member_realms._looks.update(last=0, set=False)
    member_realms.request_look()
    run_timers()
    assert len(eu.sent("federal_vote_list")) == before
    run_timers(member_realms.VISIT_STUCK + 1)  # one that has not ended by then is taken for dead
    assert len(eu.sent("federal_vote_list")) > before


def test_a_realm_leaves_at_once_and_its_open_votes_are_withdrawn_in_batches_after_it():
    eu = member_of_the_eu({"ok": True, "votes": [their_vote(f"FV-{i}") for i in range(member_realms.OPEN_MAX)],
                           "next": None})
    assert len(open_of()) == member_realms.OPEN_MAX
    fake_chain.state["timers"][:] = []
    ok("membership_remove", "ctl", realm=EU)
    assert Membership["id", EU].status == "ended"
    assert len(open_of()) == member_realms.OPEN_MAX  # the message that ended it withdrew nothing yet
    sizes = []
    for _ in range(member_realms.OPEN_MAX):
        before = len(open_of())
        timers, fake_chain.state["timers"][:] = list(fake_chain.state["timers"]), []
        for secs, cb in timers:
            if secs == 0:
                message(cb)
            else:
                fake_chain.state["timers"].append((secs, cb))
        sizes.append(before - len(open_of()))
        if not open_of():
            break
    assert not open_of() and max(sizes) <= member_realms.WITHDRAW_BATCH
    assert all(p.status == "withdrawn" for p in rows(Proposal) if p.title.startswith("The EU"))
    assert eu.sent("link_notify")


@op.op(None)
def t_traps_as_an_action(c, args):
    fake_chain.trap("the action of a passed vote traps")


def test_a_passed_vote_whose_action_traps_holds_up_no_other_vote_nor_any_visit():
    from test_member_realms import ES, TERMS, leg, union

    eu = member_of_the_eu()
    union({**TERMS, "more_than": {"realms": 0}}, es=48, fr=68)
    first = ok("federal_vote_propose", "alice", title="It traps", action={"op": "t_traps_as_an_action", "args": {}},
               voters="member_realms")["vote"]
    second = ok("federal_vote_propose", "alice", title="A threshold of 60 %", action=ACTION, voters="member_realms")["vote"]
    for vote in (first, second):
        leg(ES, vote, "passed")
    before = len(eu.sent("federal_vote_list"))
    fake_chain.state["timers"][:] = []
    fake_chain.state["now"] += 8 * 86400  # both are past their deadline: France did not vote, and counts as no
    member_realms._looks.update(last=0, set=False)
    member_realms.request_look()
    messages()
    assert FederalVote["id", first].status == "open"  # its message trapped: it is tried again at the next look
    assert FederalVote["id", second].status == "passed"
    assert len(eu.sent("federal_vote_list")) == before + 1


def test_a_vote_that_ended_there_and_takes_no_leg_gives_up_its_place_though_the_list_is_never_whole():
    gone, kept = their_vote("FV-1", window=2 * 86400), their_vote("FV-3", window=2 * 86400)
    eu = member_of_the_eu({"ok": True, "votes": [gone, kept], "next": 999})
    for vid in ("FV-1", "FV-3"):
        p = Proposal[MembershipVote["id", f"{EU}:{vid}"].proposal_id]
        for who in world.PEOPLE:
            if Proposal[p.id].status == "voting":
                ok("proposal_vote", who, proposal=p.id, choice="yes")
    eu.answer("federal_vote_list", {"ok": True, "votes": [kept], "next": 999})  # FV-3 still waits for legs (absent: wait)
    eu.answer("member_realm_report", lambda args: {"ok": False, "error": "it takes no leg after its deadline"}
              if args.get("leg") else {"ok": True, "member": fake_chain.SELF})
    run_timers(3 * 86400)
    assert MembershipVote["id", f"{EU}:FV-1"].status == "closed"  # it ended there, is listed no more, and was refused
    assert MembershipVote["id", f"{EU}:FV-3"].status == "open"  # still listed: it is reported again at the next look


def test_a_realm_of_realms_ends_a_membership_and_a_vote_that_waited_only_for_it_ends():
    from ggg import FederalVoteLeg, MemberRealm
    from test_member_realms import ES, FR, TERMS, due, leg, propose, union

    union({**TERMS, "more_than": {"realms": 0}}, es=48, fr=68)
    vote = propose()
    leg(ES, vote, "passed")  # the vote waits for France's leg only
    fake_chain.state["timers"][:] = []
    told = len(fake_chain.state["peers"][FR].sent("link_notify"))
    ok("member_realm_remove", "ctl", member=FR)
    assert MemberRealm["id", FR].status == "ended"
    ended = fake_chain.state["peers"][FR].sent("link_notify")[told:]
    assert ended and "Ended" in ended[-1]["status"]  # France is told, as an operation of the realm
    assert FederalVoteLeg["id", f"{vote}:{FR}"].status == "open"  # its leg is cancelled in the messages after
    due()
    assert FederalVoteLeg["id", f"{vote}:{FR}"].status == "cancelled"
    assert FederalVote["id", vote].status == "passed"  # all its legs are in: it ends


def large_vote(vid):
    """A vote of the EU near the largest this realm takes, with its own hash."""
    action = {**ACTION, "title": "t" * (member_realms.ACTION_MAX - 200)}
    deadline = fake_chain.now() + 7 * 86400
    return {"id": vid, "action": action, "rule": QUALIFIED, "deadline": deadline, "status": "open",
            "hash": federation.freeze(action, QUALIFIED, deadline)}


def counting_hashes(monkeypatch):
    hashed = []
    real = federation.freeze
    monkeypatch.setattr(federation, "freeze", lambda *a: hashed.append(a) or real(*a))
    return hashed


def test_a_vote_begun_here_is_not_hashed_again_at_later_looks(monkeypatch):
    votes = [their_vote(f"FV-{i}") for i in range(3)]
    hashed = counting_hashes(monkeypatch)
    member_of_the_eu({"ok": True, "votes": votes, "next": None})
    assert len(hashed) == 3 and len(open_of()) == 3
    for _ in range(3):
        run_timers(member_realms.HOUR)
    assert len(hashed) == 3 and len(open_of()) == 3  # listed with the hash it was begun with: the same vote


def test_a_visit_hashes_at_most_HASHED_MAX_characters_of_new_votes_and_the_rest_at_later_looks(monkeypatch):
    votes = [large_vote(f"FV-{i}") for i in range(10)]
    size = len(json.dumps(votes[0]))
    per_visit = member_realms.HASHED_MAX // size
    assert 1 <= per_visit < 10
    hashed = counting_hashes(monkeypatch)
    member_of_the_eu({"ok": True, "votes": votes, "next": None})
    assert len(hashed) == per_visit and len(open_of()) == per_visit
    run_timers(member_realms.HOUR)
    assert len(hashed) == 2 * per_visit and len(open_of()) == 2 * per_visit
    for _ in range(10):
        run_timers(member_realms.HOUR)
    assert len(open_of()) == 10 and len(hashed) == 10  # each was hashed once
