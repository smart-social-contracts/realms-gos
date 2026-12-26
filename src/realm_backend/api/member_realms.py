"""Member realms (GGG's model §10, "Member realms"): the realms this one is a member of (``Membership``), the realms that
are members of it (``MemberRealm``), and the votes they cast in it. Spain is a member of the EU and votes there as one.

A membership is a link both sides vote on, as a legislation link is, and api.links makes, tells and ends both kinds. The
two are separate: Norway takes the EU's legislation without being a member of it.

**A vote of member realms** (``federal_vote_propose`` with ``voters`` ``member_realms``) opens one leg per active member
realm. Each finds it with ``federal_vote_list``, decides it by its own rules, and reports it with ``member_realm_report``:
counts, never names. How the legs count is the realm's choice and no part of the core: its codex decides it, when it has a
function for it (``judged``), and else the rule that ``quarter_configure`` sets by vote does (``valid_rule``). Until the
realm has voted that rule no such vote opens, for its action runs as the realm itself. Who decides a member realm's leg is
its codex's choice too (``deciding``): the whole realm unless the codex names a department.

Both sides look once an hour (``tick``), only on a capital: a quarter calls no other realm.
"""

import json

from api import codex, federation, links, proposals, quarters
from core import chain, legislation, records
from core.db import Conflict, Fail, Forbidden, each, find, next_id, page, page_by, view
from core.op import op
from core.ratio import ONE
from ggg import Department, FederalVote, FederalVoteLeg, Membership, MembershipVote, MemberRealm, Proposal, Quarter

HOUR, DAY = 3600, 86400
VOTES_MAX, PAGES_MAX = 50, 20  # open votes of one realm that a member realm looks at, and the pages it reads for them
OUTCOME = "federal_vote_outcome"  # the function of a single-file codex that decides which votes of member realms pass
ACTION_MAX = 20_000  # characters of the action of another realm's vote, as JSON
RULE_MAX = 4_000  # characters of its rule, as JSON: the longest that valid_rule takes is about half of it
VOTE_MAX = ACTION_MAX + RULE_MAX + 2_000  # characters of the whole vote as another realm lists it, read before any hash
OPEN_MAX = 50  # votes of one realm this one is a member of that it has open at once: the rest are begun at a later look
# Characters of new votes one visit hashes (federation.freeze): hashing costs basilisk 0.15.2 about 84,000 instructions a
# character (2.03 billion for the largest vote accepted, tests/deployed/test_member_realm_costs.py), so this keeps a visit
# near 8.4 billion of the 40 an update may spend. A vote it does not reach is hashed at a later look.
HASHED_MAX = 100_000
WITHDRAW_BATCH = 20  # of a membership that ended, the open votes withdrawn in one message
VISIT_STUCK = 6 * HOUR  # a visit of one membership still under way after this long is taken for dead
INVOICES_MAX = 50  # of another realm's invoices, the newest page kept to be shown
HEX = frozenset("0123456789abcdef")
# The fields of an invoice another realm bills this one that are kept to be shown, each checked for its type.
INVOICE_FIELDS = {
    "id": lambda v: isinstance(v, str) and 0 < len(v) <= 100,
    "status": lambda v: v in ("pending", "overdue"),
    "amount": lambda v: (type(v) is int and v >= 0) or (isinstance(v, str) and 0 < len(v) <= 40 and v.isascii()
                                                         and v.isdigit()),
    "symbol": lambda v: isinstance(v, str) and len(v) <= 32,
    "due_at": lambda v: type(v) is int and v >= 0,
    "reason": lambda v: isinstance(v, str) and len(v) <= 200,
    "pay_to": lambda v: (isinstance(v, dict) and set(v) == {"owner", "subaccount"} and isinstance(v["owner"], str)
                         and len(v["owner"]) <= 100 and isinstance(v["subaccount"], str) and len(v["subaccount"]) <= 64
                         and set(v["subaccount"]) <= HEX),
    "decimals": lambda v: type(v) is int and 0 <= v <= 36,
    "ledger": lambda v: isinstance(v, str) and len(v) <= 100,
}
MEASURES = ("realms", "population", "votes", "weight")
ABSENT = ("no", "ignore", "wait")
PASSED = ("accepted", "executed", "execution_scheduled")
_timer = {"armed": False}  # one chain of ticks per heap: an upgrade empties it and ``resume`` starts it again
LOOK_PAUSE = 5 * 60  # seconds: the shortest time between the starts of two looks
# Whether a look waits, at most one, and when the last one started; an upgrade empties it, as it does the timers.
_looks = {"set": False, "last": 0, "due": 0}
_visiting = {}  # each membership whose visit is under way, and when it began: one at a time per membership


# ---- The links


def valid_realm(args):
    links.capital_of(args.get("realm"))


def valid_membership(args):
    valid_realm(args)
    if not isinstance(args.get("name"), str) or not 0 < len(args["name"]) <= links.NAME_MAX:
        raise Fail(f"name is 1 to {links.NAME_MAX} characters")


def valid_member(args):
    links.capital_of(args.get("member"))


@op("sync_source.manage", governed=proposals.realm_wide, check=valid_membership)
def membership_add(c, args):
    """Become a member of the realm whose capital is ``realm``, called ``name``. The link is ``requested`` until that
    realm accepts this one, and ``active`` then, in either order. A realm that is a member of this one, directly or
    through others, is a cycle (Conflict); one that cannot be read is Unavailable. Only the capital of a federation links
    it to other realms. It takes no legislation from ``realm``: that is ``sync_source_add``."""
    links.only_capital()
    key = args["realm"]
    if key == chain.self_id():
        raise Conflict("a realm is not a member of itself")
    links.refuse_standing(Membership["id", key], key, "realm this one is a member of")
    out = yield from links.vote_link(Membership, key, (key, chain.self_id()), name=args["name"])
    arm()
    return out


@op("sync_source.manage", governed=proposals.realm_wide, check=valid_realm)
def membership_remove(c, args):
    """Stop being a member of ``realm``: the link ends, by this realm and now, that realm is told, and the votes this
    realm had not cast there are withdrawn. Invoices already billed stay. Reserved (§10.4 of the layered codex): no
    legislation can forbid, guard or hook it, so a realm can always leave."""
    links.only_capital()
    return (yield from links.end_link(Membership, args["realm"]))


@op("follower.manage", governed=proposals.realm_wide, check=valid_member)
def member_realm_accept(c, args):
    """Accept the realm whose capital is ``member`` as a member of this one. The link is ``requested`` until that realm
    has voted to become one, and ``active`` then, in either order. Accepting a realm that this one is a member of,
    directly or through others, is a cycle (Conflict)."""
    links.only_capital()
    key = args["member"]
    if key == chain.self_id():
        raise Conflict("a realm is not a member of itself")
    links.refuse_standing(MemberRealm["id", key], key, "member realm")
    out = yield from links.vote_link(MemberRealm, key, (chain.self_id(), key))
    MemberRealm["id", key].name = yield from name_of(key)
    arm()
    return out


def name_of(key):
    """The name realm ``key`` gives itself in realm_info, cut to NAME_MAX; "" when it does not answer, or answers no realm
    with a name in text: the id names the realm, and an answer of another kind changes nothing else. A generator."""
    try:
        info = yield from records.ask_realm(key, "realm_info", {})
    except Fail:
        return ""
    named = info.get("realm")
    name = named.get("name") if isinstance(named, dict) else None
    return name[:links.NAME_MAX] if isinstance(name, str) else ""


@op("follower.manage", governed=proposals.realm_wide, check=valid_member)
def member_realm_remove(c, args):
    """End the membership of ``member``: ended by this realm and now, and the member realm is told. The votes it had not
    cast here are withdrawn; invoices already billed to it stay."""
    links.only_capital()
    return (yield from links.end_link(MemberRealm, args["member"]))


def membership_view(m):
    """A membership as GGG's ``Realm.memberships`` lists it, in the realm's JSON."""
    return {"realm": m.id, "name": m.name, "status": links.link_status(m)}


def member_view(m):
    """A member realm as GGG's ``MemberRealm`` has it, in the realm's JSON."""
    return {"id": m.id, "name": m.name, "status": links.link_status(m), "population": m.population,
            "reported_at": m.reported_at}


@op("realm.data_view", read=True, returns="members")
def member_realm_list(c, args):
    """The realms that are members of this one, ``count`` at a time (default 100, at most 500) from row ``from``
    (default 1), each with the status of its link and the population it last reported. Returns ``members`` and
    ``next``."""
    rows, nxt = page(MemberRealm, args)
    return {"members": [member_view(m) for m in rows], "next": nxt}


def changed(link):
    """A membership link became active, or ended (api.links): the first look comes in the next message, and an ended one
    withdraws the legs that were not cast, on both sides."""
    if link.status == "active":
        request_look()
    elif isinstance(link, Membership):
        chain.set_timer(0, lambda key=link.id: withdraw_some(key))
    elif isinstance(link, MemberRealm):
        chain.set_timer(0, lambda key=link.id: cancel_legs(key))


def withdraw_some(key):
    """After the membership of ``key`` ended, in a message of its own: up to WITHDRAW_BATCH of the votes this realm had
    open there are withdrawn, and the next batch follows in the next message, so that however many there are, the
    message that ends the membership stays small and a realm can always leave. A membership taken up again meanwhile
    keeps the rest."""
    link = Membership["id", key]
    if link is None or link.status != "ended":
        return
    left = open_here(key)
    for mine in left[:WITHDRAW_BATCH]:
        withdraw(mine)
    if len(left) > WITHDRAW_BATCH:
        chain.set_timer(0, lambda: withdraw_some(key))


def cancel_legs(key, start=1):
    """After the membership of member realm ``key`` ended: its open legs cancelled, a page of this realm's open votes of
    member realms at a time, each page in a message of its own."""
    link = MemberRealm["id", key]
    if link is None or link.status != "ended":
        return
    votes, following = page_by(FederalVote, "open_to", "member_realms", {"from": start, "count": WITHDRAW_BATCH})
    for vote in votes:
        leg = FederalVoteLeg["id", federation.leg_id(vote.id, key)]
        if leg is not None and leg.status == "open":
            leg.status = "cancelled"
            finish_if_complete(vote)
    if following is not None:
        chain.set_timer(0, lambda: cancel_legs(key, following))


# ---- How the legs count: the rule the realm votes


def valid_rule(rule):
    """The rule of the votes of member realms, as ``quarter_configure`` takes it with ``voters`` ``member_realms``. It always
    states two things, which the realm decides and the core never supplies:

    - ``window``: the seconds a vote is open, an hour at least;
    - ``absent``: a leg that is not in at the deadline counts as ``no``, is left out (``ignore``), or the vote waits for
      it (``wait``).

    And what the member realms must reach, unless the codex decides it (``decided_by_codex``). Each condition must hold:

    - ``at_least`` and ``more_than``: the share, in hundred-millionths, that the legs that passed must reach or exceed, by
      measure: ``realms`` (one per realm), ``population``, ``weight`` (the votes ``weights`` gives each realm), or ``votes``
      (the members' own yes votes, of their yes and no votes);
    - ``weights``: ``[[population, votes], ...]``, ascending: a realm has the votes of the last entry its population
      exceeds.

    The EU's qualified majority is ``at_least`` 55 % of ``realms`` and 65 % of ``population`` (TEU Art. 16(4)); the
    Bundesrat's is ``more_than`` 50 % of ``weight``, with 3 votes, 4 above 2 million, 5 above 6 and 6 above 7
    (Grundgesetz Art. 51(2), 52(3))."""
    known = {"voters", "at_least", "more_than", "weights", "absent", "window"}
    if set(rule) - known:
        raise Fail(f"the rule of the votes of member realms has no {', '.join(sorted(set(rule) - known))}")
    asked = []
    for kind, least, most in (("at_least", 1, ONE), ("more_than", 0, ONE - 1)):
        shares = rule.get(kind) or {}
        if not isinstance(shares, dict) or any(m not in MEASURES or type(s) is not int or not least <= s <= most
                                               for m, s in shares.items()):
            raise Fail(f"{kind} gives {', '.join(MEASURES)} a share between {least} and {most}")
        asked += list(shares)
    if not asked and not decided_by_codex():
        raise Fail("the rule says what the member realms must reach: at_least or more_than, by measure")
    weights = rule.get("weights") or []
    if not (isinstance(weights, list) and len(weights) <= 50 and all(
            isinstance(w, list) and len(w) == 2 and all(type(n) is int and n >= 0 for n in w) for w in weights)
            and [w[0] for w in weights] == sorted({w[0] for w in weights})):
        raise Fail("weights are [[population, votes], ...] in ascending order of population")
    if "weight" in asked and not weights:
        raise Fail("a share of weight needs the weights")
    if rule.get("absent") not in ABSENT:
        raise Fail(f"absent is one of {', '.join(ABSENT)}: what a realm that has not voted by the deadline counts as")
    window = rule.get("window")
    if type(window) is not int or not HOUR <= window <= 366 * DAY:
        raise Fail("window, how long a vote is open, is in seconds, from an hour to a year")
    return rule


def decided_by_codex():
    """Whether the active codex has a function that says which votes of member realms pass: ``federal_vote_outcome`` in the
    ``hooks`` of a single-file one, ``compute_federal_vote_finalize`` in a chapter of a layered one."""
    running = codex.active_legacy()
    if running is not None:
        return OUTCOME in (running.manifest or {}).get("hooks", [])
    return legislation.own_word("federal_vote_finalize")


def rule_in_force(action):
    """The rule of a vote opened now on ``action``: the one the realm voted, and ``decided_by`` ``codex`` when its codex has the
    function, so that the member realms read how their votes will count, and it stays so. No codex decides on a reserved
    operation, such as going back to an earlier codex (core.legislation.is_reserved): the shares of the rule do."""
    rule = (quarters.realm().manifest_data or {}).get("federation", {}).get("member_rule")
    if not rule:
        raise Conflict("this realm has not voted how the votes of its member realms count: quarter_configure sets the rule")
    if decided_by_codex() and not legislation.is_reserved("federal_vote_propose", {"action": action}):
        return {**rule, "decided_by": "codex"}
    if not (rule.get("at_least") or rule.get("more_than")):
        raise Conflict("the rule of the votes of member realms leaves it to the codex, which does not decide this one: "
                       "quarter_configure sets what they must reach")
    return rule


def weight(rule, population):
    votes = 0
    for above, n in rule.get("weights") or []:
        if population > above or above == 0:
            votes = n
    return votes


def count(vote):
    """``(status, tally)``: the vote's frozen rule over its legs. The populations are those of the day it opened."""
    rule = vote.rule
    legs = [leg for leg in vote.legs if leg.status != "cancelled"]
    cast = [leg for leg in legs if leg.status == "reported"]
    base, yes = legs if rule["absent"] != "ignore" else cast, [leg for leg in cast if leg.outcome == "passed"]
    sizes = {"realms": lambda rows: len(rows), "population": lambda rows: sum(leg.population for leg in rows),
             "weight": lambda rows: sum(weight(rule, leg.population) for leg in rows)}
    reached = {m: [size(yes), size(base)] for m, size in sizes.items()}
    reached["votes"] = [sum(leg.yes for leg in cast), sum(leg.yes + leg.no for leg in cast)]
    met = [whole > 0 and part * ONE >= share * whole
           for m, share in (rule.get("at_least") or {}).items() for part, whole in [reached[m]]]
    met += [whole > 0 and part * ONE > share * whole
            for m, share in (rule.get("more_than") or {}).items() for part, whole in [reached[m]]]
    tally = {"yes": len(yes), "no": len(cast) - len(yes), "absent": len(legs) - len(cast), "realms": len(legs),
             "reached": reached}
    return "passed" if met and all(met) else "failed", tally


def judged(vote, tally):
    """``(status, reason)``: what the active codex says of ``vote``, which its rule leaves to it. The function gets the ``vote``,
    its ``action``, its ``legs`` (each with its ``realm``, ``name``, ``population`` on the day the vote opened, ``member``, whether it
    still is one, ``status``, open, reported or cancelled, ``outcome`` and the counts of its own vote) and the ``tally``. Only
    True passes the vote: a text is the reason it fails, and a function that fails, or is gone, passes nothing. A
    generator."""
    members = {m.id: m for m in each(MemberRealm, "status", "active")}
    legs = [{**view(leg, "population", "status", "outcome", "yes", "no", "abstain", "eligible"), "realm": leg.quarter,
             "member": leg.quarter in members, "name": members[leg.quarter].name if leg.quarter in members else ""}
            for leg in vote.legs]
    asked = {"vote": vote.id, "action": legislation.carried(vote.action), "legs": legs, "tally": tally}
    try:
        out = yield from codex.hook(OUTCOME, asked, effects="refuse")
        if out is not None:
            answer = out.get("result") if out.get("ok") else str(out.get("error"))
        elif legislation.own_word("federal_vote_finalize"):
            answer = yield from codex.compute("federal_vote_finalize", asked)
        else:
            answer = "the codex has no function for it any more"
    except Exception as e:  # noqa: BLE001  whatever it failed with, the codex has not passed the vote
        answer = str(e)
    if answer is True:
        return "passed", ""
    return "failed", answer[:500] if isinstance(answer, str) and answer else "the codex did not pass it"


# ---- The realm of realms: its votes


def open_votes():
    return list(each(FederalVote, "open_to", "member_realms"))


def open_vote(action, origin):
    """Open a vote of the member realms on ``action`` and tell each: its leg waits for its report. The action is checked
    as a proposal's is (proposals.check_action), whoever opens the vote: one proposed here, and one a quarter passes on."""
    proposals.check_action(action)
    if FederalVote.count_by("open_to", "member_realms") >= federation.OPEN_MOST:
        raise Conflict(f"the realm holds {federation.OPEN_MOST} votes of its member realms open, the most it holds at "
                       "once: one must end first")
    members = list(each(MemberRealm, "status", "active"))
    if not members:
        raise Conflict("no realm is an active member of this one")
    rule = rule_in_force(action)
    if len(json.dumps(action)) > ACTION_MAX:
        raise Fail(f"the action of a vote of member realms is at most {ACTION_MAX} characters")
    deadline = chain.now() + rule["window"]
    vid, digest = next_id(FederalVote, "FV"), federation.freeze(action, rule, deadline)
    vote = FederalVote(id=vid, voters="member_realms", open_to="member_realms", origin_quarter=origin, action=action, rule=rule, hash=digest,
                       deadline=deadline)
    for m in members:
        FederalVoteLeg(id=federation.leg_id(vid, m.id), vote=vote, quarter=m.id, population=m.population, hash=digest)
        chain.set_timer(0, lambda key=m.id: nudge(key))
    arm()
    return {"vote": vid, "hash": digest, "deadline": deadline, "realms": len(members)}


def nudge(key):
    """Tell a member realm to look now rather than within the hour: the notice of its link, which changes nothing. One
    that is not answered costs nothing, as the member realm looks by itself. A generator."""
    link = MemberRealm["id", key]
    if link is not None and link.status == "active":
        try:
            yield from quarters.ask(key, "link_notify", {"side": links.SIDES[MemberRealm], "status": "active"})
        except Exception:  # noqa: BLE001  the realm is stopped or gone
            pass


def valid_report(args):
    if type(args.get("population")) is not int or args["population"] < 0:
        raise Fail("population is a whole number")
    leg = args.get("leg")
    if leg is None:
        return
    if not (isinstance(leg, dict) and isinstance(leg.get("vote"), str) and leg.get("outcome") in ("passed", "failed")
            and all(type(leg.get(k)) is int and leg[k] >= 0 for k in ("yes", "no", "abstain", "eligible"))):
        raise Fail("a leg has its vote, its outcome (passed or failed) and its yes, no, abstain and eligible counts")
    if leg["yes"] + leg["no"] + leg["abstain"] > leg["eligible"]:
        raise Fail("a leg's yes, no and abstain add up to no more than its eligible")


@op("link.sync", check=valid_report, returns="member")
def member_realm_report(c, args):
    """From the capital of an active member realm: its ``population``, its own count of its members, and optionally its
    ``leg`` of an open vote (``vote``, ``outcome``, ``yes``, ``no``, ``abstain``, ``eligible`` and the vote's ``hash``),
    once: a leg is not changed after it is cast. The last leg ends the vote. A population reported while a vote is open
    counts from the next vote on. The population and a leg's eligible are the member realm's own word, which this realm
    cannot check: a leg's yes, no and abstain add up to no more than its eligible, and eligible is not bounded by the
    population reported, which may be old. Returns ``member``."""
    member = MemberRealm["id", c.by]
    if member is None:
        raise Forbidden(f"{c.by} is not a member realm this realm has accepted")
    if member.status != "active":
        raise Conflict("the link is not active")
    if args.get("leg"):
        cast(member, args["leg"])
    member.population, member.reported_at = args["population"], chain.now()
    return {"member": member.id}


def cast(member, data):
    leg = FederalVoteLeg["id", federation.leg_id(data["vote"], member.id)]
    if leg is None or leg.vote is None or leg.vote.voters != "member_realms":
        raise Fail(f"{member.id} has no leg of {data['vote']}")
    if leg.vote.status != "open" or leg.status != "open":
        raise Conflict(f"the leg of {data['vote']} is already {leg.status if leg.vote.status == 'open' else 'closed'}")
    if chain.now() > leg.vote.deadline and leg.vote.rule["absent"] != "wait":
        raise Conflict(f"{leg.vote.id} takes no leg after its deadline")
    if data.get("hash") != leg.vote.hash:
        raise Fail(f"the leg does not match {leg.vote.id}'s published action and rule")
    leg.outcome, leg.status = data["outcome"], "reported"
    leg.yes, leg.no, leg.abstain, leg.eligible = data["yes"], data["no"], data["abstain"], data["eligible"]
    finish_if_complete(leg.vote)


def waiting(vote):
    return [leg.quarter for leg in vote.legs if leg.status == "open"]


def finish_if_complete(vote):
    if vote.status == "open" and not waiting(vote):
        chain.set_timer(0, lambda vid=vote.id: finish(vid))


def finish(vid):
    """End vote ``vid`` if it is still open. A generator."""
    vote = FederalVote["id", vid]
    if vote is not None and vote.status == "open":
        yield from finalize(vote)


def finalize(vote):
    """Decide the vote, once every leg is in or its deadline has passed. A passed vote runs its action here as the realm:
    under a proposal of the realm that records who decided it, as any act of the realm has one. A generator."""
    missing = waiting(vote)
    if missing and (chain.now() <= vote.deadline or vote.rule["absent"] == "wait"):
        raise Conflict(f"{vote.id} is waiting for legs from {', '.join(missing)}")
    status, tally = count(vote)
    if vote.rule.get("decided_by") == "codex":
        status, reason = yield from judged(vote, tally)
        tally = {**tally, "reason": reason} if reason else tally
    vote.status, vote.open_to, vote.tally = status, "", tally
    if status == "passed":
        result = yield from execute(vote, tally)
        vote = find(FederalVote, vote.id)  # read again: the action may have called other canisters
        vote.tally = {**tally, "result": result}
    for leg in list(vote.legs):
        chain.set_timer(0, lambda key=leg.quarter: nudge(key))
    return {"vote": vote.id, "status": status, **tally}


def execute(vote, tally):
    action = vote.action
    here = chain.self_id()
    try:
        p = proposals.new_proposal(f"{vote.id}: {action.get('title') or action['op']}", here, here, proposals.root(),
                                   {"op": action["op"], "args": action.get("args") or {}},
                                   f"Decided by the member realms in {vote.id}")
    except Fail as e:
        return {"ok": False, "error": str(e), "kind": e.kind}
    proposals.end(p, "accepted")
    p.tally = {"yes": tally["yes"], "no": tally["no"], "abstain": 0, "eligible": tally["realms"], "voters": "member_realms"}
    yield from proposals.run_action(p)
    return {**(find(Proposal, p.id).result or {}), "proposal": p.id}


# ---- The member realm: the votes it casts


def open_here(realm):
    return [mine for mine in each(MembershipVote, "status", "open") if mine.realm == realm]


@op("sync_source.manage", governed=proposals.realm_wide)
def membership_vote_cast(c, args):
    """What a member realm with quarters votes on in each of them: its word on ``vote`` of ``realm``, a realm it is a
    member of. It changes nothing by itself: the capital reports the result there."""
    return {}


@op("realm.data_view", read=True, returns="votes")
def membership_vote_list(c, args):
    """The votes of the realms this one is a member of, as this realm casts them, ``count`` at a time from row ``from``;
    with ``status`` (open, reported, closed) only those: each with its ``realm``, ``vote``, ``title``, ``action``,
    ``deadline``, the ``proposal`` or ``federal_vote`` that decides it here, and its ``outcome``. Also ``memberships``, each
    with the ``invoices`` it has billed this realm and the ``error`` of the last look, if it failed. Returns ``votes`` and
    ``next``."""
    rows, nxt = page_by(MembershipVote, "status", args["status"], args) if args.get("status") else page(MembershipVote, args)
    members = [{**membership_view(m), "invoices": m.invoices, "error": m.error} for m in links.links_of(Membership)]
    return {"votes": [view(row) for row in rows], "memberships": members, "next": nxt}


def deciding(realm, vote, action):
    """Who decides this realm's word on ``vote`` of ``realm``: the department its codex names, or the whole realm. A
    single-file codex answers with its hook ``member_realm_vote`` (``{"department": id}``), a layered one with
    ``compute_member_realm_report`` (the id). A codex that fails leaves it to the whole realm. A generator."""
    chosen = None
    try:
        out = yield from codex.hook("member_realm_vote", {"realm": realm, "vote": vote, "action": action})
        if out is not None:
            chosen = (out.get("result") or {}).get("department") if out.get("ok") else None
        elif legislation.own_word("member_realm_report"):
            chosen = yield from codex.compute("member_realm_report", {"realm": realm, "vote": vote, "action": action})
    except Exception:  # noqa: BLE001  the codex records its own failure
        chosen = None
    found = Department["id", chosen] if isinstance(chosen, str) and chosen else None
    return found or proposals.root()


def listed(v):
    """Whether ``v`` reads as a vote as ``federal_vote_list`` lists it, of a size this realm takes: the whole vote at most
    VOTE_MAX characters as JSON, its action ACTION_MAX and its rule RULE_MAX, with a hash in text. Nothing of it is hashed
    here (``sealed``)."""
    if not isinstance(v, dict) or len(json.dumps(v)) > VOTE_MAX:
        return False
    action = v.get("action")
    return (isinstance(action, dict) and isinstance(action.get("op"), str) and isinstance(v.get("rule"), dict)
            and isinstance(v.get("id"), str) and 0 < len(v["id"]) <= 100 and type(v.get("deadline")) is int
            and isinstance(v.get("hash"), str) and len(json.dumps(action)) <= ACTION_MAX
            and len(json.dumps(v["rule"])) <= RULE_MAX)


def sealed(v):
    """Whether the hash ``v`` was published with is that of its action, rule and deadline: what this realm puts to its
    members is what the other realm counts. It costs about 84,000 instructions a character (HASHED_MAX)."""
    return federation.freeze(v["action"], v["rule"], v["deadline"]) == v["hash"]


def readable(v):
    """Whether ``v`` is a vote as ``federal_vote_list`` lists it, and the one its hash says: what another realm sends is
    checked before it is kept, its size before anything of it is hashed."""
    return listed(v) and sealed(v)


def begin(realm, name, v):
    """Put vote ``v`` of ``realm`` to this realm. The vote here ends before the one there does, so that its result arrives
    in time: a quarter of the time left earlier, two hours at most. A generator."""
    left = v["deadline"] - chain.now()
    if left <= 0:
        return
    action, title = v["action"], str(v["action"].get("title") or v["action"]["op"])[:200]
    department = yield from deciding(realm, v["id"], action)
    key = f"{realm}:{v['id']}"
    if MembershipVote["id", key] is not None or Membership["id", realm].status != "active":
        return  # another look began it, or the realm left, while the codex answered
    row = {"id": key, "realm": realm, "vote": v["id"], "title": title, "action": action, "hash": v["hash"],
           "deadline": v["deadline"]}
    deadline, here = chain.now() + left - min(2 * HOUR, left // 4), chain.self_id()
    heading = f"{name}, {v['id']}: {title}"
    if department.is_root and next(iter(each(Quarter, "status", "active")), None) is not None:
        question = {"op": "membership_vote_cast", "args": {"realm": realm, "vote": v["id"]}, "title": heading}
        MembershipVote(**row)  # before the quarters are asked, so that a look meanwhile does not begin it again
        try:
            opened = yield from federation.open_vote(question, here, here, here, deadline=deadline)
        except Exception:  # noqa: BLE001  a quarter did not answer: the vote is put to all of them at the next look
            MembershipVote["id", key].delete()
            raise
        MembershipVote["id", key].federal_vote = opened["vote"]
        return
    about = (f"This realm's vote in {name}, a realm it is a member of. If {name} passes it, this runs there, not here:\n\n"
             + json.dumps({"op": action["op"], "args": action.get("args") or {}}, ensure_ascii=False, indent=1)[:4000])
    p = proposals.new_proposal(heading, here, here, department, None, about)
    if not p.deadline or p.deadline > deadline:
        p.deadline = deadline
        proposals.arm(p)
    MembershipVote(**row, proposal_id=p.id)


def result(mine):
    """This realm's leg once its own vote has ended, None before: the proposal, or the vote of its quarters."""
    if mine.federal_vote:
        vote = FederalVote["id", mine.federal_vote]
        if vote is None or vote.status not in ("passed", "failed"):
            return None
        return {"outcome": vote.status, **federation.votes_in(vote)}
    p = Proposal["id", mine.proposal_id] if mine.proposal_id else None
    if p is None or p.status == "voting":
        return None
    tally = p.tally or {}
    return {"outcome": "passed" if p.status in PASSED else "failed",
            **{k: int(tally.get(k, 0)) for k in ("yes", "no", "abstain", "eligible")}}


def settle_quarters(vid):
    """After its deadline, or once their votes are decided, have each quarter settle and report its leg of this realm's own
    vote ``vid``, then decide it. One that has not decided yet refuses, and is asked again at the next look. A generator."""
    vote = FederalVote["id", vid]
    if vote is None or vote.status != "open":
        return
    for key in [leg.quarter for leg in vote.legs if leg.status == "open" and leg.quarter != chain.self_id()]:
        try:
            yield from quarters.ask(key, "federal_vote_finalize", {"vote": vid})
        except Exception:  # noqa: BLE001  the quarter is stopped: the vote waits for it, or not, by its rule
            pass
    try:
        yield from federation.finalize(find(FederalVote, vid))
    except Conflict:
        pass  # still open


def withdraw(mine):
    """The vote there ended, or this realm left, before this one was cast: it is not asked any more."""
    p = Proposal["id", mine.proposal_id] if mine.proposal_id else None
    if p is not None and p.status in proposals.OPEN:
        proposals.end(p, "withdrawn")
    vote = FederalVote["id", mine.federal_vote] if mine.federal_vote else None
    if vote is not None and vote.status == "open":
        chain.set_timer(0, lambda vid=vote.id: cancel(vid))
    mine.status = "closed"


def cancel(vid):
    vote = FederalVote["id", vid]
    if vote is not None and vote.status == "open":
        yield from federation.cancel(vote)


def votes_of(key):
    """``(votes, whole)``: the open votes of realm ``key`` that wait for this one's leg, by id, read a page at a time and
    ``VOTES_MAX`` or a few more of them, and whether they are all. A generator."""
    found, start = {}, 1
    for _ in range(PAGES_MAX):
        reply = yield from records.ask_realm(key, "federal_vote_list", {
            "status": "open", "voters": "member_realms", "caster": chain.self_id(), "from": start})
        votes, start = reply.get("votes"), reply.get("next")
        found.update({v["id"]: v for v in (votes if isinstance(votes, list) else [])[:VOTES_MAX] if listed(v)})
        if type(start) is not int or len(found) >= VOTES_MAX:
            break
    return found, start is None


def visit(key):
    """Look at one realm this one is a member of: put its new votes to this realm, withdraw those that ended there, report
    the ones decided here, and read its invoices. A generator."""
    link, refused = Membership["id", key], ""
    theirs, whole = yield from votes_of(key)
    for mine in open_here(key):  # a vote begun here was hashed then: the one listed is it when its hash is the same
        if whole and (mine.vote not in theirs or theirs[mine.vote]["hash"] != mine.hash):
            withdraw(mine)
    room, budget = OPEN_MAX - len(open_here(key)), HASHED_MAX
    for vid, v in theirs.items():
        if room <= 0:
            break  # the others are begun at a later look, once some of these have ended
        if MembershipVote["id", f"{key}:{vid}"] is not None:
            continue
        size = len(json.dumps(v))
        if size > budget:
            break  # hashed at a later look: one visit hashes HASHED_MAX characters at most
        budget -= size
        if sealed(v):  # else its hash is not its own, and it is never put to the members
            yield from begin(key, link.name, v)
            room -= MembershipVote["id", f"{key}:{vid}"] is not None
    reported = False
    for mine in open_here(key):
        if mine.federal_vote:
            yield from settle_quarters(mine.federal_vote)
            mine = MembershipVote["id", mine.id]
        leg = result(mine)
        if leg is not None and mine.status == "open":
            try:
                yield from records.ask_realm(key, "member_realm_report", {
                    "population": population(), "leg": {"vote": mine.vote, "hash": mine.hash, **leg}})
            except Fail as e:  # the vote closed meanwhile, for one: the other legs are reported all the same
                refused = refused or str(e)
                if chain.now() > mine.deadline and (theirs.get(mine.vote) or {}).get("hash") != mine.hash:
                    withdraw(mine)  # it ended there and takes no leg: it holds no place among the open ones here
                continue
            mine, reported = MembershipVote["id", mine.id], True
            mine.status, mine.outcome = "reported", leg["outcome"]
            mine.yes, mine.no, mine.abstain, mine.eligible = (leg[k] for k in ("yes", "no", "abstain", "eligible"))
    link = Membership["id", key]
    if not reported and (link.told != population() or chain.now() - link.reported_at >= DAY):
        yield from records.ask_realm(key, "member_realm_report", {"population": population()})
        reported = True
    if reported:
        link = Membership["id", key]
        link.told, link.reported_at = population(), chain.now()
    for bill in Membership["id", key].invoices[:5]:  # one it has paid since the last look is checked there, which books it
        try:
            yield from records.ask_realm(key, "invoice_check", {"invoice": bill["id"]})
        except Fail:
            pass  # its ledger does not answer: it is asked again at the next look
    billed = (yield from records.ask_realm(key, "my_invoices", {"count": INVOICES_MAX})).get("invoices")
    if isinstance(billed, list) and len(json.dumps(billed)) <= 50_000:
        kept = [invoice_kept(i) for i in billed[:INVOICES_MAX]]
        Membership["id", key].invoices = [i for i in kept if i is not None]
    if refused:
        raise Fail(refused)  # noted by the look


def invoice_kept(invoice):
    """An invoice another realm lists as billed to this one, as this realm keeps it to show: its ``id`` and its ``status``
    (pending or overdue, else None), and of its other INVOICE_FIELDS those of their type; nothing else it sent."""
    if not (isinstance(invoice, dict) and INVOICE_FIELDS["id"](invoice.get("id"))
            and INVOICE_FIELDS["status"](invoice.get("status"))):
        return None
    return {field: invoice[field] for field, right in INVOICE_FIELDS.items() if field in invoice and right(invoice[field])}


def population():
    """The realm's members: the capital's own, and those each of its quarters last reported."""
    return quarters.population() + sum(q.population for q in quarters.known())


# ---- When both sides look


def needed():
    return any(m.status != "ended" for cls in (Membership, MemberRealm) for m in links.links_of(cls)) or bool(open_votes())


def arm():
    """The hourly look, while the realm has a membership on either side or a vote open: one chain of timers."""
    if not _timer["armed"] and needed():
        _timer["armed"] = True
        chain.set_timer(HOUR, tick)


def resume():
    """Timers do not survive an upgrade, nor does a look or a visit waiting or under way: the batches of votes still to
    withdraw after a membership ended, and of legs to cancel, start again."""
    _timer["armed"] = False
    _looks["set"] = False
    _visiting.clear()
    for link in each(Membership, "status", "ended"):
        if open_here(link.id):
            chain.set_timer(0, lambda key=link.id: withdraw_some(key))
    for link in each(MemberRealm, "status", "ended"):
        chain.set_timer(0, lambda key=link.id: cancel_legs(key))
    arm()


def tick():
    _timer["armed"] = False
    arm()  # first: a look that fails leaves the next one set
    request_look()


def request_look():
    """A look soon: at once when the last one started LOOK_PAUSE ago or more, else when that pause is over. At most one
    waits at a time, and one that waits answers every notice that comes meanwhile, so none is lost: whoever can tell this
    realm to look (link_notify, from any realm it is linked to) makes it look once a pause at most, however often it
    tells it. A look whose message trapped, taking the end of its wait with it, is set again by the next request, the
    hourly tick's at the latest."""
    if _looks["set"] and chain.now() <= _looks["due"] + LOOK_PAUSE:
        return  # one waits; one that has not run a pause after it was due was lost, its message trapped
    due = max(chain.now(), _looks["last"] + LOOK_PAUSE)
    _looks.update(set=True, due=due)
    chain.set_timer(due - chain.now(), started)


def started():
    """The look that waited."""
    _looks.update(set=False, last=chain.now())
    look()


def look():
    """End the votes whose deadline has passed, then look at each realm this one is a member of: each in a message of its
    own, so that a vote whose action traps or waits for good, or a realm that does, holds up no other. It awaits
    nothing itself."""
    if quarters.federated():
        return
    for vid in [v.id for v in open_votes() if chain.now() > v.deadline]:
        chain.set_timer(0, lambda vid=vid: finish_due(vid))
    for key in [m.id for m in each(Membership, "status", "active")]:
        began = _visiting.get(key)
        if began is not None and chain.now() - began < VISIT_STUCK:
            continue  # still under way: it is not visited twice at once
        _visiting[key] = chain.now()
        chain.set_timer(0, lambda key=key, began=chain.now(): visit_alone(key, began))


def finish_due(vid):
    """End vote ``vid``, past its deadline, in a message of its own. A generator."""
    try:
        yield from finish(vid)
    except Conflict:
        pass  # its rule waits for every leg


def visit_alone(key, began):
    """The visit of one realm this one is a member of, in a message of its own: one that traps, or waits for an answer
    that never comes, holds up no other. What fails is noted on the membership. Its mark is cleared at the end, unless a
    newer visit has taken its place since. A generator."""
    error = ""
    try:
        yield from visit(key)
    except Exception as e:  # noqa: BLE001  whatever fails for one realm, the others are still looked at
        error = str(e)[:300]
    finally:
        if _visiting.get(key) == began:
            del _visiting[key]
    if Membership["id", key] is not None:
        Membership["id", key].error = error
