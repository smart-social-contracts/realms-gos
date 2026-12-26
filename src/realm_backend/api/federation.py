import json

from core import auth, chain, it_team, legislation
from api import propagation, proposals, quarters
from core.db import PAGE_MAX, Conflict, Fail, Forbidden, Unavailable, bounded, each, find, next_id, page, page_by, view
from ggg import FederalVote, FederalVoteLeg, FederationMessage, Proposal, Quarter
from core.op import GENERATOR, dispatch, op, ops
from core.ratio import ONE

PASSED = ("accepted", "executed")
COUNTS = ("yes", "no", "abstain", "eligible")
GRACE = quarters.GRACE
# The federal votes a capital holds open at once, at most: each opens a vote in every quarter, up to MAX_QUARTERS.
OPEN_MOST = 100
# What a quarter has not taken of how its federal votes ended is told again at its reports (``tell_owed``): the first
# TOLD_AT_ONCE votes, each a call of its own, at most once every TELL_AGAIN seconds, since a quarter reports every hour
# and may sync at any time.
TOLD_AT_ONCE = 20
TELL_AGAIN = 3600
AGAIN = (Conflict.kind, Unavailable.kind)  # a quarter's refusals that may change by the next time it is told
# On the capital, when it last told each quarter how its votes ended, by quarter id. Not stored: after an upgrade a
# quarter's next report tells it at once.
_told = {}
# On a quarter, the last time it reported each of its legs to the capital and the answer, by vote id: a leg the capital
# has taken is not sent again, and one it has not is sent at most once every REPORT_AGAIN seconds, whoever asks
# (``report_leg``). Not stored: after an upgrade the next federal_vote_finalize reports it again.
REPORT_AGAIN = 60
_reported = {}
REPLY_MAX = 200_000  # characters of the votes in one page for a member realm, which checks the hash of each it reads


def leg_id(vote, quarter):
    return f"{vote}:{quarter}"


def index_legs():
    """Index every leg by its proposal: ``FederalVoteLeg.proposal_id`` gained its index with the layered codex
    runtime, and the legs written before that release need their entries, once, where the realm starts."""
    start = 1
    while start is not None:
        rows, start = page(FederalVoteLeg, {"from": start, "count": PAGE_MAX})
        for leg in rows:
            leg.db().field_index_add(leg._type, "proposal_id", leg.proposal_id, leg._id)  # the row id, as Row indexes it


def freeze(action, rule, deadline):
    return quarters.digest({"action": action, "rule": rule, "deadline": deadline})


def ballot(vote, action, deadline, proposer, by, prepared_by=""):
    """The local leg of a federal vote: a realm-wide proposal with no action of its own. ``prepared_by`` is the delegate
    whose pending action the proposer approved: it does not vote on the leg, nor do the proposer's other delegates."""
    p = proposals.new_proposal(f"{vote}: {action.get('title') or action['op']}", proposer, by, proposals.root(),
                               None, f"Local leg of federal vote {vote}", prepared_by=prepared_by)
    p.deadline = deadline
    return p


def federal_rule():
    """The rule a federal vote opens with: the published one, whose ``window`` is the realm's own voting window unless
    the federal rule sets one. A federal vote has a deadline (ggg FederalVote), and a window of 0 or less would close it
    before anyone could vote: such a window, a realm's own "no deadline" among them, gives the default window instead."""
    rule = quarters.published_rule()
    if int(rule.get("window") or 0) <= 0:
        rule = {**rule, "window": proposals.DEFAULT_WINDOW}
    return rule


def open_vote(action, proposer, by, origin, prepared_by="", deadline=0):
    """Open a vote of the quarters, until ``deadline`` or for the realm's voting window. A generator."""
    proposals.check_action(action)
    if FederalVote.count_by("status", "open") >= OPEN_MOST:
        raise Conflict(f"the realm holds {OPEN_MOST} federal votes open, the most it holds at once: one must end first")
    rule = federal_rule()
    deadline = deadline or chain.now() + rule["window"]
    vid, h = next_id(FederalVote, "FV"), freeze(action, rule, deadline)
    # Recorded before the first call, so that a vote opened while the quarters answer takes the next id, not this one.
    FederalVote(id=vid, origin_quarter=origin, action=action, rule=rule, hash=h, deadline=deadline)
    body = {"vote": vid, "action": action, "rule": rule, "deadline": deadline, "hash": h, "proposer": proposer,
            "origin": origin, "prepared_by": prepared_by}
    legs, named = {}, {}
    # What the capital knows of each quarter's people before the round of calls: their legs are bounded by it.
    before = {q.id: quarters.counted_before(q.id) for q in each(Quarter, "status", "active")}
    asking = ""
    try:
        for cid in before:
            asking = cid
            reply = yield from quarters.ask(cid, "federation_message", {"topic": "federal_vote.open", "body": body})
            if not reply.get("ok"):
                raise Fail(f"{cid} refused {vid}: {reply.get('error')}")
            legs[cid], named[cid] = reply["proposal"], reply.get("voters")
    except Exception as e:  # noqa: BLE001  a refusal, or a quarter that cannot be reached
        find(FederalVote, vid).status = "cancelled"  # it never opened: its id stays taken
        # The quarters that opened their copy are told it is cancelled, each in a message of its own (``tell``), and
        # so is one whose answer did not come, which may have opened it. The call ends with a Fail, not a trap, so
        # that the cancellation and those messages stay.
        for cid in [*legs, *([asking] if not isinstance(e, Fail) else [])]:
            chain.set_timer(0, lambda vote=vid, q=cid: tell(vote, q))
        if isinstance(e, Fail):
            raise
        raise Fail(f"{asking} cannot be reached for {vid}: {str(e)[:200]}")
    v = find(FederalVote, vid)
    legs[chain.self_id()] = ballot(vid, action, deadline, proposer, by, prepared_by).id
    for cid, pid in legs.items():
        bound = quarters.leg_bound(cid, before[cid], named.get(cid)) if cid in before else -1
        FederalVoteLeg(id=leg_id(vid, cid), vote=v, quarter=cid, proposal_id=pid, hash=h, bound=bound)
    return {"vote": vid, "hash": h, "deadline": deadline, "quarters": len(legs)}


def settle(leg):
    p = find(Proposal, leg.proposal_id)
    if p.status == "voting":
        result = proposals.outcome(p, chain.now() > p.deadline)
        if result is None:
            raise Conflict(f"{p.id} is still open until {p.deadline}")
        tally, size, _ = proposals.count(p)
        proposals.end(p, result)
        p.tally = {**(p.tally or {}), **tally, "eligible": size}
    tally, size, _ = proposals.count(p)
    leg.outcome, leg.status = "passed" if p.status in PASSED else "failed", "reported"
    leg.yes, leg.no, leg.abstain, leg.eligible = tally["yes"], tally["no"], tally["abstain"], size
    leg.codex, leg.compliance = quarters.codex()["id"], quarters.own_compliance()


def leg_data(leg):
    return {"vote": leg.vote.id, "outcome": leg.outcome, "yes": leg.yes, "no": leg.no, "abstain": leg.abstain,
            "eligible": leg.eligible, "hash": leg.hash, "codex": leg.codex}


def reporting_ends(v):
    """The last second the capital takes a quarter's leg of ``v``: its deadline, and the grace its rule gives."""
    return v.deadline + int(rule_of(v).get("grace", GRACE))


def waiting_ends(v):
    """The last second a vote whose rule says ``absent: wait`` waits for the legs still missing, None to wait for as long
    as it takes: what its rule chose, or a vote opened before a release kept it, which waits as before."""
    rule = rule_of(v)
    if "grace" not in rule or rule.get("wait_at_most") is None:
        return None
    return reporting_ends(v) + int(rule["wait_at_most"])


def record_leg(q, data):
    """Quarter ``q`` reports its leg of a federal vote. The capital takes what it can check: the leg names the vote's
    published action and rule, its numbers are whole and add up, it counts no more voters than the people the capital
    knew in ``q`` when the vote opened (quarters.leg_bound), and it comes once, by the vote's deadline and grace
    (reporting_ends). The same report again changes nothing; one with other figures is refused. How the people of ``q``
    voted, within those numbers, is the quarter's word: a leg carries counts, never names. Returns whether it recorded
    the leg."""
    leg = find(FederalVoteLeg, leg_id(data["vote"], q.id))
    v = leg.vote
    if v.status != "open":
        raise Conflict(f"{v.id} is already {v.status}")
    if data.get("hash") != v.hash:
        raise Fail(f"the leg does not match {v.id}'s published action and rule")
    counts = {k: data.get(k, 0) for k in COUNTS}
    if data.get("outcome") not in ("passed", "failed") or not all(type(n) is int and n >= 0 for n in counts.values()):
        raise Fail("a leg reports its outcome, passed or failed, and its yes, no, abstain and eligible as whole numbers")
    if counts["yes"] + counts["no"] + counts["abstain"] > counts["eligible"]:
        raise Fail(f"the leg holds more votes than the {counts['eligible']} voters it counts")
    bound = leg.bound if leg.bound >= 0 else quarters.bound_now(q.id)
    if counts["eligible"] > bound:
        raise Fail(f"the leg counts {counts['eligible']} voters, and the capital knows of {bound} people in {q.id}")
    if leg.status == "reported":
        if [leg.outcome] + [getattr(leg, k) for k in COUNTS] != [data["outcome"]] + list(counts.values()):
            raise Conflict(f"{q.id} has reported its leg of {v.id} already, with other figures")
        return False
    if chain.now() > reporting_ends(v):
        raise Conflict(f"the legs of {v.id} were taken until {reporting_ends(v)}")
    leg.outcome, leg.status = data["outcome"], "reported"
    leg.yes, leg.no, leg.abstain, leg.eligible = (counts[k] for k in COUNTS)
    leg.codex = data.get("codex", "")
    leg.compliance = propagation.judge(q, data.get("codex"), propagation.required())
    return True


def rule_of(v):
    return {**quarters.RULE, **(v.rule or {})}


def count(v):
    """Apply the vote's frozen rule to the legs (I-FED-2). Under majority_of_quarters, a vote that waited for absent
    quarters until its wait ended counts each of them as a quarter against: they cannot pass it by keeping silent,
    nor hold it open for ever. Under majority_of_members their members' votes are not in the pool, as under any
    ``absent``."""
    rule, legs = rule_of(v), list(v.legs)
    reported = [leg for leg in legs if leg.status == "reported"]
    absent = len(legs) - len(reported)
    if rule["kind"] == "majority_of_members":
        yes, no = sum(leg.yes for leg in reported), sum(leg.no for leg in reported)
    else:
        yes = sum(leg.outcome == "passed" for leg in reported)
        no = len(reported) - yes + (absent if rule["absent"] in ("no", "wait") else 0)
    status = "passed" if yes * ONE > int(rule["threshold"]) * (yes + no) else "failed"
    return status, {"yes": yes, "no": no, "absent": absent, "quarters": len(legs)}


def votes_in(v):
    """The votes of the members of every quarter in ``v``: those of its legs, on the capital. A quarter holds its own leg
    alone, so there they are what the capital sent with the result (``on_result``)."""
    return (v.tally or {}).get("votes") or {k: sum(int(getattr(leg, k)) for leg in v.legs)
                                            for k in ("yes", "no", "abstain", "eligible")}


def withdraw(leg):
    p = Proposal["id", leg.proposal_id]
    if p is not None and p.status in proposals.OPEN:
        proposals.end(p, "withdrawn")
    leg.status = "cancelled"


def execute(v):
    """Replay the passed action on the capital as its local leg's proposal: a realm-wide one, which is the
    authority a federal vote has (api.members.within needs a proposal to name it)."""
    own_leg = find(FederalVoteLeg, leg_id(v.id, chain.self_id()))
    out = yield from dispatch(v.action["op"], json.dumps(v.action.get("args", {})), origin="replay",
                              signer=chain.self_id(), proposal=own_leg.proposal_id)
    return json.loads(out)


def proposing(user, args, grant):
    """What a federal vote does: its action runs in every quarter, as the realm itself, if it passes."""
    effect = ("The vote opens in every quarter of the federation. If it passes, its action runs in each of them as the "
              "realm itself, not as you")
    if args.get("voters") == "member_realms":
        effect = ("Each realm that is a member of this one votes. If they pass it, its action runs here as the realm itself, "
                  "not as you")
    return [{"label": "What changes", "value": effect}]


def valid_voters(args):
    """GGG 0.3.1's voters: the realm's quarters, or its member realms (api.member_realms)."""
    if args.get("voters") not in (None, "quarters", "member_realms"):
        raise Fail("voters is quarters or member_realms")


def opened(action, voters, user, by, origin, prepared_by=""):
    from api import member_realms  # it imports this module

    if voters == "member_realms":
        return member_realms.open_vote(action, origin)
    return (yield from open_vote(action, user, by, origin, prepared_by))


@op("federal_vote.propose", summary=proposing, title="Propose a federal vote", check=valid_voters)
def federal_vote_propose(c, args):
    """Propose a federal vote titled ``title`` on ``action`` (``{"op": …, "args": …}``), held in every active quarter
    under the published rule; a quarter passes it to the capital. With ``voters`` ``member_realms`` each member realm casts
    one vote, under the rule this realm voted for them (quarter_configure), and the action runs here. Returns ``vote``."""
    action = {**args["action"], "title": args["title"]}
    proposals.check_action(action)
    auth.refuse_forbidden_action(c.user, action)
    voters = args.get("voters") or "quarters"
    if not quarters.federated():
        return (yield from opened(action, voters, c.user, c.by, chain.self_id(), c.prepared_by))
    reply = yield from quarters.ask(quarters.capital(), "federation_message",
                                    {"topic": "federal_vote.propose",
                                     "body": {"action": action, "voters": voters, "proposer": c.user,
                                              "prepared_by": c.prepared_by}})
    if not reply.get("ok"):
        raise Fail(f"the capital refused the vote: {reply.get('error')}")
    return {"vote": reply["vote"]}


def waiting_for(caster, args):
    """One page of the open votes of member realms that wait for the leg of ``caster``: ``count`` votes are looked at from
    row ``from``, and fewer when those found reach ``REPLY_MAX``, one at least."""
    rows, following = page_by(FederalVote, "open_to", "member_realms", args)
    votes, size = [], 0
    for v in rows:
        leg = FederalVoteLeg["id", leg_id(v.id, caster)]
        if leg is not None and leg.status == "open":
            listed = shown(v)
            size += len(json.dumps(listed))
            if votes and size > REPLY_MAX:
                return {"votes": votes, "next": int(v._id)}
            votes.append(listed)
    return {"votes": votes, "next": following}


def listing_permission(args):
    """What federal_vote_list needs: ``link.sync`` for the votes that wait for the leg of ``caster``, which only the
    caster itself reads (a member realm, over its link), and ``realm.data_view`` for the realm's own list."""
    return "link.sync" if args.get("caster") else "realm.data_view"


@op("realm.data_view", read=True, returns="votes", perm_for=listing_permission)
def federal_vote_list(c, args):
    """One page of the federal votes this realm holds, by id (``from``, ``count``); with ``status`` (open, passed,
    failed or cancelled) only those, with ``voters`` (quarters or member_realms) only theirs, and with ``caster`` the open
    votes of member realms that wait for the leg of this one, of which a page also ends where the reply would get too
    long, to the caster itself only, each as anyone reads a vote (``shown``). Each vote names ``proposal``: this realm's
    own proposal that is the vote's local leg, the ballot its members vote on, or "" while the realm has none for it.
    Returns ``votes`` and ``next``."""
    if args.get("caster"):
        if args["caster"] != c.user:
            raise Forbidden("the votes that wait for a member realm's leg are its own to read: caster is the caller")
        return waiting_for(args["caster"], args)
    rows, more = page(FederalVote, args, lambda v: (not args.get("status") or v.status == args["status"])
                      and (not args.get("voters") or v.voters == args["voters"]))
    return {"votes": [{**shown(v), "proposal": own_proposal(v)} for v in rows], "next": more}


def own_proposal(v):
    """The id of this realm's own proposal that is the local leg of ``v``, or "" when it has none. The capital and a
    quarter alike keep their own leg under ``leg_id(v.id, self)``; the capital's legs of the quarters name the
    quarters' proposals, which are not this realm's."""
    leg = FederalVoteLeg["id", leg_id(v.id, chain.self_id())]
    return leg.proposal_id if leg is not None else ""


def shown(v):
    """The federal vote ``v`` as anyone who reads it sees it: its carried action, and the result of running it on the
    capital, without what the action's operation keeps secret (``secret=``), as a proposal (core.legislation
    .proposal_shown). A vote that an earlier release decided may still hold them in its result."""
    data = view(v)
    tally = data.get("tally") or {}
    if "result" in tally:
        tally = {**tally, "result": kept(v, tally["result"])}
    return {**data, "action": legislation.carried(data["action"]), "tally": tally}


def message_shown(shown):
    """``shown``, a FederationMessage as an export gives it: the calls its body and response carry without their
    secrets, and the result of a federal vote's action that a result message's response holds (one an earlier release
    kept whole) without what the vote's operation keeps secret, or left out once the vote's row is gone."""
    body, response = legislation.carried(shown.get("body")), legislation.carried(shown.get("response"))
    if shown.get("topic") == "federal_vote.result" and isinstance(response, dict) and "result" in response:
        named = (shown.get("body") or {}).get("vote") if isinstance(shown.get("body"), dict) else None
        v = FederalVote["id", named] if isinstance(named, str) and named else None
        if v is not None and isinstance(v.action, dict):
            response = {**response, "result": kept(v, response["result"])}
        else:
            response = {k: x for k, x in response.items() if k != "result"}
    return {**shown, "body": body, "response": response}


def kept(v, result):
    """The ``result`` of running the action of ``v`` as a record or a reply keeps it: without what its operation keeps
    secret (core.legislation.kept), as a proposal's result is kept."""
    return legislation.kept(v.action.get("op"), result)


@op("federal_vote.manage", governed=proposals.realm_wide)
def federal_vote_cancel(c, args):
    """On the capital, cancel the open federal ``vote`` and withdraw its local vote in every quarter."""
    v = find(FederalVote, args["vote"])
    if quarters.federated() or v.status != "open":
        raise Conflict(f"{v.id} can only be cancelled on the capital while open")
    yield from cancel(v)
    return {"status": "cancelled"}


def cancel(v):
    """Cancel the open vote ``v``. The member realms see that it is no longer open when they look; the quarters are told. A
    generator."""
    v.status = "cancelled"
    if v.voters == "member_realms":
        v.open_to = ""
        for leg in list(v.legs):
            leg.status = "cancelled"
        return
    withdraw(find(FederalVoteLeg, leg_id(v.id, chain.self_id())))
    announce(v)  # each quarter is told in a message of its own
    return
    yield  # noqa: unreachable, on purpose: a generator, as its callers take it


@op(None, public=True, returns="vote")
def federal_vote_finalize(c, args):
    """On a quarter: settle and report the local leg of ``vote``. On the capital: decide the vote and announce it; a
    passed vote runs its action. The capital decides once every quarter has reported, or once the deadline and the
    grace for the quarters to report have passed (reporting_ends): absent quarters then count as the rule says, and
    under ``wait`` the vote waits for them until its wait ends (waiting_ends), then counts them as ``count`` says.
    Whoever calls, and when, the outcome is the same."""
    v = find(FederalVote, args["vote"])
    if v.status != "open":
        raise Conflict(f"{v.id} is already {v.status}")
    return (yield from finalize(v))


def finalize(v):
    """Settle, report or decide the open vote ``v`` (federal_vote_finalize). A generator."""
    from api import member_realms  # it imports this module

    if v.voters == "member_realms":
        return (yield from member_realms.finalize(v))
    here = chain.self_id()
    own = find(FederalVoteLeg, leg_id(v.id, here))
    if quarters.federated():
        if own.status != "reported":
            settle(own)
        return (yield from report_leg(v, own))
    missing = [leg.quarter for leg in v.legs if leg.status != "reported" and leg.quarter != here]
    if missing and chain.now() <= reporting_ends(v):
        raise Conflict(f"{v.id} is waiting for legs from {', '.join(missing)}, which it takes until {reporting_ends(v)}")
    if missing and rule_of(v)["absent"] == "wait" and (waiting_ends(v) is None or chain.now() <= waiting_ends(v)):
        until = f", until {waiting_ends(v)}" if waiting_ends(v) is not None else ""
        raise Conflict(f"{v.id} is waiting for legs from {', '.join(missing)}{until}")
    if own.status != "reported":
        settle(own)
    status, tally = count(v)
    v.status, v.tally = status, tally
    announce(v)  # before the action runs: what it calls cannot keep the quarters from being told
    if status == "passed":
        result = yield from execute(v)
        v = find(FederalVote, v.id)  # read again: the action may have called other canisters
        v.tally = {**tally, "result": bounded(kept(v, result))}
    return {"vote": v.id, "status": status, **tally}


def report_leg(v, own):
    """On a quarter: report its settled leg ``own`` of ``v`` to the capital. Once the capital has taken it, and within
    REPORT_AGAIN seconds of a try it did not, the answer is that of the last try, and nothing is sent. A generator."""
    last = _reported.get(v.id)
    if last is None or not (last["reported"] or chain.now() < last["at"] + REPORT_AGAIN):
        try:
            reply = yield from quarters.ask(quarters.capital(), "quarter_report",
                                            {**quarters.report(), "leg": leg_data(own)})
        except Exception as e:  # noqa: BLE001  a capital that is down or upgrading: tried again at a later call
            reply = {"ok": False, "error": str(e)[:300]}
        last = _reported[v.id] = {"at": chain.now(), "reported": bool(reply.get("ok")), "error": reply.get("error", "")}
    return {"vote": v.id, "leg": own.outcome, "reported": last["reported"], "error": last["error"]}


def announce(v):
    """On the capital: tell each quarter of ``v`` how the vote ended, each in a message of its own, so that one that
    cannot be reached, or does not take it, holds up no other. Until a quarter has taken it, its leg here says it is
    owed it (``owed_to``), and its reports bring it again (``tell_owed``)."""
    for leg in list(v.legs):
        if leg.quarter != chain.self_id():
            leg.owed_to = leg.quarter
            _told[leg.quarter] = chain.now()
            chain.set_timer(0, lambda vote=v.id, cid=leg.quarter: tell(vote, cid))


def ending(v):
    """The message that tells a quarter how ``v`` ended: its cancellation, or its result with the votes of the members of
    every quarter (``votes_in``)."""
    if v.status == "cancelled":
        return "federal_vote.cancel", {"vote": v.id, "hash": v.hash}
    return "federal_vote.result", {"vote": v.id, "status": v.status, "hash": v.hash, "votes": votes_in(v)}


def tell(vote, cid):
    """Tell quarter ``cid`` how the federal vote ``vote`` ended (``ending``). It is owed it no more once it has taken it,
    or refused it for a reason that holds however often it is told: it does not hold that vote, or does not take the
    message from this capital. One that is down, stopped or upgrading, traps, gives no reply, or answers that it is not
    ready for it (``AGAIN``), is told again. A generator."""
    topic, body = ending(find(FederalVote, vote))
    try:
        reply = yield from quarters.ask(cid, "federation_message", {"topic": topic, "body": body})
    except Exception:  # noqa: BLE001  a call that failed, or a reply that is no JSON: it stays owed
        return
    taken = reply.get("ok") or reply.get("kind") not in (None, *AGAIN)
    leg = FederalVoteLeg["id", leg_id(vote, cid)]
    if taken and leg is not None and leg.owed_to == cid:
        leg.owed_to = ""


def tell_owed(q):
    """On the capital, at a report of quarter ``q``: tell it again how the federal votes ended that it has not taken
    (``announce``), the first TOLD_AT_ONCE of them, each in a message of its own, at most once every TELL_AGAIN
    seconds."""
    if chain.now() < _told.get(q.id, -TELL_AGAIN) + TELL_AGAIN:
        return
    legs, _ = FederalVoteLeg.find_by("owed_to", q.id, count=TOLD_AT_ONCE)
    if legs:
        _told[q.id] = chain.now()
    for leg in legs:
        chain.set_timer(0, lambda vote=leg.vote.id, cid=q.id: tell(vote, cid))


def on_propose(c, body):
    """A quarter passes on a federal vote one of its members proposes. The capital takes its word for who, as far as its
    directory of homes can tell: the proposer is held by that quarter, and the delegate it names, who keeps out of
    the vote, is no member of another quarter. The capital's own legislation is asked of the vote as of one proposed
    here (``refuse_forbidden``), with the ``voters`` it names (quarters, or member_realms) among the facts, so that a
    forbid can refuse a vote of the member realms."""
    if quarters.federated():
        raise Forbidden("federal votes are opened by the capital")
    valid_voters(body)
    proposer, prepared_by = body["proposer"], body.get("prepared_by", "")
    if not quarters.holds(c.by, proposer):
        raise Forbidden(f"{proposer} is no member of {c.by}: a quarter proposes for its own members")
    if prepared_by and quarters.home_of(prepared_by) and not quarters.holds(c.by, prepared_by):
        raise Forbidden(f"{prepared_by} is a member of another quarter: a quarter names only its own")
    action = body["action"]
    proposals.check_action(action)
    refuse_forbidden(proposer, action, prepared_by, body.get("voters"))
    return (yield from opened(action, body.get("voters") or "quarters", proposer, c.by, c.by, prepared_by))


def refuse_forbidden(proposer, action, prepared_by, voters=None):
    """Ask the capital's own legislation of a federal vote a quarter passes on, as dispatch asks it of a
    federal_vote_propose made here (core.auth): the forbids of federal_vote_propose on its facts, ``voters`` among
    them when the quarter named them, the member's call as it was prepared, and those of the operation its action
    carries."""
    args = {"title": action.get("title", ""), "action": {k: v for k, v in action.items() if k != "title"},
            **({"voters": voters} if voters is not None else {})}
    stated = {**args, "on_behalf_of": proposer} if prepared_by else args
    auth.refuse_forbidden(proposer, "federal_vote_propose", ops()["federal_vote_propose"], stated, "")
    auth.refuse_forbidden_action(proposer, action)


def on_open(c, body):
    quarters.from_capital(c)
    if freeze(body["action"], body["rule"], body["deadline"]) != body["hash"]:
        raise Fail("the vote's hash does not match its action, rule and deadline")
    if FederalVote["id", body["vote"]]:
        raise Conflict(f"{body['vote']} is already open here")
    v = FederalVote(id=body["vote"], origin_quarter=body["origin"], action=body["action"], rule=body["rule"],
                    hash=body["hash"], deadline=body["deadline"])
    p = ballot(v.id, v.action, v.deadline, body["proposer"], c.by, body.get("prepared_by", ""))
    FederalVoteLeg(id=leg_id(v.id, chain.self_id()), vote=v, quarter=chain.self_id(), proposal_id=p.id, hash=v.hash)
    return {"proposal": p.id, "voters": proposals.count(p)[1]}  # the electorate the leg fixed, which bounds its report


def mirrored(c, body):
    """The federal vote the capital's message ``body`` names, as this quarter holds it."""
    quarters.from_capital(c)
    v = find(FederalVote, body["vote"])
    if body["hash"] != v.hash:
        raise Fail(f"this does not match vote {v.id}")
    return v


def on_result(c, body):
    """A quarter runs a passed vote's action too, except one that changes a setting the capital keeps in sync: the
    capital ran it, and its push brings the change here (a quarter would refuse it). The capital tells a quarter again
    until it has taken the result (``tell``): a vote that has ended here already is left as it is."""
    v = mirrored(c, body)
    if v.status != "open":
        return {"status": v.status}
    own = FederalVoteLeg["id", leg_id(v.id, chain.self_id())]
    if own is not None and own.status != "reported" and chain.now() <= reporting_ends(v):
        raise Conflict(f"a result of {v.id} comes once every quarter has reported or the time to report has ended: this "
                       "quarter has not reported its leg")
    v.status = body["status"]
    if body.get("votes"):  # what a codex's update rules count, here as on the capital; an older capital sends none
        v.tally = {"votes": body["votes"]}
    if v.status == "passed" and quarters.changes_synced(v.action):
        return {"status": v.status, "result": {"ok": True, "skipped": "the capital's settings push carries it"}}
    if v.status == "passed":
        return {"status": v.status, "result": kept(v, (yield from run_here(v, own)))}
    return {"status": v.status}


def run_here(v, own):
    """On a quarter, the passed action of ``v`` run here (``execute``), ``own`` being this quarter's leg. A vote its
    capital's codex filed names the capital itself as its proposer (core.sandbox), and the capital screened its action
    against the capital's own IT admin team only (core.it_team): here it is screened against this quarter's, which no
    call a codex files may change (§10.3). Refused, it runs nothing, and the result says why."""
    ballot = Proposal["id", own.proposal_id] if own is not None else None
    if ballot is not None and ballot.proposer == quarters.capital():
        try:
            it_team.refuse_change(v.action["op"], v.action.get("args") or {})
        except Forbidden as e:
            return {"ok": False, "error": str(e), "kind": e.kind}
    return (yield from execute(v))


def on_cancel(c, body):
    """The capital cancelled the vote: its local vote here is withdrawn. Told again, as ``on_result``, it changes
    nothing."""
    v = mirrored(c, body)
    if v.status == "open":
        end_copy(v)
    return {"status": v.status}


def end_copy(v):
    """End this quarter's copy of the capital's open vote ``v``: cancelled, and the local vote on it withdrawn."""
    v.status = "cancelled"
    own = FederalVoteLeg["id", leg_id(v.id, chain.self_id())]
    if own is not None:
        withdraw(own)


def end_copies():
    """On a quarter that leaves its federation (quarters.quarter_secede): end every federal vote it holds open. Each is
    its capital's, whose result it will no longer hear, and a quarter decides none: none of them runs here."""
    start = 1
    while start is not None:
        rows, start = page(FederalVote, {"from": start, "count": PAGE_MAX})
        for v in rows:
            if v.status == "open":
                end_copy(v)


# Every message between the canisters of a realm, by its topic, and the operation that sends it: a move
# (self_change_quarter), a secession (quarter_secede), the settings (quarter_configure, a change of a synced setting),
# a codex (its install and revert) and a federal vote (its own operations). The realm's own code sends each of them,
# and nothing else does: no person, an admin or a controller included, and no chapter. The capital's codex reaches a
# quarter in every quarter_sync answer.
TOPICS = {"user.arrive": quarters.on_arrive, "quarter.secede": quarters.on_secede,
          quarters.LOCAL_SETTINGS: quarters.on_local_settings, quarters.SETTINGS_TOPIC: quarters.on_settings,
          propagation.STAGE: propagation.on_stage, propagation.UNSTAGE: propagation.on_unstage,
          propagation.REVERT: propagation.on_revert,
          "federal_vote.propose": on_propose, "federal_vote.open": on_open, "federal_vote.result": on_result,
          "federal_vote.cancel": on_cancel}


CARRYING = ("federal_vote.propose", "federal_vote.open")  # the topics whose body carries a federal vote's action


class UnknownTopic(Fail):
    """A federation message whose topic this release does not handle. The refusal names it (``unknown_topic``), so that
    a sender of a later release tells its people that this canister is behind (quarters.settings_reply)."""

    def __init__(self, topic):
        super().__init__(f"{topic!r} is no federation message this realm handles")
        self.fields = {"unknown_topic": str(topic)}


def recorded(topic, body):
    """``body`` as the record of its message keeps it: a member's move keeps their picture by its reference only, and the
    action a federal vote carries, which its quarters run as it is, keeps none of what its operation keeps secret."""
    if topic == "user.arrive":
        return quarters.arrival_record(body)
    return legislation.carried(body) if topic in CARRYING else body


@op("quarter.sync", secret=("census",))
def federation_message(c, args):
    """From a registered canister of this federation: handle ``topic`` (one of ``TOPICS``) with ``body``, and record
    the checksum of the codex the sender ran, the ``codex`` it carries, and its flag. A ``user.arrive`` also carries
    the arriving member's ``census`` record (core.letters), which neither the audit log nor the record of the message
    keeps. The realm's own operations send these messages; anyone else, a holder of quarter.sync here included, is
    refused, and so is a topic this realm does not handle."""
    topic, body = args["topic"], args.get("body", {})
    if Quarter["id", c.by] is None:
        raise Forbidden("federation messages are sent by this realm's own operations, from one of its canisters to "
                        "another: nobody sends one by hand")
    flag, handler = Quarter["id", c.by].compliance, TOPICS.get(topic)  # read first: a quarter that secedes is forgotten
    if handler is None:
        raise UnknownTopic(topic)
    out = handler(c, {**body, "census": args.get("census")} if topic == "user.arrive" else body)
    if isinstance(out, GENERATOR):
        out = yield from out
    m = FederationMessage(id=next_id(FederationMessage, "FM"), topic=topic, source=c.by, body=recorded(topic, body),
                          response=out, codex=args.get("codex", ""), compliance=flag)
    return {"message": m.id, **out}
