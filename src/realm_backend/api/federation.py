import json

from core import auth, chain
from api import propagation, proposals, quarters
from core.db import PAGE_MAX, Conflict, Fail, Forbidden, each, find, next_id, page, page_by, view
from ggg import FederalVote, FederalVoteLeg, FederationMessage, Proposal, Quarter
from core.op import GENERATOR, dispatch, op
from core.ratio import ONE

PASSED = ("accepted", "executed")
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


def open_vote(action, proposer, by, origin, prepared_by="", deadline=0):
    """Open a vote of the quarters, until ``deadline`` or for the realm's voting window. A generator."""
    proposals.check_action(action)
    rule = quarters.published_rule()
    deadline = deadline or chain.now() + rule["window"]
    vid, h = next_id(FederalVote, "FV"), freeze(action, rule, deadline)
    # Recorded before the first call, so that a vote opened while the quarters answer takes the next id, not this one.
    FederalVote(id=vid, origin_quarter=origin, action=action, rule=rule, hash=h, deadline=deadline)
    body = {"vote": vid, "action": action, "rule": rule, "deadline": deadline, "hash": h, "proposer": proposer,
            "origin": origin, "prepared_by": prepared_by}
    legs = {}
    try:
        for cid in [q.id for q in each(Quarter, "status", "active")]:
            reply = yield from quarters.ask(cid, "federation_message", {"topic": "federal_vote.open", "body": body})
            if not reply.get("ok"):
                raise Fail(f"{cid} refused {vid}: {reply.get('error')}")
            legs[cid] = reply["proposal"]
    except Exception:
        find(FederalVote, vid).status = "cancelled"  # it never opened: its id stays taken
        raise
    v = find(FederalVote, vid)
    legs[chain.self_id()] = ballot(vid, action, deadline, proposer, by, prepared_by).id
    for cid, pid in legs.items():
        FederalVoteLeg(id=leg_id(vid, cid), vote=v, quarter=cid, proposal_id=pid, hash=h)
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


def record_leg(q, data):
    leg = find(FederalVoteLeg, leg_id(data["vote"], q.id))
    if leg.vote.status != "open":
        raise Conflict(f"{leg.vote.id} is already {leg.vote.status}")
    if data.get("hash") != leg.vote.hash:
        raise Fail(f"the leg does not match {leg.vote.id}'s published action and rule")
    leg.outcome, leg.status = "passed" if data["outcome"] == "passed" else "failed", "reported"
    leg.yes, leg.no, leg.abstain, leg.eligible = (int(data.get(k, 0)) for k in ("yes", "no", "abstain", "eligible"))
    leg.codex = data.get("codex", "")
    leg.compliance = propagation.judge(q, data.get("codex"), propagation.required())


def rule_of(v):
    return {**quarters.RULE, **(v.rule or {})}


def count(v):
    """Apply the vote's frozen rule to the legs (I-FED-2)."""
    rule, legs = rule_of(v), list(v.legs)
    reported = [leg for leg in legs if leg.status == "reported"]
    absent = len(legs) - len(reported)
    if rule["kind"] == "majority_of_members":
        yes, no = sum(leg.yes for leg in reported), sum(leg.no for leg in reported)
    else:
        yes = sum(leg.outcome == "passed" for leg in reported)
        no = len(reported) - yes + (absent if rule["absent"] == "no" else 0)
    status = "passed" if yes * ONE > int(rule["threshold"]) * (yes + no) else "failed"
    return status, {"yes": yes, "no": no, "absent": absent, "quarters": len(legs)}


def votes_in(v):
    """The votes of the members of every quarter in ``v``: those of its legs, on the capital. A quarter holds its own leg
    alone, so there they are what the capital sent with the result (``on_result``)."""
    return (v.tally or {}).get("votes") or {k: sum(int(getattr(leg, k)) for leg in v.legs)
                                            for k in ("yes", "no", "abstain", "eligible")}


def withdraw(leg):
    p = Proposal[leg.proposal_id]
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
        leg = FederalVoteLeg[leg_id(v.id, caster)]
        if leg is not None and leg.status == "open":
            shown = view(v)
            size += len(json.dumps(shown))
            if votes and size > REPLY_MAX:
                return {"votes": votes, "next": int(v._id)}
            votes.append(shown)
    return {"votes": votes, "next": following}


@op("realm.data_view", read=True, returns="votes")
def federal_vote_list(c, args):
    """One page of the federal votes this realm holds, by id (``from``, ``count``); with ``status`` (open, passed,
    failed or cancelled) only those, with ``voters`` (quarters or member_realms) only theirs, and with ``caster`` the open
    votes of member realms that wait for the leg of this one, of which a page also ends where the reply would get too
    long. Returns ``votes`` and ``next``."""
    if args.get("caster"):
        return waiting_for(args["caster"], args)
    rows, more = page(FederalVote, args, lambda v: (not args.get("status") or v.status == args["status"])
                      and (not args.get("voters") or v.voters == args["voters"]))
    return {"votes": [view(v) for v in rows], "next": more}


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
    for leg in list(v.legs):
        if leg.quarter == chain.self_id():
            withdraw(leg)
        else:
            yield from quarters.ask(leg.quarter, "federation_message",
                                    {"topic": "federal_vote.cancel", "body": {"vote": v.id, "hash": v.hash}})


@op(None, public=True, returns="vote")
def federal_vote_finalize(c, args):
    """On a quarter: settle and report the local leg of ``vote``. On the capital: decide the vote and announce it.
    The capital waits for missing legs, even past the deadline if the rule says wait; a passed vote runs its action."""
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
        reply = yield from quarters.ask(quarters.capital(), "quarter_report", {**quarters.report(), "leg": leg_data(own)})
        return {"vote": v.id, "leg": own.outcome, "reported": bool(reply.get("ok")), "error": reply.get("error", "")}
    missing = [leg.quarter for leg in v.legs if leg.status != "reported" and leg.quarter != here]
    if missing and (chain.now() <= v.deadline or rule_of(v)["absent"] == "wait"):
        raise Conflict(f"{v.id} is waiting for legs from {', '.join(missing)}")
    if own.status != "reported":
        settle(own)
    status, tally = count(v)
    v.status, v.tally = status, tally
    if status == "passed":
        result = yield from execute(v)
        v = find(FederalVote, v.id)  # read again: the action may have called other canisters
        v.tally = {**tally, "result": result}
    for cid in [leg.quarter for leg in v.legs if leg.quarter != here]:
        yield from quarters.ask(cid, "federation_message",
                                {"topic": "federal_vote.result", "body": {"vote": v.id, "status": status, "hash": v.hash,
                                                                          "votes": votes_in(v)}})
    return {"vote": v.id, "status": status, **tally}


def on_propose(c, body):
    if quarters.federated():
        raise Forbidden("federal votes are opened by the capital")
    return (yield from opened(body["action"], body.get("voters") or "quarters", body["proposer"], c.by, c.by,
                              body.get("prepared_by", "")))


def on_open(c, body):
    quarters.from_capital(c)
    if freeze(body["action"], body["rule"], body["deadline"]) != body["hash"]:
        raise Fail("the vote's hash does not match its action, rule and deadline")
    if FederalVote[body["vote"]]:
        raise Conflict(f"{body['vote']} is already open here")
    v = FederalVote(id=body["vote"], origin_quarter=body["origin"], action=body["action"], rule=body["rule"],
                    hash=body["hash"], deadline=body["deadline"])
    p = ballot(v.id, v.action, v.deadline, body["proposer"], c.by, body.get("prepared_by", ""))
    FederalVoteLeg(id=leg_id(v.id, chain.self_id()), vote=v, quarter=chain.self_id(), proposal_id=p.id, hash=v.hash)
    return {"proposal": p.id}


def mirrored(c, body):
    quarters.from_capital(c)
    v = find(FederalVote, body["vote"])
    if body["hash"] != v.hash or v.status != "open":
        raise Fail(f"this does not match open vote {v.id}")
    return v


def on_result(c, body):
    """A quarter runs a passed vote's action too, except one that changes a setting the capital keeps in sync: the
    capital ran it, and its push brings the change here (a quarter would refuse it)."""
    v = mirrored(c, body)
    v.status = body["status"]
    if body.get("votes"):  # what a codex's update rules count, here as on the capital; an older capital sends none
        v.tally = {"votes": body["votes"]}
    if v.status == "passed" and quarters.changes_synced(v.action):
        return {"status": v.status, "result": {"ok": True, "skipped": "the capital's settings push carries it"}}
    if v.status == "passed":
        return {"status": v.status, "result": (yield from execute(v))}
    return {"status": v.status}


def on_cancel(c, body):
    v = mirrored(c, body)
    v.status = "cancelled"
    withdraw(find(FederalVoteLeg, leg_id(v.id, chain.self_id())))
    return {"status": "cancelled"}


TOPICS = {"user.arrive": quarters.on_arrive, "quarter.secede": quarters.on_secede, "codex": quarters.on_codex,
          quarters.LOCAL_SETTINGS: quarters.on_local_settings, quarters.SETTINGS_TOPIC: quarters.on_settings,
          propagation.STAGE: propagation.on_stage, propagation.UNSTAGE: propagation.on_unstage,
          propagation.REVERT: propagation.on_revert,
          "federal_vote.propose": on_propose, "federal_vote.open": on_open, "federal_vote.result": on_result,
          "federal_vote.cancel": on_cancel}
# The realm's own messages: only its own operations send them (an install, a revert, a realm-wide vote's
# quarter_configure, a change of a synced setting), so federation_message never relays one for a member, or a chapter.
OWN = propagation.OWN + (quarters.LOCAL_SETTINGS, quarters.SETTINGS_TOPIC)


def recorded(topic, body):
    """``body`` as the record of its message keeps it: a member's move keeps their picture by its reference only."""
    return quarters.arrival_record(body) if topic == "user.arrive" else body


@op("quarter.sync", secret=("census",))
def federation_message(c, args):
    """From a registered quarter: handle ``topic`` with ``body``, and record the checksum of the codex the sender ran,
    the ``codex`` it carries, and its flag. A ``user.arrive`` also carries the arriving member's ``census`` record
    (core.letters), which neither the audit log nor the record of the message keeps. From a local holder of quarter.sync: send it out, to quarter ``to`` or by
    default to every active quarter."""
    topic, body = args["topic"], args.get("body", {})
    if Quarter[c.by] is None:
        if topic in OWN:
            raise Forbidden(f"{topic} is the realm's own: only its own operations send it, it is never relayed")
        targets = [find(Quarter, args["to"]).id] if args.get("to") else [
            q.id for q in each(Quarter, "status", "active")]
        replies = {}
        for cid in targets:
            replies[cid] = yield from quarters.ask(cid, "federation_message", {"topic": topic, "body": body})
        m = FederationMessage(id=next_id(FederationMessage, "FM"), topic=topic, source=chain.self_id(),
                              body=recorded(topic, body), response=replies, codex=quarters.codex()["id"],
                              compliance=quarters.own_compliance())
        return {"message": m.id, "replies": replies}
    flag, handler = Quarter[c.by].compliance, TOPICS.get(topic)  # read first: a quarter that secedes is forgotten
    out = handler(c, {**body, "census": args.get("census")} if topic == "user.arrive" else body) if handler else {}
    if isinstance(out, GENERATOR):
        out = yield from out
    m = FederationMessage(id=next_id(FederationMessage, "FM"), topic=topic, source=c.by, body=recorded(topic, body),
                          response=out, codex=args.get("codex", ""), compliance=flag)
    return {"message": m.id, **out}
